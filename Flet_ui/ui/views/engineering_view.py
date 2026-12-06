"""第一階段工程模型頁：案例參數與來源、背景執行、結果總覽、逐步演算、人工驗證、存檔／載入與報告匯出。

本畫面只呈現 :class:`~application.engineering.session.EngineeringSession` 的狀態並呼叫其方法，
不重算任何工程公式；長時間執行（約 1 分鐘）在背景執行緒進行，完成後才在 UI 執行緒更新畫面。
"""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path
from typing import Any

import flet as ft

from application.engineering.session import EngineeringSession
from application.engineering.verification import MANUAL_STATES
from domain.engineering.trace import StepKind

from ..calculation_runner import CalculationOutcome, CalculationRunner
from ..components.engineering_card import EngineeringCard
from ..theme import TOKENS, primary_button_style, secondary_button_style, style_dropdown, style_text_field

SECTIONS = (("overview", "結果總覽"), ("params", "參數與來源"), ("trace", "逐步演算"), ("verify", "人工驗證"), ("export", "報告與圖表"))
STATUS = {"success": "成功", "partial": "部分結果", "failed": "失敗", "pass": "通過", "fail": "未通過", "pending": "待驗證"}
DISCLAIMER = "理論工程建模與計算驗證，非實機性能認證；示範參數不是實機參數。"
MAX_STEPS = 150


def fmt(value: Any, digits: int = 6) -> str:
    """顯示用數值格式（None／非有限 → 未知）。

參數：
    value: 值。
    digits: 有效位數。

回傳：
    字串。"""
    if value is None:
        return "未知"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return f"{value:.{digits}g}" if math.isfinite(value) else "未知"
    return str(value)


def _text(value: str, *, size: float | None = None, color: str | None = None, weight: ft.FontWeight | None = None,
          selectable: bool = True) -> ft.Text:
    """文字。"""
    return ft.Text(value, size=size or TOKENS.body, color=color or TOKENS.text_primary, weight=weight, selectable=selectable)


def _row_table(headers: list[str], rows: list[list[str]], widths: list[int] | None = None) -> ft.Column:
    """簡單表格（以 Row 組成，避免大型 DataTable 的效能問題）。"""
    widths = widths or [140] * len(headers)

    def line(cells: list[str], bold: bool = False) -> ft.Row:
        return ft.Row([ft.Container(_text(c, size=TOKENS.caption, weight=ft.FontWeight.W_600 if bold else None), width=w)
                       for c, w in zip(cells, widths)], spacing=6, vertical_alignment=ft.CrossAxisAlignment.START)

    return ft.Column([line(headers, True), ft.Divider(height=1)] + [line(r) for r in rows], spacing=4)


class EngineeringView(ft.Column):
    """第一階段工程模型頁。"""

    def __init__(self, session: EngineeringSession, *, runner: CalculationRunner) -> None:
        """建立畫面。

參數：
            session: 工作階段（組合根建立）。
            runner: 背景執行器。

回傳：
            無。"""
        super().__init__(expand=True, spacing=TOKENS.spacing_md, scroll=ft.ScrollMode.AUTO)
        self.session = session
        self.runner = runner
        self.busy = False
        self.section = "overview"
        self.export_result: dict[str, Any] | None = None
        self.message = _text("尚未執行。按「執行全部案例」以目前輸入執行 C01–C08（約 1 分鐘）。", color=TOKENS.text_secondary)
        self.stale_banner = ft.Container(
            content=_text("⚠ 結果與目前輸入不一致（參數已修改或尚未執行）：請重新執行；過期結果不可匯出或做人工核對。", color=TOKENS.error),
            visible=False, padding=TOKENS.spacing_sm, border=ft.Border.all(1, TOKENS.error), border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
        self.run_button = ft.Button(content="執行全部案例", icon=ft.Icons.PLAY_ARROW_ROUNDED, on_click=self._on_run, style=primary_button_style())
        self.cancel_button = ft.Button(content="取消", icon=ft.Icons.STOP_CIRCLE_OUTLINED, on_click=self._on_cancel,
                                       style=secondary_button_style(), disabled=True)
        self.export_button = ft.Button(content="匯出報告（MD + PDF）", icon=ft.Icons.PICTURE_AS_PDF_OUTLINED, on_click=self._on_export,
                                       style=secondary_button_style())
        self.save_button = ft.Button(content="存檔", icon=ft.Icons.SAVE_OUTLINED, on_click=self._on_save, style=secondary_button_style())
        self.load_button = ft.Button(content="載入", icon=ft.Icons.FOLDER_OPEN_OUTLINED, on_click=self._on_load, style=secondary_button_style())
        self.switcher = ft.SegmentedButton(allow_empty_selection=False, selected=[self.section],
                                           segments=[ft.Segment(value=k, label=ft.Text(v)) for k, v in SECTIONS], on_change=self._on_section)
        self.body = ft.Column(spacing=TOKENS.spacing_md)
        # 參數頁
        self.param_case = style_dropdown(ft.Dropdown(label="案例", value="C01", options=[ft.dropdown.Option(c) for c in session.cases],
                                                     on_select=lambda _e: self._render()))
        self.edit_id = style_text_field(ft.TextField(label="參數 ID", dense=True), dense=True)
        self.edit_value = style_text_field(ft.TextField(label="新 SI 值（空白 = 未知）", dense=True), dense=True)
        self.edit_reason = style_text_field(ft.TextField(label="修改理由（必填）", dense=True), dense=True)
        # 演算頁
        self.trace_case = style_dropdown(ft.Dropdown(label="案例", value="C01", options=[ft.dropdown.Option(c) for c in session.cases],
                                                     on_select=self._on_trace_case))
        self.trace_group = style_dropdown(ft.Dropdown(label="演算群組", on_select=lambda _e: self._render()))
        # 人工驗證頁
        self.verify_row = style_dropdown(ft.Dropdown(label="驗證列", on_select=lambda _e: self._render()))
        self.verify_status = style_dropdown(ft.Dropdown(label="核對結論", value=MANUAL_STATES[0],
                                                        options=[ft.dropdown.Option(s) for s in MANUAL_STATES]))
        self.verify_reviewer = style_text_field(ft.TextField(label="核對者", dense=True), dense=True)
        self.verify_method = style_text_field(ft.TextField(label="核對方式（例如計算機手算）", dense=True), dense=True)
        self.verify_comment = style_text_field(ft.TextField(label="說明", dense=True), dense=True)
        self.controls = [
            _text(DISCLAIMER, color=TOKENS.text_secondary, size=TOKENS.caption),
            ft.Row([self.run_button, self.cancel_button, self.export_button, self.save_button, self.load_button], wrap=True,
                   spacing=TOKENS.spacing_sm),
            self.message, self.stale_banner, self.switcher, self.body,
        ]
        self._render()

    # ------------------------------------------------------------ AppShell 協定
    def activate_route(self, _route_key: str) -> None:
        """切換到此頁時重繪。

參數：
            _route_key: 路由。

回傳：
            無。"""
        self._render()

    def set_output_unit_system(self, _unit_system: str) -> None:
        """本頁固定以 SI 與 °C／kW 顯示（演算書一致性），忽略單位系統切換。

參數：
            _unit_system: 單位系統。

回傳：
            無。"""

    # ------------------------------------------------------------ 事件
    def _set_busy(self, busy: bool, message: str) -> None:
        """切換忙碌狀態。"""
        self.busy = busy
        for b in (self.run_button, self.export_button, self.save_button, self.load_button):
            b.disabled = busy
        self.cancel_button.disabled = not busy
        self.message.value = message
        self._safe_update()

    def _on_run(self, _e: Any) -> None:
        """背景執行全部案例。"""
        if self.busy:
            return
        self._set_busy(True, "執行中：C01–C08 與驗證矩陣（約 1 分鐘），可按「取消」在目前案例完成後停止…")
        self.runner.submit(self.session.run, self._on_run_done)

    def _on_run_done(self, outcome: CalculationOutcome) -> None:
        """執行完成（UI 執行緒）。"""
        if outcome.error is not None:
            self._set_busy(False, f"執行失敗：{type(outcome.error).__name__}: {outcome.error}")
        else:
            snap = outcome.value
            done = len(snap.outcomes)
            failed = [k for k, o in snap.outcomes.items() if o.status == "failed"]
            note = f"完成 {done} 個案例" + (f"（失敗：{', '.join(failed)}）" if failed else "") + (
                "；已取消，其餘案例未執行" if done < len(self.session.cases) else "")
            self._set_busy(False, note)
            self.trace_case.value = next(iter(snap.outcomes), "C01")
            self.trace_group.value = None
        self._render()

    def _on_cancel(self, _e: Any) -> None:
        """取消。"""
        self.session.cancel()
        self.message.value = "已要求取消：會在目前案例完成後停止。"
        self._safe_update()

    def _on_export(self, _e: Any) -> None:
        """背景匯出。"""
        if self.busy:
            return
        if self.session.results_stale:
            self.message.value = "結果已過期或尚未執行：請先執行再匯出。"
            self._render()
            return
        self._set_busy(True, "匯出中：圖表、四份報告（Markdown + PDF），約 30 秒…")
        self.runner.submit(self.session.export, self._on_export_done)

    def _on_export_done(self, outcome: CalculationOutcome) -> None:
        """匯出完成。"""
        if outcome.error is not None:
            self._set_busy(False, f"匯出失敗：{type(outcome.error).__name__}: {outcome.error}")
        else:
            self.export_result = outcome.value
            self._set_busy(False, f"已匯出至 {outcome.value['run_dir']}")
            self.section = "export"
            self.switcher.selected = ["export"]
        self._render()

    def _on_save(self, _e: Any) -> None:
        """存檔。"""
        try:
            self.session.save()
            self.message.value = "工作階段已存檔（參數、修改紀錄、人工核對紀錄）。"
        except (OSError, ValueError) as exc:
            self.message.value = f"存檔失敗：{exc}"
        self._render()

    def _on_load(self, _e: Any) -> None:
        """載入。"""
        try:
            loaded = self.session.load()
            self.message.value = "已載入工作階段；結果需重新執行。" if loaded else "沒有已存檔的工作階段。"
        except (OSError, ValueError, KeyError) as exc:
            self.message.value = f"載入失敗：{exc}"
        self._render()

    def _on_section(self, e: Any) -> None:
        """切換區段。"""
        selected = list(e.control.selected or [])
        self.section = selected[0] if selected else "overview"
        self._render()

    def _on_trace_case(self, _e: Any) -> None:
        """切換演算案例。"""
        self.trace_group.value = None
        self._render()

    def _on_apply_edit(self, _e: Any) -> None:
        """套用參數修改。"""
        raw = (self.edit_value.value or "").strip()
        try:
            value = None if raw == "" else float(raw)
            if value is not None and not math.isfinite(value):
                raise ValueError("數值必須有限")
            self.session.set_parameter((self.edit_id.value or "").strip(), value, self.edit_reason.value or "")
            self.message.value = f"已修改 {self.edit_id.value}（來源改為研究假設）；結果已過期，請重新執行。"
        except ValueError as exc:
            self.message.value = f"修改失敗：{exc}"
        self._render()

    def _on_save_check(self, _e: Any) -> None:
        """儲存人工核對。"""
        snap = self.session.last_run
        if snap is None or self.verify_row.value is None:
            self.message.value = "請先執行並選擇驗證列。"
        else:
            row = snap.verification[int(self.verify_row.value)]
            try:
                self.session.set_manual_check(row, self.verify_status.value or "未核對", self.verify_reviewer.value or "",
                                              date.today().isoformat(), self.verify_method.value or "", self.verify_comment.value or "")
                self.message.value = "已記錄人工核對（綁定目前輸入指紋）；按「存檔」保存。"
            except ValueError as exc:
                self.message.value = f"無法記錄：{exc}"
        self._render()

    # ------------------------------------------------------------ 呈現
    def _safe_update(self) -> None:
        """控制項已掛載時更新。"""
        try:
            if self.page is not None:
                self.update()
        except RuntimeError:
            pass

    def _render(self) -> None:
        """重繪目前區段。"""
        self.stale_banner.visible = self.session.results_stale and self.session.last_run is not None
        builder = {"overview": self._overview, "params": self._params, "trace": self._trace, "verify": self._verify,
                   "export": self._export}[self.section]
        self.body.controls = builder()
        self._safe_update()

    def _need_run(self) -> list[ft.Control] | None:
        """沒有結果時的提示。"""
        if self.session.last_run is None:
            return [EngineeringCard("尚無結果", _text("請按「執行全部案例」。"), icon=ft.Icons.INFO_OUTLINE)]
        return None

    def _overview(self) -> list[ft.Control]:
        """結果總覽。"""
        if (hint := self._need_run()) is not None:
            return hint
        snap = self.session.last_run
        assert snap is not None
        rows = [[k, o.name, STATUS.get(o.status, o.status), str(len(o.trace.steps)), str(len(o.warnings)), o.error or ""]
                for k, o in snap.outcomes.items()]
        cards: list[ft.Control] = [EngineeringCard("案例執行狀態", _row_table(["案例", "名稱", "狀態", "演算步驟", "警示", "錯誤"], rows,
                                                                       [50, 260, 80, 80, 60, 300]), icon=ft.Icons.FACT_CHECK_OUTLINED)]
        c01 = snap.outcomes.get("C01")
        if c01 is not None:
            r = []
            for vid, res in c01.results.items():
                s = res["summary"]
                r.append([vid, fmt(s["mass_flow_kg_s"], 4), fmt(s["refrigeration_capacity_w"] / 1000, 4), fmt(s["compressor_power_w"] / 1000, 4),
                          fmt(s["heat_rejection_w"] / 1000, 4), fmt(s["cop_cycle_cooling"], 4), fmt(s["energy_residual_w"], 3)])
            cards.append(EngineeringCard("C01 指定設計點（模型 A）", _row_table(["變體", "ṁ_r kg/s", "Q_e kW", "W_r kW", "Q_c kW", "COP 冷", "殘差 W"],
                                                                         r, [70, 90, 90, 90, 90, 80, 80]), icon=ft.Icons.LOOP))
        c05 = snap.outcomes.get("C05")
        if c05 is not None:
            r = []
            for vid, entry in c05.raw.items():
                res = entry["result"]
                v = res.values or {}
                cops = {c.boundary: c for c in res.cops}

                def cop(b: str) -> str:
                    c = cops.get(b)
                    return "—" if c is None or c.value is None else f"{c.value:.3f}{'' if c.status == 'complete' else '*'}"
                r.append([vid, "成功" if res.success else "失敗", fmt(v.get("Te_k", math.nan) - 273.15, 4), fmt(v.get("Tc_k", math.nan) - 273.15, 4),
                          fmt(v.get("Q_e_cycle_w", math.nan) / 1000, 4), fmt(v.get("P_comp_el_w", math.nan) / 1000, 4), cop("循環"), cop("主機"), cop("系統"),
                          fmt(max((abs(x) for x in res.residuals_w.values()), default=math.nan), 2)])
            cards.append(EngineeringCard("C05 共同運轉點（模型 B）", ft.Column([
                _row_table(["變體", "結果", "Te °C", "Tc °C", "Q_e kW", "P_comp kW", "COP 循環", "COP 主機", "COP 系統", "最大殘差 W"], r,
                           [70, 50, 70, 70, 70, 80, 75, 75, 75, 85]),
                _text("* = 部分邊界（分母含未知電力項，未以 0 填補）", size=TOKENS.caption, color=TOKENS.text_secondary)]),
                icon=ft.Icons.HUB_OUTLINED))
        warn = sorted({w for o in snap.outcomes.values() for w in o.warnings})
        cards.append(EngineeringCard(f"警示（{len(warn)}）", ft.Column([_text("• " + w, size=TOKENS.caption) for w in warn[:60]], spacing=2),
                                     icon=ft.Icons.WARNING_AMBER_OUTLINED))
        return cards

    def _params(self) -> list[ft.Control]:
        """參數與來源。"""
        case_id = self.param_case.value or "C01"
        rows = [[p["binding"], p["parameter_id"], p["name"], fmt(p["si_value"]), p["si_unit"], p["source_type"], p["status"], p["scope"],
                 p["source_locator"]] for p in self.session.case_parameters(case_id)]
        edits = [[e["parameter_id"], fmt(e["from"]), fmt(e["to"]), e["reason"]] for e in self.session.edits]
        return [
            EngineeringCard("案例參數（SI）", ft.Column([self.param_case, _row_table(
                ["綁定", "參數 ID", "名稱", "值", "單位", "來源", "驗證狀態", "範圍", "出處"], rows, [110, 170, 150, 80, 60, 40, 110, 40, 340])]),
                "來源：A 實測、B 原廠、C 歷史設計、D 推導、E 研究假設、F 未知（未知不補值）。", icon=ft.Icons.TUNE),
            EngineeringCard("修改參數（研究情境）", ft.Column([
                ft.Row([self.edit_id, self.edit_value, self.edit_reason], wrap=True),
                ft.Button(content="套用修改", icon=ft.Icons.EDIT_NOTE, on_click=self._on_apply_edit, style=secondary_button_style()),
                _text("修改後來源一律標為 E 研究假設並保留原值與理由；不會把假設升級為實測。", size=TOKENS.caption, color=TOKENS.text_secondary),
                _row_table(["參數", "原值", "新值", "理由"], edits, [170, 100, 100, 400]) if edits else _text("尚無修改。", size=TOKENS.caption)]),
                icon=ft.Icons.EDIT_OUTLINED),
        ]

    def _trace(self) -> list[ft.Control]:
        """逐步演算。"""
        if (hint := self._need_run()) is not None:
            return hint
        snap = self.session.last_run
        assert snap is not None
        outcome = snap.outcomes.get(self.trace_case.value or "")
        if outcome is None:
            return [self.trace_case, _text("此案例未執行。")]
        trace = outcome.trace
        groups = [s for s in trace.steps if s.kind is StepKind.GROUP and s.parent_id is None]
        self.trace_group.options = [ft.dropdown.Option(key="__top__", text="（頂層步驟）")] + [
            ft.dropdown.Option(key=g.step_id, text=f"{g.step_id} {g.title}") for g in groups]
        top_steps = [s for s in trace.steps if s.parent_id is None and s.kind is not StepKind.GROUP]
        if self.trace_group.value is None:
            self.trace_group.value = groups[0].step_id if groups and not top_steps else "__top__"
        chosen = self.trace_group.value
        if chosen == "__top__":
            steps = top_steps
        else:
            ids = {chosen}
            steps = []
            for s in trace.steps:
                if s.parent_id in ids:
                    ids.add(s.step_id)
                    steps.append(s)
        shown = steps[:MAX_STEPS]
        items: list[ft.Control] = [self._step_card(s) for s in shown]
        if len(steps) > MAX_STEPS:
            items.append(_text(f"此群組共 {len(steps)} 步，畫面只顯示前 {MAX_STEPS} 步；完整內容見匯出的演算書與 calculation_trace.json。",
                               color=TOKENS.text_secondary))
        return [ft.Row([self.trace_case, self.trace_group], wrap=True),
                _text(f"{outcome.case_id}：共 {len(trace.steps)} 步；Trace 由模型計算時寫入，畫面不重算。", size=TOKENS.caption,
                      color=TOKENS.text_secondary)] + items

    def _step_card(self, s: Any) -> ft.Control:
        """一個步驟的呈現。"""
        lines: list[ft.Control] = []
        if s.purpose:
            lines.append(_text(s.purpose, size=TOKENS.caption, color=TOKENS.text_secondary))
        if s.kind is StepKind.FORMULA:
            lines.append(_text(f"{s.formula_id} v{s.formula_version}：{s.equation_text}", size=TOKENS.caption))
            if s.substitution_text:
                lines.append(_text(f"代入：{s.substitution_text}", size=TOKENS.caption))
            if s.unit_check:
                lines.append(_text(f"量綱：{s.unit_check}", size=TOKENS.caption, color=TOKENS.text_secondary))
        for v in s.inputs[:12]:
            lines.append(_text(f"  已知 {v.symbol} = {fmt(v.value, 10)} {v.unit}　{v.source or v.description}", size=TOKENS.caption))
        for v in s.outputs[:12]:
            lines.append(_text(f"  → {v.symbol} = {fmt(v.value, 10)} {v.unit}", size=TOKENS.caption, weight=ft.FontWeight.W_600))
        if s.kind is StepKind.CHECK:
            lines.append(_text("檢查通過" if s.data.get("passed") else "檢查未通過", color=TOKENS.text_primary if s.data.get("passed") else TOKENS.error))
        for w in s.warnings:
            lines.append(_text(f"⚠ {w}", size=TOKENS.caption, color=TOKENS.error))
        return ft.Container(content=ft.Column([_text(f"{s.step_id}　{s.title}", weight=ft.FontWeight.W_600)] + lines, spacing=2),
                            padding=TOKENS.spacing_sm, border=ft.Border.all(1, TOKENS.border_strong),
                            border_radius=ft.BorderRadius.all(TOKENS.radius_sm))

    def _verify(self) -> list[ft.Control]:
        """人工驗證。"""
        if (hint := self._need_run()) is not None:
            return hint
        snap = self.session.last_run
        assert snap is not None
        fp = self.session.fingerprint
        self.verify_row.options = [ft.dropdown.Option(key=str(i), text=f"{r.verification_id} {r.case_id} {r.check}"[:90])
                                   for i, r in enumerate(snap.verification)]
        rows = []
        for r in snap.verification:
            manual = self.session.manual.status_for(r, fp)["status"]
            rows.append([r.verification_id, r.case_id, r.check, fmt(r.expected, 8), fmt(r.model, 8), r.unit, STATUS[r.status], r.independence, manual])
        detail: list[ft.Control] = []
        if self.verify_row.value is not None:
            r = snap.verification[int(self.verify_row.value)]
            detail = [_text(f"公式來源：{r.formula_source}；方法：{r.method}", size=TOKENS.caption),
                      _text(f"已知輸入：{r.known_inputs}", size=TOKENS.caption),
                      _text(f"假設：{r.assumptions or '—'}；容許值依據：{r.tolerance_basis}；{r.reason}", size=TOKENS.caption)]
        return [
            EngineeringCard("記錄人工核對", ft.Column([self.verify_row, *detail,
                                                 ft.Row([self.verify_status, self.verify_reviewer, self.verify_method, self.verify_comment], wrap=True),
                                                 ft.Button(content="記錄核對", icon=ft.Icons.TASK_ALT, on_click=self._on_save_check,
                                                           style=secondary_button_style())]),
                            "核對紀錄只由使用者填寫並綁定輸入指紋；輸入改變後自動視為過期。本程式不會自動標為已核對。", icon=ft.Icons.RULE),
            EngineeringCard(f"驗證矩陣 V01–V22（{len(rows)} 列）", _row_table(
                ["ID", "案例", "核對項目", "期望（獨立）", "模型", "單位", "狀態", "獨立性", "人工核對"], rows,
                [45, 60, 280, 105, 105, 60, 60, 200, 120]), icon=ft.Icons.FACT_CHECK),
        ]

    def _export(self) -> list[ft.Control]:
        """報告與圖表。"""
        if self.export_result is None:
            return [EngineeringCard("尚未匯出", _text("執行後按「匯出報告（MD + PDF）」產生四份老師文件、圖表與原始資料。"),
                                    icon=ft.Icons.INFO_OUTLINE)]
        res = self.export_result
        files = [_text(f"{stem}：{paths.get('pdf', '')}", size=TOKENS.caption) for stem, paths in res["reports"].items()]
        images = []
        for name, path in res["figures"].items():
            p = Path(path)
            if p.is_file():
                images.append(ft.Column([_text(name, size=TOKENS.caption), ft.Image(src=p.read_bytes(), width=560)], spacing=2))
        return [EngineeringCard("匯出檔案", ft.Column([_text(f"輸出目錄：{res['run_dir']}"), *files,
                                                    *[_text(f"⚠ {w}", color=TOKENS.error) for w in res["warnings"]]]),
                                icon=ft.Icons.FOLDER_OUTLINED),
                EngineeringCard("圖表", ft.Row(images, wrap=True, spacing=TOKENS.spacing_md), icon=ft.Icons.INSIGHTS)]
