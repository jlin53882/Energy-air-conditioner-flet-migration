"""冷凍循環頁的元件詳情、P-h／T-s 圖與八狀態點表（版面、元件、文字照樣稿 t1.js）。

互動只更新本面板（不重建整個分頁）：選元件、換圖、換狀態點都在原地換內容。
"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.component_detail import ComponentDetail, component_detail, component_io, component_order
from application.engineering.piping_design.loop_scene import HITS, OUTDOOR_HITS, VIEW_H, VIEW_W, loop_scene
from application.engineering.piping_design.presentation import is_outdoor, state_rows, thin_name
from application.engineering.piping_design.thermo_scene import ZOOMABLE, baseline_gap, thermo_scene
from domain.engineering.piping_design.results import ValidCombination

from . import spec as ds
from .kit import W5, box, card, hint, num, rich, seg, tag, txt
from .kit_table import Col, badge, legend_item, pill, sub_card, table
from .scene_view import render_scene
from .units import split_unit
from .spec import C

POINT_KEYS = ("1", "2,3", "4", "5", "6,7", "8")
OUTDOOR_POINT_KEYS = ("1", "2,3", "4,5", "6", "7", "8")
BAR_COLORS = (C.pr, C.lo, C.wa, C.ok)
BAR_RESOLUTION = 1_000  # 壓降長條的比例解析度（Row 內的 expand 權重）
CHART_HEIGHT = 430
LOOP_MAX_HEIGHT = 330
ZOOM_HINTS = {
    "liquid": "紅色虛線是無管路基準：4 直接在冷凝壓力進膨脹閥，不經液管壓降。",
    "thin": "紅色虛線是無管路基準：膨脹閥直接降到蒸發壓力，沒有細管壓降。",
    "suction": "紅色虛線是無管路基準：壓縮機直接從 8 吸氣，沒有吸氣管壓降，所以壓縮線從 8 出發；青色線先降到 1 才壓縮。蒸發段兩者相同。",
}
STATE_COLS = (Col("點", 0.5, True), Col("位置／來源", 2.5, True), Col("壓力", 1.9), Col("溫度（°C）", 1.1), Col("比焓（kJ/kg）", 1.3),
              Col("比熵（kJ/(kg·K)）", 1.7), Col("密度（kg/m³）", 1.4), Col("相態", 1.1, True), Col("乾度 x", 0.9),
              Col("過熱／過冷", 1.6, True))


class DiagramPanel:
    """元件按鈕列、元件詳情、熱力圖與八狀態點表（由 CycleTab 持有）。"""

    def __init__(self, ctx) -> None:
        """建立。

參數：
    ctx: 共用環境（需提供 ``content_width()``）。

回傳：
    無。"""
        self.ctx = ctx
        self.component = "compressor"
        self.kind = "ph"
        self.baseline = True
        self.point = ""
        self.host = ft.Container()

    @property
    def _outdoor(self) -> bool:
        return is_outdoor(self.ctx.session.result.conditions)

    @property
    def _thin(self) -> str:
        return thin_name(self.ctx.session.result.conditions)

    # ----- 事件（只換本面板內容） -----
    def _redraw(self) -> None:
        self.host.content = self._body()
        try:
            self.host.update()
        except Exception:  # noqa: BLE001 - 尚未掛上頁面（測試或切頁中）時不更新，下次 render 會帶出最新狀態
            pass

    def _pick_component(self, key: str) -> None:
        self.component, self.point = key, ""
        self._redraw()

    def _pick_point(self, value: str) -> None:
        self.point = "" if value == self.point else value
        self._redraw()

    def _widths(self) -> tuple[float, float]:
        """左右欄內容寬（grid2 5fr／7fr、間距 14、卡片內距 16＋邊框 1）。"""
        total = self.ctx.content_width() - ds.GRID_GAP
        pad = 2 * (ds.CARD_PAD_X + 1)
        return total * 5 / 12 - pad, total * 7 / 12 - pad

    # ----- 元件按鈕與示意圖 -----
    def _component_bar(self) -> ft.Control:
        buttons = []
        for key in component_order(self._outdoor):
            name, _a, _b, out = component_io(self._outdoor)[key]
            on = key == self.component and not self.point
            buttons.append(ft.Container(
                ft.Column([txt(name, ds.SEG, C.pr if on else C.ink, 400), txt(f"出口 {out}", 11, C.pr if on else C.mu, mono=True)],
                          spacing=0, tight=True, horizontal_alignment=ft.CrossAxisAlignment.START),
                bgcolor=C.prs if on else C.sf, border=ft.Border.all(1, C.pr if on else C.bd2),
                border_radius=ft.BorderRadius.all(8), padding=ft.Padding.symmetric(vertical=4, horizontal=10), width=None,
                on_click=lambda _e, k=key: self._pick_component(k)))
        return ft.Row(buttons, wrap=True, spacing=6, run_spacing=6)

    def _loop(self, width: float) -> ft.Control:
        scale = min(width / VIEW_W, LOOP_MAX_HEIGHT / VIEW_H)
        scene = loop_scene(self.component if not self.point else "", scale, self._outdoor)
        hits = [ft.Container(left=x * scale, top=y * scale, width=w * scale, height=h * scale,
                             on_click=lambda _e, k=key: self._pick_component(k)) for key, (x, y, w, h) in (OUTDOOR_HITS if self._outdoor else HITS).items()]
        stack = ft.Stack([render_scene(scene), *hits], width=scene.width, height=scene.height)
        return ft.Container(stack, alignment=ft.Alignment.CENTER, margin=ft.Margin.only(top=8))

    # ----- 元件詳情 -----
    @staticmethod
    def _kv(card_) -> ft.Control:
        rows = []
        for sym, value, unit in card_.rows:
            rows.append(ft.Row([txt(f"{sym}：", ds.KV, C.mu), ft.Container(num(value, unit, ds.KV), expand=True,
                                                                          alignment=ft.Alignment.CENTER_RIGHT)],
                               spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER))
        return ft.Column(rows, spacing=1, tight=True)

    def _state_card(self, title: str, card_) -> ft.Control:
        position = card_.position.split("（")[0]
        head = ft.Row([badge(card_.number), rich(f"{title}・{position}", 13, C.ink, W5)], spacing=6,
                      vertical_alignment=ft.CrossAxisAlignment.CENTER)
        return sub_card(ft.Column([ft.Container(head, margin=ft.Margin.only(bottom=4)), self._kv(card_)], spacing=0, tight=True))

    @staticmethod
    def _derived_item(item, width: float) -> ft.Control:
        if item.tag:
            value: ft.Control = tag(item.value, "ok" if item.tag == "ok" else "")
        else:
            value = num(item.value, item.unit, 16, C.ink, W5, C.mu)
        parts = [rich(item.label, 12, C.mu), value]
        if item.note:
            parts.append(ft.Container(rich(item.note, 11.5, C.mu), margin=ft.Margin.only(top=2)))
        return box(ft.Column(parts, spacing=0, tight=True), None, C.bd, pad=(7, 10), width=width)

    def _sbar(self, detail: ComponentDetail, width: float) -> ft.Control:
        fmt = self.ctx.fmt
        total_abs = sum(abs(v) for _n, v in detail.pressure_bar) or 1.0
        segments, legend = [], []
        for index, (name, value) in enumerate(detail.pressure_bar):
            share = abs(value) / total_abs
            segments.append(ft.Container(txt(name if share > 0.14 else "", 11, "#FFFFFF", no_wrap=True),
                                         alignment=ft.Alignment.CENTER, expand=max(1, round(share * BAR_RESOLUTION)),
                                         bgcolor=BAR_COLORS[index % len(BAR_COLORS)], opacity=0.65 if value < 0 else 1.0))
            legend.append(ft.Row([ft.Container(width=10, height=10, bgcolor=BAR_COLORS[index % len(BAR_COLORS)],
                                               border_radius=ft.BorderRadius.all(2)),
                                  txt(f"{name} {fmt.pressure_difference(value, 2)}", 12, C.ink2)], spacing=5, tight=True))
        legend.append(txt(f"合計：{fmt.pressure_difference(sum(v for _n, v in detail.pressure_bar), 2)}", 12, C.ink2))
        bar = ft.Container(ft.Row(segments, spacing=0), height=20, bgcolor=C.sf3, border_radius=ft.BorderRadius.all(4),
                           clip_behavior=ft.ClipBehavior.HARD_EDGE, margin=ft.Margin.symmetric(vertical=5))
        return ft.Container(ft.Column([txt("壓降組成（帶號；靜壓負值＝壓力回升）", 12, C.mu), bar,
                                       ft.Row(legend, wrap=True, spacing=14, run_spacing=6)], spacing=0, tight=True), width=width)

    def _detail(self, width: float) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        detail = component_detail(self.component, session.result, session.current_combination(), fmt)
        if detail.message:
            return hint(detail.message, C.wa)
        io = ft.Row([ft.Container(self._state_card("入口", detail.inlet), expand=1),
                     ft.Container(txt("→", 18, C.mu), width=24, alignment=ft.Alignment.CENTER),
                     ft.Container(self._state_card("出口", detail.outlet), expand=1)], spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.START)
        columns = max(1, int((width + 8) // 148))
        item_w = (width - (columns - 1) * 8) / columns
        cells = [self._derived_item(it, width if it.wide else item_w) for it in detail.derived]
        if detail.pressure_bar:
            cells.append(self._sbar(detail, width))
        return ft.Column([ft.Container(io, margin=ft.Margin.only(top=12)),
                          ft.Container(ft.Row(cells, wrap=True, spacing=8, run_spacing=8), margin=ft.Margin.only(top=10))],
                         spacing=0, tight=True)

    def _components_card(self) -> ft.Control:
        left, _ = self._widths()
        return card("四大元件與管路", self._component_bar(), self._loop(left), self._detail(left),
                    sub="流向：壓縮機 → 冷凝器 → " + ("膨脹閥 → 細管" if self._outdoor else "液管 → 膨脹閥") + " → 蒸發器 → 吸氣管")

    # ----- 熱力圖 -----
    def _chart_hint(self, current, baseline, zoom: str) -> str:
        fmt = self.ctx.fmt
        if zoom:
            name, first, last, _out = component_io(self._outdoor)[zoom]
            tail = ZOOM_HINTS.get("thin" if self._outdoor and zoom == "liquid" else zoom, "")
            note = ("6、7 位於兩相區。" if self._outdoor else "4、5 位於過冷液區。") if zoom == "liquid" else "8、1 位於過熱蒸氣區。"
            return (f"已放大{name}這一段（狀態 {first} → {last}），座標改為線性。"
                    f"{tail if self.baseline else ''}{note}選其他元件回到整個循環。")
        if self.kind != "ph":
            *_, low, high = baseline_gap(current, baseline)
            return (f"紅色虛線是無管路基準，與目前案例的管端壓差比例為 {low:.1f}～{high:.1f}%，選{self._thin}或吸氣管看放大。"
                    if self.baseline else "整個循環。")
        body = ""
        if self.baseline:
            pe, p1, pc, p5, low, high = baseline_gap(current, baseline)
            body = (f"紅色虛線是無管路基準，與目前案例的管端壓差比例為 {low:.1f}～{high:.1f}%"
                    f"（蒸發 {fmt.absolute_pressure(pe)} vs 吸氣 {fmt.absolute_pressure(p1)}、{'蒸發' if self._outdoor else '冷凝'} "
                    f"{fmt.absolute_pressure(pc)} vs {'膨脹閥出口' if self._outdoor else '液管出口'} {fmt.absolute_pressure(p5)}），"
                    f"選{self._thin}或吸氣管看放大。")
        else:
            body = "整個循環，P 為絕對壓力對數軸。"
        return body + "淺藍底是過冷液區（飽和液線左側）。"

    def _chart_card(self, combo) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        if not isinstance(combo, ValidCombination):
            return card("P-h／T-s 圖", hint("目前管徑組合沒有有效循環：不畫封閉循環，也不補假狀態。請到「管路配置與選型」換管徑。"))
        data = self.ctx.services.diagram_data(session.result, session.selection.liquid_size_id, session.selection.suction_size_id)
        if data is None:
            return card("P-h／T-s 圖", hint("（圖表暫時無法產生）"))
        dome, current, baseline = data
        _, right = self._widths()
        factor, label = fmt.pressure_axis()
        zoom = self.component if self.component in ZOOMABLE and not self.point else ""
        scene = thermo_scene(dome, current, baseline, mode=self.kind, width=right, height=CHART_HEIGHT,
                             component=self.component, point=self.point, with_baseline=self.baseline,
                             p_factor=factor, p_label=label)

        def pick_kind(value: str) -> None:
            self.kind = value
            self._redraw()

        def pick_base(value: str) -> None:
            self.baseline = value == "1"
            self._redraw()

        controls = ft.Row([seg((("ph", "P-h"), ("ts", "T-s")), self.kind, pick_kind, True),
                           seg((("1", "疊上無管路基準"), ("0", "只看目前案例")), "1" if self.baseline else "0", pick_base, True)],
                          spacing=8, wrap=True)
        legend = [legend_item("目前案例（含管路）", C.pr), legend_item("節流（等焓）", C.pr, "dashed")]
        if self.baseline:
            legend.append(legend_item("無管路基準", C.hi, "dashed"))
        legend += [legend_item("飽和線", C.mu), legend_item("蒸發／冷凝飽和壓力" if self.kind == "ph" else "蒸發／冷凝溫度", C.mu, "dotted")]
        chips = ft.Row([txt("狀態點", 12, C.mu), pill("元件", not self.point, lambda _e: self._pick_point("")),
                        *[pill(k, k == self.point, lambda _e, v=k: self._pick_point(v)) for k in (OUTDOOR_POINT_KEYS if self._outdoor else POINT_KEYS)]],
                       spacing=6, run_spacing=6, wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        return card("P-h／T-s 圖", ft.Container(hint(self._chart_hint(current, baseline, zoom)), margin=ft.Margin.only(bottom=6)),
                    render_scene(scene), ft.Container(ft.Row(legend, wrap=True, spacing=14, run_spacing=6),
                                                      margin=ft.Margin.only(top=6)),
                    ft.Container(chips, margin=ft.Margin.only(top=6)), right=controls)

    # ----- 八個狀態點 -----
    def _states_card(self, combo) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        if not isinstance(combo, ValidCombination):
            return card("八個狀態點", hint("沒有有效循環：不顯示狀態點。"))
        keep = set(self.point.split(",")) if self.point else set(component_io(self._outdoor)[self.component][1:3])
        rows = state_rows(combo.cycle, fmt, session.result.conditions, combo)
        keys = OUTDOOR_POINT_KEYS if self._outdoor else POINT_KEYS
        same = ("3", "5") if self._outdoor else ("3", "7")
        body = []
        for r in rows:
            where = ft.Column([rich(r[1], ds.TABLE, C.ink), rich(r[10], 11, C.mu)], spacing=0, tight=True)
            num_only = [split_unit(v)[0] if i < 5 else v for i, v in enumerate(r[2:7])]
            body.append([badge(r[0], r[0] in same), where, *num_only, r[7], r[8], r[9]])
        cols = list(STATE_COLS)
        for index, base in ((3, "溫度"), (4, "比焓"), (5, "比熵"), (6, "密度")):
            unit = split_unit(rows[0][index])[1] if rows else ""
            cols[index] = Col(f"{base}（{unit}）" if unit else base, cols[index].flex, cols[index].left)
        cols[2] = Col(f"壓力（{fmt.pressure_axis()[1]}）", 1.9)
        on = {i for i, r in enumerate(rows) if r[0] in keep}
        dim = {i for i, r in enumerate(rows) if r[0] in same}
        return card("八個狀態點", table(cols, body, on, dim, lambda i: self._pick_point(
            next(key for key in keys if rows[i][0] in key.split(",")))),
            sub=f"2≡3、{'4≡5' if self._outdoor else '6≡7'}（簡化重合，淡色列）；2、3 為等熵壓縮出口。點一列可在圖上標出。")

    def render(self) -> ft.Control:
        """建立面板（元件詳情、熱力圖、狀態點表）。

回傳：
    控制項。"""
        self.host.content = self._body()
        return self.host

    def _body(self) -> ft.Control:
        combo = self.ctx.session.current_combination()
        top = ft.Row([ft.Container(self._components_card(), expand=5), ft.Container(self._chart_card(combo), expand=7)],
                     spacing=ds.GRID_GAP, vertical_alignment=ft.CrossAxisAlignment.START)
        return ft.Column([top, self._states_card(combo)], spacing=ds.VIEW_GAP, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
