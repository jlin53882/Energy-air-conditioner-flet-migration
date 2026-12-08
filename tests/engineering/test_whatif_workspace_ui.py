"""試算工作區：暫時試算不改正式資料、正式套用需確認與理由、草稿保留、取消與過期回呼、掃描與匯出。"""

from __future__ import annotations

import copy

import flet as ft
import pytest

from Flet_ui.ui.calculation_runner import CalculationOutcome
from Flet_ui.ui.views.engineering import EngineeringWorkspaceView

from .conftest import ImmediateRunner

ETA = "P.CMP.ETA_IS_DEMO"


class HeldRunner:
    """送出的工作先保留，由測試決定何時完成。"""

    def __init__(self):
        self.jobs = []

    def submit(self, work, on_done):
        self.jobs.append((work, on_done))

    def finish(self):
        work, on_done = self.jobs.pop(0)
        try:
            outcome = CalculationOutcome(work(), None)
        except Exception as exc:  # noqa: BLE001 - 與正式執行器相同：例外交給回呼
            outcome = CalculationOutcome(None, exc)
        on_done(outcome)


def _texts(control) -> str:
    out, stack = [], [control]
    while stack:
        c = stack.pop()
        if isinstance(c, ft.Text) and c.value:
            out.append(c.value)
        content = getattr(c, "content", None)
        if isinstance(content, str):
            out.append(content)
        elif content is not None:
            stack.append(content)
        stack.extend(getattr(c, "controls", None) or [])
        title = getattr(c, "title", None)
        if title is not None and not isinstance(title, str):
            stack.append(title)
    return "\n".join(out)


def _open(session, pid=ETA, runner=None):
    view = EngineeringWorkspaceView(session, runner=runner or ImmediateRunner())
    view.request_run(None)
    if runner is not None:
        runner.finish()
    view.edit_parameter(pid)
    return view, view.tabs["whatif"]


def _formal_state(s):
    return (copy.deepcopy(s.params), copy.deepcopy(s.cases), dict(s.outcomes), list(s.edits), s.revision, s.result_version, s.dirty,
            s.baseline_auto, s.baseline_manual, s.manual.to_dict())


def test_trial_shows_unsaved_result_and_leaves_the_case_untouched(make_session):
    s = make_session(real=True, reuse_c07=True)
    view, tab = _open(s)
    before = _formal_state(s)
    tab.draft_value = "0.78"
    tab._trial()
    assert _formal_state(s) == before and s.busy_kind == ""
    shown = _texts(tab.root)
    assert "暫時試算（未保存）" in shown and "非實機驗證" in shown and "排氣溫度" in shown
    assert not s.edits and "試算頁尚未套用的草稿" in tab.unsaved_draft()


def test_trial_result_is_withdrawn_after_a_formal_change(make_session):
    s = make_session()
    view, tab = _open(s)
    tab.draft_value = "0.75"
    tab._trial()
    s.set_parameter("P.EVAP.UA", 1700.0, "其他修改")
    view.refresh()
    assert "暫時試算（已作廢）" in _texts(tab.root)


def test_trial_can_be_cancelled_and_blocks_other_calculations(make_session):
    runner = HeldRunner()
    s = make_session()
    view, tab = _open(s, runner=runner)
    tab.draft_value = "0.75"
    tab._trial()
    assert s.busy_kind == "trial"
    tab._trial()  # 連點不會再送一次
    assert len(runner.jobs) == 1 and not tab.feedback_ok
    assert view.request_run(("C05",), force=True) == "busy"
    view.cancel()
    runner.finish()
    assert s.busy_kind == "" and tab.trials == {} and "丟棄" in tab.feedback


def test_late_trial_callback_does_not_touch_the_new_case(make_session):
    runner = HeldRunner()
    s = make_session()
    view, tab = _open(s, runner=runner)
    tab.draft_value = "0.75"
    tab._trial()
    s.new_case("other", "另一案例")
    view.case_switched()
    runner.finish()
    view.select("whatif")
    assert view.tabs["whatif"] is not tab and view.tabs["whatif"].trials == {} and s.busy_kind == ""


@pytest.mark.parametrize("bad", ["", "abc", "nan", "inf"])
def test_invalid_input_is_reported_in_place_and_keeps_the_text(make_session, bad):
    s = make_session()
    view, tab = _open(s)
    tab.draft_value, tab.draft_reason = bad, "情境試算"
    tab._trial()
    assert not tab.feedback_ok and s.busy_kind == "" and not s.edits
    tab._confirm(True)
    assert view.flow.open_dialog is None and not s.edits and tab.draft_value == bad


def test_formal_apply_needs_reason_and_confirmation(make_session):
    s = make_session()
    view, tab = _open(s)
    tab.draft_value = "0.75"
    tab._confirm(False)
    assert view.flow.open_dialog is None and "理由" in tab.feedback
    tab.draft_reason = "情境試算"
    tab._confirm(False)
    dialog = view.flow.open_dialog
    assert dialog is not None and not s.edits
    assert ETA in _texts(dialog) and "會失效的有效結果" in _texts(dialog)
    dialog.actions[0].on_click(None)
    assert len(s.edits) == 1 and tab.unsaved_draft() == ""


def test_drafts_are_kept_per_parameter(make_session):
    s = make_session()
    view, tab = _open(s)
    tab.draft_value, tab.draft_reason = "0.75", "甲"
    tab.select_parameter("P.EVAP.UA")
    assert tab.draft_value == "" and tab.draft_reason == ""
    tab.select_parameter(ETA)
    assert (tab.draft_value, tab.draft_reason) == ("0.75", "甲")
    s.set_display_mode("full", persist=False)
    view.refresh()
    assert tab.draft_value == "0.75"


def test_search_does_not_rebuild_the_field_or_run_the_model(make_session):
    s = make_session()
    view, tab = _open(s)
    renders, field = tab.render_count, tab.search.field
    revision, result_version = s.revision, s.result_version
    tab.search.field.value = "isentropic"
    tab.search.apply()
    assert tab.render_count == renders and tab.search.field is field
    assert (s.revision, s.result_version, s.busy_kind) == (revision, result_version, "")
    tab.search.field.value = "不存在xyz"
    tab.search.apply()
    assert "找不到符合的參數" in _texts(tab.results)
    tab._clear_filters()
    assert tab.search.field.value == "" and "找不到符合的參數" not in _texts(tab.results)


def test_jump_from_parameter_table_clears_hiding_filters_and_offers_back(make_session):
    s = make_session()
    view, tab = _open(s)
    tab.search.field.value = "不存在xyz"
    tab.search.apply()
    view.select("parameters")
    view.edit_parameter("P.EVAP.UA")
    assert tab.selected == "P.EVAP.UA" and tab.search.field.value == ""
    assert "返回設備參數" in _texts(tab.root)
    view.go_back()
    assert view.current == "parameters"


def test_narrow_layout_is_single_column(make_session):
    s = make_session()
    view, tab = _open(s)
    view.ctx.viewport.width = 700
    view.refresh()
    assert isinstance(tab.root.controls[-1], ft.Column)
    view.ctx.viewport.width = 1200
    view.refresh()
    assert isinstance(tab.root.controls[-1], ft.Row)


def test_scan_runs_exports_and_leaves_the_case_untouched(make_session, tmp_path):
    s = make_session(real=True, reuse_c07=True)
    view, tab = _open(s)
    drawn = []
    s.scan_figure_fn = lambda xs, ys, outside, *labels: drawn.append((xs, ys, labels)) or None

    def export(scan):
        path = tmp_path / "scan.csv"
        path.write_text("x", encoding="utf-8")
        return {"csv": str(path)}

    s.scan_export_fn = export
    before = _formal_state(s)
    tab._set_section("scan")
    panel = tab.scan
    panel.start, panel.stop, panel.points = "0.65", "0.75", "3"
    panel.run()
    assert panel.result is not None and panel.result["completed_points"] == 3
    assert _formal_state(s) == before and s.busy_kind == ""
    assert len(drawn[0][0]) == 3 and "探索" in drawn[0][2][0]
    assert "非實機驗證" in _texts(tab.root)
    panel.export()
    assert (tmp_path / "scan.csv").exists()


def test_scan_rejects_bad_input_without_running(make_session):
    s = make_session()
    view, tab = _open(s)
    tab._set_section("scan")
    for start, stop, points in (("0.8", "0.6", "5"), ("a", "0.8", "5"), ("0.6", "0.8", "999"), ("0.6", "0.8", "2.5")):
        tab.scan.start, tab.scan.stop, tab.scan.points = start, stop, points
        tab.scan.run()
        assert tab.scan.message.startswith("無法掃描") and tab.scan.result is None and s.busy_kind == ""


def test_scan_chart_leaves_gaps_for_missing_points():
    from infrastructure.engineering_reports.figures import scan_png

    png = scan_png([1.0, 2.0, 3.0], [1.0, None, 2.0], [False, False, True], "標題", "x（1）", "y（kW）")
    assert png and png.startswith(b"\x89PNG")
    assert scan_png([1.0], [None], [False], "標題", "x", "y") is None
