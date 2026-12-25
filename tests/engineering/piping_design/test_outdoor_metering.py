"""室外節流（冷房）：細管為閥後兩相流，由蒸發器入口反推；室內節流的結果不變。"""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from application.engineering.piping_design.session import choose_pipes
from domain.engineering.piping_design.common import FailureCode, IndoorPosition, Metering
from domain.engineering.piping_design.cycle import solve_boundary
from domain.engineering.piping_design.inputs import PipeSelection, StudyConditions
from domain.engineering.piping_design.properties import FluidModel
from domain.engineering.piping_design.results import InvalidPhysicalState, LineSolution, ValidCombination, max_thin_dp_share
from domain.engineering.piping_design.study import solve_line, solve_study
from domain.thermodynamics.state_service import ThermodynamicStateService
from domain.units.converter import CanonicalUnitConverter

OUTDOOR = StudyConditions(metering=Metering.OUTDOOR, segments=50)


@pytest.fixture(scope="module")
def provider():
    return ThermodynamicStateService(CanonicalUnitConverter())


@pytest.fixture(scope="module")
def outdoor(provider):
    return solve_study(provider, OUTDOOR)


def thin(provider, conditions, size_id="acr_1_4"):
    model = FluidModel(provider, conditions.fluid)
    return solve_line(model, "liquid", size_id, conditions, solve_boundary(model, conditions))


def test_states_follow_the_outdoor_valve_layout(outdoor):
    combo = outdoor.combination("acr_1_4", "acr_1_2")
    s = combo.cycle.states
    assert list(s) == ["1", "2", "3", "4", "5", "6", "7", "8"]
    assert (s["5"].pressure_pa, s["5"].enthalpy_j_kg) == (s["4"].pressure_pa, s["4"].enthalpy_j_kg)  # 閥在室外機內
    assert s["6"].enthalpy_j_kg == pytest.approx(s["4"].enthalpy_j_kg, abs=1e-6)
    assert s["6"].pressure_pa == pytest.approx(combo.liquid.inlet_pressure_pa)
    assert s["7"].pressure_pa == pytest.approx(outdoor.boundary.evaporating_pressure_pa)
    assert s["6"].enthalpy_j_kg - s["7"].enthalpy_j_kg == pytest.approx(9.80665 * 5.0, abs=1e-6)
    assert s["4"].pressure_pa > s["6"].pressure_pa > s["7"].pressure_pa
    assert 0 < s["6"].quality < s["7"].quality < 1
    assert abs(combo.cycle.performance.energy_balance_residual_w) < 1e-6


def test_thin_pipe_does_not_change_the_ideal_cop(provider, outdoor):
    indoor = solve_study(provider, replace(OUTDOOR, metering=Metering.INDOOR))
    a, b = (x.combination("acr_3_8", "acr_1_2").cycle.performance for x in (outdoor, indoor))
    assert a.cop == pytest.approx(b.cop, rel=1e-12) and a.mass_flow_kg_s == pytest.approx(b.mass_flow_kg_s, rel=1e-12)
    cops = {c.cycle.performance.cop for (_l, s), c in outdoor.combinations.items()
            if s == "acr_1_2" and isinstance(c, ValidCombination)}
    assert len(cops) == 1


def test_profile_is_in_flow_direction_and_pressure_closes(outdoor):
    line = outdoor.liquid_lines["acr_1_4"]
    assert line.two_phase and [p.position_m for p in line.profile] == sorted(p.position_m for p in line.profile)
    first, last = line.profile[0], line.profile[-1]
    assert first.pressure_pa - last.pressure_pa == pytest.approx(line.dp_total_pa, abs=1e-6)
    assert last.dp_acceleration_cum_pa == line.dp_acceleration_pa > 0
    assert line.dp_elevation_pa > 0 and line.dp_friction_pa > 0


def test_one_segment_matches_hand_calculation(provider):
    """短管、水平、無彎頭：f·(L/D)·G²/(2ρ)＋G²·Δ(1/ρ)，摩擦係數以 Colebrook 式獨立反算。"""
    c = replace(OUTDOOR, total_length_m=0.1, vertical_length_m=0.0, elbows_per_line=0, segments=2)
    line = thin(provider, c)
    d = line.tube.inner_diameter_m
    flux = line.mass_flow_kg_s / (math.pi * d * d / 4)
    a, b = line.profile[0], line.profile[-1]
    re = flux * d / a.viscosity_pa_s
    f = 0.02
    for _ in range(50):
        f = (-2 * math.log10(1.5e-6 / d / 3.7 + 2.51 / (re * math.sqrt(f)))) ** -2
    expected = f * 0.1 / d * flux**2 / 2 / a.density_kg_m3 + flux**2 * (1 / b.density_kg_m3 - 1 / a.density_kg_m3)
    assert line.dp_total_pa == pytest.approx(expected, rel=2e-3)


def test_zero_length_limit_returns_to_the_evaporating_pressure(provider):
    line = thin(provider, replace(OUTDOOR, total_length_m=1e-6, vertical_length_m=0.0, elbows_per_line=0))
    assert line.dp_total_pa == pytest.approx(0.0, abs=0.1)


@pytest.mark.parametrize("capacity_kw", [2.5, 5.0, 7.1])
def test_refining_segments_converges(provider, capacity_kw):
    drops = [thin(provider, replace(OUTDOOR, capacity_w=capacity_kw * 1000, segments=n)).dp_total_pa for n in (25, 200)]
    assert drops[0] == pytest.approx(drops[1], rel=5e-3)


def test_drop_grows_with_capacity_and_shrinks_with_diameter(provider):
    by_flow = [thin(provider, replace(OUTDOOR, capacity_w=q)).dp_total_pa for q in (2500.0, 5000.0, 7100.0)]
    assert by_flow == sorted(by_flow)
    assert thin(provider, OUTDOOR, "acr_3_8").dp_total_pa < by_flow[1]


def test_lower_indoor_unit_recovers_static_pressure(provider):
    line = thin(provider, replace(OUTDOOR, indoor_position=IndoorPosition.BELOW), "acr_1_2")
    assert line.dp_elevation_pa < 0


@pytest.mark.parametrize("fluid", ["R32", "R410A", "R407C"])
def test_lever_rule_matches_the_full_flash(provider, fluid):
    line = thin(provider, replace(OUTDOOR, fluid=fluid))
    for sample in (line.profile[0], line.profile[-1]):
        state = provider.calculate_state_si(fluid, [("P", sample.pressure_pa), ("H", sample.enthalpy_j_kg)])
        assert sample.density_kg_m3 == pytest.approx(state["D"], rel=5e-3)
        assert sample.temperature_k == pytest.approx(state["T"], abs=0.2)
        assert sample.quality == pytest.approx(state["Q"], abs=5e-3)


def test_excessive_drop_is_reported_without_a_cop(provider):
    c = replace(OUTDOOR, capacity_w=16_000.0, total_length_m=60.0)
    result = solve_study(provider, c)
    event = result.liquid_lines["acr_1_4"]
    assert isinstance(event, InvalidPhysicalState)
    assert event.code in (FailureCode.INVALID_EXPANSION_PRESSURE, FailureCode.CHOKED_FLOW)
    assert not isinstance(result.combination("acr_1_4", "acr_3_4"), ValidCombination)


def test_old_conditions_without_metering_stay_indoor():
    data = StudyConditions().to_dict()
    del data["metering"]
    assert StudyConditions.from_dict(data).metering == Metering.INDOOR
    assert StudyConditions.from_dict(OUTDOOR.to_dict()) == OUTDOOR


# 日立 NP 系列（R32）實際管徑，經銷商規格頁，2026-12-22 查閱。(kW, 細管, 粗管, 工具的粗管)
HITACHI_NP = (
    (2.2, 2, 3, 3), (2.8, 2, 3, 3), (3.6, 2, 3, 4), (4.1, 2, 3, 4), (5.0, 2, 4, 4), (6.3, 2, 4, 4), (7.2, 2, 4, 4),
    (8.0, 2, 5, 5), (8.7, 2, 5, 5), (11.0, 3, 5, 5), (12.5, 3, 5, 5), (14.0, 3, 5, 5), (16.0, 3, 5, 6),
)
FEN = {"acr_1_4": 2, "acr_3_8": 3, "acr_1_2": 4, "acr_5_8": 5, "acr_3_4": 6}


@pytest.mark.parametrize("capacity_kw, thin_fen, _oem_gas, tool_gas", HITACHI_NP)
def test_default_sizing_against_hitachi_np(provider, capacity_kw, thin_fen, _oem_gas, tool_gas):
    """細管 13 級全部與原廠相同；粗管有 3 級（3.6、4.1、16 kW）工具大一級，屬已知差異。"""
    result = solve_study(provider, replace(OUTDOOR, capacity_w=capacity_kw * 1000, segments=20))
    picked = choose_pipes(result, PipeSelection())
    assert picked.reason == ""
    assert (FEN[picked.selection.liquid_size_id], FEN[picked.selection.suction_size_id]) == (thin_fen, tool_gas)


@pytest.mark.parametrize("capacity_kw, thin_size", ((7.1, "acr_1_4"), (8.0, "acr_1_4"), (8.8, "acr_3_8")))
def test_r410a_sizing_against_maker_data(provider, capacity_kw, thin_size):
    """日立 7.1、8 kW 用 2／5 分，大金北美 8.8 kW 用 3／5 分；各廠差異見 docs/split_ac/reference_digest.md。"""
    result = solve_study(provider, replace(OUTDOOR, fluid="R410A", capacity_w=capacity_kw * 1000, segments=20))
    assert choose_pipes(result, PipeSelection()).selection == PipeSelection(thin_size, "acr_5_8")


def test_only_r410a_has_its_own_thin_limit():
    assert [max_thin_dp_share(x) for x in ("R410A", " r410a ", "R32", "R407C", "R22")] == [0.48, 0.48, 0.43, 0.43, 0.43]


def test_all_thin_pipes_over_the_limit_keep_a_reason(provider):
    result = solve_study(provider, replace(OUTDOOR, segments=20))
    assert all(isinstance(line, LineSolution) for line in result.liquid_lines.values())
    tight = {size: replace(line, available_dp_pa=1.0) for size, line in result.liquid_lines.items()}
    assert choose_pipes(replace(result, liquid_lines=tight), PipeSelection()).reason == "細管壓降超限"
