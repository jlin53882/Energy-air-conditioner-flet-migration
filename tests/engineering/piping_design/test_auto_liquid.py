"""液管一律自動選為最小不閃蒸尺寸（James 決定）：15 kW 自動換、6 分也閃蒸、使用者選了不閃蒸的也照樣重設。"""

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
    session.set_conditions(replace(StudyConditions(), capacity_w=capacity_w, **changes))
    if selection is not None:
        session.set_selection(selection)
    session.run_blocking()
    return session


def test_flashing_liquid_is_replaced_by_the_smallest_non_flashing_size(provider):
    session = _run(provider, 15000.0)  # 預設選 2 分：15 kW 下 2 分閃蒸
    assert session.auto_liquid.chosen_id == smallest_non_flashing(session.result) == "acr_3_8"
    assert session.selection.liquid_size_id == "acr_3_8" and session.selection.suction_size_id == "acr_1_2"  # 吸氣管不動
    assert session.auto_liquid.changed and session.auto_liquid.previous_id == "acr_1_4"
    assert session.auto_liquid.previous_event is not None  # 原 2 分的閃蒸事件（含位置）
    assert isinstance(session.current_combination(), ValidCombination)  # 照常輸出 COP
    kind, text = auto_liquid_notice(session, FMT)
    assert kind == "info" and "已自動改為" in text and "原 " in text and "位置" in text


def test_always_uses_the_smallest_non_flashing_even_if_user_picked_a_larger_one(provider):
    session = _run(provider, 5000.0, PipeSelection("acr_5_8", "acr_1_2"))
    assert smallest_non_flashing(session.result) == "acr_1_4" and session.selection.liquid_size_id == "acr_1_4"
    assert session.auto_liquid.previous_event is None
    kind, text = auto_liquid_notice(session, FMT)
    assert kind == "info" and "雖然不閃蒸，但一律使用最小不閃蒸尺寸" in text


def test_unchanged_choice_is_still_labelled_as_automatic(provider):
    session = _run(provider, 5000.0)
    kind, text = auto_liquid_notice(session, FMT)
    assert kind == "ok" and "已自動選為" in text and not session.auto_liquid.changed


def test_all_sizes_flashing_keeps_the_invalid_state_and_says_so(provider):
    session = _run(provider, 300000.0, PipeSelection("acr_5_8", "acr_3_4"), total_length_m=30.0, vertical_length_m=5.0)
    assert session.auto_liquid.chosen_id is None and smallest_non_flashing(session.result) is None
    assert session.auto_liquid.all_flash  # 五條都真的是閃蒸
    assert session.selection == PipeSelection("acr_5_8", "acr_3_4")  # 沒有可選尺寸：沿用原選擇，不重設成預設
    assert not isinstance(session.current_combination(), ValidCombination)
    assert auto_liquid_notice(session, FMT) == ("er", ALL_FLASH_TEXT) and "2～6 分" in ALL_FLASH_TEXT


def test_manual_pick_after_calculation_is_flagged_until_next_calculation(provider):
    session = _run(provider, 5000.0)
    session.set_selection(PipeSelection("acr_5_8", "acr_1_2"))
    assert session.liquid_is_manual
    kind, text = auto_liquid_notice(session, FMT)
    assert kind == "w" and "手動" in text and "重設為最小不閃蒸" in text
    session.run_blocking()
    assert not session.liquid_is_manual and session.selection.liquid_size_id == "acr_1_4"


def test_zero_subcooling_is_not_reported_as_flash(provider):
    """SC4 = 0 時 2～6 分都回傳飽和邊界（不是閃蒸）：訊息不可說成「都會閃蒸」。"""
    session = _run(provider, 5000.0, subcooling_k=0.0)
    if session.auto_liquid.chosen_id is not None:
        pytest.skip("此條件下仍有可用尺寸")
    kind, text = auto_liquid_notice(session, FMT)
    assert not session.auto_liquid.all_flash and kind == "er" and "不全是閃蒸" in text and text != ALL_FLASH_TEXT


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
