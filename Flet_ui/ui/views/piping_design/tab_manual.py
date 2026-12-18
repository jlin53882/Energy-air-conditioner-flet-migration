"""手算與查表：R32 十六步與教材範例逐步說明。R32 案例鎖定固定條件，不受目前輸入影響。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.manual_guide import (
    CASE_LABELS, LOCKED_SELECTION, evaluate_answer, r32_checks, r32_steps, textbook_checks, textbook_steps,
)
from application.engineering.piping_design.manual_formulas import formula_for
from application.engineering.piping_design.presentation import size_label

from ...theme import TOKENS
from ..engineering.formula_view import formula_view
from ..engineering.widgets import PagedTable, caption, chips, panel, text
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
        self.answers: dict[str, dict[int, str]] = {}
        """每個案例各自保存使用者答案（切換案例不會把 A 的答案拿去核對 B）。"""
        self.revealed: set[tuple[str, int]] = set()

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
        formulas, case = self.ctx.services.formulas, self.case
        rows = [[str(s.number), s.title, formula_view(formula_for(case, s.number, s.formula), formulas), s.substitution,
                 s.result, s.source] for s in steps]
        return panel(CASE_LABELS[self.case], caption(note), PagedTable(
            ["步", "項目", "公式", "代入", "結果", "依據"], rows, [34, 150, 420, 190, 380, 170], page_size=20))

    def _checks(self) -> ft.Control | None:
        if self.case == "r32":
            if self.ctx.services._locked is None:
                return None
            checks = r32_checks(self.ctx.services.locked_study())
        else:
            checks = textbook_checks(self.case)
        if not checks:
            return None
        answers = self.answers.setdefault(self.case, {})
        rows: list[ft.Control] = []
        for index, check in enumerate(checks):
            reveal_key = (self.case, index)
            shown = reveal_key in self.revealed
            result = evaluate_answer(check, answers.get(index, ""))
            color = {"pass": TOKENS.success, "fail": TOKENS.error, "invalid": TOKENS.warning}.get(result.status, TOKENS.text_muted)
            label = {"pass": "接近參考值", "fail": "超出容差", "invalid": "輸入無效", "empty": "尚未填寫"}[result.status]

            def reveal(_e, k=reveal_key) -> None:
                self.revealed.symmetric_difference_update({k})
                self.ctx.refresh()

            rows.append(ft.Row([
                text(f"步驟 {check.step}", size=TOKENS.caption),
                ft.TextField(label=f"{check.label}（{check.unit}）", value=answers.get(index, ""), dense=True, width=260,
                             on_change=lambda e, i=index: self.answers[self.case].__setitem__(i, e.control.value),
                             on_submit=lambda _e: self.ctx.refresh()),
                text(label, size=TOKENS.caption, color=color, weight=ft.FontWeight.W_600),
                caption(result.message if result.status in ("pass", "fail") else ""),
                ft.TextButton("隱藏答案" if shown else "揭示答案", on_click=reveal),
                caption(f"參考值 {check.reference:.6g} {check.unit}（{check.source}）" if shown else ""),
            ], wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=TOKENS.spacing_sm))
        rows.append(ft.Row([ft.TextButton("核對全部答案", on_click=lambda _e: self.ctx.refresh())]))
        return panel("我的手算核對", *rows,
                     note="填入自己手算的答案（單位如欄位所示），按 Enter 或「核對全部答案」比較。參考值不隨答案改變、不覆蓋目前工況；"
                          "上方「代入」欄只是軟體計算追溯，不等於獨立手算驗證。「接近參考值」不代表實機正確。")

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        selector = chips(tuple(CASE_LABELS.items()), self.case, self._pick)
        failure = [text(f"鎖定案例計算失敗：{self.failed}", color=TOKENS.error)] if self.failed else []
        checks = self._checks()
        return ft.Column([selector, *failure, self._steps(), *([checks] if checks is not None else [])], spacing=TOKENS.spacing_md,
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
