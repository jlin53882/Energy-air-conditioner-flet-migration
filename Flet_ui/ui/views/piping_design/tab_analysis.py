"""性能與沿程分析（版面照樣稿 t3.js）：KPI、管別選擇卡、壓降瀑布與回油評估、沿程剖面（可切指標）與敏感度掃描。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design import comparison
from application.engineering.piping_design.auto_liquid import dt_text, margin_reserve, performance_values, sizing_facts, sizing_limit, sizing_status
from application.engineering.piping_design.chart_scene import PROFILE_COLORS, profile_scene
from application.engineering.piping_design.presentation import (
    share_of, SECTION_LABELS, energy_closed, energy_tolerance_w, failure_message, line_name, oil_rows, pressure_waterfall, profile_ranges, sci_or_zero,
    side_name, size_label, thin_check,
)
from domain.engineering.piping_design.inputs import IndoorPosition
from domain.engineering.piping_design.results import ValidCombination

from . import spec as ds
from .context import PipingTab
from .kit import W5, box, callout, card, hint, kpi, kpi_row, seg, tag, txt
from .kit_table import Col, legend_item, scroll_table, table
from .scene_view import render_scene
from .spec import C
from .tab_sweep import SweepPanel
from .units import compact_size, split_unit

PROFILE = (("pressure", "壓力"), ("margin", ""), ("velocity", "流速"), ("temperature", "溫度"))
BAR = {"friction": C.pr, "elbow": C.lo, "static": C.wa, "acceleration": C.ok, "total": C.ink}
LABEL_W, VALUE_W, PROFILE_H = 150, 96, 280


def _margin(sample, fmt) -> str:
    """沿程表的過冷／過熱度；兩相細管改列乾度。"""
    return fmt.delta_t(sample.margin_k) if sample.quality is None else f"{sample.quality:.4f}"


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
        self.table_open = False

    def _widths(self) -> tuple[float, float]:
        total = self.ctx.content_width() - ds.GRID_GAP
        pad = 2 * (ds.CARD_PAD_X + 1)
        return total * 5 / 12 - pad, total * 7 / 12 - pad

    # ----- 管別選擇卡 -----
    def _pipe_card(self, role: str, combo: ValidCombination) -> ft.Control:
        fmt = self.ctx.fmt
        line = combo.liquid if role == "liquid" else combo.suction
        name = line_name(line)
        margin = "最低過冷度" if role == "liquid" else "最低過熱度"
        on = self.which == role

        def pick(_e) -> None:
            self.which = role
            self.ctx.refresh()

        def fact(label: str, value: str, tail: str = "") -> ft.Control:
            head, unit = split_unit(value)
            return ft.Row([txt(label, ds.TABLE, C.ink2), txt(head, ds.TABLE, C.ink, W5, mono=True), txt(f" {unit}{tail}", ds.TABLE, C.ink2)],
                          spacing=0, tight=True)

        check = (fact("占可用壓差：", *thin_check(line, self.ctx.fmt)[1:]) if line.two_phase else
                 fact(f"{margin}：", fmt.delta_t(line.min_margin_k), f" @ {fmt.length(line.min_margin_position_m)}"))
        facts = ft.Row([fact("總壓降：", fmt.pressure_difference(line.dp_total_pa, 2)),
                        check,
                        fact("最大流速：", fmt.velocity(line.max_velocity_m_s))], spacing=18, run_spacing=4, wrap=True)
        header = ft.Row([txt(name, ds.BODY, C.ink, W5, selectable=False),
                         tag(f"{compact_size(size_label(line.tube.size_id))}・ID {fmt.diameter(line.tube.inner_diameter_m)}")], spacing=8)
        session = self.ctx.session
        loss, limit = sizing_limit(line, session.result)
        header.controls.append(tag(*sizing_status(session, line, limit)))
        header.wrap = True
        details = [hint(v, C.ink2) for v in sizing_facts(line, limit, fmt)]
        if session.selection_is_manual:
            header.controls.append(tag("手動選擇"))
        if limit:
            used = share_of(loss, limit)
            details.insert(1, ft.ProgressBar(value=min(used, 1), color=C.ok if used <= 1 else C.wa if role == "liquid" else C.hi, bgcolor=C.bd, height=4))
        if role == "liquid" and not line.two_phase:
            details.append(hint(f"相對參考值的過冷裕量 {margin_reserve(line, fmt)}"))
        return box(ft.Column([header, facts, *details], spacing=4, tight=True), C.prs if on else C.sf, C.pr if on else C.bd, radius=8,
                   pad=(9 if on else 10, 13 if on else 14), bd_width=2 if on else 1, expand=1, on_click=pick)

    # ----- 壓降瀑布與回油 -----
    def _waterfall(self, line, lane: float) -> ft.Control:
        rows: list[ft.Control] = []
        for bar in pressure_waterfall(line, self.ctx.fmt):
            total = bar.kind == "total"
            label: list[ft.Control] = [txt(bar.label, ds.TABLE, C.ink, W5 if total else 400)]
            if bar.note:
                label.append(txt(bar.note, 11, C.mu))
            start, width = bar.start * lane, max(3.0, (bar.end - bar.start) * lane)
            track = ft.Container(ft.Stack([ft.Container(left=start, top=0, width=width, height=14, bgcolor=BAR[bar.kind],
                                                        border_radius=ft.BorderRadius.all(2))], height=14), width=lane, height=14,
                                 bgcolor=C.sf2, border_radius=ft.BorderRadius.all(2))
            rows.append(ft.Row([ft.Container(ft.Column(label, spacing=0, tight=True), width=LABEL_W), track,
                                ft.Container(txt(bar.value_text, ds.TABLE, C.ink, W5, mono=True, no_wrap=True), width=VALUE_W,
                                             alignment=ft.Alignment.CENTER_RIGHT)], spacing=8,
                               vertical_alignment=ft.CrossAxisAlignment.CENTER))
        return ft.Column(rows, spacing=8, tight=True)

    def _oil(self, line) -> list[ft.Control]:
        if line.role == "liquid":
            note = ("細管檢查總壓降占用多少膨脹閥壓差，不做回油評估。" if line.two_phase else "液管檢查過冷裕量與摩擦壓降，不做回油評估。")
            return [ft.Container(hint(note), margin=ft.Margin.only(top=8))]
        oil = line.oil_return
        out: list[ft.Control] = [ft.Container(txt("回油評估（只在吸氣上升段）", 13, C.ink, W5), margin=ft.Margin.only(top=12, bottom=4))]
        if oil is None:
            return out
        if not oil.applicable:
            reason = oil.reason if oil.reason.startswith("不適用") else "不適用：" + oil.reason
            out.append(callout("info", "i", txt(reason, 13, C.lo)))
        rows = oil_rows(line, self.ctx.fmt)
        out.append(ft.Container(table((Col("項目", 1.4, True), Col("內容", 3, True)), rows), margin=ft.Margin.only(top=6)))
        out.append(ft.Container(hint("門檻為研究判定依據（主 7.62 m/s，敏感度 6.0 與 8.0 m/s），部分負載流速可能降低，仍須核對實機回油條件。"), margin=ft.Margin.only(top=8)))
        return out

    def _line_card(self, role: str, combo: ValidCombination) -> ft.Control:
        fmt = self.ctx.fmt
        line = combo.liquid if role == "liquid" else combo.suction
        name = line_name(line)
        left, _ = self._widths()
        lane = left - LABEL_W - VALUE_W - 16
        sections = [[SECTION_LABELS[v.section], fmt.length(v.length_m),
                     f"{fmt.velocity(v.min_m_s)}–{fmt.velocity(v.max_m_s)}"] for v in line.section_velocities]
        body: list[ft.Control] = [self._waterfall(line, lane),
                                  ft.Container(txt("區段", 13, C.ink, W5), margin=ft.Margin.only(top=12, bottom=4)),
                                  table((Col("區段", 1.4, True), Col("長度", 1), Col("流速範圍", 1.6)), sections),
                                  *self._oil(line)]
        return card(f"{name}壓降組成", *body, sub=f"{compact_size(size_label(line.tube.size_id))}，ID {fmt.diameter(line.tube.inner_diameter_m)}")

    # ----- 沿程剖面 -----
    def _profile_scene(self, line, role: str, width: float):
        fmt = self.ctx.fmt
        spec = comparison.profile_spec(line, self.metric, role, fmt)
        sections = line.section_velocities
        lengths = [fmt.length_value(v.length_m)[0] for v in sections]
        total = spec.xs[-1] if spec.xs else sum(lengths)
        joint = lengths[0] if len(sections) > 1 else total
        above = self.ctx.session.conditions.indoor_position == IndoorPosition.ABOVE
        show_min = role == "liquid" and self.metric == "margin" and not line.two_phase
        decimals = 1 if self.metric == "pressure" else 2
        if self.ctx.session.conditions.route:
            spans = [(SECTION_LABELS[name], fmt.length_value(a)[0], fmt.length_value(b)[0], name != "horizontal")
                     for name, a, b in profile_ranges(line)]
            shade = max(((a, b) for _n, a, b, vertical in spans if vertical), key=lambda s: s[1] - s[0], default=(0.0, 0.0))
            wide = [(name, (a + b) / 2) for name, a, b, _v in spans if (b - a) * 8 > total]  # 太短的段不標字，避免重疊
            return profile_scene(spec, width, PROFILE_H, shade=shade, joint=total, labels=wide, total=total, show_min=show_min,
                                 y_decimals=decimals)
        ranges, start = [], 0.0
        for section, length in zip(sections, lengths, strict=True):
            vertical = section.section != "horizontal"
            direction = ("上升" if above else "下降") if role == "liquid" else ("下降" if above else "上升")
            ranges.append(((f"垂直段（{direction}）" if vertical else "水平段"), start, start + length, vertical))
            start += length
        shade = next(((a, b) for _n, a, b, vertical in ranges if vertical), (0.0, 0.0))
        labels = [(name, (a + b) / 2) for name, a, b, _v in ranges]
        return profile_scene(spec, width, PROFILE_H, shade=shade, joint=joint, labels=labels, total=total,
                             show_min=show_min, y_decimals=decimals)

    def _profile_table(self, line) -> ft.Control:
        fmt = self.ctx.fmt
        step = max(1, len(line.profile) // 20)
        rows = [[fmt.length(s.position_m), fmt.absolute_pressure(s.pressure_pa), fmt.temperature(s.temperature_k),
                 _margin(s, fmt), fmt.velocity(s.velocity_m_s), f"{s.reynolds:.0f}", f"{s.darcy_factor:.4f}"]
                for s in (*line.profile[:-1:step], line.profile[-1])]
        suction = self.which == "suction"
        cols = (Col("位置", 1), Col("壓力", 1.4), Col("溫度", 1), Col("過熱" if suction else "乾度 x" if line.two_phase else "過冷", 1), Col("流速", 1), Col("Re", 1), Col("f", 1))
        return scroll_table(cols, rows, self._widths()[1], 840)

    def _profile_card(self, combo: ValidCombination) -> ft.Control:
        role = self.which
        line = combo.suction if role == "suction" else combo.liquid
        name = line_name(line)
        _, right = self._widths()

        def pick(metric: str) -> None:
            self.metric = metric
            self.ctx.refresh()

        def toggle(_e) -> None:
            self.table_open = not self.table_open
            self.ctx.refresh()

        items = tuple((k, label or ("過熱度" if role == "suction" else "乾度" if line.two_phase else "過冷度")) for k, label in PROFILE)
        extra = (("cumulative", "累計壓差"), *(() if line.two_phase else (("equivalent", "等效 ΔTsat"),)), ("density", "密度"),
                 ("reynolds", "Re"), ("darcy", "f"))
        if self.metric == "equivalent" and line.two_phase:
            self.metric = "pressure"
        spec = comparison.profile_spec(line, self.metric, role, self.ctx.fmt)
        legend = [legend_item(s.name, getattr(C, color)) for s, color in zip(spec.series, PROFILE_COLORS)]
        flow = "蒸發器出口 → 垂直段 → 水平段 → 壓縮機" if role == "suction" else (
            "膨脹閥 → 水平段 → 垂直段 → 蒸發器入口" if line.two_phase else "冷凝器出口 → 水平段 → 垂直段 → 膨脹閥")
        summary = ft.Container(ft.Row([txt("−" if self.table_open else "+", 12, C.mu),
                                       txt("收合沿程表格" if self.table_open else "展開沿程表格（完整資料可匯出 CSV）", ds.TABLE, C.ink2)], spacing=6),
                               padding=ft.Padding.symmetric(vertical=8), on_click=toggle, margin=ft.Margin.only(top=6))
        body = [ft.Row([seg(items, self.metric, pick, small=True), seg(extra, self.metric, pick, small=True)], wrap=True),
                hint(f"流向：{flow}。垂直段以底色標示，交接處為垂直虛線。"),
                *([ft.Row(legend, wrap=True)] if len(legend) > 1 else []),
                render_scene(self._profile_scene(line, role, right))]
        if self.metric == "equivalent":
            body.append(hint("從入口累計直管與彎頭損失，排除高差。× 表示無法換算。"))
        if self.metric == "temperature":
            body.append(hint("兩相區內冷媒溫度就是飽和溫度，兩線重合；沿程溫度隨壓力下降。" if line.two_phase else
                             "當地 Tsat 依實際壓力換算，包含高差。兩線之差為過冷度或過熱度。"))
        body.append(summary)
        if self.table_open:
            body.append(self._profile_table(line))
        return card("沿程剖面", *body, sub=name)

    def _diagnostic(self, combo) -> ft.Control:
        """無效組合的診斷：失效管別、原因，以及失效前的有效前綴取樣（沒有 COP 與下游狀態）。"""
        prefix = getattr(combo.cause, "partial_profile", ())
        side = side_name(combo)
        if not prefix:
            return card(f"{side}診斷", hint("失效前沒有可用的有效前綴（例如缺資料或入口即無效）。"))
        fmt = self.ctx.fmt
        rows = [[fmt.length(s.position_m), fmt.absolute_pressure(s.pressure_pa), fmt.temperature(s.temperature_k), _margin(s, fmt),
                 fmt.velocity(s.velocity_m_s), f"{s.reynolds:.0f}", f"{s.darcy_factor:.4f}"] for s in prefix[:: max(1, len(prefix) // 20)]]
        cols = (Col("位置", 1), Col("壓力", 1.4), Col("溫度", 1), Col("乾度 x" if prefix[0].quality is not None else "過冷／過熱", 1.2), Col("流速", 1), Col("Re", 1), Col("f", 1))
        return card(f"{side}診斷（失效前的有效前綴）", table(cols, rows), sub="此組合沒有 COP、功與下游狀態；表格只列失效位置之前的有效區段。")

    def _render_main(self) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        combo = session.current_combination()
        if combo is None:
            return self.no_result()
        banner = self.stale_banner()
        if not isinstance(combo, ValidCombination):
            return ft.Column([*([banner] if banner else []), card("目前管徑組合無法計算", hint(failure_message(combo, fmt), C.er)),
                              self._diagnostic(combo)], spacing=ds.VIEW_GAP)
        performance = combo.cycle.performance
        baseline = session.result.baseline.cycle.performance.cop
        closed = energy_closed(performance.energy_balance_residual_w, max(performance.capacity_w, performance.compressor_power_w))
        note_main = f"無管路基準 {baseline:.3f}"
        residual = sci_or_zero(performance.energy_balance_residual_w, energy_tolerance_w(max(performance.capacity_w, performance.compressor_power_w)))
        power_delta, ratio = performance_values(combo, session.result, fmt)
        kpis = kpi_row(
            kpi("COP", fmt.number(performance.cop, 3), note=note_main, main=True),
            kpi("壓縮機理論功率", *split_unit(fmt.power(performance.compressor_power_w))),
            kpi("冷凍能力", *split_unit(fmt.power(performance.capacity_w))),
            kpi("壓縮比", ratio))
        losses = kpi_row(
            kpi("ΔCOP", fmt.percent(combo.delta_cop_percent), note="相對無管路"),
            kpi("ΔW", *split_unit(power_delta), note="相對無管路"),
            kpi("細管占可用壓差", thin_check(combo.liquid, fmt)[1], note="上限以日立機型校準") if combo.liquid.two_phase else
            kpi("液管摩擦等效 ΔTsat", *split_unit(dt_text(combo.liquid.profile[-1].friction_delta_t_k, fmt))),
            kpi("吸氣管摩擦等效 ΔTsat", *split_unit(dt_text(combo.suction.profile[-1].friction_delta_t_k, fmt))))
        quality = ft.ExpansionTile(title=txt("計算品質 · " + ("能量平衡封閉" if closed else "能量平衡未封閉"), 14,
                                             C.ok if closed else C.er),
                                   controls=[hint(f"管路求解完成。能量平衡殘差 Qc − Qe − W = {residual} W（容許 1 × 10⁻⁹ × 規模）")])
        cards = ft.Row([self._pipe_card("liquid", combo), self._pipe_card("suction", combo)], spacing=10,
                       vertical_alignment=ft.CrossAxisAlignment.START)
        detail = ft.Row([ft.Container(self._line_card(self.which, combo), expand=5), ft.Container(self._profile_card(combo), expand=7)],
                        spacing=ds.GRID_GAP, vertical_alignment=ft.CrossAxisAlignment.START)
        return ft.Column([*([banner] if banner else []), kpis, losses, cards, detail, quality], spacing=ds.VIEW_GAP,
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    def render(self) -> ft.Control:
        """建立內容（掃描面板獨立於目前組合：即使組合無效也能掃描）。

回傳：
    控制項。"""
        return ft.Column([self._render_main(), self.sweep.render()], spacing=ds.VIEW_GAP, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
