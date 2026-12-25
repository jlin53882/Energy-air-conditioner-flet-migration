"""手算與查表（版面照樣稿 t4.js）：R32 十六步（核對欄在每一步下方）與教材範例（教材值與本工具並排）。R32 案例鎖定固定條件。

公式以 matplotlib mathtext 轉成圖片（Flet 沒有 KaTeX）；其餘文字、表格、標籤、差異條都用原生元件。
"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design import manual_guide as guide
from application.engineering.piping_design.manual_formulas import formula_for
from application.engineering.piping_design.presentation import size_label

from ..engineering.formula_view import formula_view
from application.engineering.piping_design.plain import plain_number
from . import spec as ds
from .context import PipingTab
from .kit import W5, box, button, callout, card, field, hint, kpi, kpi_row, rich, seg, tag, txt
from .kit_table import Col, table
from .spec import C
from .units import compact_size

BAR_W = 150
STATUS = {"pass": ("接近參考值", "ok"), "fail": ("超出容差", "er"), "invalid": ("輸入無效", "w"), "empty": ("尚未填寫", "")}
BAR_COLOR = {"pass": C.ok, "fail": C.er, "invalid": C.wa, "empty": C.bd}
SOURCE_KIND = {"CoolProp R32": "pr", "能量平衡": "lo", "Darcy–Weisbach": "w", "無管路基準": "hi", "教材＋模型": "w"}
MODES = (("read", "看解答"), ("practice", "自己算（先藏答案）"))


def _src(name: str) -> ft.Control:
    return tag(name, SOURCE_KIND.get(name, ""))


def _diff_bar(percent: float) -> ft.Control:
    """差異條：淺色帶＝±容差、中線＝零差異、圓點＝本工具相對教材的位置。"""
    low, high, point, out = guide.diff_marker(percent)
    return ft.Stack([
        ft.Container(left=low * BAR_W, width=(high - low) * BAR_W, top=3, height=8, bgcolor=C.prs, border_radius=ft.BorderRadius.all(4)),
        ft.Container(left=BAR_W / 2, width=1, top=0, height=14, bgcolor=C.mu),
        ft.Container(left=point * BAR_W - 5, top=2, width=10, height=10, border_radius=ft.BorderRadius.all(5),
                     bgcolor=C.er if out else C.pr, tooltip=f"與教材相差 {percent:+.2f}%")], width=BAR_W, height=14)


def _value(number: float | None, unit: str, digits: int | None = None, bold: bool = False) -> ft.Control:
    if number is None:
        return txt("—", ds.TABLE, C.mu)
    shown = f"{number:.{digits}f}" if digits is not None else plain_number(number, 6)
    row: list[ft.Control] = [txt(shown, ds.TABLE, C.ink, W5 if bold else 400, mono=True)]
    if unit:
        row.append(ft.Container(txt(unit, 11, C.mu), margin=ft.Margin.only(left=3)))
    return ft.Row(row, spacing=0, tight=True, alignment=ft.MainAxisAlignment.END)


def _cell(title: str, note: str = "") -> ft.Control:
    return ft.Column([txt(title, ds.TABLE, C.ink, W5), *([txt(note, 11, C.mu)] if note else [])], spacing=0, tight=True)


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
        reading = self.case == "r32" and self.mode == "read"  # 「看解答」＝每一題的參考值都直接列出
        shown = reading or (self.case, index) in self.revealed
        answers = self.answers.setdefault(self.case, {})
        label, kind = STATUS[result.status]

        def reveal(_e) -> None:
            self.revealed.symmetric_difference_update({(self.case, index)})
            self.ctx.refresh()

        info: list[ft.Control] = [tag(label, kind)]
        if result.status in ("pass", "fail"):
            info.append(hint(result.message))
        if not reading:
            info.append(button("隱藏答案" if shown else "揭示答案", reveal, "ghost", small=True))
        if shown:
            info.append(hint(f"參考值 {plain_number(check.reference, 6)} {check.unit}（{check.source}，容差 ±{check.tolerance_percent:.1f}%）"))
        return ft.Row([field(check.label, answers.get(index, ""), check.unit, lambda v, i=index: self.answers[self.case].__setitem__(i, v),
                             width=260, on_submit=self.ctx.refresh),
                       ft.Container(ft.Row(info, spacing=8, run_spacing=4, wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                                    expand=True, padding=ft.Padding.only(top=18))], spacing=12, vertical_alignment=ft.CrossAxisAlignment.START)

    def _progress(self, checks, results) -> ft.Control:
        count = {k: sum(1 for r in results if r.status == k) for k in STATUS}
        done = len(results) - count["empty"]

        def clear(_e) -> None:
            self.answers[self.case] = {}
            self.revealed = {k for k in self.revealed if k[0] != self.case}
            self.ctx.refresh()

        bar = ft.Row([ft.Container(expand=count[k], height=8, bgcolor=BAR_COLOR[k]) for k in ("pass", "fail", "invalid", "empty") if count[k]],
                     spacing=0)
        legend = ft.Row([rich(f"已填 {done}／{len(results)}", ds.HINT, C.ink2),
                         *[ft.Row([ft.Container(width=10, height=10, bgcolor=BAR_COLOR[k], border_radius=ft.BorderRadius.all(2)),
                                   txt(f"{STATUS[k][0]} {count[k]}", ds.HINT, C.ink2)], spacing=5, tight=True)
                           for k in ("pass", "fail", "invalid")]], spacing=14, wrap=True)
        where = "答案欄就在每一步下面" if self.case == "r32" else "填入你自己算的答案，單位照欄位"
        body: list[ft.Control] = [ft.Container(bar, margin=ft.Margin.only(bottom=8), border_radius=ft.BorderRadius.all(4), clip_behavior=ft.ClipBehavior.HARD_EDGE), legend]
        if self.case != "r32":
            body.append(ft.Container(ft.Column([self._check_box(i, c, r) for i, (c, r) in enumerate(zip(checks, results, strict=True))],
                                               spacing=10), margin=ft.Margin.only(top=12)))
        body.append(ft.Container(hint("「代入」欄是軟體計算的追溯，不等於獨立手算驗證；「接近參考值」也不代表實機正確。"
                                      + ("" if self.case == "r32" else "教材範例的數值是歷史驗算記錄，不是用目前輸入重算；頁碼待核對。")),
                                 margin=ft.Margin.only(top=8)))
        actions = ft.Row([button("清除答案", clear), button("核對全部答案", lambda _e: self.ctx.refresh(), "pri")], spacing=8)
        return card("核對進度" if self.case == "r32" else "我的手算核對", *body, right=actions,
                    sub=f"{where}，按 Enter 核對單題；參考值不隨目前輸入改變")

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
        items = [("COP", f"{perf.cop:.4f}", "", f"無管路 {study.baseline.cycle.performance.cop:.4f}", 15),
                 ("ΔCOP", f"{combo.delta_cop_percent:+.2f}%", "", "有高差時可高於基準", 16),
                 ("液管 ΔP", *self._split(fmt.pressure_difference(combo.liquid.dp_total_pa, 2)), "", 9),
                 ("吸氣管 ΔP", *self._split(fmt.pressure_difference(combo.suction.dp_total_pa, 2)), "", 12),
                 ("液管最低過冷度", *self._split(fmt.delta_t(combo.liquid.min_margin_k)),
                  f"位置 {fmt.length(combo.liquid.min_margin_position_m)}", 10)]
        return kpi_row(*[kpi(label, "？" if self._masked(step, checks) else value, "" if self._masked(step, checks) else unit, note,
                             main=index == 0) for index, (label, value, unit, note, step) in enumerate(items)])

    @staticmethod
    def _split(text: str) -> tuple[str, str]:
        from .units import split_unit

        return split_unit(text)

    def _step_row(self, step, checks, results, last: bool) -> ft.Control:
        formulas = self.ctx.services.formulas
        masked = self._masked(step.number, checks)
        formula = formula_for(self.case, step.number, step.formula)
        middle: list[ft.Control] = [formula_view(formula, formulas)]
        if step.substitution:
            middle.append(rich(step.substitution, 12, C.ink2, 400))
        result: ft.Control = (box(rich("答案已隱藏　先在下方填入你的答案再核對", ds.TABLE, C.mu), C.sf2, radius=6, pad=(6, 10))
                              if masked else rich(step.result, ds.BODY, C.ink, W5))
        main = ft.Row([ft.Container(txt(str(step.number), ds.TABLE, C.mu, mono=True), expand=1),
                       ft.Container(ft.Column([txt(step.title, ds.TABLE, C.ink, W5), ft.Row([_src(step.source)])], spacing=4, tight=True), expand=3),
                       ft.Container(ft.Column(middle, spacing=3, tight=True), expand=4), ft.Container(result, expand=4)], spacing=14,
                      vertical_alignment=ft.CrossAxisAlignment.START)
        mine = [(i, c) for i, c in enumerate(checks) if c.step == step.number]
        boxes = [ft.Container(self._check_box(i, c, results[i]), padding=ft.Padding.only(left=44, top=8)) for i, c in mine]
        return ft.Container(ft.Column([main, *boxes], spacing=0, tight=True), padding=ft.Padding.symmetric(vertical=10),
                            border=None if last else ft.Border.only(bottom=ft.BorderSide(1, C.bd)))

    def _r32(self, checks, results) -> ft.Control:
        study = self.ctx.services.locked_study()
        steps = {s.number: s for s in guide.r32_steps(study, self.ctx.fmt)}
        if not steps:
            return hint("鎖定案例的管徑組合無法計算。")
        cards = []
        for index, (title, sub, numbers) in enumerate(guide.R32_SECTIONS, start=1):
            badge = ft.Container(txt(str(index), 12, C.on, W5, mono=True), width=24, height=24, bgcolor=C.pr, alignment=ft.Alignment.CENTER,
                                 border_radius=ft.BorderRadius.all(12))
            head = ft.Row([badge, txt(title, ds.H2, C.ink, W5)], spacing=8, tight=True)
            header = ft.Container(ft.Row([ft.Container(hint("步"), expand=1), ft.Container(hint("項目／依據"), expand=3),
                                          ft.Container(hint("公式與代入"), expand=4), ft.Container(hint("結果"), expand=4)], spacing=14),
                                  padding=ft.Padding.symmetric(vertical=6), border=ft.Border.only(bottom=ft.BorderSide(1, C.bd)))
            rows = [self._step_row(steps[n], checks, results, last=k == len(numbers) - 1) for k, n in enumerate(numbers)]
            cards.append(card(head, header, *rows, sub=sub))
        return ft.Column([self._kpis(study, checks), *cards], spacing=ds.VIEW_GAP)

    def _lock_bar(self) -> ft.Control:
        sel = guide.LOCKED_SELECTION
        text = (f"L 15 m（水平 10 m＋垂直 5 m）　室內機在上　室內機膨脹　液管 {compact_size(size_label(sel.liquid_size_id))}　"
                f"吸氣管 {compact_size(size_label(sel.suction_size_id))}　Q<sub>e</sub> = 5 kW・T<sub>e</sub> = 7 °C・T<sub>c</sub> = 45 °C・"
                "SH<sub>8</sub> = SC<sub>4</sub> = 5 K")
        return box(ft.Row([tag("鎖定案例", "pr"), rich(text, ds.TABLE, C.ink),
                           hint("不受目前輸入影響，改輸入不會悄悄換案例")], spacing=14, run_spacing=6, wrap=True,
                          vertical_alignment=ft.CrossAxisAlignment.CENTER), C.sf, C.bd, radius=8, pad=(10, 14))

    # ----- 教材範例 -----
    def _ex192(self) -> ft.Control:
        formulas = self.ctx.services.formulas
        rows = []
        for row in guide.EX192_ROWS:
            rows.append([str(row.step), _cell(row.item, row.substitution), formula_view(formula_for("ex192", row.step, row.method), formulas),
                         _value(row.textbook, row.unit), _value(row.tool, row.unit, bold=True),
                         txt(f"{row.diff:+.1f}%", ds.TABLE, C.er if abs(row.diff) > guide.TEXTBOOK_TOLERANCE_PERCENT else C.ink, mono=True),
                         _diff_bar(row.diff)])
        cols = (Col("步", 0.5, True), Col("項目", 2, True), Col("公式／做法", 2.6, True), Col("教材", 1.2), Col("本工具", 1.2), Col("差異", 0.8),
                Col("", 1.8, True))
        sens = ft.Row([txt("敏感度：管壁粗糙度", ds.TABLE, C.ink, W5), *[rich(f"{k}：{v} {u}", ds.TABLE, C.ink2) for k, v, u in guide.EX192_SENSITIVITY],
                       hint(guide.EX192_SENSITIVITY_NOTE)], spacing=14, run_spacing=4, wrap=True)
        return card("教材 Ex 19-2：R134a 吸氣管", table(cols, rows), ft.Container(sens, margin=ft.Margin.only(top=10)),
                    sub="教材查表值與本工具計算值並排，差異條的淺色帶是 ±10% 核對容差")

    def _ex194(self) -> ft.Control:
        legend = ft.Row([ft.Row([txt(name, 12, C.ink, W5), txt(what, 12, C.mu)], spacing=4, tight=True) for name, what in guide.EX194_SOURCES],
                        spacing=18, run_spacing=4, wrap=True)
        rows = []
        for r in guide.EX194_ROWS:
            mix = ft.Column([_value(r.mixed, r.unit, r.digits), *([hint(f"{r.mixed_diff:+.2f}%")] if r.mixed_diff is not None else [])],
                            spacing=0, horizontal_alignment=ft.CrossAxisAlignment.END)
            model = ft.Column([_value(r.model, r.unit, bold=True), hint(f"{r.model_diff:+.2f}%")], spacing=0,
                              horizontal_alignment=ft.CrossAxisAlignment.END)
            rows.append([_cell(r.item, r.note), _value(r.printed, r.unit, r.digits), _value(r.derived, "") if r.derived is not None else "—",
                         model, mix, _diff_bar(r.model_diff)])
        cols = (Col("項目", 2.2, True), Col("教材印刷", 1.2), Col("自行推算", 1.1), Col("純模型", 1.3), Col("混搭", 1.3), Col("純模型 vs 教材", 1.8, True))
        props = ft.Row([txt("物性核對", ds.TABLE, C.ink, W5), *[rich(f"{k}：{v}", ds.TABLE, C.ink2) for k, v in guide.EX194_PROPERTIES]],
                       spacing=14, run_spacing=4, wrap=True)
        return card("教材 Ex 19-4：R12 液管", ft.Container(legend, margin=ft.Margin.only(bottom=8)), table(cols, rows),
                    ft.Container(hint(guide.EX194_NOTE), margin=ft.Margin.only(top=8)),
                    ft.Container(props, margin=ft.Margin.only(top=10)), sub="摩擦值有三個來源，總壓降用兩種組合比對教材")

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        def pick_mode(value: str) -> None:
            self.mode = value
            self.ctx.refresh()

        top: list[ft.Control] = [seg(tuple(guide.CASE_LABELS.items()), self.case, self._pick)]
        if self.case == "r32":
            top += [ft.Container(expand=True), hint("顯示方式"), seg(MODES, self.mode, pick_mode, small=True)]
        parts: list[ft.Control] = [ft.Row(top, spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER)]
        if self.failed:
            parts.append(txt(f"鎖定案例計算失敗：{self.failed}", ds.TABLE, C.er))
        if self.case == "r32":
            if self.ctx.services._locked is None:
                if not self.loading:
                    self._load_locked()
                parts.append(ft.Row([ft.ProgressRing(width=16, height=16, stroke_width=2, color=C.pr), hint("計算鎖定案例中…")], spacing=8))
            else:
                checks = self._checks()
                results = self._results(checks)
                parts += [self._lock_bar(), self._progress(checks, results), self._r32(checks, results)]
        else:
            checks = self._checks()
            parts += [hint("教材範例的數值是歷史驗算記錄，不是用目前輸入重算；頁碼待核對。"),
                      self._ex192() if self.case == "ex192" else self._ex194(), self._progress(checks, self._results(checks))]
        banner = []
        session = self.ctx.session
        if session.result is None or session.freshness.name == "STALE":
            banner = [callout("info", "i", txt("這一頁用固定案例，跟目前的計算狀態無關，所以"
                                               + ("還沒計算也能看。" if session.result is None else "結果過期時照常顯示。"), 13, C.lo))]
        return ft.Column([*banner, *parts], spacing=ds.VIEW_GAP, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
