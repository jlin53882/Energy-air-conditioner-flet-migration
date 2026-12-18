"""冷凍循環與冷媒管路設計主頁面：狀態列、六個任務區切換、背景計算與取消。

- 計算在背景執行緒進行（沿用 :class:`~Flet_ui.ui.calculation_runner.CalculationRunner`）；完成回呼依「世代」決定是否採用，
  取消或已被新計算取代的結果不會覆蓋目前結果。
- 輸入改變使結果過期（仍可檢視，但標示過期、禁止匯出）；SI／IP 切換只改顯示，不重算、不使結果過期。
- 任務區按需建立；內容只在狀態改變時重新繪製。
"""

from __future__ import annotations

import logging

import flet as ft

from application.engineering.piping_design.cases import has_unsaved_changes
from application.engineering.piping_design.presentation import Fmt, UnitSystem, conditions_summary, to_unit_system
from application.engineering.piping_design.session import Freshness, JobState, PipingDesignSession
from domain.engineering.piping_design.common import PipingDesignInputError

from ...calculation_runner import CalculationOutcome, CalculationRunner
from ...theme import TOKENS
from ..engineering.widgets import caption, chips, safe_update, text
from .context import PipingContext, PipingTab
from .tab_analysis import AnalysisTab
from .tab_case import CaseTab
from .tab_cycle import CycleTab
from .tab_manual import ManualTab
from .tab_pipe import PipeTab
from .tab_verify import VerifyTab

TAB_CLASSES: tuple[type[PipingTab], ...] = (CycleTab, PipeTab, AnalysisTab, ManualTab, VerifyTab, CaseTab)
TAB_KEYS = tuple(cls.key for cls in TAB_CLASSES)
TAB_LABELS = {cls.key: cls.label for cls in TAB_CLASSES}
_LOG = logging.getLogger(__name__)
FRESH_TEXT = {Freshness.NONE: ("尚無結果", TOKENS.text_muted), Freshness.FRESH: ("結果為最新", TOKENS.success),
              Freshness.STALE: ("結果已過期（輸入已變更）", TOKENS.warning)}
JOB_TEXT = {JobState.IDLE: "", JobState.RUNNING: "計算中…", JobState.CANCELLING: "取消中…", JobState.FAILED: "上次計算失敗"}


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
        super().__init__(expand=True, spacing=TOKENS.spacing_sm)
        self.session = session
        self.runner = runner
        self.unit_system = UnitSystem.SI
        self.message = ""
        self.ctx = PipingContext(session, runner, services, lambda: Fmt(self.unit_system, self.ctx.pressure_unit),
                                 self.refresh, self.notify, self.request_run, self.cancel, self.select)
        self.ctx.refresh_status = self.refresh_status
        self.tabs: dict[str, PipingTab] = {}
        self.current = TAB_KEYS[0]
        self.status_line = ft.Row(wrap=True, spacing=TOKENS.spacing_md, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        self.tab_row = ft.Row(wrap=True, spacing=TOKENS.spacing_xs)
        self.body = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=TOKENS.spacing_md,
                              horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.progress = ft.ProgressBar(visible=False)
        self.controls = [self.status_line, self.progress, self.tab_row,
                         ft.Container(self.body, expand=True, padding=ft.Padding.only(top=TOKENS.spacing_xs))]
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
        self.status_line.controls = self._status()
        safe_update(self.status_line)

    def _tab(self, key: str) -> PipingTab:
        if key not in self.tabs:
            self.tabs[key] = next(cls for cls in TAB_CLASSES if cls.key == key)(self.ctx)
        return self.tabs[key]

    def _status(self) -> list[ft.Control]:
        fresh_text, fresh_color = FRESH_TEXT[self.session.freshness]
        if self.session.draft_dirty:
            fresh_text, fresh_color = "輸入未提交（結果待更新）", TOKENS.warning
        parts: list[ft.Control] = [
            ft.Container(text("理論模型・非實機驗證", size=TOKENS.caption, color=TOKENS.warning, weight=ft.FontWeight.W_600),
                         bgcolor=TOKENS.warning_soft, padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                         border_radius=ft.BorderRadius.all(TOKENS.radius_sm)),
            text(fresh_text, size=TOKENS.caption, color=fresh_color, weight=ft.FontWeight.W_600),
            caption(f"單位：{self.unit_system.value}（純顯示）"),
        ]
        if self.session.result is not None and (self.session.draft_dirty or self.session.freshness != Freshness.FRESH):
            parts.append(caption("舊結果對應：" + conditions_summary(
                self.session.result.conditions, None, None, Fmt(self.unit_system, self.ctx.pressure_unit))))
        if JOB_TEXT[self.session.job_state]:
            parts.append(text(JOB_TEXT[self.session.job_state], size=TOKENS.caption, color=TOKENS.info))
        if has_unsaved_changes(self.session):
            parts.append(caption("有未儲存的輸入變更"))
        if self.message:
            parts.append(caption(self.message))
        return parts

    def _build(self) -> None:
        busy = self.session.job_state in (JobState.RUNNING, JobState.CANCELLING)
        self.status_line.controls = self._status()
        self.progress.visible = busy
        self.tab_row.controls = [chips(tuple((key, f"{index + 1}　{TAB_LABELS[key]}") for index, key in enumerate(TAB_KEYS)),
                                       self.current, self.select)]
        try:
            self.body.controls = [self._tab(self.current).render()]
        except PipingDesignInputError as error:
            self.body.controls = [text(str(error), color=TOKENS.error)]
