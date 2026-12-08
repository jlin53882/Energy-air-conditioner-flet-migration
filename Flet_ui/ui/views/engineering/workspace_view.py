"""工程建模與驗證主頁面：只負責頁面框架、分頁切換與共用狀態協調。

版面（由上而下）：固定頁首（:mod:`header`）→ 進度、訊息與持續警示 → 區內子分頁＋分頁內容（只有內容捲動）。
案例的新建、載入、儲存與離開前保護在 :mod:`case_flow`；單欄／雙欄依內容寬度（:mod:`layout`）。
- 五個任務區見 :data:`AREAS`；區內只有一頁時不顯示子分頁列。
- 分頁按需建立：進入頁面只建立框架與第一個分頁；其餘分頁第一次被選取時才建立。
- 所有分頁共用同一個 :class:`~application.engineering.session.EngineeringSession`（同一工程案例）。
- 計算在背景執行緒進行（沿用 :class:`~Flet_ui.ui.calculation_runner.CalculationRunner`），完成後由 session 依
  執行世代與工作案例 ID 決定是否接受，舊案例或舊執行的結果不會覆蓋目前案例。
- 第二階段「動態模擬與性能改善」將是另一個主頁面，共用同一組 application 服務；本頁不預留空白分頁。
"""

from __future__ import annotations

import logging
import time
from typing import Any

import flet as ft

from application.engineering.session import EngineeringSession

from ...calculation_runner import CalculationRunner
from ...theme import TOKENS
from .area_nav import AREA_OF_TAB, AREAS, area_tabs, subtab_controls
from .case_flow import CaseFlow
from .context import EngineeringTab, TabContext
from .header import HeaderBar
from .run_control import RunControlMixin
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


class EngineeringWorkspaceView(RunControlMixin, ft.Column):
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
        self.flow = CaseFlow(self)
        self.ctx = TabContext(session, runner, self.request_run, self.notify, self.refresh, self.select,
                              edit_parameter=self.edit_parameter, open_section=self.open_section, flow=self.flow,
                              alert=self.alert, go_back=self.go_back, draft_changed=self._on_draft)
        self.tabs: dict[str, EngineeringTab] = {}
        self.current = TAB_KEYS[0]
        self.area_page: dict[str, str] = {area: tabs[0] for area, _label, tabs in AREAS}  # 各區上次看的分頁
        self.offsets: dict[str, float] = {}  # 各分頁的捲動位置
        self.timings: dict[str, list[float]] = {}
        self._workspace = session.workspace_id
        self.message = caption("修改參數後只會重算受影響的案例；失效結果會標示「參數已變更，需重新計算」。")
        self.progress = ft.ProgressBar(visible=False, color=TOKENS.primary, bgcolor=TOKENS.surface_muted)
        self.alert_text = text("", size=TOKENS.caption, color=TOKENS.error)
        self.alert_box = ft.Container(ft.Row([ft.Icon(ft.Icons.ERROR_OUTLINE, color=TOKENS.error, size=18),
                                              ft.Container(self.alert_text, expand=True),
                                              button("知道了", lambda _e: self.alert(""))]),
                                      visible=False, padding=TOKENS.spacing_sm, border=ft.Border.all(1, TOKENS.error),
                                      border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
        self.header = HeaderBar(self)
        self.status, self.run_state = self.header.status, self.header.run_state
        self.run_button, self.cancel_button = self.header.run_button, self.header.cancel_button
        self.more_menu = self.header.more_menu
        self.tab_bar = ft.Row(wrap=True, spacing=TOKENS.spacing_xs)
        self.body = ft.Container()
        # 只有分頁內容捲動；頁首與子分頁列固定在上方。內容區寬度改變時決定單欄或雙欄。
        self.page_scroll = ft.Column([self.body], expand=True, scroll=ft.ScrollMode.AUTO, on_scroll=self._on_scroll,
                                     horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.size_probe = ft.Container(self.page_scroll, expand=True, on_size_change=self._on_size)
        self.controls = [self.header.status_row, self.header.nav_row, self.progress, self.message, self.alert_box, self.tab_bar,
                         self.size_probe]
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

    def is_stale(self, area_or_tab: str) -> bool:
        """任務區或分頁依賴的案例是否有失效結果。

參數：
            area_or_tab: 分頁鍵（導覽元件逐一查詢）。

回傳：
            布林。"""
        cls = TAB_CLASSES[TAB_KEYS.index(area_or_tab)]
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
        return subtab_controls([(cls.key, cls.title, cls.icon) for cls in classes], self.current, self.is_stale, self.select)

    def edit_parameter(self, pid: str) -> None:
        """明確的「編輯／試算」：切到試算並選取參數，記住來源分頁以便返回。

參數：
            pid: 參數 ID。

回傳：
            無。"""
        origin = self.current if self.current != "whatif" else self.ctx.return_to
        self.ctx.return_to = origin
        self.offsets.pop("whatif", None)  # 定位到所選參數
        self.tab("whatif").select_parameter(pid)
        self.select("whatif")

    def go_back(self) -> None:
        """從試算回到來源分頁（保留該頁的搜尋、篩選、頁碼、選取與捲動位置）。

回傳：
            無。"""
        target, self.ctx.return_to = self.ctx.return_to, ""
        if target:
            self.select(target)

    def case_switched(self) -> None:
        """新建或載入案例後：丟棄所有分頁物件（選取、草稿、捲動位置都屬於舊案例）。

回傳：
            無。"""
        self.alert("")
        self.refresh()

    def _reset_if_switched(self) -> None:
        """工作案例已改變時重設分頁狀態。"""
        if self._workspace == self.session.workspace_id:
            return
        self._workspace = self.session.workspace_id
        self.tabs.clear()
        self.offsets.clear()
        self.ctx.return_to = ""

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
        self._reset_if_switched()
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
                self._restore_scroll()

    def mounted_page(self) -> Any:
        """已掛載時的 Flet page（未掛載時 None）。

回傳：
            page 或 None。"""
        try:
            return self.page
        except RuntimeError:  # 尚未掛載
            return None

    def _restore_scroll(self) -> None:
        """回到該分頁上次的捲動位置（第一次或新案例為頂端）。"""
        page = self.mounted_page()
        if page is not None and hasattr(page, "run_task"):
            page.run_task(self.page_scroll.scroll_to, offset=self.offsets.get(self.current, 0))

    def _on_scroll(self, event: Any) -> None:
        """記住目前分頁的捲動位置。"""
        self.offsets[self.current] = float(event.pixels)

    def _on_size(self, event: Any) -> None:
        """內容區寬度改變：跨過斷點時重建目前分頁（草稿保存在分頁物件與 session，不會遺失）。"""
        before = self.ctx.viewport.narrow
        self.ctx.viewport.width = float(event.width)
        if self.ctx.viewport.narrow != before:
            self.refresh()

    def refresh(self) -> None:
        """共用狀態改變後：只更新目前分頁與狀態列（其他分頁在被選取時才更新）。

回傳：
            無。"""
        self.select(self.current)

    def _on_draft(self) -> None:
        """未套用的草稿改變：只更新頁首的存檔狀態。"""
        self.header.update_save_state()
        safe_update(self.header.save_state)

    def _update_header(self) -> None:
        """頁首與子分頁列。"""
        self.progress.visible = bool(self.session.busy_kind)
        self.message.max_lines = 1 if self.ctx.viewport.narrow else None  # 窄視窗固定區只留一行訊息
        self.message.overflow = ft.TextOverflow.ELLIPSIS
        self.message.tooltip = self.message.value if self.ctx.viewport.narrow else None
        self.header.update(AREA_OF_TAB[self.current])
        tabs = self._tab_bar()
        self.tab_bar.controls = tabs
        self.tab_bar.visible = len(tabs) > 1  # 區內只有一頁時不顯示子分頁列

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
