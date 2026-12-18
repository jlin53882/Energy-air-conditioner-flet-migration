"""工程驗證：獨立驗算、分段收斂與歷史證據（教材印刷、自行推算、本工具模型、混搭分開標示）。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.verification import CATEGORY_LABELS, HISTORICAL

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, button, caption, panel, text
from .context import PipingTab


class VerifyTab(PipingTab):
    """工程驗證任務區。"""

    key = "verify"
    label = "工程驗證"

    def __init__(self, ctx) -> None:
        """建立。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        super().__init__(ctx)
        self.convergence: list | None = None
        self.running = False
        self.error: str | None = None

    def _run_convergence(self, _event=None) -> None:
        self.running = True
        self.error = None
        session = self.ctx.session

        def done(outcome) -> None:
            self.running = False
            if outcome.error is not None:
                self.error = str(outcome.error)
            else:
                self.convergence = outcome.value
            self.ctx.refresh()

        self.ctx.runner.submit(lambda: self.ctx.services.convergence(session), done)
        self.ctx.refresh()

    def _independent(self) -> ft.Control:
        checks = self.ctx.services.verification_checks(self.ctx.session)
        if not checks:
            return panel("獨立驗算", caption("需要目前管徑組合有最新且有效的結果。"))
        rows = [[c.name, f"{c.expected:.8g}", f"{c.actual:.8g}", f"{c.error:.1e}", f"{c.tolerance:.0e}", c.unit,
                 "通過" if c.passed else "未通過", c.note] for c in checks]
        colors = [None if c.passed else TOKENS.error for c in checks]
        return panel("獨立驗算（CoolProp 直接計算＋Heun 預測校正）", PagedTable(
            ["項目", "獨立值", "研究值", "相對誤差", "容許", "單位", "結果", "備註"], rows, [200, 120, 120, 90, 70, 60, 70, 220],
            row_colors=colors), note="驗算程式不匯入被驗證的模型")

    def _convergence(self) -> ft.Control:
        parts: list[ft.Control] = [button("計算分段收斂（N = 50／100／200／400）", self._run_convergence,
                                          icon=ft.Icons.TIMELINE, disabled=self.running)]
        if self.running:
            parts.append(ft.Row([ft.ProgressRing(width=16, height=16, stroke_width=2), caption("計算中…")]))
        if self.error:
            parts.append(text(f"計算失敗：{self.error}", color=TOKENS.error))
        if self.convergence:
            fmt = self.ctx.fmt
            rows = [[str(n), f"{cop:.8f}", fmt.pressure_difference(liq, 3), fmt.pressure_difference(suc, 3)] for n, cop, liq, suc in self.convergence]
            parts.append(PagedTable(["分段數 N", "COP", "液管總壓降", "吸氣管總壓降"], rows, [90, 130, 130, 130]))
        return panel("分段收斂", *parts, note="目前管徑組合；背景計算，可繼續使用其他頁面")

    def _history(self) -> ft.Control:
        fmt = self.ctx.fmt
        rows = [[e.case, e.item, f"{e.value:g} {e.unit}", CATEGORY_LABELS[e.category], e.source, e.page_status] for e in HISTORICAL]
        colors = [TOKENS.text_primary if e.category == "textbook" else TOKENS.text_secondary for e in HISTORICAL]
        del fmt
        return panel("歷史驗證證據", PagedTable(["範例", "項目", "數值", "類別", "來源", "頁碼"], rows,
                                               [70, 220, 130, 100, 330, 70], row_colors=colors, page_size=24),
                     note="教材印刷值、自行推算、本工具模型與混搭分開標示；歷史資料不隨目前輸入改變")

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        banner = self.stale_banner()
        return ft.Column([*([banner] if banner else []), self._independent(), self._convergence(), self._history()],
                         spacing=TOKENS.spacing_md, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
