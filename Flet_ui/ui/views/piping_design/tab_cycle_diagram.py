"""冷凍循環頁的四大元件圖與 P-h／T-s 熱力圖（共用同一份結果快照）。"""

from __future__ import annotations

import base64

import flet as ft

from application.engineering.piping_design.diagrams import COMPONENTS, component_rows
from application.engineering.piping_design.presentation import state_rows
from domain.engineering.piping_design.results import ValidCombination

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, caption, chips, panel, text

POINT_KEYS = ("1", "2,3", "4", "5", "6,7", "8")


class DiagramPanel:
    """元件示意、元件詳情與熱力圖（由 CycleTab 持有）。"""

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
        self.point = "1"

    def _flow(self) -> ft.Control:
        """壓縮機→冷凝器→液管→膨脹閥→蒸發器→吸氣管→壓縮機（可點選的示意；狀態點標在連接處）。"""
        labels = {"compressor": "壓縮機", "condenser": "冷凝器", "liquid": "液管", "valve": "膨脹閥",
                  "evaporator": "蒸發器", "suction": "吸氣管"}
        points = {"compressor": "2,3 →", "condenser": "4 →", "liquid": "5 →", "valve": "6,7 →", "evaporator": "8 →",
                  "suction": "1 →"}
        cells: list[ft.Control] = []
        for key, _label in COMPONENTS:
            active = key == self.component

            def pick(_e, k=key) -> None:
                self.component = k
                self.ctx.refresh()

            cells.append(ft.Container(
                ft.Column([text(labels[key], weight=ft.FontWeight.W_600,
                                color=ft.Colors.WHITE if active else TOKENS.text_primary),
                           caption(points[key])], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                width=110, height=58, alignment=ft.Alignment.CENTER, ink=True, on_click=pick,
                bgcolor=TOKENS.primary if active else TOKENS.surface_muted,
                border=ft.Border.all(1, TOKENS.border), border_radius=ft.BorderRadius.all(TOKENS.radius_sm)))
        return ft.Row(cells, wrap=True, spacing=TOKENS.spacing_sm, run_spacing=TOKENS.spacing_sm)

    def components(self) -> ft.Control:
        """四大元件與兩條管路。"""
        session, fmt = self.ctx.session, self.ctx.fmt
        rows = component_rows(self.component, session.result, session.current_combination(), fmt)
        return panel("四大元件與管路", self._flow(),
                     PagedTable(["項目", "數值"], rows, [220, 640]),
                     note="流向：壓縮機 → 冷凝器 → 液管 → 膨脹閥 → 蒸發器 → 吸氣管 → 壓縮機；箭頭旁為出口狀態點（2≡3、6≡7）。"
                          "無效管徑組合只顯示原因，不用無管路基準數值冒充。")

    def _point_table(self, combo: ValidCombination) -> ft.Control:
        keys = self.point.split(",")
        rows = [r for r in state_rows(combo.cycle, self.ctx.fmt, self.ctx.session.result.conditions, combo) if r[0] in keys]
        return PagedTable(["點", "位置", "壓力", "溫度", "比焓", "比熵", "密度", "相態", "乾度 x", "過熱／過冷", "來源"], rows,
                          [30, 170, 110, 90, 100, 120, 100, 120, 80, 110, 240])

    def diagrams(self) -> ft.Control:
        """P-h／T-s 圖。"""
        session = self.ctx.session
        combo = session.current_combination()
        if not isinstance(combo, ValidCombination):
            return panel("P-h／T-s 圖", caption("目前管徑組合沒有有效循環：不畫封閉循環，也不補假狀態。請到「管路配置與選型」換管徑。"))

        def pick_kind(value: str) -> None:
            self.kind = value
            self.ctx.refresh()

        def pick_point(value: str) -> None:
            self.point = value
            self.ctx.refresh()

        def toggle(value: str) -> None:
            self.baseline = value == "on"
            self.ctx.refresh()

        png = self.ctx.services.diagram_png(
            session.result, session.selection.liquid_size_id, session.selection.suction_size_id, self.kind,
            with_baseline=self.baseline, selected=self.point)
        image = caption("（圖表暫時無法產生）") if png is None else ft.Image(
            src=base64.b64encode(png).decode("ascii"), width=720, height=480, fit=ft.BoxFit.CONTAIN)
        controls = ft.Column([
            chips((("ph", "P-h 圖"), ("ts", "T-s 圖")), self.kind, pick_kind),
            chips((("on", "疊上無管路基準"), ("off", "只看目前案例")), "on" if self.baseline else "off", toggle),
            ft.Row([caption("狀態點"), chips(tuple((k, k) for k in POINT_KEYS), self.point, pick_point)], wrap=True),
        ], spacing=TOKENS.spacing_xs)
        return panel("P-h／T-s 圖", controls, image, self._point_table(combo),
                     note="飽和線與循環點都來自同一物性模型與同一結果快照；實線為算出的過程，虛線為端點示意。"
                          "P-h 為絕對壓力對數軸。")
