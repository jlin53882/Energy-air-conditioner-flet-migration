"""近共沸／非共沸混合冷媒（R410A、R407C）在管路設計中的泡點、露點語意。"""

from dataclasses import replace
from pathlib import Path

import CoolProp.CoolProp as CP
import pytest

from application.engineering.piping_design.presentation import Fmt, state_rows
from domain.engineering.piping_design.common import Metering
from domain.engineering.piping_design.inputs import StudyConditions
from domain.engineering.piping_design.properties import FluidModel
from domain.engineering.piping_design.results import ValidCombination
from domain.engineering.piping_design.study import solve_study
from domain.thermodynamics.state_service import DESIGN_BLENDS, ThermodynamicStateService
from domain.units.converter import CanonicalUnitConverter
from tests.engineering.piping_design.test_ui import _texts

BLENDS = DESIGN_BLENDS
SEGMENTS = 50  # 這裡只看泡點、露點語意，不看分段精度


@pytest.fixture(scope="module")
def provider():
    return ThermodynamicStateService(CanonicalUnitConverter())


@pytest.fixture(scope="module")
def studies(provider):
    """每種冷媒只解一次，供本檔測試共用。"""
    return {fluid: solve_study(provider, replace(StudyConditions(), fluid=fluid, segments=SEGMENTS)) for fluid in BLENDS}


@pytest.mark.parametrize("name, expected", [("R410A", "R410A"), (" r407c ", "R407C"), ("R32", "R32")])
def test_design_fluid_accepts_supported_blends(provider, name, expected):
    assert provider.resolve_design_fluid(name) == expected


@pytest.mark.parametrize("name", ["R404A", "R454B", "R32&R125", "nonsense"])
def test_design_fluid_rejects_unsupported(provider, name):
    with pytest.raises(ValueError):
        provider.resolve_design_fluid(name)


@pytest.mark.parametrize("name", ["R404A", "R32&R125"])
def test_unsupported_blend_message_names_supported_blends(provider, name):
    with pytest.raises(ValueError, match="R410A、R407C"):
        provider.resolve_design_fluid(name)


def test_hint_and_user_guide_list_every_supported_blend():
    """支援清單改了，欄位提示與使用說明也要一起改，否則使用者看到的範圍是錯的。"""
    root = Path(__file__).resolve().parents[3]
    for name in ("Flet_ui/ui/views/piping_design/tab_cycle.py", "docs/piping_design/user_guide.md"):
        text = (root / name).read_text(encoding="utf-8")
        assert all(blend in text for blend in DESIGN_BLENDS), f"{name} 沒有列出全部支援的混合冷媒 {DESIGN_BLENDS}"


def test_pure_only_resolver_is_unchanged(provider):
    with pytest.raises(ValueError):
        provider.resolve_pure_fluid("R410A")


@pytest.mark.parametrize("fluid", ("R32", *BLENDS))
def test_saturation_reports_bubble_and_dew(provider, fluid):
    sat = FluidModel(provider, fluid).saturation(1.5e6)
    assert sat.bubble_temperature_k == pytest.approx(CP.PropsSI("T", "P", 1.5e6, "Q", 0, fluid), abs=1e-6)
    assert sat.dew_temperature_k == pytest.approx(CP.PropsSI("T", "P", 1.5e6, "Q", 1, fluid), abs=1e-6)


@pytest.mark.parametrize("fluid", BLENDS)
def test_study_uses_dew_for_evaporation_and_bubble_for_condensing(studies, fluid):
    result = studies[fluid]
    conditions = result.conditions
    boundary = result.boundary
    assert boundary.evaporating_pressure_pa == pytest.approx(
        CP.PropsSI("P", "T", conditions.evaporating_temperature_k, "Q", 1, fluid), rel=1e-9)
    assert boundary.condensing_pressure_pa == pytest.approx(
        CP.PropsSI("P", "T", conditions.condensing_temperature_k, "Q", 0, fluid), rel=1e-9)
    combo = result.combinations[("acr_3_8", "acr_5_8")]
    assert isinstance(combo, ValidCombination), combo
    # 沿程裕度：液管對泡點、吸氣管對露點
    first_liquid, first_suction = combo.liquid.profile[0], combo.suction.profile[0]
    assert first_liquid.margin_k == pytest.approx(conditions.subcooling_k, abs=0.05)
    assert first_suction.margin_k == pytest.approx(conditions.superheat_k, abs=0.05)


def test_discharge_superheat_is_measured_from_dew_point(studies):
    result = studies["R407C"]
    conditions = result.conditions
    cycle = result.combinations[("acr_3_8", "acr_5_8")].cycle
    dew = CP.PropsSI("T", "P", cycle.condensing_pressure_pa, "Q", 1, "R407C")
    expected = Fmt("SI").delta_t(cycle.states["2"].temperature_k - dew)
    assert state_rows(cycle, Fmt("SI"), conditions)[1][-2] == f"SH {expected}"


@pytest.mark.parametrize("fluid", BLENDS)
def test_blend_runs_through_every_tab_diagram_and_export(tmp_path, fluid):
    """計算後逐一切分頁、建立 P-h 圖資料並匯出。"""
    from Flet_ui.engineering.piping_design_composition import build_piping_design
    from Flet_ui.ui.calculation_runner import run_work
    from Flet_ui.ui.views.piping_design import PipingDesignView
    from infrastructure.storage.json_document_store import JsonDocumentStore

    class InlineRunner:
        def submit(self, work, on_done):
            on_done(run_work(work))

    session, services = build_piping_design(JsonDocumentStore(tmp_path / "cases"), tmp_path / "out")
    session.with_conditions(metering=Metering.INDOOR, heating=None)
    view = PipingDesignView(session, runner=InlineRunner(), services=services)
    session.set_conditions(StudyConditions(fluid=fluid, segments=20))
    session.run_blocking()
    view.select("cycle")
    assert "研究級" in "".join(_texts(view.tabs["cycle"]._summary()))
    for key in view.tabs:
        view.select(key)
    selection = session.selection
    dome, *_ = services.diagram_data(session.result, selection.liquid_size_id, selection.suction_size_id)
    assert dome.fluid == fluid
    assert all(path.exists() for path in services.export(session, "blend"))
