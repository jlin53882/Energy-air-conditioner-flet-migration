"""性能與沿程分析：目前組合的壓降分解、回油評估、沿程剖面圖與取樣表。"""

from __future__ import annotations

import base64

import flet as ft

from application.engineering.piping_design.presentation import (
    failure_message, oil_rows, pressure_budget_rows, sci_or_zero, size_label,
)
from domain.engineering.piping_design.results import ValidCombination

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, caption, chips, panel, text
from .context import PipingTab
from .tab_sweep import SweepPanel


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

    def _line_panel(self, role: str, combo: ValidCombination) -> ft.Control:
        fmt = self.ctx.fmt
        line = combo.liquid if role == "liquid" else combo.suction
        name = "液管" if role == "liquid" else "吸氣管"
        margin = "最低過冷度" if role == "liquid" else "最低過熱度"
        head = ft.Row([
            self.ctx.kpi(f"{name}內徑", fmt.diameter(line.tube.inner_diameter_m), note=size_label(line.tube.size_id)),
            self.ctx.kpi("總壓降", fmt.pressure_difference(line.dp_total_pa, 2)),
            self.ctx.kpi(margin, fmt.delta_t(line.min_margin_k), note=f"位置 {fmt.length(line.min_margin_position_m)}"),
            self.ctx.kpi("最大流速", fmt.velocity(line.max_velocity_m_s))], wrap=True, spacing=TOKENS.spacing_sm)
        sections = [[("水平段" if v.section == "horizontal" else "垂直段"), fmt.length(v.length_m),
                     f"{fmt.velocity(v.min_m_s)}–{fmt.velocity(v.max_m_s)}"] for v in line.section_velocities]
        parts: list[ft.Control] = [head, PagedTable(["壓降項目", "數值"], pressure_budget_rows(line, fmt), [330, 130]),
                                   PagedTable(["區段", "長度", "流速範圍"], sections, [110, 100, 220])]
        if role == "suction" and line.oil_return is not None:
            parts.append(text("回油評估（只在吸氣上升段）", weight=ft.FontWeight.W_600))
            parts.append(PagedTable(["項目", "內容"], oil_rows(line, fmt), [190, 520]))
            parts.append(caption("門檻為研究判定依據（主 7.62 m/s，敏感度 6.0 與 8.0 m/s），不代表實機回油合規。"))
        return panel(name, *parts)

    def _figure(self, line, title: str) -> ft.Control:
        png = self.ctx.services.profile_png(line, title)
        if not png:
            return caption("（沿程圖暫時無法產生）")
        return ft.Image(src=base64.b64encode(png).decode("ascii"), width=640, fit=ft.BoxFit.CONTAIN)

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

    def _profile_table(self, line) -> ft.Control:
        fmt = self.ctx.fmt
        step = max(1, len(line.profile) // 20)
        rows = [[fmt.length(s.position_m), fmt.absolute_pressure(s.pressure_pa), fmt.temperature(s.temperature_k),
                 fmt.delta_t(s.margin_k), fmt.velocity(s.velocity_m_s), f"{s.reynolds:.0f}", f"{s.darcy_factor:.4f}"]
                for s in line.profile[::step]]
        return PagedTable(["位置", "壓力", "溫度", "過冷／過熱", "流速", "Re", "f"], rows, [90, 100, 100, 110, 110, 80, 80])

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

        def pick(which: str) -> None:
            self.which = which
            self.ctx.refresh()

        selector = chips((("suction", "吸氣管"), ("liquid", "液管")), self.which, pick)
        role_line = combo.suction if self.which == "suction" else combo.liquid
        title = f"{'吸氣管' if self.which == 'suction' else '液管'}沿程壓力與流速"
        return ft.Column([
            *([banner] if banner else []),
            ft.Row([self.ctx.kpi("COP", fmt.number(combo.cycle.performance.cop, 3), note=f"ΔCOP {fmt.percent(combo.delta_cop_percent)}"),
                    self.ctx.kpi("能量平衡殘差", f"{sci_or_zero(combo.cycle.performance.energy_balance_residual_w, 1e-6)} W", note="Qc − Qe − W")],
                   wrap=True, spacing=TOKENS.spacing_sm),
            selector, self._line_panel(self.which, combo),
            panel("沿程剖面", self._figure(role_line, title), self._profile_table(role_line),
                  note="表格約取 20 點；完整資料請至「案例與報告」匯出 CSV"),
        ], spacing=TOKENS.spacing_md, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    def render(self) -> ft.Control:
        """建立內容（掃描面板獨立於目前組合：即使組合無效也能掃描）。

回傳：
    控制項。"""
        return ft.Column([self._render_main(), self.sweep.render()], spacing=TOKENS.spacing_md,
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
