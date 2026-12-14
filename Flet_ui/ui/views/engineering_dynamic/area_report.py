"""05 驗證與報告：驗證矩陣 DV01–DV18、人工核對紀錄、單一時間步的完整演算，以及報告匯出。"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.dynamic import catalog, display
from application.engineering.verification import MANUAL_STATES, matrix_summary

from ...theme import TOKENS, style_dropdown, style_text_field
from ..engineering.collapsible import collapsible_card
from ..engineering.trace_viewer import step_card
from ..engineering.widgets import button, caption, card, text
from .common import banner, table

STATUS = {"pass": "通過", "fail": "未通過", "pending": "待驗證"}
STEP_PAGE = 20


class ReportArea:
    """05 驗證與報告。"""

    key, title = "report", "05 驗證與報告"

    def __init__(self, view: Any) -> None:
        self.view = view
        self.selected: int | None = None
        self.trace: Any = None
        self.trace_info = ""
        self.trace_fingerprint = ""  # 這份演算屬於哪一次執行：草稿改動並重跑後就不再顯示
        self.trace_page = 0
        self.matrix_page = 0  # 驗證矩陣目前頁碼（選列或存檔後重畫時保留）
        self.step_index = style_text_field(ft.TextField(label="時間步編號（0 起算）", value="4", width=180, dense=True), dense=True)
        self.f_status = style_dropdown(ft.Dropdown(label="核對結論", value=MANUAL_STATES[0], width=180,
                                                   options=[ft.dropdown.Option(x) for x in MANUAL_STATES]))
        self.f_reviewer = style_text_field(ft.TextField(label="核對者", width=160, dense=True), dense=True)
        self.f_date = style_text_field(ft.TextField(label="日期（YYYY-MM-DD）", width=170, dense=True), dense=True)
        self.f_value = style_text_field(ft.TextField(label="人工計算結果（選填）", width=190, dense=True), dense=True)
        self.f_comment = style_text_field(ft.TextField(label="方法與結論", width=420, dense=True), dense=True)

    # ---- 驗證矩陣
    def _verification(self) -> ft.Control:
        v, s = self.view, self.view.session
        run_button = button("重算驗證矩陣（約 40 秒）", lambda _e: v.run_verification(), icon=ft.Icons.FACT_CHECK_OUTLINED, primary=True,
                            disabled=v.running)
        rows = s.verification
        if rows is None:
            return card("驗證矩陣 DV01–DV18", run_button,
                        caption("每一列的預期值由驗證模組用基本算術獨立重算，再和模型輸出比對；不是把模型自己的結果拿來對自己。"),
                        icon=ft.Icons.FACT_CHECK_OUTLINED)
        summary = matrix_summary(rows)
        counts = {k: sum(1 for r in rows if r.status == k) for k in STATUS}
        fp = v.exporter.input_fingerprint
        data = [[r.verification_id, r.item, r.check, display.fmt(r.expected, 8), display.fmt(r.model, 8), r.unit, STATUS.get(r.status, r.status),
                 s.manual.status_for(r, fp)["status"]] for r in rows]
        colors = [TOKENS.error if r.status == "fail" else TOKENS.warning if r.status == "pending" else None for r in rows]
        body: list[ft.Control] = [
            run_button,
            banner(f"{len(rows)} 列：通過 {counts['pass']}、未通過 {counts['fail']}、待驗證 {counts['pending']}。"
                   "「通過」是數學與程式層面的檢查，不代表模型已和實機比對；人工核對欄只由使用者填寫。",
                   "error" if counts["fail"] else "info"),
            table(["ID", "項目", "檢查", "預期（獨立重算）", "模型", "單位", "狀態", "人工核對"], data, [60, 200, 300, 140, 140, 70, 70, 130],
                  page_size=25, on_select=self._select, row_colors=colors)]
        matrix = body[-1]
        if hasattr(matrix, "page_index"):
            matrix.page_index = min(self.matrix_page, matrix.page_count - 1)
            matrix._render()
            self._matrix = matrix
        if self.selected is not None and self.selected < len(rows):
            r = rows[self.selected]
            body.append(ft.Container(content=ft.Column([
                text(f"{r.verification_id}　{r.item}：{r.check}", weight=ft.FontWeight.W_600),
                caption(f"公式來源：{r.formula_source}"), caption(f"方法：{r.method}"), caption(f"獨立性：{r.independence}"),
                caption(f"已知輸入：{display.inputs_text(r.known_inputs)}"), caption(f"假設：{r.assumptions or '無'}"),
                caption(f"容許：{r.tolerance_basis}　絕對誤差 {display.fmt(r.abs_error, 4)}　相對誤差 {display.fmt(r.rel_error, 4)}"
                        + (f"　原因：{r.reason}" if r.reason else "")),
                text("人工核對紀錄（由核對者本人填寫；輸入變更後紀錄自動標為過期）", weight=ft.FontWeight.W_600),
                ft.Row([self.f_status, self.f_reviewer, self.f_date, self.f_value, self.f_comment], wrap=True, spacing=TOKENS.spacing_sm),
                button("儲存人工核對紀錄", lambda _e: self._save_manual(), icon=ft.Icons.SAVE_OUTLINED)], spacing=TOKENS.spacing_xs),
                padding=TOKENS.spacing_sm, border=ft.Border.all(1, TOKENS.border_strong), border_radius=ft.BorderRadius.all(TOKENS.radius_sm)))
        else:
            body.append(caption("點選一列可查看公式來源、已知輸入，並填寫人工核對紀錄。"))
        del summary
        return card("驗證矩陣 DV01–DV18", *body, icon=ft.Icons.FACT_CHECK_OUTLINED)

    def _select(self, index: int) -> None:
        self.selected = index
        self.matrix_page = getattr(getattr(self, "_matrix", None), "page_index", 0)
        self.view.refresh()

    def _save_manual(self) -> None:
        v, s = self.view, self.view.session
        if self.selected is None or s.verification is None:
            return
        if not (self.f_reviewer.value or "").strip() or not (self.f_date.value or "").strip():
            v.alert("人工核對紀錄需要核對者與日期。")
            return
        raw = (self.f_value.value or "").strip()
        try:
            manual_result = float(raw) if raw else None
        except ValueError:
            v.alert(f"人工計算結果需要數值：{raw!r}")
            return
        s.record_manual(s.verification[self.selected], v.exporter.input_fingerprint, status=self.f_status.value,
                        reviewer=self.f_reviewer.value.strip(), date=self.f_date.value.strip(), manual_result=manual_result,
                        comment=(self.f_comment.value or "").strip())
        v.notify("已儲存人工核對紀錄。")
        v.refresh()

    # ---- 單步演算
    def _trace(self) -> ft.Control:
        v, s = self.view, self.view.session
        run = s.draft_run()
        if run is None:
            return card("單一時間步的完整演算", caption("先在「02 動態模擬」執行草稿。"), icon=ft.Icons.FUNCTIONS)
        body: list[ft.Control] = [
            ft.Row([self.step_index, button("重算這一步的完整演算", lambda _e: v.replay_step(self.step_index.value), icon=ft.Icons.FUNCTIONS,
                                            primary=True, disabled=v.running),
                    caption(f"可選 0–{run.result.steps - 1}。以同一組狀態、控制輸出與求解初值重算，數值與模擬時逐位元相同。")], wrap=True,
                   spacing=TOKENS.spacing_sm, vertical_alignment=ft.CrossAxisAlignment.CENTER)]
        if self.trace is not None and self.trace_fingerprint == run.fingerprint:
            steps = list(self.trace.steps)
            pages = max(1, -(-len(steps) // STEP_PAGE))
            self.trace_page = min(self.trace_page, pages - 1)
            start = self.trace_page * STEP_PAGE
            body.append(text(f"{self.trace_info}：共 {len(steps)} 個步驟（第 {self.trace_page + 1}/{pages} 頁）", weight=ft.FontWeight.W_600))
            body.append(ft.Row([button("上一頁", lambda _e: self._page(-1), disabled=self.trace_page == 0),
                                button("下一頁", lambda _e: self._page(1), disabled=self.trace_page >= pages - 1)], spacing=TOKENS.spacing_xs))
            body += [step_card(st) for st in steps[start:start + STEP_PAGE]]
        return card("單一時間步的完整演算", *body, icon=ft.Icons.FUNCTIONS)

    def set_trace(self, trace: Any, info: str, fingerprint: str) -> None:
        """顯示重算結果（綁定該次執行的輸入指紋）。"""
        self.trace, self.trace_info, self.trace_fingerprint, self.trace_page = trace, info, fingerprint, 0

    def _page(self, step: int) -> None:
        self.trace_page += step
        self.view.refresh()

    # ---- 匯出
    def _export(self) -> ft.Control:
        v, s = self.view, self.view.session
        missing = []
        if s.study is None:
            missing.append("還沒執行案例研究（在「04 性能改善」選一個案例執行）")
        if s.verification is None:
            missing.append("還沒重算驗證矩陣")
        body: list[ft.Control] = [
            button("匯出案例研究報告（五份文件 MD＋PDF、時間序列、圖表、清冊）", lambda _e: v.export_study(), icon=ft.Icons.PICTURE_AS_PDF_OUTLINED,
                   primary=True, disabled=v.running or bool(missing)),
            *[caption(f"尚不能匯出：{m}") for m in missing],
            caption("報告只包含這次已執行的案例；每份文件、JSON 資料檔與清冊都帶輸入指紋、模型版本與 git commit（CSV 只有欄位與單位，指紋見同名 JSON）。完整 D01–D12 請用："
                    "uv run python scripts/run_engineering_phase2.py")]
        if v.last_export:
            body.append(text("最近一次匯出", weight=ft.FontWeight.W_600))
            body += [caption(f"{k}：{p}") for k, p in v.last_export.items()]
        return card("報告匯出", *body, icon=ft.Icons.FOLDER_OPEN_OUTLINED)

    def render(self) -> list[ft.Control]:
        """畫面內容。"""
        return [self._verification(), self._trace(), self._export(),
                collapsible_card("人工驗算指引（照著做可以用計算機核對）",
                                 table(["主題", "對應驗證列", "做法"], [list(g) for g in catalog.MANUAL_GUIDE], [140, 130, 680]),
                                 section_key="report.manual", open_sections=self.view.open_sections, icon=ft.Icons.MENU_BOOK_OUTLINED),
                collapsible_card("第三階段需要的量測", table(["量測項目", "取樣", "要求", "用途", "對應參數"],
                                                       [[a, b, c, d, "、".join(e)] for a, b, c, d, e in catalog.MEASUREMENTS],
                                                       [260, 80, 300, 220, 220]),
                                 section_key="report.measure", open_sections=self.view.open_sections, icon=ft.Icons.SENSORS_OUTLINED)]
