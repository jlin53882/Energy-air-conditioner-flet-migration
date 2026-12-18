"""手算與查表：R32 十六步（核對欄在每一步下方）與教材範例（教材值與本工具並排）。R32 案例鎖定固定條件。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design import manual_guide as guide
from application.engineering.piping_design.manual_formulas import formula_for
from application.engineering.piping_design.presentation import size_label

from ...theme import TOKENS
from ..engineering.formula_view import formula_view
from ..engineering.widgets import PagedTable, button, caption, chips, panel, text
from .context import PipingTab

BAR_W = 150
STATUS_TEXT = {"pass": ("接近參考值", "success"), "fail": ("超出容差", "error"), "invalid": ("輸入無效", "warning"),
               "empty": ("尚未填寫", "text_muted")}
MODES = (("read", "看解答"), ("practice", "自己算（先藏答案）"))


def _tag(label: str, color: str) -> ft.Control:
    return ft.Container(text(label, size=TOKENS.caption, color=color, weight=ft.FontWeight.W_600, selectable=False),
                        padding=ft.Padding.symmetric(horizontal=6, vertical=1), border=ft.Border.all(1, color),
                        border_radius=ft.BorderRadius.all(8))


def _diff_bar(percent: float) -> ft.Control:
    """差異條：淺色帶＝±容差、中線＝零差異、圓點＝本工具相對教材的位置。"""
    low, high, point, out = guide.diff_marker(percent)
    return ft.Stack([
        ft.Container(left=round(low * BAR_W), width=round((high - low) * BAR_W), top=3, height=8, bgcolor=TOKENS.primary_soft,
                     border_radius=ft.BorderRadius.all(4)),
        ft.Container(left=BAR_W // 2, width=1, top=0, height=14, bgcolor=TOKENS.text_muted),
        ft.Container(left=round(point * BAR_W) - 5, top=2, width=10, height=10, border_radius=ft.BorderRadius.all(5),
                     bgcolor=TOKENS.error if out else TOKENS.primary, tooltip=f"與教材相差 {percent:+.2f}%")],
        width=BAR_W, height=14)


def _value(number: float | None, unit: str, digits: int | None = None, bold: bool = False) -> ft.Control:
    if number is None:
        return caption("—")
    shown = f"{number:.{digits}f}" if digits is not None else f"{number:g}"
    return ft.Row([text(shown, size=TOKENS.caption, weight=ft.FontWeight.W_700 if bold else None),
                   caption(unit)], spacing=4, tight=True)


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
        self.mode = "read"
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

    # ----- 核對 -----
    def _checks(self) -> list[guide.ManualCheck]:
        if self.case == "r32":
            return guide.r32_checks(self.ctx.services.locked_study()) if self.ctx.services._locked is not None else []
        return guide.textbook_checks(self.case)

    def _results(self, checks) -> list[guide.AnswerCheck]:
        answers = self.answers.setdefault(self.case, {})
        return [guide.evaluate_answer(c, answers.get(i, "")) for i, c in enumerate(checks)]

    def _check_box(self, index: int, check: guide.ManualCheck, result: guide.AnswerCheck) -> ft.Control:
        shown = (self.case, index) in self.revealed
        answers = self.answers.setdefault(self.case, {})
        label, color = STATUS_TEXT[result.status]

        def reveal(_e) -> None:
            self.revealed.symmetric_difference_update({(self.case, index)})
            self.ctx.refresh()

        return ft.Row([
            ft.TextField(label=f"{check.label}（{check.unit}）", value=answers.get(index, ""), dense=True, width=300,
                         on_change=lambda e, i=index: self.answers[self.case].__setitem__(i, e.control.value),
                         on_submit=lambda _e: self.ctx.refresh()),
            _tag(label, getattr(TOKENS, color)),
            caption(result.message if result.status in ("pass", "fail") else ""),
            ft.TextButton("隱藏答案" if shown else "揭示答案", on_click=reveal),
            caption(f"參考值 {check.reference:.6g} {check.unit}（{check.source}，容差 ±{check.tolerance_percent:.1f}%）"
                    if shown else "")], wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=TOKENS.spacing_sm)

    def _progress(self, checks, results) -> ft.Control:
        count = {k: sum(1 for r in results if r.status == k) for k in STATUS_TEXT}
        done = len(results) - count["empty"]

        def clear(_e) -> None:
            self.answers[self.case] = {}
            self.revealed = {k for k in self.revealed if k[0] != self.case}
            self.ctx.refresh()

        segments = [ft.Container(expand=count[k], height=8, bgcolor=getattr(TOKENS, STATUS_TEXT[k][1]))
                    for k in ("pass", "fail", "invalid") if count[k]]
        if count["empty"]:
            segments.append(ft.Container(expand=count["empty"], height=8, bgcolor=TOKENS.border))
        where = "答案欄就在每一步下面" if self.case == "r32" else "填入你自己算的答案，單位照欄位"
        body: list[ft.Control] = [
            ft.Row([caption(f"{where}，按 Enter 核對單題；參考值不隨目前輸入改變"), ft.Row([
                button("清除答案", clear), button("核對全部答案", lambda _e: self.ctx.refresh(), primary=True)])],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN, wrap=True),
            ft.Row(segments, spacing=0),
            ft.Row([caption(f"已填 {done}／{len(results)}"), caption(f"接近參考值 {count['pass']}"),
                    caption(f"超出容差 {count['fail']}"), caption(f"輸入無效 {count['invalid']}")], spacing=TOKENS.spacing_md)]
        if self.case != "r32":
            body += [self._check_box(i, c, r) for i, (c, r) in enumerate(zip(checks, results))]
        return panel("核對進度" if self.case == "r32" else "我的手算核對", *body,
                     note="「代入」欄是軟體計算的追溯，不等於獨立手算驗證；「接近參考值」也不代表實機正確。"
                          + ("" if self.case == "r32" else "教材範例的數值是歷史驗算記錄，不是用目前輸入重算；頁碼待核對。"))

    # ----- R32 十六步 -----
    def _masked(self, step: int, checks) -> bool:
        if self.mode != "practice":
            return False
        mine = [i for i, c in enumerate(checks) if c.step == step]
        return bool(mine) and not all((self.case, i) in self.revealed for i in mine)

    def _kpis(self, study, checks) -> ft.Control:
        fmt = self.ctx.fmt
        combo = study.combination(guide.LOCKED_SELECTION.liquid_size_id, guide.LOCKED_SELECTION.suction_size_id)
        perf = combo.cycle.performance
        items = [("COP", f"{perf.cop:.4f}", f"無管路 {study.baseline.cycle.performance.cop:.4f}", 15),
                 ("ΔCOP", f"{combo.delta_cop_percent:+.2f}%", "有高差時可高於基準", 16),
                 ("液管 ΔP", fmt.pressure_difference(combo.liquid.dp_total_pa, 2), "", 9),
                 ("吸氣管 ΔP", fmt.pressure_difference(combo.suction.dp_total_pa, 2), "", 12),
                 ("液管最低過冷度", fmt.delta_t(combo.liquid.min_margin_k), f"位置 {fmt.length(combo.liquid.min_margin_position_m)}", 10)]
        return ft.Row([self.ctx.kpi(label, "？" if self._masked(step, checks) else value, note, fill=True)
                       for label, value, note, step in items], spacing=TOKENS.spacing_sm)

    def _step_row(self, step, checks, results) -> ft.Control:
        formulas = self.ctx.services.formulas
        masked = self._masked(step.number, checks)
        formula = formula_for(self.case, step.number, step.formula)
        middle = [formula_view(formula, formulas)] + ([caption(step.substitution)] if step.substitution else [])
        result: ft.Control = (ft.Container(caption("答案已隱藏：先在下方填入你的答案再核對", color=TOKENS.text_muted),
                                           padding=TOKENS.spacing_sm, bgcolor=TOKENS.surface_variant,
                                           border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
                              if masked else text(step.result, size=TOKENS.body, weight=ft.FontWeight.W_600))
        main = ft.Row([
            ft.Container(text(str(step.number), size=TOKENS.body, weight=ft.FontWeight.W_700), width=30),
            ft.Container(ft.Column([text(step.title, weight=ft.FontWeight.W_600), _tag(step.source, TOKENS.text_muted)], spacing=3), width=200),
            ft.Container(ft.Column(middle, spacing=3), expand=4), ft.Container(result, expand=4)],
            vertical_alignment=ft.CrossAxisAlignment.START, spacing=TOKENS.spacing_md)
        mine = [(i, c) for i, c in enumerate(checks) if c.step == step.number]
        boxes = [ft.Container(self._check_box(i, c, results[i]), padding=ft.Padding.only(left=44)) for i, c in mine]
        return ft.Column([main, *boxes], spacing=TOKENS.spacing_xs)

    def _r32(self, checks, results) -> ft.Control:
        study = self.ctx.services.locked_study()
        steps = {s.number: s for s in guide.r32_steps(study, self.ctx.fmt)}
        if not steps:
            return caption("鎖定案例的管徑組合無法計算。")
        cards = []
        for index, (title, sub, numbers) in enumerate(guide.R32_SECTIONS, start=1):
            head = ft.Row([text(f"{index}　{title}", size=16, weight=ft.FontWeight.W_600), caption(sub)], spacing=TOKENS.spacing_sm,
                          wrap=True)
            rows = [self._step_row(steps[n], checks, results) for n in numbers]
            body = [x for row in rows for x in (row, ft.Divider(height=1))][:-1]
            cards.append(ft.Container(ft.Column([head, *body], spacing=TOKENS.spacing_sm), padding=TOKENS.spacing_md,
                                      border=ft.Border.all(1, TOKENS.border), bgcolor=TOKENS.surface,
                                      border_radius=ft.BorderRadius.all(TOKENS.radius_sm)))
        return ft.Column([self._kpis(study, checks), *cards], spacing=TOKENS.spacing_md)

    def _lock_bar(self) -> ft.Control:
        sel = guide.LOCKED_SELECTION
        return ft.Container(ft.Row([
            _tag("鎖定案例", TOKENS.primary),
            caption(f"L 15 m（水平 10 m＋垂直 5 m）　室內機在上　液管 {size_label(sel.liquid_size_id)}　吸氣管 {size_label(sel.suction_size_id)}　"
                    "Qe = 5 kW・Te = 7 °C・Tc = 45 °C・SH₈ = SC₄ = 5 K"),
            caption("不受目前輸入影響，改輸入不會悄悄換案例")], wrap=True, spacing=TOKENS.spacing_sm), padding=TOKENS.spacing_sm,
            bgcolor=TOKENS.primary_soft, border_radius=ft.BorderRadius.all(TOKENS.radius_sm))

    # ----- 教材範例 -----
    def _ex192(self) -> ft.Control:
        formulas = self.ctx.services.formulas
        rows = []
        for row in guide.EX192_ROWS:
            step_formula = formula_for("ex192", row.step, row.method)
            rows.append([str(row.step), ft.Column([text(row.item, weight=ft.FontWeight.W_600),
                                                   *([caption(row.substitution)] if row.substitution else [])], spacing=2),
                         formula_view(step_formula, formulas), _value(row.textbook, row.unit), _value(row.tool, row.unit, bold=True),
                         text(f"{row.diff:+.1f}%", size=TOKENS.caption,
                              color=TOKENS.error if abs(row.diff) > guide.TEXTBOOK_TOLERANCE_PERCENT else None),
                         _diff_bar(row.diff)])
        sens = ft.Row([text("敏感度：管壁粗糙度", weight=ft.FontWeight.W_600),
                       *[caption(f"{k}：{v} {u}") for k, v, u in guide.EX192_SENSITIVITY], caption(guide.EX192_SENSITIVITY_NOTE)],
                      wrap=True, spacing=TOKENS.spacing_md)
        return panel("教材 Ex 19-2：R134a 吸氣管", caption("教材查表值與本工具計算值並排，差異條的淺色帶是 ±10% 核對容差"),
                     PagedTable(["步", "項目", "公式／做法", "教材", "本工具", "差異", ""], rows, [30, 180, 260, 120, 120, 70, 160],
                                page_size=20), sens)

    def _ex194(self) -> ft.Control:
        legend = ft.Row([caption(f"{name}：{what}") for name, what in guide.EX194_SOURCES], wrap=True, spacing=TOKENS.spacing_md)
        rows = []
        for r in guide.EX194_ROWS:
            mixed = ft.Column([_value(r.mixed, r.unit, r.digits), *([caption(f"{r.mixed_diff:+.2f}%")] if r.mixed_diff is not None else [])],
                              spacing=0)
            model = ft.Column([_value(r.model, r.unit, bold=True), caption(f"{r.model_diff:+.2f}%")], spacing=0)
            rows.append([ft.Column([text(r.item, weight=ft.FontWeight.W_600), *([caption(r.note)] if r.note else [])], spacing=2),
                         _value(r.printed, r.unit, r.digits), _value(r.derived, "") if r.derived is not None else caption("—"),
                         model, mixed, _diff_bar(r.model_diff)])
        props = ft.Row([text("物性核對", weight=ft.FontWeight.W_600), *[caption(f"{k}：{v}") for k, v in guide.EX194_PROPERTIES]],
                       wrap=True, spacing=TOKENS.spacing_md)
        return panel("教材 Ex 19-4：R12 液管", caption("摩擦值有三個來源，總壓降用兩種組合比對教材"), legend,
                     PagedTable(["項目", "教材印刷", "自行推算", "純模型", "混搭", "純模型 vs 教材"], rows,
                                [220, 120, 110, 130, 130, 170], page_size=20),
                     caption(guide.EX194_NOTE), props)

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        def pick_mode(value: str) -> None:
            self.mode = value
            self.ctx.refresh()

        top = [chips(tuple(guide.CASE_LABELS.items()), self.case, self._pick)]
        if self.case == "r32":
            top += [caption("顯示方式"), chips(MODES, self.mode, pick_mode)]
        parts: list[ft.Control] = [ft.Row(top, wrap=True, spacing=TOKENS.spacing_sm,
                                          vertical_alignment=ft.CrossAxisAlignment.CENTER)]
        if self.failed:
            parts.append(text(f"鎖定案例計算失敗：{self.failed}", color=TOKENS.error))
        if self.case == "r32":
            if self.ctx.services._locked is None:
                if not self.loading:
                    self._load_locked()
                parts.append(ft.Row([ft.ProgressRing(width=16, height=16, stroke_width=2), caption("計算鎖定案例中…")]))
            else:
                checks = self._checks()
                results = self._results(checks)
                parts += [self._lock_bar(), self._progress(checks, results), self._r32(checks, results)]
        else:
            checks = self._checks()
            parts += [caption("教材範例的數值是歷史驗算記錄，不是用目前輸入重算；頁碼待核對。"),
                      self._ex192() if self.case == "ex192" else self._ex194(), self._progress(checks, self._results(checks))]
        return ft.Column(parts, spacing=TOKENS.spacing_md, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
