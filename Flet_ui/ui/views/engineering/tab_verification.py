"""07 計算驗證：核心人工驗算指南（預設）、完整工程公式、公式變形、單位轉換、數值代入、中間演算（Trace）、驗證矩陣、人工核對與誤差比較。"""

from __future__ import annotations

from datetime import date
from typing import Any

import flet as ft

from application.engineering.catalog import formula_rows, formula_usage, formula_variants
from application.engineering.glossary import BUTTONS
from application.engineering.interpretation import COOLPROP_EXPLANATION, READING_ORDER, verification_learning
from application.engineering.verification import MANUAL_STATES, matrix_summary, verification_class

from ...theme import TOKENS, style_dropdown, style_text_field
from .context import EngineeringTab
from .explain import info_button, interpretation_view
from .guide_view import GuidePanel
from .presentation import STATUS_LABELS, fmt
from .trace_viewer import TraceViewer
from .collapsible import collapsible_card
from .widgets import PagedTable, button, caption, card, chips, safe_update, text

SECTIONS = (("guide", "核心人工驗算指南"), ("formulas", "公式目錄與變形"), ("trace", "逐步演算"), ("matrix", "驗證矩陣與人工核對"), ("errors", "誤差比較"))
STATUS_FILTERS = (("all", "全部"), ("pass", "通過"), ("fail", "未通過"), ("pending", "待驗證"))


class FormulaDetail(ft.Column):
    """單一公式：LaTeX 圖、純文字、變數與單位、量綱檢查、SymPy 變形（背景按需計算）、使用位置。"""

    def __init__(self, ctx: Any, row: dict[str, Any], usage: list[tuple[str, str]]) -> None:
        super().__init__(spacing=TOKENS.spacing_xs)
        self.ctx, self.row = ctx, row
        self.variants_box = ft.Column([button("產生公式變形（SymPy）", self._variants, icon=ft.Icons.FUNCTIONS)])
        image = ctx.session.formula_image(row["latex"]) if ctx.session.formula_image_fn else None
        self.controls = [
            text(f"{row['formula_id']} v{row['version']}　{row['title']}", weight=ft.FontWeight.W_600),
            ft.Image(src=image, height=48) if image else caption(row["latex"]),
            text(f"純文字：{row['text']}", size=TOKENS.caption),
            PagedTable(["符號", "單位", "說明"], [[row["result"][0] + "（結果）", row["result"][1], row["result"][2]],
                                              *[[v[0], v[1], v[2]] for v in row["variables"]]], [120, 110, 420]),
            caption(f"單位／量綱：{row['dimension_check']}"),
            caption(f"出處：{row['reference']}" + (f"；原文：{row['original_text']}" if row["original_text"] else "")),
            *([caption("假設：" + "；".join(row["assumptions"]))] if row["assumptions"] else []),
            caption(f"使用位置：{len(usage)} 處" + ("（" + "、".join(f"{c}:{s}" for c, s in usage[:12]) + ("…" if len(usage) > 12 else "") + "）"
                                                if usage else "（有效結果中未使用）")),
            self.variants_box,
        ]

    def _variants(self, _e: Any) -> None:
        self.variants_box.controls = [ft.Row([ft.ProgressRing(width=16, height=16, stroke_width=2), caption("SymPy 推導中…")])]
        safe_update(self.variants_box)
        self.ctx.runner.submit(lambda: formula_variants(self.row["formula_id"]), self._done)

    def _done(self, outcome: Any) -> None:
        if outcome.error is not None:
            self.variants_box.controls = [caption(f"推導失敗：{outcome.error}", TOKENS.error)]
        else:
            rows = [[v["variable"], v["unit"], "；".join(v["solutions"]) or v["error"], "；".join(v["conditions"]) or "—", "是" if v["unique"] else "否"]
                    for v in outcome.value]
            self.variants_box.controls = [caption("公式變形由 SymPy 依同一條公式求解（LaTeX 原文）；定義域條件列於右側。"),
                                          PagedTable(["求解變數", "單位", "變形（LaTeX）", "條件", "唯一解"], rows, [80, 80, 520, 160, 60])]
        safe_update(self.variants_box)


class VerificationTab(EngineeringTab):
    """計算驗證。"""

    key, title, icon = "verification", "計算驗證", ft.Icons.FACT_CHECK_OUTLINED
    cases = ("C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08")

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self.section = "guide"
        self.guide = GuidePanel(ctx, self.touch)
        self.formula_query = ""
        self.formula_id: str | None = None
        self.status_filter, self.case_filter = "all", "all"
        self.row_index: int | None = None
        self.trace_viewer: TraceViewer | None = None
        self._formula_rows: list[dict[str, Any]] | None = None
        self.query_field = style_text_field(ft.TextField(label="搜尋公式（ID／名稱）", dense=True, width=260,
                                                         on_submit=lambda e: self._set("formula_query", e.control.value or "")), dense=True)
        self.m_status = style_dropdown(ft.Dropdown(label="核對結論", value=MANUAL_STATES[0], width=160,
                                                   options=[ft.dropdown.Option(x) for x in MANUAL_STATES]))
        self.m_reviewer = style_text_field(ft.TextField(label="核對者", dense=True, width=140), dense=True)
        self.m_method = style_text_field(ft.TextField(label="核對方式（例如計算機手算）", dense=True, width=240), dense=True)
        self.m_comment = style_text_field(ft.TextField(label="說明", dense=True, width=260), dense=True)
        self._m_version = -1  # 矩陣表單載入時的人工核對版本（指南記錄後同步）

    def _set(self, attr: str, value: Any) -> None:
        setattr(self, attr, value)
        self.touch()

    # ------------------------------------------------------------ 公式
    def _formulas(self) -> list[ft.Control]:
        if self._formula_rows is None:
            self._formula_rows = formula_rows()
        q = self.formula_query.strip().lower()
        rows = [r for r in self._formula_rows if not q or q in r["formula_id"].lower() or q in r["title"].lower()]
        usage = formula_usage({c: o for c in self.session.cases if (o := self.session.valid_outcome(c)) is not None})
        table = PagedTable(["ID", "名稱", "純文字公式", "結果單位", "使用次數"],
                           [[r["formula_id"], r["title"], r["text"], r["result"][1], str(len(usage.get(r["formula_id"], [])))] for r in rows],
                           [140, 220, 420, 80, 70], page_size=20, on_select=lambda i: self._set("formula_id", rows[i]["formula_id"]))
        detail: list[ft.Control] = []
        chosen = next((r for r in self._formula_rows if r["formula_id"] == self.formula_id), None)
        if chosen is not None:
            detail = [card("公式詳細", FormulaDetail(self.ctx, chosen, usage.get(chosen["formula_id"], [])), icon=ft.Icons.FUNCTIONS)]
        return [card(f"工程公式目錄（{len(self._formula_rows)} 條，點選列查看詳細與變形）",
                     ft.Row([self.query_field, button("搜尋", lambda _e: self._set("formula_query", self.query_field.value or ""), icon=ft.Icons.SEARCH)]),
                     table, icon=ft.Icons.MENU_BOOK_OUTLINED), *detail]

    # ------------------------------------------------------------ Trace
    def _trace(self) -> list[ft.Control]:
        if self.trace_viewer is None:
            self.trace_viewer = TraceViewer(self.ctx)
        else:
            self.trace_viewer.refresh(update=False)
        return [card("逐步演算（Calculation Trace）", caption("每個公式步驟列出：公式、變形、單位／量綱檢查、數值代入、中間結果與來源。"),
                     self.trace_viewer, icon=ft.Icons.ACCOUNT_TREE_OUTLINED)]

    # ------------------------------------------------------------ 驗證矩陣
    def _rows(self) -> list[tuple[int, Any]]:
        out = []
        for i, r in enumerate(self.session.verification):
            if self.status_filter != "all" and r.status != self.status_filter:
                continue
            if self.case_filter != "all" and r.case_id != self.case_filter:
                continue
            out.append((i, r))
        return out

    def _load_matrix_form(self) -> None:
        """把選取列的既有人工核對（與指南共用）載入矩陣表單；過期紀錄不帶入，人工值不代填。

回傳：
            無。"""
        s = self.session
        if self.row_index is None or self.row_index >= len(s.verification):
            return
        st = s.manual_status(s.verification[self.row_index])
        fresh = not st.get("stale")
        self.m_status.value = st["status"] if fresh and st["status"] in MANUAL_STATES else MANUAL_STATES[0]
        self.m_reviewer.value = (st.get("reviewer") or "") if fresh else ""
        self.m_method.value = (st.get("method") or "") if fresh else ""
        self.m_comment.value = (st.get("comment") or "") if fresh else ""
        self._m_version = s.manual_version

    def _select_matrix_row(self, index: int) -> None:
        """點選矩陣列：記住列並載入其人工核對表單。

參數：
            index: 驗證列索引。

回傳：
            無。"""
        self.row_index = index
        self._load_matrix_form()
        self.touch()

    def _save_check(self, _e: Any) -> None:
        s = self.session
        if self.row_index is None or self.row_index >= len(s.verification):
            self.row_index = None
            self.ctx.notify("請先點選驗證列。")
            return
        row = s.verification[self.row_index]
        st = s.manual_status(row)
        fresh = not st.get("stale")  # 過期紀錄的人工值、來源與備註不沿用（不代填）
        try:
            s.set_manual_check(row, self.m_status.value or MANUAL_STATES[0], self.m_reviewer.value or "",
                               date.today().isoformat(), self.m_method.value or "", self.m_comment.value or "",
                               manual_result=st.get("manual_result") if fresh else None,
                               data_source=(st.get("data_source") or "") if fresh else "",
                               notes=(st.get("notes") or "") if fresh else "")
            self.ctx.notify("已記錄人工核對（綁定該列結果的依賴指紋）；按頁首「存檔」或 Ctrl+S 寫入檔案。")
        except ValueError as exc:
            self.ctx.notify(f"無法記錄：{exc}")
        self.touch()

    def _matrix(self) -> list[ft.Control]:
        s = self.session
        if not s.verification:
            return [caption("尚無驗證矩陣；請先計算。")]
        if self._m_version != s.manual_version:  # 指南記錄後，矩陣表單同步為同一份紀錄
            self._load_matrix_form()
        rows = self._rows()
        table_rows, colors = [], []
        for _i, r in rows:
            valid = s.row_valid(r)
            manual = s.manual_status(r)["status"]
            table_rows.append([r.verification_id, r.case_id, r.check, fmt(r.expected, 8), fmt(r.model, 8), r.unit,
                               STATUS_LABELS.get(r.status, r.status) if valid else "參數已變更，需重新計算", r.independence, manual])
            colors.append(TOKENS.error if (valid and r.status == "fail") else (None if valid else TOKENS.warning))
        case_opts = [("all", "全部案例"), *[(c, c) for c in sorted({r.case_id for r in s.verification})]]
        detail: list[ft.Control] = []
        if self.row_index is not None and self.row_index < len(s.verification):
            r = s.verification[self.row_index]
            status = s.manual_status(r)
            learning = verification_learning(r, status)
            detail = [card(f"{r.verification_id} {r.case_id}：{r.check}",
                           caption(f"驗證類別：{verification_class(r)}；類型：{r.verification_type}；獨立性：{r.independence}"),
                           PagedTable(["面向", "內容"], [list(x) for x in learning], [150, 760], page_size=16),
                           *([caption(f"方法：{r.method}"), caption(f"原因／備註：{r.reason or '—'}")] if self.full else []),
                           ft.Row([self.m_status, self.m_reviewer, self.m_method, self.m_comment,
                                   button(BUTTONS["record_check"], self._save_check, icon=ft.Icons.TASK_ALT, disabled=not s.row_valid(r))], wrap=True),
                           caption("人工核對只由使用者填寫並綁定該列結果的依賴指紋；參數變更使結果失效時，核對紀錄自動視為過期。"),
                           icon=ft.Icons.RULE)]
        summary = matrix_summary(s.verification)
        by_class = [[k, str(v["pass"]), str(v["fail"]), str(v["pending"])] for k, v in summary["by_class"].items()]
        interp = s.interpretation_bundle().get("verification")
        reading = collapsible_card("怎麼讀驗證結果", *[caption(x) for x in READING_ORDER],
                                   ft.Row([caption("說明："), info_button(self.ctx, "MANUAL"), info_button(self.ctx, "FIELD_VERIFY")], spacing=2),
                                   section_key="explain:verification-reading", open_sections=self.ctx.open_sections,
                                   icon=ft.Icons.MENU_BOOK_OUTLINED)
        guide = card("驗證摘要", PagedTable(["驗證類別", "通過", "未通過", "待驗證"], by_class, [200, 70, 70, 70]),
                     interpretation_view([interp] if interp else [], full=self.full), icon=ft.Icons.FACT_CHECK_OUTLINED)
        coolprop = card("CoolProp 物性查詢在做什麼", *[text(x) for x in COOLPROP_EXPLANATION], icon=ft.Icons.SCIENCE_OUTLINED)
        return [reading, guide, coolprop, card(f"驗證矩陣 V01–V22（{len(rows)}／{len(s.verification)} 列；點選列可核對）",
                     chips(STATUS_FILTERS, self.status_filter, lambda v: self._set("status_filter", v)),
                     chips(case_opts, self.case_filter, lambda v: self._set("case_filter", v)),
                     PagedTable(["ID", "案例", "核對項目", "期望（獨立）", "模型", "單位", "狀態", "獨立性", "人工核對"], table_rows,
                                [45, 50, 280, 110, 110, 60, 110, 220, 120], page_size=25, row_colors=colors,
                                on_select=lambda k: self._select_matrix_row(rows[k][0])), icon=ft.Icons.FACT_CHECK), *detail]

    def _errors(self) -> list[ft.Control]:
        s = self.session
        rows = sorted([r for r in s.verification if r.rel_error is not None or r.abs_error is not None],
                      key=lambda r: -(r.rel_error if r.rel_error is not None else 0.0))
        return [card("誤差比較（模型 vs 獨立參考驗算〔AI 產生，待人工核對〕；依相對誤差排序）",
                     caption("誤差由驗證矩陣計算（application 層）；此處只排序與呈現。容許值依據見各列。"),
                     PagedTable(["ID", "案例", "核對項目", "期望", "模型", "單位", "絕對誤差", "相對誤差", "容許（abs／rel）", "狀態"],
                                [[r.verification_id, r.case_id, r.check, fmt(r.expected, 8), fmt(r.model, 8), r.unit or "—", fmt(r.abs_error, 3), fmt(r.rel_error, 3),
                                  f"{fmt(r.tolerance_abs, 3)}／{fmt(r.tolerance_rel, 3)}",
                                  STATUS_LABELS.get(r.status, r.status) if s.row_valid(r) else "需重新計算"] for r in rows],
                                [45, 50, 260, 110, 110, 70, 90, 90, 130, 90], page_size=30), icon=ft.Icons.COMPARE_ARROWS)]

    def render(self) -> list[ft.Control]:
        body = {"guide": self.guide.controls, "formulas": self._formulas, "trace": self._trace, "matrix": self._matrix, "errors": self._errors}[self.section]()
        return [chips(SECTIONS, self.section, lambda v: self._set("section", v)), *body]
