"""審查發現的回歸：試算值與輸入不一致、草稿保存狀態、過期人工草稿、對話框失敗保留輸入、參數表狀態保留。"""

from __future__ import annotations

import flet as ft

from Flet_ui.ui.views.engineering import EngineeringWorkspaceView

from .conftest import ImmediateRunner

ETA = "P.CMP.ETA_IS_DEMO"


def _walk(control):
    stack = [control]
    while stack:
        c = stack.pop()
        yield c
        for child in (getattr(c, "content", None), getattr(c, "title", None)):
            if child is not None and not isinstance(child, str):
                stack.append(child)
        stack.extend(getattr(c, "controls", None) or [])


def _texts(control) -> str:
    out = []
    for c in _walk(control):
        if isinstance(c, ft.Text) and c.value:
            out.append(c.value)
        if isinstance(getattr(c, "content", None), str):
            out.append(c.content)
    return "\n".join(out)


def _view(session):
    view = EngineeringWorkspaceView(session, runner=ImmediateRunner())
    view.request_run(None)
    return view


def test_trial_card_is_marked_when_the_input_no_longer_matches(make_session):
    view = _view(make_session())
    view.edit_parameter(ETA)
    tab = view.tabs["whatif"]
    tab.draft_value = "0.75"
    tab._trial()
    assert "這次試算的輸入值：0.75" in _texts(tab.root) and "暫時試算（輸入已改變）" not in _texts(tab.root)

    class Event:
        class control:  # noqa: N801 - 模擬輸入事件
            value = "0.8"

    tab._on_value(Event)
    assert "暫時試算（輸入已改變）" in _texts(tab.root) and "仍是 0.75 的結果" in _texts(tab.root)


def test_save_message_and_header_say_trial_drafts_are_not_in_the_file(make_session):
    view = _view(make_session())
    view.edit_parameter(ETA)
    view.tabs["whatif"].draft_value = "0.8"
    view.ctx.draft_changed()
    assert "試算草稿未寫入檔案" in view.header.save_state.value
    assert view.flow.save()
    assert "沒有寫入檔案" in view.message.value and "試算草稿未寫入檔案" in view.header.save_state.value


def test_reason_only_draft_is_protected(make_session):
    view = _view(make_session())
    view.edit_parameter(ETA)
    view.tabs["whatif"].draft_reason = "還沒填值"
    assert view.flow.has_unsaved and ETA in view.tabs["whatif"].unsaved_draft()


def test_stale_manual_draft_stays_stale_until_confirmed(make_session):
    s = make_session(real=True)
    s.run(case_ids=["C02"])
    row = next(t for t in s.manual_guide() if t.topic.topic_id == "G03").comparisons[0]["row"]
    s.set_manual_draft(row, manual_result="0.01", reviewer="甲")
    s.set_parameter("P.CYC.SH_DEMO", 7.0, "改工況")
    s.run(case_ids=["C02"])
    current = next(r for r in s.verification if (r.verification_id, r.case_id, r.item) == (row.verification_id, row.case_id, row.item))
    assert s.manual_draft(current)["stale"]
    s.set_manual_draft(current, manual_result="0.01", reviewer="乙", notes="只改備註")
    assert s.manual_draft(current)["stale"]
    s.confirm_manual_draft(current)
    assert not s.manual_draft(current)["stale"]


def test_case_dialogs_stay_open_with_the_error(make_session):
    view = _view(make_session())
    view.flow.new_case()
    dialog = view.flow.open_dialog
    dialog.content.controls[0].value = "不合法 代號"
    dialog.actions[0].on_click(None)
    assert view.flow.open_dialog is dialog and "建立失敗" in _texts(dialog)
    assert dialog.content.controls[0].value == "不合法 代號"
    view.flow.close()
    view.flow.save()
    view.flow.load_case()
    dialog = view.flow.open_dialog
    dialog.actions[0].on_click(None)
    assert view.flow.open_dialog is dialog and "請選擇案例" in _texts(dialog)


def test_detail_page_parameter_table_keeps_its_state_after_a_rebuild(make_session):
    view = _view(make_session())
    view.select("steady")
    tab = view.tabs["steady"]
    tab._set("show_params", True)
    table = tab._param_tables[("C05",)]
    table.search.field.value = "UA"
    table.search.apply()
    table._select("P.EVAP.UA")
    view.session.set_parameter("P.EVAP.UA", 1700.0, "情境")
    view.request_run(None)
    view.select("steady")
    rebuilt = tab._param_tables[("C05",)]
    assert rebuilt is not table
    assert (rebuilt.query, rebuilt.selected, rebuilt.search.field.value) == ("UA", "P.EVAP.UA", "UA")
