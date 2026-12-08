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
    s = make_session(real=True, reuse_c07=True)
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
    s = make_session(real=True, reuse_c07=True)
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
    s = make_session(real=True, reuse_c07=True)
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


class BrokenRunner:
    def submit(self, work, on_done):
        raise RuntimeError("無法排程")


def test_cancelled_studies_are_discarded(make_session):
    s = make_session()
    s.studies_fn = lambda _p, _c05: {"compressor_fit": None, "ua": None}
    view = _view(s)
    view.select("analysis")
    tab = view.tabs["analysis"]
    tab._select_group("assumption")
    held = HeldRunner()
    view.ctx.runner = held
    tab._run_studies()
    view.cancel(None)
    held.finish()
    assert s.busy_kind == "" and s.peek_cached("studies", ("C05",)) is None
    assert "已取消" in view.message.value and "計算研究" in _texts(tab.root)


def test_studies_slot_is_released_when_submission_fails(make_session):
    s = make_session()
    s.studies_fn = lambda _p, _c05: {}
    view = _view(s)
    view.select("analysis")
    tab = view.tabs["analysis"]
    tab._select_group("assumption")
    view.ctx.runner = BrokenRunner()
    tab._run_studies()
    assert s.busy_kind == "" and not tab.studies_loading


def test_draft_from_an_older_file_must_be_confirmed_before_overwriting(make_session):
    s = make_session(real=True, reuse_c07=True)
    s.run()
    row = next(t for t in s.manual_guide() if t.topic.topic_id == "G03").comparisons[0]["row"]
    s.set_manual_draft(row, manual_result="1", reviewer="舊草稿")
    _record_elsewhere(s, row)
    for draft in s.manual_drafts.values():  # 模擬修正前版本寫出的檔案
        draft.pop("superseded")
        draft.pop("tracked")
    s.save()
    assert s.load(s.case_key)
    s.run()
    assert s.manual_draft(row)["stale"]


def test_scan_figure_submission_failure_does_not_stay_drawing(make_session):
    s = make_session()
    s.scan_figure_fn = lambda *a, **k: None
    view = _view(s)
    view.edit_parameter(ETA)
    tab = view.tabs["whatif"]
    tab.section = "scan"
    tab.touch()
    panel = tab.scan
    panel.start, panel.stop, panel.points = "0.6", "0.7", "2"
    panel.run()
    view.ctx.runner = BrokenRunner()
    panel.images.clear()
    tab.touch()
    assert not panel.drawing and "圖表產生失敗" in _texts(tab.root)


def test_cancel_after_studies_already_cached_still_discards(make_session):
    s = make_session()
    s.studies_fn = lambda _p, _c05: {"compressor_fit": None, "ua": None}
    view = _view(s)
    view.select("analysis")
    tab = view.tabs["analysis"]
    tab._select_group("assumption")
    held = HeldRunner()
    view.ctx.runner = held
    tab._run_studies()
    work, on_done = held.jobs.pop()
    from Flet_ui.ui.calculation_runner import run_work

    outcome = run_work(work)  # 結果已寫入快取，完成回呼還沒執行
    view.cancel(None)
    on_done(outcome)
    assert s.peek_cached("studies", ("C05",)) is None and "計算研究" in _texts(tab.root)


def test_loading_a_case_with_drafts_can_be_saved_again_without_overwrite_prompt(make_session):
    s = make_session(real=True, reuse_c07=True)
    s.run()
    row = next(t for t in s.manual_guide() if t.topic.topic_id == "G03").comparisons[0]["row"]
    s.set_manual_draft(row, reviewer="草稿")
    s.save()
    view = EngineeringWorkspaceView(s, runner=ImmediateRunner())
    assert s.load(s.case_key)
    assert view.flow.save() and view.flow.open_dialog is None


def test_a_value_built_for_a_previous_case_is_not_cached_into_the_next(make_session):
    s = make_session()
    s.run()

    def build(_snap):
        s.new_case("switched", "切換用案例")
        return "舊案例的值"

    assert s.cached("probe", ("C05",), build) == "舊案例的值"
    s.run()
    assert s.peek_cached("probe", ("C05",)) is None


def test_calculation_slot_is_released_when_the_browser_disconnects(make_session):
    """網頁在計算途中斷線：結果照常併回、計算槽釋放（重連後不會停在「計算中」）。"""
    import asyncio
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from flet.messaging.connection import Connection
    from flet.messaging.session import Session
    from flet.pubsub.pubsub_hub import PubSubHub

    from Flet_ui.ui.calculation_runner import FletCalculationRunner
    from Flet_ui.ui.views.engineering import EngineeringWorkspaceView

    class Transport(Connection):
        def send_message(self, message):
            pass

    s = make_session()
    release, inner = threading.Event(), s.run_fn

    def gated(*args):
        assert release.wait(timeout=10)
        return inner(*args)

    s.run_fn = gated

    async def scenario():
        loop = asyncio.get_running_loop()
        errors: list = []
        loop.set_exception_handler(lambda _loop, context: errors.append(context))
        with ThreadPoolExecutor(max_workers=2) as executor:
            transport = Transport()
            transport.loop, transport.executor = loop, executor
            transport.pubsubhub = PubSubHub(loop=loop, executor=executor)
            session = Session(transport)
            view = EngineeringWorkspaceView(s, runner=FletCalculationRunner(session.page))
            session.page.add(view)
            assert view.request_run(None) == "started" and s.busy_kind == "run"
            await session.disconnect(60)
            release.set()
            for _ in range(500):
                if not s.busy_kind:
                    break
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.05)  # 讓完成回呼的畫面更新跑完
        return view, errors

    view, errors = asyncio.run(scenario())
    assert s.busy_kind == "" and s.outcomes and errors == []
    assert view.run_state.value != "計算中" and not view.progress.visible
