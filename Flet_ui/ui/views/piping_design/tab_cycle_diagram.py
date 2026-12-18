"""冷凍循環頁的元件詳情與 P-h／T-s 熱力圖（共用同一份結果快照）。

互動只更新本面板（不重建整個分頁）：選元件、換圖、換狀態點都在原地換內容。
"""

from __future__ import annotations

import base64

import flet as ft

from application.engineering.piping_design.component_detail import COMPONENT_IO, ORDER, ComponentDetail, component_detail
from application.engineering.piping_design.presentation import state_rows
from domain.engineering.piping_design.results import ValidCombination

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, caption, chips, text

POINT_KEYS = ("1", "2,3", "4", "5", "6,7", "8")
BAR_COLORS = (TOKENS.primary, "#4F8FB0", TOKENS.warning)
CHART_WIDTH = 960
BAR_RESOLUTION = 1_000  # 壓降長條的比例解析度（Row 內的 expand 權重）
ZOOM_HINTS = {
    "liquid": "飽和液線在右側圖外：4、5 都在它左邊，屬於過冷液。紅色虛線是無管路基準：4 直接在冷凝壓力進膨脹閥，不經液管壓降。",
    "suction": "紅色虛線是無管路基準：壓縮機直接從 8 吸氣，沒有吸氣管壓降，所以壓縮線從 8 出發；主色線先降到 1 才壓縮。",
}


def _card_style(active: bool) -> ft.ButtonStyle:
    """元件按鈕：選中時淺綠底、深青外框、文字維持深色（深底看不到副標的問題）。"""
    return ft.ButtonStyle(
        color=TOKENS.text_primary, bgcolor=TOKENS.primary_soft if active else TOKENS.surface,
        side=ft.BorderSide(2 if active else 1, TOKENS.primary if active else TOKENS.border_strong),
        shape=ft.RoundedRectangleBorder(radius=TOKENS.radius_sm), padding=ft.Padding.symmetric(horizontal=14, vertical=8))


class DiagramPanel:
    """元件按鈕列、元件詳情、熱力圖與八狀態點表（由 CycleTab 持有）。"""

    def __init__(self, ctx) -> None:
        """建立。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        self.ctx = ctx
        self.component = "compressor"
        self.kind = "ph"
        self.baseline = True
        self.point = ""
        self.host = ft.Container()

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

    # ----- 元件詳情 -----
    def _component_bar(self) -> ft.Control:
        buttons = []
        for key in ORDER:
            name, _a, _b, out = COMPONENT_IO[key]
            active = key == self.component and not self.point
            buttons.append(ft.Button(
                # 按鈕內的文字不可選取：可選取文字會吞掉點擊，造成按了沒反應
                content=ft.Column([text(name, weight=ft.FontWeight.W_600, color=TOKENS.text_primary, selectable=False),
                                   text(f"出口 {out}", size=TOKENS.caption, color=TOKENS.text_secondary, selectable=False)],
                                  spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                style=_card_style(active), on_click=lambda _e, k=key: self._pick_component(k), height=56, width=112))
        return ft.Row(buttons, wrap=True, spacing=TOKENS.spacing_xs, run_spacing=TOKENS.spacing_xs)

    @staticmethod
    def _kv(label: str, value: str, unit: str, bold: bool = False) -> ft.Control:
        return ft.Row([ft.Container(caption(label), width=24),
                       text(value, size=TOKENS.body, weight=ft.FontWeight.W_600 if bold else None),
                       caption(unit)], spacing=TOKENS.spacing_xs, vertical_alignment=ft.CrossAxisAlignment.END)

    def _state_card(self, title: str, card) -> ft.Control:
        head = ft.Row([ft.Container(text(card.number, size=TOKENS.caption, weight=ft.FontWeight.W_700,
                                         color=ft.Colors.WHITE), bgcolor=TOKENS.primary, padding=ft.Padding.symmetric(
                                             horizontal=7, vertical=1), border_radius=ft.BorderRadius.all(10)),
                       text(f"{title}・{card.position}", size=TOKENS.caption, weight=ft.FontWeight.W_600)],
                      spacing=TOKENS.spacing_xs)
        rows = [self._kv(sym, value, unit) for sym, value, unit in card.rows]
        return ft.Container(ft.Column([head, *rows], spacing=3), padding=TOKENS.spacing_sm, expand=True,
                            bgcolor=TOKENS.surface_variant, border=ft.Border.all(1, TOKENS.border),
                            border_radius=ft.BorderRadius.all(TOKENS.radius_sm))

    @staticmethod
    def _derived(detail: ComponentDetail) -> ft.Control:
        cells: list[ft.Control] = []
        for item in detail.derived:
            if item.tag:
                value: ft.Control = ft.Container(
                    text(item.value, size=TOKENS.caption, weight=ft.FontWeight.W_600,
                         color=TOKENS.success if item.tag == "ok" else TOKENS.text_secondary),
                    bgcolor=TOKENS.success_soft if item.tag == "ok" else TOKENS.surface_muted,
                    padding=ft.Padding.symmetric(horizontal=8, vertical=2), border_radius=ft.BorderRadius.all(10))
            else:
                value = ft.Row([text(item.value, size=TOKENS.body, weight=ft.FontWeight.W_600), caption(item.unit)],
                               spacing=4, vertical_alignment=ft.CrossAxisAlignment.END, wrap=True)
            parts = [caption(item.label), value, *([caption(item.note)] if item.note else [])]
            cells.append(ft.Container(ft.Column(parts, spacing=2), padding=TOKENS.spacing_sm,
                                      width=680 if item.wide else 220, border=ft.Border.all(1, TOKENS.border),
                                      border_radius=ft.BorderRadius.all(TOKENS.radius_sm), bgcolor=TOKENS.surface,
                                      ))
        return ft.Row(cells, wrap=True, spacing=TOKENS.spacing_xs, run_spacing=TOKENS.spacing_xs)

    @staticmethod
    def _pressure_bar(detail: ComponentDetail, fmt) -> ft.Control:
        total_abs = sum(abs(v) for _n, v in detail.pressure_bar) or 1.0
        segments, legend = [], []
        for index, (name, value) in enumerate(detail.pressure_bar):
            share = abs(value) / total_abs
            segments.append(ft.Container(
                text(name if share > 0.14 else "", size=TOKENS.caption, color=ft.Colors.WHITE), alignment=ft.Alignment.CENTER,
                expand=max(1, round(share * BAR_RESOLUTION)), height=24, bgcolor=BAR_COLORS[index % 3],
                opacity=0.65 if value < 0 else 1.0))
            legend.append(caption(f"■ {name} {fmt.pressure_difference(value, 2)}", color=BAR_COLORS[index % 3]))
        total = sum(v for _n, v in detail.pressure_bar)
        legend.append(caption(f"合計 {fmt.pressure_difference(total, 2)}"))
        return ft.Column([caption("壓降組成（帶號；靜壓負值＝壓力回升）"),
                          ft.Row(segments, spacing=1), ft.Row(legend, wrap=True, spacing=TOKENS.spacing_sm)], spacing=4)

    def _detail(self) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        detail = component_detail(self.component, session.result, session.current_combination(), fmt)
        if detail.message:
            return caption(detail.message, color=TOKENS.warning)
        io = ft.Row([self._state_card("入口", detail.inlet), caption("→"), self._state_card("出口", detail.outlet)],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=TOKENS.spacing_sm)
        parts = [io, self._derived(detail)]
        if detail.pressure_bar:
            parts.append(self._pressure_bar(detail, fmt))
        return ft.Column(parts, spacing=TOKENS.spacing_sm)

    def _components_card(self) -> ft.Control:
        return _card("四大元件與管路", "流向：壓縮機 → 冷凝器 → 液管 → 膨脹閥 → 蒸發器 → 吸氣管；2≡3、6≡7（簡化重合）",
                     self._component_bar(), self._detail())

    # ----- 熱力圖 -----
    def _chart_card(self, combo) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        if not isinstance(combo, ValidCombination):
            return _card("P-h／T-s 圖", "", caption("目前管徑組合沒有有效循環：不畫封閉循環，也不補假狀態。請到「管路配置與選型」換管徑。"))

        def pick_kind(value: str) -> None:
            self.kind = value
            self._redraw()

        def pick_base(value: str) -> None:
            self.baseline = value == "on"
            self._redraw()

        zoom = self.component if self.component in ("liquid", "suction") and not self.point else ""
        png = self.ctx.services.diagram_png(
            session.result, session.selection.liquid_size_id, session.selection.suction_size_id, self.kind,
            with_baseline=self.baseline, selected=self.point, zoom=zoom, p_axis=fmt.pressure_axis())
        if png is None:
            image: ft.Control = caption("（圖表暫時無法產生）")
        else:
            image = ft.Image(src=base64.b64encode(png).decode("ascii"), width=CHART_WIDTH, height=int(CHART_WIDTH * 5.6 / 9.6),
                             fit=ft.BoxFit.CONTAIN)
        if zoom:
            name = COMPONENT_IO[zoom][0]
            hint = (f"已放大「{name}」這一段（狀態 {COMPONENT_IO[zoom][1]} → {COMPONENT_IO[zoom][2]}），座標改為線性。"
                    f"{ZOOM_HINTS.get(zoom, '')}選其他元件回到整個循環。")
        else:
            hint = "整個循環；P 為絕對壓力（對數軸）。選元件或狀態點看放大。" if self.kind == "ph" else "整個循環。選元件或狀態點看放大。"
        controls = ft.Row([chips((("ph", "P-h"), ("ts", "T-s")), self.kind, pick_kind),
                           chips((("on", "疊上無管路基準"), ("off", "只看目前案例")), "on" if self.baseline else "off", pick_base)],
                          wrap=True, spacing=TOKENS.spacing_md)
        points = ft.Row([caption("狀態點"), *[ft.Button(
            content=k, style=_card_style(k == self.point), on_click=lambda _e, v=k: self._pick_point(v))
            for k in POINT_KEYS]], wrap=True, spacing=TOKENS.spacing_xs, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        return _card("P-h／T-s 圖", "飽和線與循環點取自同一物性模型與同一結果快照（CoolProp）", controls, caption(hint), image, points)

    # ----- 八個狀態點 -----
    def _states_card(self, combo) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        if not isinstance(combo, ValidCombination):
            return _card("八個狀態點", "", caption("沒有有效循環：不顯示狀態點。"))
        keep = set(self.point.split(",")) if self.point else set()
        rows = []
        for row in state_rows(combo.cycle, fmt, session.result.conditions, combo):
            rows.append(row)
        colors = [TOKENS.primary_soft if (row[0] in keep) else None for row in rows]
        compact = [[r[0], f"{r[1]}｜{r[10]}", r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9]] for r in rows]
        table = PagedTable(["點", "位置／來源", "壓力", "溫度", "比焓", "比熵", "密度", "相態", "乾度 x", "過熱／過冷"], compact,
                           [30, 230, 115, 85, 105, 125, 95, 90, 70, 100], row_colors=colors)
        return _card("八個狀態點", "2≡3、6≡7（簡化重合）；2、3 為等熵壓縮出口。選上方狀態點會標亮對應列", table)

    def render(self) -> ft.Control:
        """建立面板（元件詳情、熱力圖、狀態點表）。

回傳：
    控制項。"""
        self.host.content = self._body()
        return self.host

    def _body(self) -> ft.Control:
        combo = self.ctx.session.current_combination()
        return ft.Column([self._components_card(), self._chart_card(combo), self._states_card(combo)],
                         spacing=TOKENS.spacing_md, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


def _card(title: str, sub: str, *controls: ft.Control) -> ft.Container:
    head = ft.Row([text(title, size=16, weight=ft.FontWeight.W_600), *([caption(sub)] if sub else [])], wrap=True,
                  spacing=TOKENS.spacing_sm, vertical_alignment=ft.CrossAxisAlignment.CENTER)
    return ft.Container(ft.Column([head, *controls], spacing=TOKENS.spacing_sm, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                        padding=TOKENS.spacing_md, border=ft.Border.all(1, TOKENS.border),
                        border_radius=ft.BorderRadius.all(TOKENS.radius_sm), bgcolor=TOKENS.surface)
