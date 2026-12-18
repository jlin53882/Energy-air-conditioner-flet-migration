"""管路配置與選型的圖表區：液管最低過冷度、吸氣管四圖與邊際效益、壓差分解、回油專項、管規與銅管剖面。

資料都來自應用層的 ``comparison``（全精度結果、已換算單位）；這裡只把 PNG 與表格排版，窄視窗自動換行。
"""

from __future__ import annotations

import base64

import flet as ft

from application.engineering.piping_design import comparison
from application.engineering.piping_design.presentation import OIL_REFERENCES, minimum_liquid_size, size_label
from domain.engineering.piping_design.results import LineSolution

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, caption, chips, panel, text

CHART_WIDTH = 530
CHART_HEIGHT = 331
BAR_MAX = 100  # 資料長條最長像素


def _image(png: bytes | None, width: int = CHART_WIDTH, height: int = CHART_HEIGHT) -> ft.Control:
    if png is None:
        return caption("（圖表暫時無法產生）")
    return ft.Image(src=base64.b64encode(png).decode("ascii"), width=width, height=height, fit=ft.BoxFit.CONTAIN)


def _grid(images: list[ft.Control]) -> ft.Control:
    return ft.Row(images, wrap=True, spacing=TOKENS.spacing_md, run_spacing=TOKENS.spacing_md)


def _data_bar(value: float, top: float, label: str) -> ft.Control:
    """表格內嵌資料長條（長度＝數值占最大值的比例）。"""
    share = 0.0 if top <= 0 else max(0.0, min(1.0, value / top))
    return ft.Row([ft.Container(width=max(2, round(share * BAR_MAX)), height=10, bgcolor=TOKENS.primary,
                                border_radius=ft.BorderRadius.all(2)),
                   text(label, size=TOKENS.caption, selectable=False)], spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER)


class ChartsSection:
    """圖表區（由 PipeTab 持有；狀態：壓差管別、回油參考流速）。"""

    def __init__(self, ctx) -> None:
        """建立。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        self.ctx = ctx
        self.dp_role = "suction"
        self.oil_ref = 7.62
        self.specs_open = False

    @property
    def _tag(self) -> str:
        return self.ctx.session.result_fingerprint or ""

    def liquid(self) -> ft.Control:
        """液管檢查：結論卡、最低過冷度圖與明細。"""
        session, fmt = self.ctx.session, self.ctx.fmt
        result = session.result
        smallest = minimum_liquid_size(result)
        if smallest is None:
            head = text("目前沒有液管尺寸能在整段維持過冷（或缺資料）；各尺寸原因見下圖與表。", weight=ft.FontWeight.W_600)
        else:
            line = result.liquid_lines[smallest]
            head = text(f"整段不閃蒸的最小液管尺寸：{size_label(smallest)}；沿程最低 SC {fmt.delta_t(line.min_margin_k)}，"
                        f"位置 {fmt.length(line.min_margin_position_m)}", weight=ft.FontWeight.W_600)
        values = [x.min_margin_k for x in result.liquid_lines.values() if isinstance(x, LineSolution)]
        top = max(values) if values else 1.0
        rows, previous = [], None
        for sid in result.liquid_lines:
            line = result.liquid_lines[sid]
            if isinstance(line, LineSolution):
                gain = "—" if previous is None else fmt.delta_t(line.min_margin_k - previous)
                rows.append([size_label(sid), _data_bar(line.min_margin_k, top, fmt.delta_t(line.min_margin_k)),
                             fmt.length(line.min_margin_position_m), fmt.pressure_difference(line.dp_total_pa, 2), "可計算", gain])
                previous = line.min_margin_k
            else:
                from application.engineering.piping_design.presentation import failure_message

                rows.append([size_label(sid), "—", "—", "—", failure_message(line, fmt), "—"])
        colors = [TOKENS.primary_soft if sid == session.selection.liquid_size_id else None for sid in result.liquid_lines]
        return panel("液管檢查：沿程最低過冷度", head, PagedTable(
            ["液管", "沿程最低 SC", "最低位置", "總壓差", "狀態", "較前一有效尺寸"], rows, [110, 230, 100, 110, 220, 120],
            row_bg=colors),
            note="只看液管本身是否全程維持過冷，僅依研究單相條件，不代表實機管路合規；不給「推薦」。長條＝SC 大小")

    def suction(self) -> ft.Control:
        """吸氣管並列比較四張圖（壓差分解可切吸氣管／液管）＋邊際效益表。"""
        session, fmt = self.ctx.session, self.ctx.fmt
        liquid_id = session.selection.liquid_size_id
        specs = comparison.suction_charts(session.result, liquid_id, fmt, self._tag)

        def pick(role: str) -> None:
            self.dp_role = role
            self.ctx.refresh()

        dp_spec = comparison.pressure_chart(session.result, self.dp_role, fmt, self._tag)
        cells = [_image(self.ctx.services.chart_png(specs[0])), _image(self.ctx.services.chart_png(specs[1])),
                 ft.Column([chips((("suction", "吸氣管"), ("liquid", "液管")), self.dp_role, pick),
                            _image(self.ctx.services.chart_png(dp_spec))], spacing=TOKENS.spacing_xs),
                 _image(self.ctx.services.chart_png(specs[3]))]
        marginal = PagedTable(["吸氣管", "比較基準", "COP 差", "相對改善"],
                              comparison.marginal_rows(session.result, liquid_id, fmt), [190, 190, 100, 100])
        return panel(f"吸氣管並列比較（液管固定 {size_label(liquid_id)}）", _grid(cells),
                     text("邊際效益（相鄰有效尺寸）", weight=ft.FontWeight.W_600), marginal,
                     note="同工況下有效液管尺寸不直接改變 COP，所以同一吸氣管欄的 COP 相同是模型特性；"
                          "最高 COP 只代表本工況有效候選中最高，不是推薦。壓差＝P_in − P_out，正值＝壓力下降、負值＝靜壓回升。")

    def oil(self) -> ft.Control:
        """回油專項：三張圖共用管徑軸，參考流速可切換（只換參考值，不重算）。"""
        session, fmt = self.ctx.session, self.ctx.fmt

        def pick(value: str) -> None:
            self.oil_ref = float(value)
            self.ctx.refresh()

        selector = chips(tuple((f"{v:g}", label) for v, label in OIL_REFERENCES), f"{self.oil_ref:g}", pick)
        specs = comparison.oil_charts(session.result, session.selection.liquid_size_id, self.oil_ref, fmt, self._tag)
        return panel("回油專項（吸氣上升段流速篩查）", selector, _grid([_image(self.ctx.services.chart_png(s)) for s in specs]),
                     note="需求比例＝上升管最低參考質量流率 ÷ 目前研究質量流率；僅作回油流速篩查，不代表實際最低壓縮機負載，"
                          "也不是回油保證。無上升段時為「不適用」，不是 0。")

    def specs(self) -> ft.Control:
        """管規表與同比例銅管剖面（可收合）。"""
        fmt = self.ctx.fmt
        table = PagedTable(["尺寸", "標稱外徑", "外徑", "壁厚", "內徑", "流通截面積", "狀態", "管材", "來源"],
                           comparison.spec_rows(fmt), [60, 80, 80, 80, 80, 100, 160, 130, 190])

        def toggle(_e) -> None:
            self.specs_open = not self.specs_open
            self.ctx.refresh()

        body: list[ft.Control] = [table]
        if self.specs_open:
            body.append(_image(self.ctx.services.sections_png(), 640, 231))
        from ..engineering.widgets import button

        return panel("管規（ASTM B280-23 Table 2 軟質盤管）", *body,
                     button("隱藏銅管剖面" if self.specs_open else "顯示銅管剖面（同比例）", toggle),
                     note="內徑 = 外徑 − 2×壁厚，為研究採用的標稱尺寸；不是耐壓或施工核准")
