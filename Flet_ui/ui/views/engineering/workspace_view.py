"""工程建模與驗證主頁面：只負責頁面框架、分頁切換與共用狀態協調。

版面（由上而下）：狀態列 → 導覽列（五個任務區、計算按鈕）→ 進度與訊息 → 區內子分頁＋分頁內容（可捲動）。
- 五個任務區見 :data:`AREAS`；區內只有一頁時不顯示子分頁列。
- 分頁按需建立：進入頁面只建立框架與第一個分頁；其餘分頁第一次被選取時才建立。
- 所有分頁共用同一個 :class:`~application.engineering.session.EngineeringSession`（同一工程案例）。
- 計算在背景執行緒進行（沿用 :class:`~Flet_ui.ui.calculation_runner.CalculationRunner`），完成後由 session 依
  執行世代與工作案例 ID 決定是否接受，舊案例或舊執行的結果不會覆蓋目前案例。
- 第二階段「動態模擬與性能改善」將是另一個主頁面，共用同一組 application 服務；本頁不預留空白分頁。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterable
from typing import Any

import flet as ft

from application.engineering.glossary import BUTTONS
from application.engineering.session import VALID, EngineeringSession

from ...calculation_runner import CalculationOutcome, CalculationRunner
from ...theme import TOKENS
from .area_nav import AREA_OF_TAB, AREAS, area_controls, area_tabs, bar, group, subtab_controls
from .context import EngineeringTab, TabContext
from .explain import mode_toggle
from .presentation import DISCLAIMER
from .tab_analysis import AnalysisTab
from .tab_charge import ChargeTab
from .tab_equipment import EquipmentTab
from .tab_overview import OverviewTab
from .tab_parameters import ParametersTab
from .tab_piping import PipingTab
from .tab_steady import SteadyTab
from .tab_verification import VerificationTab
from .tab_whatif import WhatIfTab
from .widgets import button, caption, safe_update, text

TAB_CLASSES: tuple[type[EngineeringTab], ...] = (OverviewTab, WhatIfTab, ParametersTab, EquipmentTab, PipingTab, ChargeTab,
                                                 SteadyTab, VerificationTab, AnalysisTab)
TAB_KEYS = tuple(cls.key for cls in TAB_CLASSES)
_LOG = logging.getLogger(__name__)


class EngineeringWorkspaceView(ft.Column):
    """工程建模與驗證主頁面。"""

    owns_header = True  # 本頁自行呈現狀態列與導覽列，AppShell 不再顯示頁首

    def __init__(self, session: EngineeringSession, *, runner: CalculationRunner) -> None:
        """建立框架（不建立分頁內容）。

參數：
            session: 共用工程案例（組合根建立）。
            runner: 背景執行器。

回傳：
            無。"""
        super().__init__(expand=True, spacing=TOKENS.spacing_sm)
        self.session = session
        self.runner = runner
        self.ctx = TabContext(session, runner, self.request_run, self.notify, self.refresh, self.select,
                              edit_parameter=self.edit_parameter, open_section=self.open_section)
        self.tabs: dict[str, EngineeringTab] = {}
        self.current = TAB_KEYS[0]
        self.area_page: dict[str, str] = {area: tabs[0] for area, _label, tabs in AREAS}  # 各區上次看的分頁
        self.timings: dict[str, list[float]] = {}
        self.message = caption("修改參數後只會重算受影響的案例；失效結果會標示「參數已變更，需重新計算」。")
        self.status = caption("")
        self.progress = ft.ProgressBar(visible=False, color=TOKENS.primary, bgcolor=TOKENS.surface_muted)
        self.cancel_button = button(BUTTONS["cancel"], self._on_cancel, icon=ft.Icons.STOP_CIRCLE_OUTLINED)
        self.cancel_button.visible = False
        self.run_button = button(BUTTONS["run_all"], lambda _e: self.request_run(None), icon=ft.Icons.PLAY_ARROW_ROUNDED, primary=True)
        self.more_menu = ft.PopupMenuButton(
            icon=ft.Icons.MORE_VERT, tooltip="更多計算選項",
            items=[ft.PopupMenuItem(content=BUTTONS["force_all"], icon=ft.Icons.REPLAY,
                                    on_click=lambda _e: self.request_run(tuple(self.session.cases), force=True))])
        self.run_state = caption("")
        self.mode_row = ft.Row(tight=True)
        self.area_row = ft.Row(tight=True, spacing=TOKENS.spacing_xs)
        self.tab_bar = ft.Row(wrap=True, spacing=TOKENS.spacing_xs)
        self.body = ft.Container()
        disclaimer_tag = ft.Container(
            content=text("理論模型・非實機驗證", size=TOKENS.caption, color=TOKENS.warning, weight=ft.FontWeight.W_600),
            tooltip=DISCLAIMER, bgcolor=TOKENS.warning_soft, padding=ft.Padding.symmetric(horizontal=8, vertical=3),
            border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
        # 自動換行的 Row 內不可放 expand 的佔位（Flet 會整塊畫成灰色錯誤框）：左右兩組用 SPACE_BETWEEN 分開
        status_row = bar(group(disclaimer_tag, self.status), group(self.mode_row, caption("本頁固定 SI 單位")))
        nav_row = bar(self.area_row, group(self.run_state, self.run_button, self.cancel_button, self.more_menu))
        # 只有分頁內容捲動；狀態列、導覽列與子分頁列固定在上方
        self.page_scroll = ft.Column([self.body], expand=True, scroll=ft.ScrollMode.AUTO)
        self.controls = [status_row, nav_row, self.progress, self.message, self.tab_bar, self.page_scroll]
        self.select(self.current, update=False)

    # ------------------------------------------------------------ AppShell 協定
    def activate_route(self, _route_key: str) -> None:
        """切換到此頁時更新目前分頁（狀態未變時不重建）。

參數：
            _route_key: 路由。

回傳：
            無。"""
        self.refresh()

    def set_output_unit_system(self, _unit_system: str) -> None:
        """本頁固定以 SI 衍生工程單位顯示（與演算書一致），忽略全域單位切換。

參數：
            _unit_system: 單位系統。

回傳：
            無。"""

    # ------------------------------------------------------------ 分頁與任務區
    def tab(self, key: str) -> EngineeringTab:
        """取得分頁物件（第一次呼叫才建立）。

參數：
            key: 分頁鍵。

回傳：
            EngineeringTab。"""
        if key not in self.tabs:
            cls = TAB_CLASSES[TAB_KEYS.index(key)]
            self.tabs[key] = cls(self.ctx)
        return self.tabs[key]

    def _is_stale(self, tab_key: str) -> bool:
        """分頁依賴的案例是否有失效結果。

參數：
            tab_key: 分頁鍵。

回傳：
            布林。"""
        cls = TAB_CLASSES[TAB_KEYS.index(tab_key)]
        return any(self.session.case_validity(c) == "stale" for c in cls.cases)

    def select_area(self, area: str) -> None:
        """切換任務區：回到該區上次看的分頁。

參數：
            area: 區鍵。

回傳：
            無。"""
        self.select(self.area_page[area])

    def _tab_bar(self) -> list[ft.Control]:
        """子分頁膠囊列（目前區內的分頁）。

回傳：
            控制項清單。"""
        classes = [TAB_CLASSES[TAB_KEYS.index(k)] for k in area_tabs(AREA_OF_TAB[self.current])]
        return subtab_controls([(cls.key, cls.title, cls.icon) for cls in classes], self.current, self._is_stale, self.select)

    def edit_parameter(self, pid: str) -> None:
        """參數表點選一列：切到「試算」並選取該參數。

參數：
            pid: 參數 ID。

回傳：
            無。"""
        self.tab("whatif").select_parameter(pid)
        self.select("whatif")

    def open_section(self, key: str, section: str) -> None:
        """切到分頁並開啟其子區段（例如研究分析的參數與結果比較）。

參數：
            key: 分頁鍵。
            section: 子區段鍵。

回傳：
            無。"""
        tab = self.tab(key)
        tab.section = section
        tab.local_version += 1  # 子區段不在狀態鍵內：手動標記為已改變，才會重建
        self.select(key)

    def select(self, key: str, *, update: bool = True) -> None:
        """切換分頁（只建立或更新被選取的分頁；同時切到所屬任務區）。

參數：
            key: 分頁鍵。
            update: 是否更新畫面。

回傳：
            無。"""
        started = time.perf_counter()
        changed = key != self.current
        self.current = key
        self.area_page[AREA_OF_TAB[key]] = key
        self.body.content = self.tab(key).show()
        self._update_header()
        elapsed = time.perf_counter() - started
        self.timings.setdefault(f"select:{key}", []).append(elapsed)
        _LOG.debug("select %s %.4f s", key, elapsed)
        if update:
            safe_update(self)
            if changed:
                self._scroll_to_top()

    def _scroll_to_top(self) -> None:
        """換分頁時回到頂端（只在已掛載於 page 時；同一分頁重建時保留捲動位置）。"""
        try:
            page = self.page
        except RuntimeError:  # 尚未掛載
            return
        if page is not None and hasattr(page, "run_task"):
            page.run_task(self.page_scroll.scroll_to, offset=0)

    def refresh(self) -> None:
        """共用狀態改變後：只更新目前分頁與狀態列（其他分頁在被選取時才更新）。

回傳：
            無。"""
        self.select(self.current)

    def _update_header(self) -> None:
        """狀態列、導覽列與子分頁列。"""
        s = self.session
        valid = sum(1 for c in s.cases if s.case_validity(c) == VALID)
        stale = s.stale_cases()
        running = f"；計算中 {s.progress_case or '…'}" if s.running else ""
        self.status.value = (f"工作案例：{s.case_title}（{s.case_key}）｜有效結果 {valid}/{len(s.cases)}"
                             + (f"｜參數已變更、需重新計算：{', '.join(stale)}" if stale else "") + running)
        self.status.color = TOKENS.warning if stale else TOKENS.text_secondary  # 紅色只用於失敗
        self.progress.visible = s.running
        self.run_state.value, self.run_state.color = self.run_state_text()
        self.mode_row.controls = [mode_toggle(s.display_mode, self.set_mode)]
        self._update_run_button()
        self.area_row.controls = area_controls(AREA_OF_TAB[self.current], self._is_stale, self.select_area)
        tabs = self._tab_bar()
        self.tab_bar.controls = tabs
        self.tab_bar.visible = len(tabs) > 1  # 區內只有一頁時不顯示子分頁列

    def _update_run_button(self) -> None:
        """主按鈕：有待計算案例時顯示數量；全部有效時停用；計算中改顯示取消。"""
        s = self.session
        if s.running:
            self.run_button.visible = False
            self.more_menu.visible = False
            self.cancel_button.visible = True
            return
        self.cancel_button.visible = False
        self.more_menu.visible = True
        self.run_button.visible = True
        plan = s.plan()
        if plan:
            self.run_button.content = f"{BUTTONS['run_all']}（{len(plan)}）"
            self.run_button.disabled = False
        else:
            self.run_button.content = "結果為最新"
            self.run_button.disabled = True

    def run_state_text(self) -> tuple[str, str]:
        """主要計算按鈕旁的狀態（尚未計算／計算中／完成／部分結果／失敗／需重新計算）。

回傳：
            (文字, 顏色)。"""
        s = self.session
        if s.running:
            return f"計算中：{s.progress_case or '…'}", TOKENS.info
        status = [s.outcomes[c].status for c in s.cases if c in s.outcomes]
        if not status:
            return f"尚未計算：請按「{BUTTONS['run_all']}」", TOKENS.text_secondary
        if s.stale_cases():
            return "參數已變更，需重新計算", TOKENS.warning
        if "failed" in status:
            return "部分案例計算失敗（見各分頁）", TOKENS.error
        if len(status) < len(s.cases):
            return f"已完成 {len(status)}/{len(s.cases)} 個案例", TOKENS.text_secondary
        if "partial" in status:
            return "計算完成（含部分結果）", TOKENS.text_secondary
        return "計算完成", TOKENS.success

    def set_mode(self, mode: str) -> None:
        """切換顯示模式：只重建目前分頁畫面，不重新計算、不呼叫物性、不重產圖表。

參數：
            mode: "basic" 或 "full"。

回傳：
            無。"""
        if mode == self.session.display_mode:
            return
        started = time.perf_counter()
        self.session.set_display_mode(mode)
        self.refresh()
        elapsed = time.perf_counter() - started
        self.timings.setdefault("mode", []).append(elapsed)
        _LOG.debug("mode %s %s %.4f s", mode, self.current, elapsed)

    def notify(self, message: str) -> None:
        """顯示訊息。

參數：
            message: 內容。

回傳：
            無。"""
        self.message.value = message
        safe_update(self.message)

    # ------------------------------------------------------------ 計算
    def perform_calculation(self, _event: Any = None) -> None:
        """計算待更新案例（頂列 Ctrl+Enter 與主按鈕相同）。

參數：
            _event: 鍵盤事件（未使用）。

回傳：
            無。"""
        self.request_run(None)

    def request_run(self, case_ids: Iterable[str] | None = None, *, force: bool = False) -> str:
        """背景計算：只算指定案例（None = 全部）中未計算或失效者及其失效上游。

參數：
            case_ids: 想取得有效結果的案例。
            force: 強制重算。

回傳：
            "started"（已送出）、"valid"（不需重算）、"busy"（已有計算進行中）或 "failed"（無法送出）。"""
        try:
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
            self.notify(f"計算失敗：{type(outcome.error).__name__}: {outcome.error}")
        elif not result.accepted:
            self.notify(f"已丟棄過期的計算結果：{result.reason}")
        else:
            failed = [c for c in result.ran if self.session.outcomes[c].status == "failed"]
            self.notify(f"完成 {len(result.ran)} 個案例（{', '.join(result.ran)}），{elapsed:.1f} s"
                        + (f"；失敗：{', '.join(failed)}" if failed else "") + (f"；{result.reason}" if result.reason else ""))
        self.refresh()

    def _on_cancel(self, _e: Any) -> None:
        """取消。"""
        self.session.cancel()
        self.notify("已要求取消：會在目前案例完成後停止。")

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
