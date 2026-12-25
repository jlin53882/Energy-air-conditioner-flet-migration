"""冷凍循環與冷媒管路設計主頁面：狀態列、七個任務區切換、背景計算與取消。

- 計算在背景執行緒進行（沿用 :class:`~Flet_ui.ui.calculation_runner.CalculationRunner`）；完成回呼依「世代」決定是否採用，
  取消或已被新計算取代的結果不會覆蓋目前結果。
- 輸入改變使結果過期（仍可檢視，但標示過期、禁止匯出）；SI／IP 切換只改顯示，不重算、不使結果過期。
- 任務區按需建立；內容只在狀態改變時重新繪製。
"""

from __future__ import annotations

import logging

import flet as ft

from application.engineering.piping_design.cases import has_unsaved_changes
from application.engineering.piping_design.presentation import (
    Fmt, UnitSystem, fluid_label, metering_label, route_short, size_label, thin_name, to_unit_system,
)
from application.engineering.piping_design.session import Freshness, JobState, PipingDesignSession
from domain.engineering.piping_design.common import PipingDesignInputError

from ...calculation_runner import CalculationOutcome, CalculationRunner
from ..engineering.widgets import safe_update, text
from . import spec as ds
from .context import PipingContext, PipingTab
from .tab_analysis import AnalysisTab
from .tab_case import CaseTab
from .tab_cycle import CycleTab
from .tab_heating import HeatingPanel
from .tab_inventory import InventoryTab
from .tab_manual import ManualTab
from .tab_pipe import PipeTab
from .tab_verify import VerifyTab
from .kit import button, callout, chip, seg, trim_number, txt
from .spec import C
from .units import compact_size

TAB_CLASSES: tuple[type[PipingTab], ...] = (CycleTab, PipeTab, AnalysisTab, InventoryTab, ManualTab, VerifyTab, CaseTab)
TAB_KEYS = tuple(cls.key for cls in TAB_CLASSES)
TAB_LABELS = {cls.key: cls.label for cls in TAB_CLASSES}
_LOG = logging.getLogger(__name__)
FRESH_CHIP = {Freshness.NONE: ("", "尚無結果"), Freshness.FRESH: ("ok", "結果為最新"), Freshness.STALE: ("w", "輸入已變更・結果已過期")}
JOB_TEXT = {JobState.IDLE: "", JobState.RUNNING: "計算中…", JobState.CANCELLING: "取消中…", JobState.FAILED: "上次計算失敗"}
TAB_SIZE = 14
COOLING_ONLY = ("manual", "verify")
SIDEBAR_AND_PAD = 256 + 2 * 24


class PipingDesignView(ft.Column):
    """冷凍循環與冷媒管路設計主頁面。"""

    def __init__(self, session: PipingDesignSession, *, runner: CalculationRunner, services) -> None:
        """建立框架（不建立任務區內容）。

參數：
    session: 研究工作階段（組合根建立）。
    runner: 背景執行器。
    services: 應用服務（案例、匯出、驗算；組合根建立）。

回傳：
    無。"""
        super().__init__(expand=True, spacing=0)
        self.session = session
        self.runner = runner
        self.unit_system = UnitSystem.SI
        self.message = ""
        self.ctx = PipingContext(session, runner, services, lambda: Fmt(self.unit_system, self.ctx.pressure_unit),
                                 self.refresh, self.notify, self.request_run, self.cancel, self.select)
        self.ctx.refresh_status = self.refresh_status
        self.ctx.calculate = self.perform_calculation
        self.tabs: dict[str, PipingTab] = {}
        self.heating = HeatingPanel(self.ctx)
        self.current = TAB_KEYS[0]
        self.ctx.content_width = self.content_width
        self.status_line = ft.Container(padding=ft.Padding.symmetric(vertical=6))
        self.tab_row = ft.Container()
        self.body = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=ds.VIEW_GAP,
                              horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.progress = ft.ProgressBar(visible=False, color=C.pr, bgcolor=C.bd, height=3)
        self.header = ft.Container()
        self.system_row = ft.Container(padding=ft.Padding.only(bottom=4))
        self.controls = [self.header, self.progress, self.status_line, self.system_row, self.tab_row,
                         ft.Container(self.body, expand=True, padding=ft.Padding.only(top=ds.VIEW_GAP))]
        self.show_terms = False
        self._build()

    # ----- 外部（AppShell）介面 -----
    def set_output_unit_system(self, unit_system: str) -> None:
        """切換顯示單位（純顯示，不重算、不使結果過期）。

參數：
    unit_system: ``SI`` 或 ``IP``。

回傳：
    無。"""
        new_system = to_unit_system(unit_system)
        old_system = self.unit_system
        self.unit_system = new_system
        cycle = self.tabs.get(CycleTab.key)
        if isinstance(cycle, CycleTab) and old_system != new_system:
            cycle.convert_units(old_system, new_system)  # 草稿保留並換算；不重算、不改物理指紋
        self._build()
        safe_update(self)

    def perform_calculation(self, _event=None) -> None:
        """Ctrl+Enter：在「冷凍循環模型」套用輸入並計算。

回傳：
    無。"""
        tab = self._tab(CycleTab.key)
        if isinstance(tab, CycleTab):
            tab.calculate()

    def perform_save(self, _event=None) -> None:
        """Ctrl+S：切到「案例與報告」並儲存。

回傳：
    無。"""
        self.select(CaseTab.key)
        tab = self._tab(CaseTab.key)
        if isinstance(tab, CaseTab):
            tab._save()

    # ----- 背景計算 -----
    def request_run(self) -> None:
        """以目前條件開始計算（背景）。

回傳：
    無。

引發：
    PipingDesignInputError：輸入不合理或已有計算進行中時。"""
        generation, snapshot, work = self.session.start_work()
        self.notify("計算中：25 組管徑組合（背景執行，可切換任務區；按取消可中止）…")
        self.refresh()

        def done(outcome: CalculationOutcome) -> None:
            accepted = self.session.accept(generation, snapshot, outcome.value, outcome.error)
            if not accepted and not self.session.is_current(generation):
                return  # 已被新的計算或載入案例取代：不要覆蓋目前畫面的訊息
            if accepted:
                self.notify("計算完成。")
            elif self.session.job_state == JobState.FAILED:
                _LOG.warning("管路設計計算失敗：%s", self.session.last_error)
                self.notify(f"計算失敗：{self.session.last_error}")
            else:
                self.notify("已取消或結果已被新的計算取代；保留原有結果。")
            self.refresh()

        try:
            self.runner.submit(work, done)
        except Exception as error:  # noqa: BLE001 — 無法送出背景工作時仍要結束這次執行
            done(CalculationOutcome(None, error))

    def cancel(self) -> None:
        """要求取消目前的計算。

回傳：
    無。"""
        self.session.cancel()
        self.notify("取消中：目前這一步完成後停止，既有結果保留。")
        self.refresh()

    # ----- 框架 -----
    def notify(self, message: str) -> None:
        """顯示一行訊息。

參數：
    message: 訊息。

回傳：
    無。"""
        self.message = message

    def select(self, key: str) -> None:
        """切換任務區。

參數：
    key: 任務區鍵。

回傳：
    無。"""
        if key in TAB_KEYS:
            self.current = key
            self._build()
            safe_update(self)

    def refresh(self) -> None:
        """重新繪製狀態列與目前任務區。

回傳：
    無。"""
        self._build()
        safe_update(self)

    def refresh_status(self) -> None:
        """只更新狀態列（輸入每個按鍵都會呼叫，不重建任務區以免失去游標）。

回傳：
    無。"""
        self.status_line.content = self._status_row()
        safe_update(self.status_line)

    def content_width(self) -> float:
        """內容區寬（px）：視窗寬扣掉側欄與邊距，上限為樣稿 main 的內容寬（1360 − 2×18）。"""
        try:
            width = self.page.width
        except RuntimeError:  # 尚未掛上頁面（測試或建立中）
            width = None
        return float(min(ds.MAIN_MAX_WIDTH - 2 * ds.MAIN_PAD_X, (width or 1440) - SIDEBAR_AND_PAD))

    def _header(self) -> ft.Control:
        """計算／儲存按鈕列（頁面圖示、標題與說明由應用外框的頁首提供，這裡不重複）。"""
        busy = self.session.job_state in (JobState.RUNNING, JobState.CANCELLING)
        def toggle(_e):
            self.show_terms = not self.show_terms
            self.refresh()

        return ft.Container(ft.Row([button("收合名詞" if self.show_terms else "工程名詞", toggle, small=True), ft.Container(expand=True),
                                    button("計算", lambda _e: self.perform_calculation(), "pri", busy, kbd="Ctrl ↵"),
                                    button("儲存", lambda _e: self.perform_save(), kbd="Ctrl S")], spacing=8,
                                   vertical_alignment=ft.CrossAxisAlignment.CENTER), padding=ft.Padding.only(bottom=4))

    def _system(self) -> ft.Control:
        """系統總覽：目前研究的配置（要更改請到「冷凍循環模型」）。"""
        c = self.session.conditions
        items = (("系統", "一對一・" + ("冷專" if c.heating is None else "冷暖")), ("膨脹閥", metering_label(c)), ("冷媒", fluid_label(c.fluid)))

        def pick(value: str) -> None:
            self.ctx.mode = value
            self.refresh()

        view = [] if c.heating is None else [txt("檢視", 12, C.mu), seg((("cooling", "冷房"), ("heating", "暖房")),
                                                                        "heating" if self.ctx.heating_on else "cooling", pick, True)]
        return ft.Row([*view, *(part for name, value in items for part in (txt(name, 12, C.mu), txt(value, 13, C.ink, ft.FontWeight.W_500)))],
                      spacing=8, wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def _tabs(self) -> ft.Control:
        cells = []
        for index, key in enumerate(TAB_KEYS):
            on = key == self.current
            dot = ft.Container(txt(str(index + 1), 12, C.on if on else C.ink2, ft.FontWeight.W_500, mono=True), width=20, height=20,
                               bgcolor=C.pr if on else C.sf3, border_radius=ft.BorderRadius.all(10), alignment=ft.Alignment.CENTER)
            cells.append(ft.Container(
                ft.Row([dot, txt(TAB_LABELS[key], TAB_SIZE, C.pr if on else C.mu, ft.FontWeight.W_500)], spacing=6, tight=True,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.only(left=14, right=14, top=10, bottom=9), on_click=lambda _e, k=key: self.select(k),
                border=ft.Border.only(bottom=ft.BorderSide(2, C.pr if on else "#00000000"))))
        return ft.Container(ft.Row(cells, spacing=2, scroll=ft.ScrollMode.HIDDEN),
                            border=ft.Border.only(bottom=ft.BorderSide(1, C.bd2)))

    def _tab(self, key: str) -> PipingTab:
        if key not in self.tabs:
            self.tabs[key] = next(cls for cls in TAB_CLASSES if cls.key == key)(self.ctx)
        return self.tabs[key]

    def _status(self) -> list[ft.Control]:
        kind, label = FRESH_CHIP[self.session.freshness]
        if self.session.draft_dirty:
            kind, label = "w", "輸入未提交（結果待更新）"
        fmt = Fmt(self.unit_system, self.ctx.pressure_unit)
        parts: list[ft.Control] = [chip("理論模型・非實機驗證", "w"), chip(label, kind, dot=kind != ""),
                                   chip(f"單位 {self.unit_system.value}（純顯示）")]
        result = self.session.result
        if result is not None:
            c, sel = result.conditions, self.session.selection
            warm = result.heating.duty if self.ctx.heating_on and result.heating is not None else None
            duty, thin, thick = (c, thin_name(c), "吸氣管") if warm is None else (warm, "暖房 細管", "熱氣管")
            parts.append(chip(trim_number(f"結果對應：{c.fluid}・{route_short(c, fmt)}・{thin} {compact_size(size_label(sel.liquid_size_id))}／"
                              f"{thick} {compact_size(size_label(sel.suction_size_id))}・"
                              f"SC {fmt.delta_t(duty.subcooling_k)}・SH {fmt.delta_t(duty.superheat_k)}")))
        if JOB_TEXT[self.session.job_state]:
            parts.append(chip(JOB_TEXT[self.session.job_state], "pr"))
        if has_unsaved_changes(self.session):
            parts.append(chip("有未儲存的變更", "w"))
        return parts

    def _status_row(self) -> ft.Control:
        left = ft.Row(self._status(), wrap=True, spacing=8, run_spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        return ft.Row([ft.Container(left, expand=True), txt(self.message, 12, C.mu)], spacing=12,
                      vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def _content(self) -> list[ft.Control]:
        """目前任務區；檢視暖房時，管徑與性能兩頁改由暖房面板繪製。"""
        if self.ctx.heating_on and self.current in (PipeTab.key, AnalysisTab.key):
            return [self.heating.render(self.current)]
        note = [callout("info", "i", txt("這一頁只有冷房的內容。", 13, C.lo))] if self.ctx.heating_on and self.current in COOLING_ONLY else []
        return [*note, self._tab(self.current).render()]

    def _build(self) -> None:
        busy = self.session.job_state in (JobState.RUNNING, JobState.CANCELLING)
        self.status_line.content = self._status_row()
        self.progress.visible = busy
        self.system_row.content = self._system()
        self.tab_row.content = self._tabs()
        self.header.content = self._header()
        try:
            from .design_help import glossary
            self.body.controls = [*([glossary()] if self.show_terms else []), *self._content()]
        except PipingDesignInputError as error:
            self.body.controls = [text(str(error), color=C.er)]
