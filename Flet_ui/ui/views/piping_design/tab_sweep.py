"""敏感度掃描面板（版面照樣稿 t3.js）：管徑、總長、垂直比例、SC₄ 四種模式共用同一份設定與圖表。

掃描固定在提交當下的基準條件與管徑；背景執行、可取消、可匯出 CSV。不污染目前研究與結果。
"""

from __future__ import annotations

import threading
from dataclasses import replace

import flet as ft

from application.engineering.piping_design import comparison, sweep
from application.engineering.piping_design.chart_scene import line_scene
from application.engineering.piping_design.auto_liquid import dt_text
from application.engineering.piping_design.presentation import OIL_REFERENCES, conditions_summary, is_outdoor, thin_name
from application.engineering.piping_design.services import ExportBlockedError
from domain.engineering.piping_design.common import SUCTION_ROLE, IndoorPosition, PipingDesignInputError, StudyCancelled

from application.engineering.piping_design.plain import plain_number
from . import spec as ds
from .kit import W5, button, card, field, hint, rich, seg, tag, txt
from .kit_table import Col, scroll_table
from .scene_view import render_scene
from .spec import C

MINI_HEIGHT = 170
MINI_GAP = 10
POSITIONS = ((IndoorPosition.ABOVE.value, "室內機在上"), (IndoorPosition.BELOW.value, "室內機在下"))
CHARTS = (("sw_cop", "理論 COP", "pr", 0, lambda v: f"{v:.2f}"), ("sw_dcop", "ΔCOP（同熱力基準，%）", "hi", 0, None),
          ("sw_dp", "{thin}總壓差（帶號）", "lo", 0, None), ("sw_dp", "吸氣管總壓差（帶號）", "wa", 1, None),
          ("sw_sc", "液管最低過冷度", "ok", 0, None))


def _y_text(v: float) -> str:
    return f"{v:.0f}" if abs(v) >= 10 else f"{v:.1f}"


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
        self.position: IndoorPosition | None = None
        """掃描用的室內機位置；None＝沿用目前研究。"""
        self.texts: dict[str, str] = {}
        self._range_ip = self._ip()
        self.error = ""
        self.running = False
        self.running_request: sweep.SweepRequest | None = None
        """掃描進行中的請求快照：執行期間「本次掃描固定」要顯示它，不能跟著主研究改變。"""
        self.progress = (0, 0)
        self.result = None
        self.message = ""
        self._cancel: threading.Event | None = None
        self._token = 0

    # ----- 執行 -----
    def _ip(self) -> bool:
        return self.ctx.fmt.ip

    def _base(self):
        base = self.ctx.session.conditions
        return base if self.position is None or base.route else replace(base, indoor_position=self.position)

    def _range_texts(self) -> dict[str, str]:
        if self._range_ip != self._ip():
            self.texts = sweep.convert_range_texts(self.mode, self.texts, self._ip())
            self._range_ip = self._ip()
        if not self.texts:
            self.texts = sweep.default_range(self.mode, self._base(), self._ip())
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
            request = sweep.SweepRequest(self._base(), session.selection, self.mode, self.role, start, stop, step, self.oil_ref)
            request.base.validate()
            if self.mode != "diameter":
                request.axis_values()
        except PipingDesignInputError as error:
            self.error = str(error)
            self.ctx.refresh()
            return
        self.error, self.message, self.result, self.running = "", "", None, True
        self.running_request = request
        self._token += 1
        token, cancel = self._token, threading.Event()
        self._cancel = cancel

        def check() -> None:
            if cancel.is_set():
                raise StudyCancelled

        def progress(done: int, total: int) -> None:
            self.progress = (done, total)

        services = self.ctx.services
        started_ref = self.oil_ref

        def done(outcome) -> None:
            if self._token != token:
                return
            self.running = False
            if self.oil_ref != started_ref:
                self.message = "回油參考流速在掃描中改變，已捨棄這次結果，請重新執行。"
            elif isinstance(outcome.error, StudyCancelled) or cancel.is_set():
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

    def _charts(self, _e=None):
        try:
            files = self.ctx.services.export_scan_charts(self.result)
            self.message = f"已匯出 {len(files)} 張 SI 掃描圖至 {files[0].parent}"
        except (ExportBlockedError, OSError) as error:
            self.message = f"匯出失敗：{error}"
        self.ctx.refresh()

    def _export(self, _e=None) -> None:
        try:
            path = self.ctx.services.export_sweep(self.result, f"{self.result.request.mode}")
        except (ExportBlockedError, OSError) as error:
            self.message = f"匯出失敗：{error}"
        else:
            self.message = f"已匯出 {path}（SI 單位，欄位含狀態與原因）"
        self.ctx.refresh()

    # ----- 設定 -----
    def _labelled(self, label: str, *body: ft.Control) -> ft.Control:
        return ft.Column([txt(label, 12, C.ink2), *body], spacing=4, tight=True)

    def _config(self) -> ft.Control:
        fmt = self.ctx.fmt
        texts = self._range_texts()
        unit = {"capacity": "BTU/h" if fmt.ip else "kW", "length": fmt.length_unit(), "vertical": "%", "subcooling": fmt.delta_t_value(0.0)[1]}.get(self.mode, "")

        def pick_mode(value: str) -> None:
            self.mode, self.texts, self.result, self.error = value, {}, None, ""
            self.ctx.refresh()

        def pick_role(value: str) -> None:
            self.role, self.result = value, None
            self.ctx.refresh()

        def pick_ref(value: str) -> None:
            self.oil_ref, self.result = float(value), None  # 回油比例是依該參考流速算的：換參考流速就要重掃
            self.ctx.refresh()

        def pick_position(value: str) -> None:
            self.position, self.texts, self.result = IndoorPosition(value), {}, None
            self.ctx.refresh()

        parts: list[ft.Control] = [self._labelled("一次只改一個變因", ft.Row([seg(tuple(sweep.MODES.items())[i:i+3], self.mode, pick_mode, small=True)
                                                   for i in range(0, len(sweep.MODES), 3)], wrap=True))]
        if self.mode == "diameter":
            parts.append(self._labelled("掃描哪一條管（另一條固定為目前選擇）",
                                        seg((("suction", "吸氣管"), ("liquid", thin_name(self._base()))), self.role, pick_role, small=True)))
        else:
            stacked = fmt.ip and self.mode != "vertical"
            inputs = [field(label, texts.get(key, ""), unit, lambda v, k=key: self.texts.__setitem__(k, v), expand=not stacked)
                      for label, key in (("起點", "start"), ("終點", "stop"), ("步距", "step"))]
            parts.append(ft.Column(inputs, spacing=6) if stacked else ft.Row(inputs, spacing=10))
        position = (self.position or self.ctx.session.conditions.indoor_position).value
        route = bool(self.ctx.session.conditions.route)  # 多段路徑的高低位置由各段高差決定，不能在這裡翻轉
        if not route:
            parts.append(self._labelled("室內機位置（決定吸氣管有沒有上升段）", seg(POSITIONS, position, pick_position, small=True)))
        above = position == IndoorPosition.ABOVE.value and not route
        reference: list[ft.Control] = [seg(tuple((plain_number(v, 6), f"{plain_number(v, 6)} m/s") for v, _l in OIL_REFERENCES), plain_number(self.oil_ref, 6), pick_ref,
                                           small=True)]
        if above:
            reference.append(hint("室內機在上時吸氣管往下流、沒有上升段，切換參考流速不會改變結果；改成「室內機在下」才會評估回油。"))
        parts.append(self._labelled("回油參考流速（只影響回油欄）", *reference))
        session = self.ctx.session
        ran = self.running_request if self.running else self.result.request if self.result is not None else None  # 顯示實際算出（或正在算）的條件
        fixed = ran.selection if ran is not None else session.selection
        parts.append(hint("基準條件：" + conditions_summary(ran.base if ran is not None else self._base(), fixed.liquid_size_id,
                                                            fixed.suction_size_id, fmt)
                          + "。僅改選定變因，不自動換管。總長掃描維持垂直比例。"))
        done, total = self.progress
        buttons: list[ft.Control] = [button("執行掃描", self._start, "pri", disabled=self.running),
                                     button("取消", self._stop, disabled=not self.running),
                                     button("匯出 CSV", self._export, disabled=self.result is None or self.running),
                                     button("另存掃描圖 PNG", self._charts, disabled=self.result is None or self.running)]
        parts.append(ft.Row(buttons, spacing=8, wrap=True))
        if self.running:
            parts.append(ft.Row([ft.ProgressRing(width=16, height=16, stroke_width=2, color=C.pr), hint(f"掃描中 {done}/{total}…")]))
        if self.error:
            parts.append(txt(self.error, ds.TABLE, C.er))
        if self.message:
            parts.append(hint(self.message))
        return ft.Column(parts, spacing=12, tight=True)

    # ----- 結果 -----
    def _mini(self, title: str, spec, color: str, index: int, width: float, y_text=None) -> ft.Control:
        spec = replace(spec, series=(spec.series[index],), ref_lines=spec.ref_lines if spec.key in ("sw_sc", "sw_oil", "sw_liquid_dt", "sw_suction_dt") else ())
        xs = spec.xs or tuple(float(i) for i in range(len(spec.categories)))
        diameter = not spec.xs
        names = tuple(c.partition("\n")[0] for c in spec.categories)
        if spec.key == "sw_sc":
            spec = replace(spec, ref_lines=(("0", 0.0), spec.ref_lines[1]))
        scene = line_scene(replace(spec, xs=xs), width, MINI_HEIGHT, (color,), margins={"l": 44, "b": 24, "t": 10},
                           x_range=(-0.4, 4.4) if diameter else None, x_ticks=xs if diameter else None,
                           x_text=(lambda v: names[int(round(v))] if 0 <= round(v) < len(names) else "") if diameter else None,
                           y_text=y_text or _y_text, dot_r=2.8, ref_colors=("er", "wa"))
        scene = replace(scene, overlay=tuple(item for item in scene.overlay if not _is_axis_title(item)))
        return ft.Column([txt(title, 13, C.ink, W5), render_scene(scene)], spacing=2, tight=True)

    def _oil_mini(self, spec, width: float) -> ft.Control:
        position = self.result.request.base.indoor_position
        title = f"回油需求比例（上升段，{plain_number(self.oil_ref, 6)} m/s）"
        riser = any(p.status == "valid" and p.oil_applicable for p in self.result.points)
        if not any(p.status == "valid" for p in self.result.points):
            return hint("回油需求比例 · 沒有可計算的循環")
        if not riser:
            msg = ("全部「無上升段」：室內機在上，吸氣管往下流，不評估回油。" if position == IndoorPosition.ABOVE and not self.result.request.base.route
                   else "所有點都沒有吸氣上升段，不評估回油。")
            return ft.Column([rich(title, 13, C.ink, W5), ft.Container(ft.Column([txt(msg, 12, C.mu), txt("不畫空白座標。", 12, C.mu)],
                                                                              spacing=0), padding=ft.Padding.only(top=12))],
                             spacing=2, tight=True)
        ratio = [p.oil_ratio if p.status == "valid" and p.oil_applicable else None for p in self.result.points]
        spec = replace(spec, series=(replace(spec.series[0], values=tuple(ratio)),), ref_lines=(("1.0＝門檻", 1.0),))
        return self._mini(title, spec, "hi", 0, width, lambda v: f"{v:.2f}")

    def _results(self, width: float) -> ft.Control:
        result, fmt = self.result, self.ctx.fmt
        specs = {s.key: s for s in comparison.sweep_charts(result, fmt)}
        columns = 3 if width > 730 else 2
        third = (width - (columns - 1) * MINI_GAP) / columns
        minis = []
        outdoor, thin = is_outdoor(result.request.base), thin_name(result.request.base)
        for key, title, color, index, y_text in CHARTS:
            title = title.replace("{thin}", thin)
            if key == "sw_dp":
                title += " · " + fmt.pressure_difference_value(0)[1]
            if key == "sw_sc" and outdoor:
                title = specs[key].title + " · %"
            elif key == "sw_sc":
                title += " · " + fmt.delta_t_value(0)[1]
            minis.append(self._mini(title, specs[key], color, index, third, y_text))
        for key, color in (("sw_liquid_dt", "pr"), ("sw_suction_dt", "lo"), ("sw_power", "hi")):
            if key not in specs:
                continue
            spec = specs[key]
            title = spec.ylabel if key == "sw_power" else spec.title + " · " + fmt.delta_t_value(1)[1]
            minis.append(self._mini(title, spec, color, 0, third))
        minis.append(self._oil_mini(specs["sw_oil"], third))
        grid = ft.Column([ft.Row([ft.Container(m, expand=1) for m in minis[i:i + columns]], spacing=MINI_GAP,
                                 vertical_alignment=ft.CrossAxisAlignment.START) for i in range(0, len(minis), columns)], spacing=10)
        invalid = [p for p in result.points if p.status != "valid"]
        note = (f"共 {len(result.points)} 點，其中 {len(invalid)} 點無效，只標示該點與原因，不連線、不當零值。" if invalid
                else f"共 {len(result.points)} 點，全部可計算。")
        head = ft.Row([tag("完成", "ok"), hint(note + f"｜請求指紋 {result.fingerprint[:8]}")], spacing=8, wrap=True)
        if result.request.mode != "diameter":
            head.controls.append(hint("已計算範圍 " + sweep.axis_label(result, result.points[0], fmt) +
                                      " 到 " + sweep.axis_label(result, result.points[-1], fmt)))
        rows = []
        for point, row in zip(result.points, sweep.sweep_rows(result, fmt), strict=True):
            if row[1] != "可計算":
                rows.append([row[0], ft.Column([tag(row[1], "er"), hint(row[2])], spacing=3, tight=True), *(["—"] * 9)])
            else:
                badge = tag("符合條件", "ok") if point.design_status == "符合條件" else hint(point.design_status, C.wa)
                if point.design_notice:
                    badge = ft.Column([badge, hint(point.design_notice, C.wa)], spacing=3, tight=True)
                rows.append([row[0], badge, row[3], row[4], "—" if outdoor else dt_text(point.liquid_dt_k, fmt), dt_text(point.suction_dt_k, fmt),
                             fmt.power(point.delta_power_w), row[5], row[6], row[7], row[8]])
        cols = (Col("點", 1.5, True), Col("狀態", 1.6, True), Col("COP", 0.9), Col("ΔCOP", 0.9),
                Col(f"{thin} ΔTsat", 1.4), Col("吸氣 ΔTsat", 1.4), Col("ΔW", 1.4), Col(f"{thin}總壓差", 1.2),
                Col("吸氣管總壓差", 1.2), Col("占可用壓差" if outdoor else "最低 SC @ 位置", 1.7), Col("回油（上升段）", 2.2, True))
        return ft.Column([ft.Container(head, margin=ft.Margin.only(bottom=6)),
                          hint(sweep.scan_summary(result, fmt), C.ink), hint("橫軸 · " + specs["sw_cop"].xlabel), grid,
                          ft.Container(txt(f"逐點表（{len(result.points)} 點）", 13, C.ink, W5), margin=ft.Margin.only(top=12, bottom=4)),
                          scroll_table(cols, rows, width, 1550 if fmt.ip else 1340)], spacing=0, tight=True)

    def render(self) -> ft.Control:
        """建立掃描卡片。

回傳：
    控制項。"""
        total = self.ctx.content_width()
        config_w = (total - ds.GRID_GAP) / 3
        config = ft.Container(self._config(), expand=1)
        if self.result is None:
            result: ft.Control = card("尚未掃描", hint("選好變因與範圍後按「執行掃描」。每點各自求解；單點無效只標示該點與原因。"), flat=True)
        else:
            result = self._results(total - config_w - ds.GRID_GAP)
        body = ft.Row([config, ft.Container(result, expand=2)], spacing=ds.GRID_GAP, vertical_alignment=ft.CrossAxisAlignment.START)
        return card("敏感度掃描", body,
                    sub="每點各自求解；單點無效只標示該點與原因、不連線、不當零值。理論模型結果，非實機驗證。")


def _is_axis_title(item) -> bool:
    """小圖不畫座標軸標題（樣稿 ``sm6`` 以上方標題代替）。"""
    return getattr(item, "size", 0) == 12 and getattr(item, "weight", 0) == 500 and getattr(item, "color", "") == "ink2"
