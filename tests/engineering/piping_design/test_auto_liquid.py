"""雙管自動選型與未達標的研究結果。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from application.engineering.piping_design.auto_liquid import ALL_FLASH_TEXT, auto_liquid_notice
from application.engineering.piping_design.presentation import Fmt, UnitSystem
from application.engineering.piping_design.session import PipingDesignSession, smallest_non_flashing
from domain.engineering.piping_design.inputs import PipeSelection, StudyConditions
from domain.engineering.piping_design.results import ValidCombination
from domain.thermodynamics.state_service import ThermodynamicStateService
from domain.units.converter import CanonicalUnitConverter

FMT = Fmt(UnitSystem.SI)


@pytest.fixture(scope="module")
def provider():
    return ThermodynamicStateService(CanonicalUnitConverter())


def _run(provider, capacity_w: float, selection: PipeSelection | None = None, **changes) -> PipingDesignSession:
    session = PipingDesignSession(provider)
    session.set_conditions(replace(StudyConditions(segments=20), capacity_w=capacity_w, **changes))
    if selection is not None:
        session.set_selection(selection)
    session.run_blocking()
    return session


def test_flashing_liquid_is_replaced_by_the_smallest_non_flashing_size(provider):
    session = _run(provider, 15000.0)  # 預設選 2 分：15 kW 下 2 分閃蒸
    assert session.selection.liquid_size_id == smallest_non_flashing(session.result) == "acr_3_8"
    assert session.selection.liquid_size_id == "acr_3_8" and session.selection.suction_size_id == "acr_3_4"
    assert session.auto_sizing.changed and session.auto_sizing.previous.liquid_size_id == "acr_1_4"
    assert isinstance(session.current_combination(), ValidCombination)  # 照常輸出 COP
    kind, text = auto_liquid_notice(session, FMT)
    assert kind == "info" and "自動選型" in text and "原 " in text and "位置" in text


def test_replaces_manual_pair_even_if_valid(provider):
    session = _run(provider, 5000.0, PipeSelection("acr_5_8", "acr_1_2"))
    assert smallest_non_flashing(session.result) == "acr_1_4" and session.selection.liquid_size_id == "acr_1_4"
    assert session.auto_sizing.changed
    kind, text = auto_liquid_notice(session, FMT)
    assert kind == "info" and "自動選型" in text


def test_unchanged_choice_is_still_labelled_as_automatic(provider):
    session = _run(provider, 5000.0)
    kind, text = auto_liquid_notice(session, FMT)
    assert kind == "ok" and "自動選型" in text and not session.auto_sizing.changed


def test_all_sizes_flashing_keeps_the_invalid_state_and_says_so(provider):
    session = _run(provider, 300000.0, PipeSelection("acr_5_8", "acr_3_4"), total_length_m=30.0, vertical_length_m=5.0)
    assert smallest_non_flashing(session.result) is None
    assert (session.auto_sizing.reason == "全部閃蒸")  # 五條都真的是閃蒸
    assert session.selection == PipeSelection("acr_5_8", "acr_3_4")  # 沒有可選尺寸：沿用原選擇，不重設成預設
    assert not isinstance(session.current_combination(), ValidCombination)
    assert auto_liquid_notice(session, FMT) == ("er", ALL_FLASH_TEXT) and "2～6 分" in ALL_FLASH_TEXT


def test_manual_pick_after_calculation_is_flagged_until_next_calculation(provider):
    session = _run(provider, 5000.0)
    session.set_selection(PipeSelection("acr_5_8", "acr_1_2"))
    assert session.selection_is_manual
    kind, text = auto_liquid_notice(session, FMT)
    assert kind == "w" and "手動" in text and "重新自動選型" in text
    session.run_blocking()
    assert not session.selection_is_manual and session.selection.liquid_size_id == "acr_1_4"


def test_zero_subcooling_is_not_reported_as_flash(provider):
    """SC4 = 0 時 2～6 分都回傳飽和邊界（不是閃蒸）：訊息不可說成「都會閃蒸」。"""
    session = _run(provider, 5000.0, subcooling_k=0.0)
    assert smallest_non_flashing(session.result) is None
    kind, text = auto_liquid_notice(session, FMT)
    assert not (session.auto_sizing.reason == "全部閃蒸") and kind == "er" and "不全是閃蒸" in text and text != ALL_FLASH_TEXT


def test_loading_a_case_voids_a_running_calculation(provider):
    """計算中載入案例：舊工作之後完成也不可改寫載入的管徑或結果。"""
    session = PipingDesignSession(provider)
    session.set_conditions(StudyConditions())
    generation, snapshot, _work = session.start_work()
    session.invalidate_work()
    session.set_selection(PipeSelection("acr_5_8", "acr_5_8"))
    assert session.accept(generation, snapshot, None, None) is False
    assert session.selection == PipeSelection("acr_5_8", "acr_5_8") and session.result is None


def test_stale_completion_after_case_load_is_ignored_and_failed_state_does_not_block_apply(provider):
    from application.engineering.piping_design.session import JobState
    from Flet_ui.ui.views.piping_design.tab_pipe import BUSY

    assert JobState.FAILED not in BUSY and JobState.RUNNING in BUSY and JobState.CANCELLING in BUSY
    session = PipingDesignSession(provider)
    generation, _snapshot, _work = session.start_work()
    session.invalidate_work()
    assert session.is_current(generation) is False and session.job_state == JobState.IDLE


@pytest.mark.parametrize("fluid", ["R32", "R22", "R134a", "R290"])
def test_each_fluid_uses_its_own_limits(provider, fluid):
    from CoolProp.CoolProp import PropsSI

    session = _run(provider, 5000, fluid=fluid)
    r = session.result
    assert isinstance(session.current_combination(), ValidCombination)
    for limit, temp, q, delta in [(r.suction_limit_pa, 280.15, 1, 1.5), (r.liquid_reference_pa, 318.15, 0, 1.0)]:
        expected = PropsSI("P", "T", temp, "Q", q, fluid) - PropsSI("P", "T", temp - delta, "Q", q, fluid)
        assert limit == pytest.approx(expected)


def test_lift_is_not_friction(provider):
    session = _run(provider, 5000, total_length_m=30, vertical_length_m=12)
    assert session.selection == PipeSelection("acr_1_4", "acr_1_2")
    assert not session.auto_sizing.reason
    assert "總壓降超過" in auto_liquid_notice(session, FMT)[1]


def test_low_subcooling_margin_warns_but_does_not_reject(provider):
    session = _run(provider, 8000, fluid="R410A")
    assert 0.5 < session.current_combination().liquid.min_margin_k < 2
    kind, text = auto_liquid_notice(session, FMT)
    assert kind == "w" and "低於參考值 2.00 K" in text and not session.auto_sizing.reason
    # 貼近飽和線的管徑仍要淘汰：R32 16 kW、10 m 的 2 分只剩約 0.15 K
    near = _run(provider, 16000, total_length_m=10)
    assert 0 < near.result.liquid_lines["acr_1_4"].min_margin_k < 0.5
    assert near.selection == PipeSelection("acr_3_8", "acr_5_8")


def test_low_sc_keeps_valid_pair_for_comparison(provider):
    original = PipeSelection("acr_3_8", "acr_5_8")
    session = _run(provider, 5000, original, subcooling_k=1)
    assert session.selection == original
    assert "未達選型條件" in auto_liquid_notice(session, FMT)[1]


def test_suction_only_manual_change_and_recalculation(provider):
    session = _run(provider, 10000)
    assert session.selection == PipeSelection("acr_1_4", "acr_5_8")
    session.set_selection(PipeSelection("acr_3_8", "acr_1_2"))
    assert session.selection_is_manual
    session.run_blocking()
    assert session.selection == PipeSelection("acr_1_4", "acr_5_8")


def test_limits_are_inclusive_but_sc_is_strict(provider):
    from application.engineering.piping_design.session import choose_pipes

    r = _run(provider, 5000).result
    line = r.liquid_lines["acr_1_4"]
    r = replace(r, suction_limit_pa=r.suction_lines["acr_1_2"].dp_friction_with_elbows_pa)
    assert choose_pipes(r, PipeSelection("acr_5_8", "acr_5_8")).selection == PipeSelection()
    r = replace(r, liquid_lines={**r.liquid_lines, "acr_1_4": replace(line, min_margin_k=0.5)})
    assert choose_pipes(r, PipeSelection()).selection.liquid_size_id == "acr_3_8"


@pytest.mark.parametrize("fluid, capacity_w, expected", [
    ("R410A", 3500, ("acr_1_4", "acr_1_2")), ("R410A", 5000, ("acr_1_4", "acr_1_2")),
    ("R410A", 6000, ("acr_1_4", "acr_5_8")), ("R410A", 7100, ("acr_1_4", "acr_5_8")),
    ("R410A", 8000, ("acr_1_4", "acr_5_8")), ("R410A", 10000, ("acr_3_8", "acr_5_8")),
    ("R32", 2500, ("acr_1_4", "acr_3_8")), ("R32", 5000, ("acr_1_4", "acr_1_2")),
    ("R32", 7100, ("acr_1_4", "acr_1_2")), ("R32", 8000, ("acr_1_4", "acr_5_8")),
])
def test_household_sizes_match_practice(provider, fluid, capacity_w, expected):
    """家用容量的選型結果。R410A 5 kW 曾因液管、吸氣管都用 1 K 淘汰而選成 3／5 分；
    7.1、8 kW 曾因過冷裕量 2 K 淘汰 2 分液管，與日立 63～90 級的 2／5 分不符。"""
    session = _run(provider, capacity_w, fluid=fluid)
    assert session.selection == PipeSelection(*expected) and not session.auto_sizing.reason


def test_friction_over_reference_warns_but_does_not_reject(provider):
    from application.engineering.piping_design.auto_liquid import sizing_status

    session = _run(provider, 5000, fluid="R410A")
    study, combo = session.result, session.current_combination()
    assert all(line.profile[-1].friction_delta_t_k > 1 for line in (combo.liquid, combo.suction))
    kind, text = auto_liquid_notice(session, FMT)
    assert kind == "w" and "液管摩擦等效" in text and "吸氣管摩擦等效" in text
    assert f"COP 相對無管路 {combo.delta_cop_percent:+.1f}%" in text
    assert sizing_status(session, combo.suction, study.suction_limit_pa) == ("自動選型・摩擦超過參考值", "w")
    # 沒有超過參考值時不可出現提醒
    assert "摩擦等效" not in auto_liquid_notice(_run(provider, 5000), FMT)[1]


def test_missing_liquid_reference_does_not_block_sizing(provider):
    from application.engineering.piping_design.session import choose_pipes

    r = replace(_run(provider, 5000).result, liquid_reference_pa=None)
    assert not choose_pipes(r, PipeSelection()).reason


def test_missing_limit_and_invalid_previous_pair_do_not_claim_success(provider):
    from application.engineering.piping_design.session import choose_pipes

    r = _run(provider, 5000).result
    previous = PipeSelection("acr_1_4", "acr_1_4")
    for limit in (None, 0.0):
        auto = choose_pipes(replace(r, suction_limit_pa=limit), previous)
        assert auto.reason and auto.selection != previous
        assert isinstance(r.combination(auto.selection.liquid_size_id, auto.selection.suction_size_id), ValidCombination)


def test_high_condensing_temperature_does_not_break_dome(provider):
    from application.engineering.piping_design.diagrams import build_dome
    from domain.engineering.piping_design.properties import FluidModel

    dome = build_dome(FluidModel(provider, "R32"), 233.15, 363.15)
    assert dome.critical and dome.liquid[-1] == dome.vapor[-1] == dome.critical
