"""性能與沿程分析：目前組合的壓降瀑布、回油評估、沿程剖面（可切換指標）與敏感度掃描。"""

from __future__ import annotations

import base64

import flet as ft

from application.engineering.piping_design.presentation import (
    failure_message, oil_rows, pressure_waterfall, sci_or_zero, size_label,
)
from domain.engineering.piping_design.results import ValidCombination

from ...theme import TOKENS
from ..engineering.collapsible import collapsible_card
from ..engineering.widgets import PagedTable, caption, chips, panel, text
from .context import PipingTab
from .tab_sweep import SweepPanel

LANE_WIDTH = 220
BAR_COLORS = {"friction": "primary", "elbow": "info", "static": "warning", "total": "text_primary"}
PROFILE_METRICS = (("pressure", "壓力"), ("margin", "過冷／過熱度"), ("velocity", "流速"), ("temperature", "溫度"))


class AnalysisTab(PipingTab):
    """性能與沿程分析任務區。"""

    key = "ana"
    label = "性能與沿程分析"

    def __init__(self, ctx) -> None:
        """建立。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        super().__init__(ctx)
        self.sweep = SweepPanel(ctx)
        self.which = "suction"
        self.metric = "pressure"

    # ----- 管別選擇卡 -----
    def _pipe_card(self, role: str, combo: ValidCombination) -> ft.Control:
        fmt = self.ctx.fmt
        line = combo.liquid if role == "liquid" else combo.suction
        name = "液管" if role == "liquid" else "吸氣管"
        margin = "最低過冷度" if role == "liquid" else "最低過熱度"
        on = self.which == role

        def pick(_e) -> None:
            self.which = role
            self.ctx.refresh()

        body = ft.Column([
            ft.Row([text(name, size=TOKENS.body, weight=ft.FontWeight.W_600, selectable=False),
                    caption(f"{size_label(line.tube.size_id)}・ID {fmt.diameter(line.tube.inner_diameter_m)}")], spacing=8),
            ft.Row([text(f"總壓降：{fmt.pressure_difference(line.dp_total_pa, 2)}", size=TOKENS.caption, selectable=False),
                    text(f"{margin}：{fmt.delta_t(line.min_margin_k)} @ {fmt.length(line.min_margin_position_m)}",
                         size=TOKENS.caption, selectable=False),
                    text(f"最大流速：{fmt.velocity(line.max_velocity_m_s)}", size=TOKENS.caption, selectable=False)],
                   spacing=TOKENS.spacing_md, wrap=True)], spacing=4)
        return ft.Container(body, expand=1, padding=TOKENS.spacing_sm, ink=True, on_click=pick,
                            bgcolor=TOKENS.primary_soft if on else TOKENS.surface,
                            border=ft.Border.all(2 if on else 1, TOKENS.primary if on else TOKENS.border),
                            border_radius=ft.BorderRadius.all(TOKENS.radius_sm))

    # ----- 壓降瀑布 -----
    def _waterfall(self, line) -> ft.Control:
        rows: list[ft.Control] = []
        for bar in pressure_waterfall(line, self.ctx.fmt):
            lead = round(bar.start * LANE_WIDTH)
            width = max(3, round((bar.end - bar.start) * LANE_WIDTH))
            color = getattr(TOKENS, BAR_COLORS[bar.kind])
            label = ft.Column([text(bar.label, size=TOKENS.caption, weight=ft.FontWeight.W_600 if bar.kind == "total" else None),
                               *([caption(bar.note)] if bar.note else [])], spacing=0)
            lane = ft.Row([ft.Container(width=lead), ft.Container(width=width, height=14, bgcolor=color,
                                                                 border_radius=ft.BorderRadius.all(2))], spacing=0)
            rows.append(ft.Row([ft.Container(label, width=190), ft.Container(lane, width=LANE_WIDTH + 6),
                                text(bar.value_text, size=TOKENS.caption, weight=ft.FontWeight.W_600)],
                               vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=TOKENS.spacing_sm))
        return ft.Column(rows, spacing=TOKENS.spacing_xs)

    def _line_panel(self, role: str, combo: ValidCombination) -> ft.Control:
        fmt = self.ctx.fmt
        line = combo.liquid if role == "liquid" else combo.suction
        name = "液管" if role == "liquid" else "吸氣管"
        sections = [[("水平段" if v.section == "horizontal" else "垂直段"), fmt.length(v.length_m),
                     f"{fmt.velocity(v.min_m_s)}–{fmt.velocity(v.max_m_s)}"] for v in line.section_velocities]
        parts: list[ft.Control] = [self._waterfall(line), text("區段", weight=ft.FontWeight.W_600),
                                   PagedTable(["區段", "長度", "流速範圍"], sections, [110, 100, 200])]
        if role == "liquid":
            parts.append(caption("液管只做閃蒸檢查，不做回油評估。"))
        elif line.oil_return is not None:
            parts.append(text("回油評估（只在吸氣上升段）", weight=ft.FontWeight.W_600))
            if not line.oil_return.applicable:
                parts.append(ft.Container(caption(line.oil_return.reason if line.oil_return.reason.startswith("不適用") else "不適用：" + line.oil_return.reason, color=TOKENS.info),
                                          padding=TOKENS.spacing_sm, bgcolor=TOKENS.info_soft,
                                          border_radius=ft.BorderRadius.all(TOKENS.radius_sm)))
            parts.append(PagedTable(["項目", "內容"], oil_rows(line, fmt), [150, 400]))
            parts.append(caption("門檻為研究判定依據（主 7.62 m/s，敏感度 6.0 與 8.0 m/s），不代表實機回油合規。"))
        return panel(f"{name}壓降組成", *parts)

    # ----- 沿程剖面 -----
    def _figure(self, line, title: str) -> ft.Control:
        png = self.ctx.services.profile_png(line, title, metric=self.metric)
        if not png:
            return caption("（沿程圖暫時無法產生）")
        return ft.Image(src=base64.b64encode(png).decode("ascii"), width=640, height=336, fit=ft.BoxFit.CONTAIN)

    def _profile_table(self, line) -> ft.Control:
        fmt = self.ctx.fmt
        step = max(1, len(line.profile) // 20)
        rows = [[fmt.length(s.position_m), fmt.absolute_pressure(s.pressure_pa), fmt.temperature(s.temperature_k),
                 fmt.delta_t(s.margin_k), fmt.velocity(s.velocity_m_s), f"{s.reynolds:.0f}", f"{s.darcy_factor:.4f}"]
                for s in line.profile[::step]]
        return PagedTable(["位置", "壓力", "溫度", "過冷／過熱", "流速", "Re", "f"], rows, [90, 100, 100, 110, 110, 80, 80])

    def _profile_panel(self, combo: ValidCombination) -> ft.Control:
        suction = self.which == "suction"
        line = combo.suction if suction else combo.liquid
        name = "吸氣管" if suction else "液管"

        def pick(metric: str) -> None:
            self.metric = metric
            self.ctx.refresh()

        flow = "蒸發器出口 → 垂直段 → 水平段 → 壓縮機" if suction else "冷凝器出口 → 水平段 → 垂直段 → 膨脹閥"
        labels = tuple((k, ("過熱度" if suction else "過冷度") if k == "margin" else v) for k, v in PROFILE_METRICS)
        return panel(f"{name}沿程剖面", chips(labels, self.metric, pick), caption(f"流向：{flow}。虛線是水平／垂直交接點。"),
                     self._figure(line, f"{name}沿程"),
                     collapsible_card("展開沿程表格（約 20 點）", self._profile_table(line), section_key=f"ana-profile-{self.which}",
                                      open_sections=self.ctx.open_sections),
                     note="完整資料請至「案例與報告」匯出 CSV")

    def _diagnostic(self, combo) -> ft.Control:
        """無效組合的診斷：失效管別、原因，以及失效前的有效前綴取樣（沒有 COP 與下游狀態）。"""
        cause = combo.cause
        prefix = getattr(cause, "partial_profile", ())
        side = "液管" if combo.side == "liquid" else "吸氣管"
        if not prefix:
            return panel(f"{side}診斷", caption("失效前沒有可用的有效前綴（例如缺資料或入口即無效）。"))
        fmt = self.ctx.fmt
        rows = [[fmt.length(s.position_m), fmt.absolute_pressure(s.pressure_pa), fmt.temperature(s.temperature_k),
                 fmt.delta_t(s.margin_k), fmt.velocity(s.velocity_m_s), f"{s.reynolds:.0f}", f"{s.darcy_factor:.4f}"]
                for s in prefix[:: max(1, len(prefix) // 20)]]
        return panel(f"{side}診斷（失效前的有效前綴）",
                     PagedTable(["位置", "壓力", "溫度", "過冷／過熱", "流速", "Re", "f"], rows, [90, 100, 100, 110, 110, 80, 80]),
                     note="此組合沒有 COP、功與下游狀態；表格只列失效位置之前的有效區段")

    def _render_main(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        session, fmt = self.ctx.session, self.ctx.fmt
        combo = session.current_combination()
        if combo is None:
            return self.no_result()
        banner = self.stale_banner()
        if not isinstance(combo, ValidCombination):
            return ft.Column([*([banner] if banner else []), panel("目前管徑組合無法計算", caption(failure_message(combo, fmt))),
                              self._diagnostic(combo)], spacing=TOKENS.spacing_md)
        performance = combo.cycle.performance
        kpis = ft.Row([
            self.ctx.kpi("COP", fmt.number(performance.cop, 3), note=f"ΔCOP {fmt.percent(combo.delta_cop_percent)}", fill=True),
            self.ctx.kpi("能量平衡殘差 Qc − Qe − W", f"{sci_or_zero(performance.energy_balance_residual_w, 1e-6)} W",
                         note="✓ 封閉" if abs(performance.energy_balance_residual_w) < 1e-6 else "未封閉", fill=True),
            self.ctx.kpi("液管總壓降", fmt.pressure_difference(combo.liquid.dp_total_pa, 2), fill=True),
            self.ctx.kpi("吸氣管總壓降", fmt.pressure_difference(combo.suction.dp_total_pa, 2), fill=True)],
            spacing=TOKENS.spacing_sm)
        cards = ft.Row([self._pipe_card("liquid", combo), self._pipe_card("suction", combo)], spacing=TOKENS.spacing_sm)
        detail = ft.Row([ft.Container(self._line_panel(self.which, combo), expand=5),
                         ft.Container(self._profile_panel(combo), expand=7)],
                        vertical_alignment=ft.CrossAxisAlignment.START, spacing=TOKENS.spacing_md)
        return ft.Column([*([banner] if banner else []), kpis, cards, detail],
                         spacing=TOKENS.spacing_md, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    def render(self) -> ft.Control:
        """建立內容（掃描面板獨立於目前組合：即使組合無效也能掃描）。

回傳：
    控制項。"""
        return ft.Column([self._render_main(), self.sweep.render()], spacing=TOKENS.spacing_md,
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
