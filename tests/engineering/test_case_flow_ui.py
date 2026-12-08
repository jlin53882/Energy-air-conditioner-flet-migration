"""案例流程（儲存、覆寫確認、離開前保護、撤銷）、快捷鍵、版面斷點與頁首狀態。"""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from tests.engineering.conftest import ImmediateRunner

ETA = "P.CMP.ETA_IS_DEMO"


def _view(session):
    from Flet_ui.ui.views.engineering import EngineeringWorkspaceView

    return EngineeringWorkspaceView(session, runner=ImmediateRunner())


def _click(view, label):
    button = next(b for b in view.flow.open_dialog.actions if b.content == label)
    button.on_click(None)


def test_ctrl_s_writes_and_header_reports_real_save(make_session):
    s = make_session()
    view = _view(s)
    s.set_parameter(ETA, 0.75, "測試")
    view.refresh()
    assert "有未儲存變更" in view.header.save_state.value
    view.perform_save()
    assert s.store.read("engcase_default") and "已儲存" in view.header.save_state.value


def test_save_failure_is_persistent_and_does_not_leave_the_case(make_session):
    s = make_session()
    view = _view(s)
    s.set_parameter(ETA, 0.75, "測試")

    def broken(*_a, **_k):
        raise OSError("磁碟已滿")

    s.store.write = broken
    left = []
    view.flow.guard("載入案例", lambda: left.append(True))
    _click(view, "儲存並繼續")
    assert left == [] and view.alert_box.visible and "磁碟已滿" in view.alert_text.value and s.dirty


def test_guard_offers_cancel_and_discard(make_session):
    s = make_session()
    view = _view(s)
    left = []
    view.flow.guard("新建案例", lambda: left.append("clean"))
    assert left == ["clean"] and view.flow.open_dialog is None
    s.set_parameter(ETA, 0.75, "測試")
    view.flow.guard("新建案例", lambda: left.append("go"))
    _click(view, "取消")
    assert left == ["clean"]
    view.flow.guard("新建案例", lambda: left.append("go"))
    _click(view, "捨棄並繼續")
    assert left == ["clean", "go"]


def test_overwrite_needs_confirmation(make_session):
    s = make_session()
    view = _view(s)
    s.save("kept", "原檔")
    s.new_case("kept", "另一個")
    view.refresh()
    view.perform_save()
    assert view.flow.open_dialog is not None and s.store.read("engcase_kept")["case_title"] == "原檔"
    _click(view, "覆寫")
    assert s.store.read("engcase_kept")["case_title"] == "另一個"


def test_shortcuts_do_not_pass_through_dialogs(make_session):
    s = make_session()
    view = _view(s)
    view.flow.show("確認", [], [("取消", None)])
    view.perform_calculation()
    view.perform_save()
    assert s.run_calls == [] and s.store.read("engcase_default") is None


def test_app_shell_routes_ctrl_s_to_the_view(make_session):
    from Flet_ui.ui.app_shell import AppShell

    saved = []
    view = SimpleNamespace(perform_save=lambda _e: saved.append(True))
    shell = SimpleNamespace(views={"x": view}, state=SimpleNamespace(route_key="x"), _page_ref=SimpleNamespace(width=1280))
    AppShell._on_keyboard_event(shell, SimpleNamespace(key="S", ctrl=True))
    assert saved == [True]


def test_width_breakpoint_rebuilds_current_tab_only_when_crossing(make_session):
    view = _view(make_session())
    tab = view.tabs["overview"]
    view._on_size(SimpleNamespace(width=1100))
    assert tab.render_count == 1
    view._on_size(SimpleNamespace(width=700))
    assert view.ctx.viewport.narrow and tab.render_count == 2
    view._on_size(SimpleNamespace(width=720))
    assert tab.render_count == 2


def test_run_button_labels_follow_calculation_state(make_session):
    s = make_session()
    view = _view(s)
    assert view.run_state.value == "尚未計算" and not view.run_button.disabled
    s.run_fn = lambda *a: (_ for _ in ()).throw(ValueError("壞掉"))
    view.perform_calculation()
    assert view.run_state.value == "計算失敗" and view.run_button.content.startswith("重試計算") and view.alert_box.visible


def test_window_close_asks_when_unsaved(make_session):
    import flet as ft

    s = make_session()
    view = _view(s)
    destroyed, shown = [], []

    async def destroy():
        destroyed.append(True)

    window = SimpleNamespace(prevent_close=False, on_event=None, destroy=destroy)
    page = SimpleNamespace(window=window, web=False, update=lambda: None, run_task=lambda task: asyncio.run(task()))
    view.guard_window_close(page, lambda: shown.append(True))
    assert window.prevent_close
    window.on_event(SimpleNamespace(type=ft.WindowEventType.CLOSE))
    assert destroyed == [True]
    s.set_parameter(ETA, 0.75, "測試")
    window.on_event(SimpleNamespace(type=ft.WindowEventType.CLOSE))
    assert destroyed == [True] and shown == [True] and view.flow.open_dialog is not None


@pytest.mark.parametrize("message, raises", [("Session closed", False), ("其他錯誤", True)])
def test_window_close_ignores_only_the_session_closed_reply(make_session, message, raises):
    import flet as ft

    view = _view(make_session())

    async def destroy():
        raise RuntimeError(message)

    window = SimpleNamespace(prevent_close=False, on_event=None, destroy=destroy)
    page = SimpleNamespace(window=window, web=False, update=lambda: None, run_task=lambda task: asyncio.run(task()))
    view.guard_window_close(page, lambda: None)
    with pytest.raises(RuntimeError) if raises else nullcontext():
        window.on_event(SimpleNamespace(type=ft.WindowEventType.CLOSE))
