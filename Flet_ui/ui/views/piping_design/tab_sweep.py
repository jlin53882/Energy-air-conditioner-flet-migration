"""敏感度掃描面板：管徑、總長、垂直比例、SC₄ 四種模式共用同一份表單與圖表。

掃描固定在提交當下的基準條件與管徑；背景執行、可取消、可匯出 CSV。不污染目前研究與結果。
"""

from __future__ import annotations

import base64
import threading

import flet as ft

from application.engineering.piping_design import comparison, sweep
from application.engineering.piping_design.presentation import OIL_REFERENCES, conditions_summary
from application.engineering.piping_design.services import ExportBlockedError
from domain.engineering.piping_design.common import SUCTION_ROLE, IndoorPosition, PipingDesignInputError, StudyCancelled

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, button, caption, chips, panel, text

CHART_WIDTH, CHART_HEIGHT = 370, 231


class SweepPanel:
    """敏感度掃描（由 AnalysisTab 持有）。"""

    def __init__(self, ctx) -> None:
        """建立。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        self.ctx = ctx
        self.mode = "diameter"
        self.role = SUCTION_ROLE
        self.oil_ref = 7.62
        self.texts: dict[str, str] = {}
        self.error = ""
        self.running = False
        self.progress = (0, 0)
        self.result = None
        self.message = ""
        self._cancel: threading.Event | None = None
        self._token = 0

    # ----- 執行 -----
    def _ip(self) -> bool:
        return self.ctx.fmt.ip

    def _range_texts(self) -> dict[str, str]:
        if not self.texts:
            self.texts = sweep.default_range(self.mode, self.ctx.session.conditions, self._ip())
        return self.texts

    def _start(self, _e=None) -> None:
        session = self.ctx.session
        if self.running:
            return
        if session.draft_dirty:
            self.error = "表單有尚未提交的修改：請先到「冷凍循環模型」按「計算」，掃描只以已提交的條件為基準。"
            self.ctx.refresh()
            return
        try:
            if self.mode == "diameter":
                start = stop = step = 0.0  # 管徑掃描不使用數值範圍
            else:
                start, stop, step = sweep.parse_range(self.mode, self._range_texts(), self._ip())
            request = sweep.SweepRequest(session.conditions, session.selection, self.mode, self.role, start, stop, step,
                                         self.oil_ref)
            request.base.validate()
            if self.mode != "diameter":
                request.axis_values()
        except PipingDesignInputError as error:
            self.error = str(error)
            self.ctx.refresh()
            return
        self.error, self.message, self.result, self.running = "", "", None, True
        self._token += 1
        token, cancel = self._token, threading.Event()
        self._cancel = cancel

        def check() -> None:
            if cancel.is_set():
                raise StudyCancelled

        def progress(done: int, total: int) -> None:
            self.progress = (done, total)

        services = self.ctx.services

        def done(outcome) -> None:
            if self._token != token:
                return
            self.running = False
            if isinstance(outcome.error, StudyCancelled) or cancel.is_set():
                self.message = "已取消，沒有採用任何部分結果。"
            elif outcome.error is not None:
                self.message = f"掃描失敗：{type(outcome.error).__name__}: {outcome.error}"
            else:
                self.result = outcome.value
            self.ctx.refresh()

        try:
            self.ctx.runner.submit(lambda: services.run_sweep(request, check, progress), done)
        except Exception as error:  # noqa: BLE001 — 提交失敗要結束「執行中」
            self.running, self.message = False, f"無法啟動掃描：{error}"
        self.ctx.refresh()

    def _stop(self, _e=None) -> None:
        if self._cancel is not None and self.running:
            self._cancel.set()

    def _export(self, _e=None) -> None:
        try:
            path = self.ctx.services.export_sweep(self.result, f"{self.result.request.mode}")
        except (ExportBlockedError, OSError) as error:
            self.message = f"匯出失敗：{error}"
        else:
            self.message = f"已匯出 {path}（SI 單位，欄位含狀態與原因）"
        self.ctx.refresh()

    # ----- 畫面 -----
    def _inputs(self) -> ft.Control:
        fmt = self.ctx.fmt
        texts = self._range_texts()
        unit = {"length": fmt.length_unit(), "vertical": "%", "subcooling": fmt.delta_t_value(0.0)[1]}.get(self.mode, "")

        def pick_mode(value: str) -> None:
            self.mode, self.texts, self.result, self.error = value, {}, None, ""
            self.ctx.refresh()

        def pick_role(value: str) -> None:
            self.role, self.result = value, None
            self.ctx.refresh()

        def pick_ref(value: str) -> None:
            self.oil_ref = float(value)
            self.ctx.refresh()

        parts: list[ft.Control] = [chips(tuple(sweep.MODES.items()), self.mode, pick_mode)]
        if self.mode == "diameter":
            parts.append(ft.Row([caption("掃描哪一條管（另一條固定為目前選擇）"),
                                 chips((("suction", "吸氣管"), ("liquid", "液管")), self.role, pick_role)], wrap=True))
        else:
            fields = [ft.TextField(label=f"{label}（{unit}）", value=texts.get(key, ""), dense=True, width=150,
                                   on_change=lambda e, k=key: self.texts.__setitem__(k, e.control.value))
                      for label, key in (("起點", "start"), ("終點", "stop"), ("步距", "step"))]
            parts.append(ft.Row(fields, wrap=True, spacing=TOKENS.spacing_sm))
        parts.append(ft.Row([caption("回油參考流速"), chips(tuple((f"{v:g}", label) for v, label in OIL_REFERENCES),
                                                          f"{self.oil_ref:g}", pick_ref)], wrap=True))
        return ft.Column(parts, spacing=TOKENS.spacing_xs)

    def _fixed_summary(self) -> ft.Control:
        session = self.ctx.session
        return caption("本次掃描固定：" + conditions_summary(
            session.conditions, session.selection.liquid_size_id, session.selection.suction_size_id, self.ctx.fmt)
            + "。一次只改一個變因；其餘條件維持基準。")

    def render(self) -> ft.Control:
        """建立掃描面板。

回傳：
    控制項。"""
        position = self.ctx.session.conditions.indoor_position
        hint = ("室內機在上時吸氣管往下流、沒有上升段，回油各欄都是「不適用」；到「冷凍循環模型」改成室內機在下才會評估回油。"
                if position == IndoorPosition.ABOVE else "室內機在下：吸氣管第一段為上升段，回油欄依參考流速判定。")
        parts: list[ft.Control] = [self._fixed_summary(), self._inputs(), caption(hint)]
        done, total = self.progress
        parts.append(ft.Row([
            button("執行掃描", self._start, icon=ft.Icons.PLAY_ARROW_ROUNDED, primary=True, disabled=self.running),
            button("取消", self._stop, icon=ft.Icons.STOP_CIRCLE_OUTLINED, disabled=not self.running),
            button("匯出 CSV", self._export, icon=ft.Icons.DOWNLOAD, disabled=self.result is None or self.running)],
            spacing=TOKENS.spacing_sm, wrap=True))
        if self.running:
            parts.append(ft.Row([ft.ProgressRing(width=16, height=16, stroke_width=2), caption(f"掃描中 {done}/{total}…")]))
        if self.error:
            parts.append(text(self.error, color=TOKENS.error))
        if self.message:
            parts.append(caption(self.message))
        config = ft.Column(parts, spacing=TOKENS.spacing_sm)
        if self.result is None:
            body: ft.Control = ft.Column([config, panel("尚未掃描", caption(
                "選好變因與範圍後按「執行掃描」。每點各自求解；單點無效只標示該點與原因。"))], spacing=TOKENS.spacing_md)
        else:
            body = ft.Row([ft.Container(config, expand=4), ft.Container(ft.Column(self._results(), spacing=TOKENS.spacing_sm), expand=8)],
                          vertical_alignment=ft.CrossAxisAlignment.START, spacing=TOKENS.spacing_md)
        return panel("敏感度掃描", body,
                     note="每點各自求解；單點無效只標示該點與原因、不連線、不當零值。理論模型結果，非實機驗證")

    def _results(self) -> list[ft.Control]:
        result, fmt = self.result, self.ctx.fmt
        images = []
        has_riser = any(p.status == "valid" and p.oil_applicable for p in result.points)
        specs = [s for s in comparison.sweep_charts(result, fmt) if has_riser or not s.key.startswith(("sw_vmin", "sw_oil", "sw_flow"))]
        for spec in specs:
            png = self.ctx.services.chart_png(spec)
            images.append(caption("（圖表暫時無法產生）") if png is None else ft.Image(
                src=base64.b64encode(png).decode("ascii"), width=CHART_WIDTH, height=CHART_HEIGHT, fit=ft.BoxFit.CONTAIN))
        invalid = [p for p in result.points if p.status != "valid"]
        note = (f"共 {len(result.points)} 點，其中 {len(invalid)} 點無效或不適用（已保留於表格與 CSV）。" if invalid
                else f"共 {len(result.points)} 點，全部可計算。")
        table = PagedTable(["點", "狀態", "原因", "COP", "ΔCOP（同熱力基準）", "液管總壓差", "吸氣管總壓差", "最低 SC @ 位置",
                            "回油（上升段）"], sweep.sweep_rows(result, fmt), [90, 90, 220, 80, 120, 110, 110, 170, 230])
        out: list[ft.Control] = [caption(note + f"｜請求指紋 {result.fingerprint[:8]}"),
                                 ft.Row(images, wrap=True, spacing=TOKENS.spacing_md, run_spacing=TOKENS.spacing_md)]
        if not has_riser:
            out.append(ft.Container(caption("回油三項全部「無上升段」（室內機在上，吸氣管往下流），不評估回油，也不畫空白座標圖。",
                                            color=TOKENS.info), padding=TOKENS.spacing_sm, bgcolor=TOKENS.info_soft,
                                    border_radius=ft.BorderRadius.all(TOKENS.radius_sm)))
        return [*out, table]
