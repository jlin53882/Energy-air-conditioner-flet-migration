"""「動態模擬與性能改善」頁的主體：狀態列、執行／取消／重置、進度（顯示模擬時間）、五個任務區。

計算一律經 ``runner`` 在背景執行緒進行；頁面只在事件迴圈更新控制項。計算槽由 DynamicSession 管理（一次只跑一件事），
取消是合作式的：下一個時間步生效，已算完的部分保留為「部分結果」並標示有效時間範圍。
這裡沒有「暫停」按鈕：模型沒有可續跑的暫停，所以不放做不到的按鈕。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import flet as ft

from application.engineering.dynamic import display
from application.engineering.dynamic.session import DynamicSession, SessionBusy

from ...theme import TOKENS
from ..engineering.area_nav import bar, group
from ..engineering.widgets import button, caption, safe_update, text
from .area_control import ControlArea
from .area_improvement import ImprovementArea
from .area_report import ReportArea
from .area_simulation import SimulationArea
from .area_system import SystemArea

AREA_CLASSES = (SystemArea, SimulationArea, ControlArea, ImprovementArea, ReportArea)
AREAS = tuple((cls.key, cls.title) for cls in AREA_CLASSES)
POLL_S = 0.4


class DynamicWorkspaceView(ft.Column):
    """動態模擬與性能改善。"""

    owns_header = True  # 自帶狀態列與導覽列

    def __init__(self, session: DynamicSession, *, runner: Any, exporter: Any, start_loop: Callable[[Any], None] | None = None) -> None:
        """
參數：
    session: 動態研究工作區。
    runner: 背景計算執行器（submit(work, on_done)）。
    exporter: 匯出器（export_run、export_study、input_fingerprint）。
    start_loop: 啟動協程的函式（page.run_task）；None 時不輪詢進度、不播放動畫（測試用）。"""
        super().__init__(expand=True, spacing=TOKENS.spacing_sm)
        self.session, self.runner, self.exporter, self.start_loop = session, runner, exporter, start_loop
        self.open_sections: set[str] = set()
        self.areas: dict[str, Any] = {}
        self.current = "simulation"
        self.running = False
        self.cancellable = False  # 目前的背景工作是否接受取消（模擬與案例研究可以；驗證、單步演算、匯出不行）
        self.last_export: dict[str, str] = {}
        self._polling = False
        self.status = text("", size=TOKENS.caption, color=TOKENS.text_secondary)
        self.run_button = button("執行模擬", self.perform_calculation, icon=ft.Icons.PLAY_ARROW, primary=True)
        self.cancel_button = button("取消", self.cancel, icon=ft.Icons.STOP_CIRCLE_OUTLINED)
        self.reset_button = button("重置草稿", self.reset, icon=ft.Icons.RESTART_ALT)
        self.progress = ft.ProgressBar(visible=False, color=TOKENS.primary, bgcolor=TOKENS.surface_muted)
        self.progress_text = caption("")
        self.message = text("", size=TOKENS.caption, color=TOKENS.text_secondary)
        self.alert_text = text("", size=TOKENS.caption, color=TOKENS.error)
        self.alert_box = ft.Container(content=ft.Row([self.alert_text, button("知道了", lambda _e: self.alert(""))], wrap=True,
                                                     spacing=TOKENS.spacing_sm), visible=False, padding=TOKENS.spacing_sm,
                                      bgcolor=TOKENS.error_soft, border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
        self.nav = ft.Row(wrap=True, spacing=0)
        self.body = ft.Column(spacing=TOKENS.spacing_md, scroll=ft.ScrollMode.AUTO, expand=True)
        self.controls = [bar(group(text("動態模擬與性能改善", size=18, weight=ft.FontWeight.W_700), self.status),
                             group(self.run_button, self.cancel_button, self.reset_button)),
                         self.nav, self.progress, self.progress_text, self.message, self.alert_box, self.body]
        if session.load_error:
            self.alert(session.load_error, update=False)
        self.refresh(update=False)

    # ------------------------------------------------------------------ AppShell 協定
    def activate_route(self, _route_key: str) -> None:
        """切到本頁時重畫。"""
        self.refresh()

    def set_output_unit_system(self, _unit_system: str) -> None:
        """本頁固定以 SI 計算、溫度以 °C 顯示。"""

    # ------------------------------------------------------------------ 畫面
    def area(self, key: str) -> Any:
        """任務區（第一次使用時才建立）。"""
        if key not in self.areas:
            self.areas[key] = next(cls for cls in AREA_CLASSES if cls.key == key)(self)
        return self.areas[key]

    def select_area(self, key: str) -> None:
        """切換任務區。"""
        self._leave()
        self.current = key
        self.refresh()

    def _leave(self) -> None:
        leave = getattr(self.areas.get(self.current), "leave", None)
        if leave is not None:
            leave()

    def draft_scenario(self) -> Any:
        """草稿建立出的情境（不合法時 None）。"""
        try:
            return self.session.service.build(self.session.draft)[0]
        except (ValueError, KeyError, TypeError):
            return None

    def refresh(self, *, update: bool = True) -> None:
        """重畫目前任務區與狀態列。"""
        s = self.session
        run = s.draft_run()
        complete = run is not None and display.status_line(run)[1]
        state = "結果為最新" if complete else "部分結果（已取消或中止）" if run is not None else "尚未執行（或設定已修改）"
        self.status.value = f"草稿：{s.draft.get('scenario_id', '')}（來源 {s.draft_origin or '—'}）　{state}　基準：{s.baseline_name or '未設定'}"
        self.status.color = TOKENS.success if complete else TOKENS.warning
        self.run_button.disabled = self.running
        self.reset_button.disabled = self.running
        self.cancel_button.visible = self.running and self.cancellable
        self.nav.controls = [ft.Container(
            content=text(title, selectable=False, weight=ft.FontWeight.W_700 if key == self.current else ft.FontWeight.W_400,
                         color=TOKENS.primary if key == self.current else TOKENS.text_secondary),
            padding=ft.Padding.symmetric(horizontal=TOKENS.spacing_sm, vertical=6),
            border=ft.Border.only(bottom=ft.BorderSide(2, TOKENS.primary if key == self.current else ft.Colors.TRANSPARENT)),
            on_click=lambda _e, k=key: self.select_area(k), ink=True) for key, title in AREAS]
        try:
            self.body.controls = self.area(self.current).render()
        except Exception as exc:  # noqa: BLE001 - 任務區畫不出來不可以讓整頁（與計算槽）卡住
            logging.getLogger(__name__).exception("任務區 %s 無法顯示", self.current)
            self.body.controls = [text(f"這個任務區目前無法顯示：{type(exc).__name__}: {exc}", color=TOKENS.error),
                                  caption("其他任務區與「重置草稿」仍可使用。")]
        self.progress_text.visible = bool(self.progress_text.value)
        self.message.visible = bool(self.message.value)
        if update:
            safe_update(self)

    def notify(self, message: str) -> None:
        """一般訊息。"""
        self.message.value, self.message.visible = message, bool(message)
        safe_update(self.message)

    def alert(self, message: str, *, update: bool = True) -> None:
        """持續顯示的錯誤（空字串＝清除）。"""
        self.alert_text.value = message
        self.alert_box.visible = bool(message)
        if update:
            safe_update(self.alert_box)

    # ------------------------------------------------------------------ 草稿
    def edit_field(self, field: display.Field, raw: Any) -> None:
        """修改草稿欄位（輸入不合法時顯示原因，草稿不變）。"""
        if self.running:
            return
        before = self.session.draft
        try:
            self.session.update_draft(display.field_change(field, raw))
        except ValueError as exc:
            self.alert(str(exc))
            self.refresh()
            return
        problem = self.session.validate_draft()
        if problem:
            # 不合法的修改不寫入草稿：否則欄位會因草稿建不出來而全部消失，只剩重置一條路。
            # 成對的設定（例如啟動／停機溫度）請先改不會違反關係的那一個。
            self.session.draft = before
            self.alert(f"「{field.label}」沒有修改：{problem}")
            self.refresh()
            return
        self.alert("")
        self.session.save_draft()
        self.refresh()

    def load_template(self, variant_id: str) -> None:
        """載入範本為草稿。"""
        if self.running or not variant_id:
            return
        self.session.load_template(variant_id)
        self.session.save_draft()
        self.notify(f"已載入範本 {variant_id}。")
        self.refresh()

    def load_saved(self, name: str) -> None:
        """載入已儲存的情境為草稿。"""
        if self.running:
            return
        self.session.load_saved(name)
        self.session.save_draft()
        self.notify(f"已把「{name}」載入為草稿；快照本身不變。")
        self.refresh()

    def reset(self, _e: Any = None) -> None:
        """重置草稿並清除它的結果。"""
        if self.running:
            return
        self.session.reset_draft()
        self.session.save_draft()
        self.area("report").set_trace(None, "", "")
        self.alert("")
        self.notify("草稿已重置為來源設定，結果已清除。已儲存的情境不受影響。")
        self.refresh()

    def save_as(self, name: str, *, overwrite: bool) -> None:
        """另存或覆寫快照。"""
        if self.running:
            return
        try:
            snap = self.session.save_as(name, overwrite=overwrite)
        except ValueError as exc:
            self.alert(str(exc))
            return
        self.alert("")
        self.notify(f"已儲存情境「{snap.name}」（指紋 {snap.fingerprint[:12]}…）。")
        self.refresh()

    def delete_saved(self, name: str) -> None:
        """刪除快照。"""
        if self.running:
            return
        self.session.delete(name)
        self.notify(f"已刪除情境「{name}」。")
        self.refresh()

    def set_baseline(self, name: str | None) -> None:
        """設定或取消比較基準。"""
        if self.running:
            return
        self.session.set_baseline(name)
        self.refresh()

    # ------------------------------------------------------------------ 背景工作
    def _submit(self, label: str, work: Callable[[], Any], done: Callable[[Any], str], *, cancellable: bool = False) -> None:
        # 上一件工作的完成回呼還沒回到事件迴圈時不接受新工作（Ctrl+Enter 不經按鈕，按鈕停用擋不住）
        if self.running:
            return
        # 在事件迴圈就先佔用計算槽：背景工作還沒開始時按「取消」也有效，而且不會同時排進兩件工作
        try:
            self.session.begin(label)
        except SessionBusy as exc:
            self.notify(str(exc))
            return
        self.running, self.cancellable = True, cancellable
        self.alert("")
        self.progress.visible, self.progress.value = True, None
        self.progress_text.value, self.progress_text.visible = f"{label}：準備中…", True

        def settle() -> None:
            self.running = False
            self.progress.visible = False
            self.progress_text.value = ""

        def finished(outcome: Any) -> None:
            settle()
            try:
                if outcome.error is not None:
                    self.alert(f"{label}失敗：{outcome.error}")
                else:
                    self.notify(done(outcome.value))
            except Exception as exc:  # noqa: BLE001 - 回呼出錯也要把畫面還原成可操作
                self.alert(f"{label}完成後整理結果失敗：{type(exc).__name__}: {exc}")
            self.refresh()

        try:
            self.refresh()
            self._poll()
            self.runner.submit(work, finished)
        except Exception as exc:  # noqa: BLE001 - 工作沒送出去就必須把計算槽還回去，否則之後什麼都不能做
            self.session.end()
            settle()
            self.alert(f"{label}無法開始：{type(exc).__name__}: {exc}")
            self.refresh()

    def _poll(self) -> None:
        """進度輪詢：顯示模擬時間（不是真實時間）。"""
        if self.start_loop is None or self._polling:
            return
        self._polling = True

        async def loop() -> None:
            try:
                while self.running:
                    self.show_progress()
                    await asyncio.sleep(POLL_S)
            finally:
                self._polling = False

        self.start_loop(loop)

    def show_progress(self) -> None:
        """把工作區的進度寫到進度列。"""
        p = self.session.progress
        if p is None:
            return
        label, done, total = p
        self.progress.value = min(max(done / total, 0.0), 1.0) if total > 0 else None
        if label.startswith("模擬時間"):
            self.progress_text.value = f"{label} {display.clock(done)} / {display.clock(total)}（取消後保留已算完的部分）"
        else:
            self.progress_text.value = f"{label}（{display.fmt(done, 6)}/{display.fmt(total, 6)}）"
        safe_update(self.progress)
        safe_update(self.progress_text)

    def perform_calculation(self, _e: Any = None) -> None:
        """執行草稿（Ctrl+Enter 也會到這裡）。"""
        problem = self.session.validate_draft()
        if problem:
            self.alert(f"草稿無法執行：{problem}")
            return
        self._submit("動態模擬", lambda: self.session.run_draft(reserved=True), lambda run: display.status_line(run)[0],
                     cancellable=True)

    def run_saved(self, name: str) -> None:
        """執行已儲存的情境。"""
        self._submit(f"執行「{name}」", lambda: self.session.run_saved(name, reserved=True), lambda run: f"「{name}」" + display.status_line(run)[0],
                     cancellable=True)

    def run_cases(self, select: list[str]) -> None:
        """執行案例研究。"""
        if not select or not select[0]:
            self.alert("請先選擇案例。")
            return
        self._submit(f"案例研究 {'、'.join(select)}", lambda: self.session.run_cases(select, reserved=True),
                     lambda study: (("案例研究已取消（沒跑到的情境不在結果內" + ("；畫面保留先前完整的研究）：" if self.session.study is not study else "）："))
                                    if study.cancelled else "案例研究完成：")
                     + "、".join(f"{o.case.case_id} {display.CASE_STATUS.get(o.status, o.status)}" for o in study.cases),
                     cancellable=True)

    def run_verification(self) -> None:
        """重算驗證矩陣。"""
        self._submit("驗證矩陣", lambda: self.session.run_verification(reserved=True),
                     lambda rows: f"驗證矩陣完成：{len(rows)} 列，未通過 {sum(1 for r in rows if r.status == 'fail')} 列。")

    def replay_step(self, raw: Any) -> None:
        """重算一個時間步的完整演算。"""
        run = self.session.draft_run()
        try:
            index = int(str(raw).strip())
        except ValueError:
            self.alert(f"時間步編號需要整數：{raw!r}")
            return
        if run is None or not 0 <= index < run.result.steps:
            self.alert("時間步編號超出範圍，或草稿尚未執行。")
            return

        def done(trace: Any) -> str:
            info = f"{run.run_id} 第 {index} 步（t = {display.clock(run.result.columns['time_s'][index])}）"
            self.area("report").set_trace(trace, info, run.fingerprint)
            return f"已重算 {info} 的完整演算。"

        self._submit("單步演算", lambda: self.session.hold(lambda: self.session.service.replay(run, index)[0]), done)

    def cancel(self, _e: Any = None) -> None:
        """要求取消（下一個時間步生效）。"""
        if not (self.running and self.cancellable):
            self.notify("目前的工作不能中途取消（驗證矩陣、單步演算與匯出需要跑完）。" if self.running else "目前沒有執行中的工作。")
            return
        self.session.cancel()
        self.notify("已要求取消：下一個時間步停止，已算完的部分會保留並標示有效時間範圍。")

    # ------------------------------------------------------------------ 匯出
    def export_run(self, *, with_comparison: bool = False) -> None:
        """匯出目前草稿的結果。"""
        run = self.session.draft_run()
        if run is None:
            self.alert("草稿尚未執行（或已修改），沒有可匯出的結果。")
            return
        cmp = self.session.compare_with_baseline(run) if with_comparison else None

        def done(paths: dict[str, str]) -> str:
            self.last_export = dict(paths)
            return f"已匯出到 {paths['folder']}"

        self._submit("匯出情境", lambda: self.session.hold(lambda: self.exporter.export_run(run, cmp)), done)

    def export_study(self) -> None:
        """匯出案例研究報告。"""
        s = self.session
        if s.study is None or s.verification is None:
            self.alert("匯出前需要先執行案例研究並重算驗證矩陣。")
            return
        study, rows, manual = s.study, list(s.verification), s.manual

        def done(written: dict[str, Any]) -> str:
            self.last_export = {"輸出目錄": written["run_dir"], "產物清冊": written["manifest"],
                                **{f"警示 {i + 1}": w for i, w in enumerate(written["warnings"])}}
            return f"報告已匯出到 {written['run_dir']}"

        self._submit("匯出報告", lambda: s.hold(lambda: self.exporter.export_study(study, rows, manual, s.service)), done)

    def will_unmount(self) -> None:
        """離開頁面時停止動畫與輪詢。"""
        self._leave()
