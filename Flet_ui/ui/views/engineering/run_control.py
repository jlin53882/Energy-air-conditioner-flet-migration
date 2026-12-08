"""主頁面的計算與快捷操作：背景計算、進度輪詢、取消、儲存、持續警示與桌面關閉保護。"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterable
from typing import Any

import flet as ft

from ...calculation_runner import CalculationOutcome
from .widgets import safe_update

_LOG = logging.getLogger("Flet_ui.ui.views.engineering.workspace_view")  # 效能紀錄與主頁面同一個 logger


class RunControlMixin:
    """``EngineeringWorkspaceView`` 的計算控制。"""

    # ------------------------------------------------------------ 計算
    def alert(self, message: str) -> None:
        """持續顯示的錯誤與下一步（空字串表示清除）。

參數：
            message: 內容。

回傳：
            無。"""
        self.alert_text.value = message
        self.alert_box.visible = bool(message)
        safe_update(self.alert_box)

    def _dialog_open(self) -> bool:
        """是否有對話框開著（快捷鍵不得穿過對話框）。"""
        if self.flow.open_dialog is not None:
            return True
        dialogs = getattr(self.mounted_page(), "_dialogs", None)
        return any(getattr(d, "open", False) for d in getattr(dialogs, "controls", []) or [])

    def perform_calculation(self, _event: Any = None) -> None:
        """主按鈕與 Ctrl+Enter：計算待更新案例；沒有待更新但有失敗案例時重算失敗者。

參數：
            _event: 事件（未使用）。

回傳：
            無。"""
        if self._dialog_open():
            return
        if self.session.busy_kind:
            self.notify("目前有計算在執行中。")
            return
        failed = tuple(c for c, o in self.session.outcomes.items() if o.status == "failed")
        if not self.session.plan() and failed:
            self.request_run(failed, force=True)
        else:
            self.request_run(None)

    def perform_save(self, _event: Any = None) -> None:
        """儲存按鈕與 Ctrl+S。

參數：
            _event: 事件（未使用）。

回傳：
            無。"""
        if not self._dialog_open():
            self.flow.save()

    def force_all(self) -> None:
        """強制全部重算（更多選單）。

回傳：
            無。"""
        self.request_run(tuple(self.session.cases), force=True)

    def cancel(self, _event: Any = None) -> None:
        """要求取消目前的計算。

參數：
            _event: 事件（未使用）。

回傳：
            無。"""
        self.session.cancel()
        self.notify("已要求取消：會在目前案例（或掃描點）完成後停止。")

    def guard_window_close(self, page: Any, show_route: Any) -> None:
        """桌面視窗關閉前，若有未儲存內容先詢問。

參數：
            page: Flet page。
            show_route: 切換到本頁的函式（對話框出現時讓使用者看得到內容）。

回傳：
            無。"""
        window = getattr(page, "window", None)
        if window is None or getattr(page, "web", False):
            return

        async def close_window() -> None:
            try:
                await window.destroy()
            except RuntimeError as exc:
                # 視窗關閉時用戶端先斷線，destroy 收不到回覆；視窗已經關了，不是錯誤。
                if str(exc) != "Session closed":
                    raise

        def destroy() -> None:
            page.run_task(close_window)

        def on_event(event: Any) -> None:
            if getattr(event, "type", None) != ft.WindowEventType.CLOSE:
                return
            if self.flow.has_unsaved:
                show_route()
                self.flow.guard("關閉程式", destroy)
            else:
                destroy()

        window.prevent_close = True
        window.on_event = on_event
        page.update()

    def request_run(self, case_ids: Iterable[str] | None = None, *, force: bool = False) -> str:
        """背景計算：只算指定案例（None = 全部）中未計算或失效者及其失效上游。

參數：
            case_ids: 想取得有效結果的案例。
            force: 強制重算。

回傳：
            "started"（已送出）、"valid"（不需重算）、"busy"（已有計算進行中）或 "failed"（無法送出）。"""
        try:
            self.alert("")
            job = self.session.begin_run(None if case_ids is None else tuple(case_ids), force=force)
        except RuntimeError as exc:
            self.notify(str(exc))
            return "busy"
        if not job.targets:
            self.notify("結果皆有效，不需重新計算。")
            self.refresh()
            return "valid"
        self.notify(f"計算中：{', '.join(job.targets)}（背景執行，可切換分頁；取消會在目前案例完成後停止）…")
        started = time.perf_counter()
        self.refresh()
        self._poll_progress()
        try:
            self.runner.submit(lambda: self.session.execute(job), lambda outcome: self._run_done(job, outcome, started))
        except Exception as exc:  # noqa: BLE001 - 無法送出背景工作時仍要結束這次執行，避免一直顯示「計算中」
            self._run_done(job, CalculationOutcome(None, exc), started)
            return "failed"
        return "started"

    def _run_done(self, job: Any, outcome: CalculationOutcome, started: float) -> None:
        """背景完成（UI 執行緒）：交給 session 決定是否接受。"""
        result = self.session.commit(job, outcome.value if outcome.error is None else None, outcome.error)
        elapsed = time.perf_counter() - started
        self.timings.setdefault("run", []).append(elapsed)
        _LOG.debug("run %s accepted=%s %.3f s", ",".join(job.targets), result.accepted, elapsed)
        if outcome.error is not None:
            self.notify("計算失敗。")
            self.alert(f"計算失敗：{type(outcome.error).__name__}: {outcome.error}。本次結果沒有採用；請檢查剛修改的參數，或按「重試計算」。")
        elif not result.accepted:
            self.notify(f"已丟棄過期的計算結果：{result.reason}")
        else:
            failed = [c for c in result.ran if self.session.outcomes[c].status == "failed"]
            self.notify(f"完成 {len(result.ran)} 個案例（{', '.join(result.ran)}），{elapsed:.1f} s"
                        + (f"；失敗：{', '.join(failed)}" if failed else "") + (f"；{result.reason}" if result.reason else ""))
        self.refresh()

    def _poll_progress(self) -> None:
        """計算期間每 0.5 秒更新狀態列的目前案例（只在已掛載於 page 時）。"""
        try:
            page = self.page
        except RuntimeError:  # 尚未掛載（測試或頁面未顯示）
            return
        if page is None or not hasattr(page, "run_task"):
            return

        async def loop() -> None:
            last = None
            while self.session.running:
                current = self.session.progress_case
                if current != last:
                    last = current
                    self._update_header()
                    safe_update(self)
                await asyncio.sleep(0.5)

        try:
            page.run_task(loop)
        except (RuntimeError, AttributeError):
            pass
