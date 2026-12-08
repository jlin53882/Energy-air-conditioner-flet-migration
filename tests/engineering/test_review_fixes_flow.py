"""第 3 輪審查回歸：指南表單不覆寫新紀錄、研究按需計算、草稿即時反映、舊匯出標示、掃描圖背景繪製、舊試算回呼。"""

from __future__ import annotations

from Flet_ui.ui.views.engineering import EngineeringWorkspaceView
from Flet_ui.ui.views.engineering.report_view import report_section, start_export

from .conftest import ImmediateRunner
from .test_review_fixes_data import HeldRunner
from .test_review_fixes_ui import _texts

ETA = "P.CMP.ETA_IS_DEMO"


def _view(session):
    view = EngineeringWorkspaceView(session, runner=ImmediateRunner())
    view.request_run(None)
    return view


def _guide(view):
    """展開 G03 並選第一個驗證列；回傳 (面板, 列)。"""
    view.select("verification")
    panel = view.tabs["verification"].guide
    topic = next(t for t in view.session.manual_guide() if t.topic.topic_id == "G03")
    panel.open_topic("G03")
    from Flet_ui.ui.views.engineering.guide_steps import key_of

    panel.select_row(key_of(topic.comparisons[0]))
    panel.goto_step(3)
    return panel, topic.comparisons[0]["row"]


def _record_elsewhere(session, row):
    session.set_manual_check(row, "有疑義", "矩陣核對者", "2026-12-08", "試算表", "矩陣新紀錄", manual_result=2.0)


def test_guide_reloads_a_record_changed_elsewhere_instead_of_overwriting_it(make_session):
    s = make_session(real=True)
    view = _view(s)
    panel, row = _guide(view)
    s.set_manual_check(row, "已核對無誤", "指南核對者", "2026-12-08", "手算", "舊", manual_result=1.0)
    panel.select_row(panel.row_key)
    _record_elsewhere(s, row)
    panel.record()  # 還沒重繪就按記錄
    assert s.manual_status(row)["reviewer"] == "矩陣核對者"
    panel.controls()
    assert panel.f_reviewer.value == "矩陣核對者"


def test_guide_draft_must_be_confirmed_after_the_row_was_recorded_elsewhere(make_session):
    s = make_session(real=True)
    view = _view(s)
    panel, row = _guide(view)
    panel.f_reviewer.value = "指南草稿"
    panel._on_field()
    _record_elsewhere(s, row)
    panel.controls()
    assert panel.draft_stale and panel.f_reviewer.value == "指南草稿"
    panel.record()
    assert s.manual_status(row)["reviewer"] == "矩陣核對者"
    panel.confirm_draft()
    assert not s.manual_draft(row)["stale"]


def test_guide_shows_the_confirm_step_after_inputs_change_and_header_follows_drafts(make_session):
    s = make_session(real=True)
    view = _view(s)
    panel, row = _guide(view)
    view.flow.save()
    assert "有未儲存變更" not in view.header.save_state.value
    panel.f_reviewer.value = "甲"
    panel._on_field()
    assert "有未儲存變更" in view.header.save_state.value
    s.set_parameter("P.CYC.SH_DEMO", 7.0, "改工況")
    view.request_run(None)
    view.select("verification")
    panel.goto_step(3)
    assert panel.draft_stale and "已依目前結果重新核對" in _texts(view.tabs["verification"].root)


def test_studies_run_only_on_request_and_use_the_calculation_slot(make_session):
    s = make_session()
    calls = []
    s.studies_fn = lambda _p, _c05: calls.append(1) or {"compressor_fit": None, "ua": None}
    view = _view(s)
    view.select("analysis")
    tab = view.tabs["analysis"]
    tab._select_group("assumption")
    assert calls == [] and "計算研究" in _texts(tab.root)
    held = HeldRunner()
    view.ctx.runner = held
    tab._run_studies()
    assert s.busy_kind == "studies" and view.request_run(None) != "started"
    held.finish()
    assert calls == [1] and s.busy_kind == ""


def test_old_export_is_marked_after_the_case_changes(make_session):
    s = make_session()
    view = _view(s)
    view.select("analysis")
    tab = view.tabs["analysis"]
    start_export(tab)
    assert "舊快照" not in "".join(_texts(c) for c in report_section(tab))
    s.set_manual_check(next(r for r in s.verification if s.row_valid(r)), "已核對無誤", "甲", "2026-12-08", "手算", "ok")
    assert "舊快照" in "".join(_texts(c) for c in report_section(tab))


def test_scan_figure_is_drawn_off_the_ui_thread(make_session):
    s = make_session()
    drawn = []
    s.scan_figure_fn = lambda *a, **k: drawn.append(1) or None
    view = _view(s)
    view.edit_parameter(ETA)
    tab = view.tabs["whatif"]
    tab.section = "scan"
    tab.touch()
    panel = tab.scan
    panel.start, panel.stop, panel.points = "0.6", "0.7", "2"
    panel.run()
    held = HeldRunner()
    view.ctx.runner = held
    panel.images.clear()
    panel.drawing.clear()
    drawn.clear()
    tab.touch()
    assert not drawn and "產生掃描圖" in _texts(tab.root)
    held.finish()
    assert drawn == [1]


def test_trial_finishing_after_a_case_switch_is_silent(make_session):
    s = make_session()
    view = _view(s)
    view.edit_parameter(ETA)
    tab = view.tabs["whatif"]
    tab.draft_value = "0.75"
    held = HeldRunner()
    view.ctx.runner = held
    tab._trial()
    s.new_case("switched", "切換用案例")
    view.message.value = "新案例"
    s.run_fn = lambda *a: (_ for _ in ()).throw(ValueError("舊工作失敗"))
    held.finish()
    assert view.message.value == "新案例" and not tab.trials
