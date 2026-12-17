"""手算與查表：R32 十六步與教材範例逐步說明。R32 案例鎖定固定條件，不受目前輸入影響。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.manual_guide import (
    CASE_LABELS, LOCKED_SELECTION, r32_steps, textbook_steps,
)
from application.engineering.piping_design.presentation import size_label

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, caption, panel, text
from .context import PipingTab


class ManualTab(PipingTab):
    """手算與查表任務區。"""

    key = "manual"
    label = "手算與查表"

    def __init__(self, ctx) -> None:
        """建立。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        super().__init__(ctx)
        self.case = "r32"
        self.loading = False
        self.failed: str | None = None

    def _pick(self, case: str) -> None:
        self.case = case
        self.ctx.refresh()

    def _load_locked(self) -> None:
        self.loading = True

        def done(outcome) -> None:
            self.loading = False
            self.failed = None if outcome.error is None else str(outcome.error)
            self.ctx.refresh()

        self.ctx.runner.submit(self.ctx.services.locked_study, done)

    def _steps(self) -> ft.Control:
        fmt = self.ctx.fmt
        if self.case == "r32":
            if self.ctx.services._locked is None:
                if not self.loading:
                    self._load_locked()
                return ft.Row([ft.ProgressRing(width=16, height=16, stroke_width=2), caption("計算鎖定案例中…")])
            steps = r32_steps(self.ctx.services.locked_study(), fmt)
            if not steps:
                return caption("鎖定案例的管徑組合無法計算。")
            note = (f"鎖定案例：L = 15 m（水平 10 m＋垂直 5 m）、室內機在上、液管 {size_label(LOCKED_SELECTION.liquid_size_id)}、"
                    f"吸氣管 {size_label(LOCKED_SELECTION.suction_size_id)}。不受目前輸入影響。")
        else:
            steps = textbook_steps(self.case)
            note = "教材範例的數值為歷史驗算記錄，不是以目前輸入重算；頁碼待核對。"
        rows = [[str(s.number), s.title, s.formula, s.substitution, s.result, s.source] for s in steps]
        return panel(CASE_LABELS[self.case], caption(note), PagedTable(
            ["步", "項目", "公式", "代入", "結果", "依據"], rows, [34, 150, 250, 190, 380, 170], page_size=20))

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        chips = ft.Row([ft.Chip(label=text(label, size=TOKENS.caption), selected=self.case == key,
                                on_click=lambda _e, k=key: self._pick(k)) for key, label in CASE_LABELS.items()],
                       wrap=True, spacing=TOKENS.spacing_xs)
        failure = [text(f"鎖定案例計算失敗：{self.failed}", color=TOKENS.error)] if self.failed else []
        return ft.Column([chips, *failure, self._steps()], spacing=TOKENS.spacing_md,
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
