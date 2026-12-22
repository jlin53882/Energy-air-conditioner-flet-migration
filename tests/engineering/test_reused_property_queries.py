"""測試用的物性查詢重用：結果必須與真實 CoolProp 相同，且測試之間不互相污染。"""

from __future__ import annotations

import pytest

from domain.thermodynamics.state_service import ThermodynamicStateService
from domain.units.converter import CanonicalUnitConverter

STATE = [("P", 1_000_000.0), ("Q", 1.0)]
SINGLE_PHASE = [("T", 320.0), ("D", 20.0)]


@pytest.fixture()
def provider():
    return ThermodynamicStateService(CanonicalUnitConverter())


@pytest.mark.parametrize("policy", ["DEF", "ASHRAE", "IIR"])
def test_reused_state_equals_a_fresh_calculation(provider, reused_property_queries, policy):
    real_state, _real_transport = reused_property_queries
    first = provider.calculate_state_si("R32", STATE, policy)
    assert provider.calculate_state_si("R32", STATE, policy) == first
    # 反覆切換 reference state 後，CoolProp 重算的 H、U 可能差最後一個位元，因此比對到相對 1e-12。
    fresh = real_state(provider, "R32", STATE, policy)
    assert fresh.pop("phase") == first.pop("phase")
    assert fresh == pytest.approx(first, rel=1e-12)


def test_reference_states_are_not_mixed(provider):
    values = {p: provider.calculate_state_si("R32", STATE, p)["H"] for p in ("ASHRAE", "IIR")}
    assert abs(values["ASHRAE"] - values["IIR"]) > 1000


def test_changing_a_result_does_not_affect_later_queries(provider):
    first = provider.calculate_state_si("R32", STATE)
    expected = first["T"]
    first["T"] = -1.0
    assert provider.calculate_state_si("R32", STATE)["T"] == expected
    transport = provider.transport_properties_si("R32", SINGLE_PHASE)
    viscosity = transport["VISCOSITY"]
    transport["VISCOSITY"] = -1.0
    assert provider.transport_properties_si("R32", SINGLE_PHASE)["VISCOSITY"] == viscosity


def test_current_policy_follows_the_active_reference_state(provider):
    provider.calculate_state_si("R32", STATE, "ASHRAE")
    provider.reference_state.set("R32", "ASHRAE")
    ashrae = provider.calculate_state_si("R32", STATE, "CURRENT")["H"]
    provider.reference_state.set("R32", "IIR")
    iir = provider.calculate_state_si("R32", STATE, "CURRENT")["H"]
    provider.reference_state.set("R32", "DEF")
    assert abs(ashrae - iir) > 1000


def test_reused_query_leaves_the_same_active_reference_state(provider):
    expected = provider.calculate_state_si("R32", STATE, "ASHRAE")["H"]
    provider.calculate_state_si("R32", STATE, "IIR")
    provider.calculate_state_si("R32", STATE, "ASHRAE")  # 重用結果，也必須切回 ASHRAE
    assert provider.calculate_state_si("R32", STATE, "CURRENT")["H"] == pytest.approx(expected, rel=1e-12)


@pytest.mark.parametrize("code", ["H", "Hmass"])
def test_transport_by_enthalpy_is_never_reused(provider, code):
    def viscosity(policy):
        provider.reference_state.set("R32", policy)
        return provider.transport_properties_si("R32", [("P", 1_000_000.0), (code, 540_000.0)])["VISCOSITY"]

    first, second = viscosity("ASHRAE"), viscosity("IIR")
    provider.reference_state.set("R32", "DEF")
    assert first != second


def test_failed_queries_still_fail_every_time(provider):
    for _attempt in range(2):
        with pytest.raises(RuntimeError):
            provider.calculate_state_si("R32", [("P", 1e12), ("Q", 1.0)])
