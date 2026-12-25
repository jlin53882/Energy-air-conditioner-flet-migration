"""暖房：輸入表單（併入「冷凍循環模型」的草稿）與三個任務區的暖房畫面。

暖房的管徑沿用目前選擇，要換管徑請在冷房檢視的 25 組矩陣套用；現場只有一組管子，冷暖共用。
"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design import comparison
from application.engineering.piping_design.chart_scene import PROFILE_COLORS, line_scene
from application.engineering.piping_design.heating_view import (
    HEATING_FIELDS, convert_heating, gas_rows, heating_form, heating_kpis, heating_notice, heating_state_rows, liquid_rows, parse_heating, shared_matrix, with_exact,
)
from application.engineering.piping_design.input_form import unit_of
from application.engineering.piping_design.presentation import line_name, size_label
from application.engineering.piping_design.thermo_scene import thermo_scene
from domain.engineering.piping_design.catalog import SIZE_IDS
from domain.engineering.piping_design.common import Metering
from domain.engineering.piping_design.heating import HeatingCombination
from domain.engineering.piping_design.inputs import HeatingDuty

from . import spec as ds
from .context import PipingTab
from .kit import button, callout, card, field, hint, kpi, kpi_row, seg, tag, txt
from .kit_table import Col, badge, legend_item, scroll_table, table
from .scene_view import render_scene
from .spec import C
from .units import compact_size, split_unit

METERINGS = ((Metering.OUTDOOR, "室外機"), (Metering.INDOOR, "室內機"))
SHARED = {"both": ("冷暖皆可", "ok"), "cooling": ("僅冷房", "w"), "heating": ("僅暖房", "w"), "none": ("不符合", "")}
METRICS = (("pressure", "壓力"), ("margin", "過冷／過熱度"), ("velocity", "流速"), ("temperature", "溫度"), ("cumulative", "累計壓差"))
VIEWS = (("", "整個循環"), ("suction", "熱氣管"), ("liquid", "細管"))
CHART_HEIGHT = 430
STATE_COLS = (Col("點", 0.5, True), Col("位置", 2.4, True), Col("壓力", 1.8), Col("溫度", 1.1), Col("比焓", 1.4), Col("比熵", 1.7),
              Col("相態", 1.1, True), Col("乾度 x", 0.9), Col("過熱／過冷", 1.2, True))


class HeatingForm:
    """暖房與膨脹閥位置的草稿（屬於 CycleTab）。"""

    def __init__(self, tab) -> None:
        self.tab = tab
        self.reset()

    def reset(self) -> None:
        """還原為已提交的條件。"""
        ctx = self.tab.ctx
        duty = ctx.session.conditions.heating
        self.active = duty is not None
        self.base = duty or HeatingDuty()
        self.values = heating_form(self.base, ctx.fmt.system)
        self.dirty: set[str] = set()
        self.exact: dict[str, float] = {}
        self.errors: dict[str, str] = {}

    @property
    def enabled(self) -> bool:
        """這份草稿會不會計算暖房。"""
        return self.active and self.tab.metering == Metering.OUTDOOR

    def convert(self, old, new) -> None:
        """切換顯示單位時換算草稿；無法解析的文字原樣保留。"""
        texts, self.exact = convert_heating(self.values, self.exact, self.dirty, old, new)
        self.values = {**heating_form(self.base, new), **texts}

    def parse(self) -> tuple[HeatingDuty | None, bool]:
        """草稿 → (暖房工況或 None, 是否有效)。"""
        self.errors = {}
        if not self.enabled:
            return None, True
        duty, self.errors = parse_heating(self.values, self.tab.ctx.fmt.system, with_exact(self.base, self.exact), self.dirty - set(self.exact))
        return duty, not self.errors

    def _set(self, key: str, value: str) -> None:
        self.values[key] = value
        self.dirty.add(key)
        self.exact.pop(key, None)
        self.errors.pop(key, None)
        self.tab._mark()

    def _toggle(self, value: str) -> None:
        if self.active != (value == "on"):
            self.active = value == "on"
            self.tab._mark()
            self.tab.ctx.refresh()

    def _pick_metering(self, value: str) -> None:
        if self.tab.metering != Metering(value):
            self.tab.metering = Metering(value)
            self.tab._mark()
            self.tab.ctx.refresh()

    def controls(self, half: float) -> list[ft.Control]:
        """膨脹閥位置、冷專／冷暖切換與暖房欄位。"""
        outdoor = self.tab.metering == Metering.OUTDOOR
        note = "細管裡是膨脹閥後的兩相冷媒；家用冷氣多屬這種" if outdoor else "細管裡是過冷液，須避免閃蒸"
        rows: list[ft.Control] = [
            ft.Row([txt("膨脹閥位置", 12, C.ink2), seg(tuple((m.value, label) for m, label in METERINGS), self.tab.metering.value, self._pick_metering),
                    hint(note)], spacing=10, wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)]
        if not outdoor:
            return [*rows, hint("暖房只支援膨脹閥在室外機；目前只計算冷房。")]
        rows.append(ft.Row([txt("機型", 12, C.ink2), seg((("on", "冷暖"), ("off", "冷專")), "on" if self.active else "off", self._toggle),
                            hint("冷暖機的管徑要冷房與暖房都通過" if self.active else "只計算冷房")], spacing=10, wrap=True,
                           vertical_alignment=ft.CrossAxisAlignment.CENTER))
        if self.active:
            columns = max(1, int((half + 10) // 128))
            width = (half - (columns - 1) * 10) / columns
            cells = []
            for spec in HEATING_FIELDS:
                error = self.errors.get(spec.key)
                entry = field(spec.label, self.values[spec.key], unit_of(spec, self.tab.ctx.fmt.system),
                              lambda value, key=spec.key: self._set(key, value), on_submit=self.tab.calculate)
                cells.append(ft.Container(ft.Column([entry, txt(error or spec.hint, 11, C.er if error else C.mu)], spacing=3, tight=True), width=width))
            rows.append(ft.Row(cells, wrap=True, spacing=10, run_spacing=10, vertical_alignment=ft.CrossAxisAlignment.START))
        return rows


class HeatingPanel(PipingTab):
    """「冷凍循環模型」「管路配置與選型」「性能與沿程分析」的暖房結果。"""

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.kind, self.zoom, self.line, self.metric = "ph", "", "gas", "pressure"

    def _pick(self, name: str):
        def pick(value: str) -> None:
            setattr(self, name, value)
            self.ctx.refresh()
        return pick

    @property
    def _sizes(self) -> tuple[str, str]:
        selection = self.ctx.session.selection
        return selection.liquid_size_id, selection.suction_size_id

    def render(self, key: str) -> ft.Control:  # type: ignore[override]
        """某任務區的暖房內容。"""
        result = self.ctx.session.result
        if result is None:
            return self.no_result()
        banner = None if key == "cycle" else self.stale_banner()
        parts: list[ft.Control] = [banner] if banner else []
        if result.heating is None:
            parts.append(card("尚無暖房結果", hint("上次計算時是冷專。請重新計算以取得暖房結果。"),
                              ft.Row([button("計算", lambda _e: self.ctx.calculate(), "pri")])))
        else:
            liquid_id, gas_id = self._sizes
            combo = result.heating.combinations[(liquid_id, gas_id)]
            kind, message = heating_notice(result.heating, liquid_id, gas_id, self.ctx.fmt)
            kind = "info" if kind == "ok" else kind
            title = f"暖房　細管 {compact_size(size_label(liquid_id))}／粗管 {compact_size(size_label(gas_id))}"
            parts += [txt(title, ds.H2, C.ink, ft.FontWeight.W_500),
                      callout(kind, {"er": "×", "w": "!", "info": "i"}[kind], txt(message, 13, {"er": C.er, "w": C.wa, "info": C.lo}[kind]))]
            parts += {"cycle": self._cycle, "pipe": self._pipe, "ana": self._analysis}[key](result, combo)
        return ft.Column(parts, spacing=ds.VIEW_GAP, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    # ----- 冷凍循環模型 -----
    def _cycle(self, result, combo) -> list[ft.Control]:
        if not isinstance(combo, HeatingCombination):
            return [hint("這組管徑沒有有效的暖房循環：不顯示 COP、功率與狀態點。")]
        fmt = self.ctx.fmt
        cards = [kpi(item.label, *split_unit(item.value), note=item.note, main=i == 0) for i, item in enumerate(heating_kpis(result.heating, combo, fmt))]
        rows = [[badge(r[0]), *r[1:9]] for r in heating_state_rows(result.heating, combo, fmt)]
        states = card("六個狀態點", scroll_table(STATE_COLS, rows, self.ctx.content_width() - 2 * (ds.CARD_PAD_X + 1), 1100),
                      sub="室內機是冷凝器，室外機是蒸發器，膨脹閥在室外機")
        return [kpi_row(*cards), self._chart(result), states,
                hint("不含除霜、四通閥與室外機內部管路壓降，也不含風量與熱交換能力。")]

    def _chart(self, result) -> ft.Control:
        data = self.ctx.services.heating_diagram_data(result, *self._sizes)
        if data is None:
            return card("P-h／T-s 圖", hint("（圖表暫時無法產生）"))
        dome, current, baseline = data
        factor, label = self.ctx.fmt.pressure_axis()
        scene = thermo_scene(dome, current, baseline, mode=self.kind, width=self.ctx.content_width() - 2 * (ds.CARD_PAD_X + 1), height=CHART_HEIGHT,
                             component=self.zoom or "compressor", point="" if self.zoom else "全部", with_baseline=True, p_factor=factor, p_label=label)
        picks = ft.Row([seg((("ph", "P-h"), ("ts", "T-s")), self.kind, self._pick("kind"), True), seg(VIEWS, self.zoom, self._pick("zoom"), True)],
                       spacing=8, wrap=True)
        legend = ft.Row([legend_item("暖房（含管路）", C.pr), legend_item("無管路基準", C.hi, "dashed"), legend_item("飽和線", C.mu)], wrap=True, spacing=14)
        return card("P-h／T-s 圖", render_scene(scene), legend, right=picks)

    # ----- 管路配置與選型 -----
    def _pipe(self, result, _combo) -> list[ft.Control]:
        fmt, study = self.ctx.fmt, result.heating
        liquid_id, gas_id = self._sizes
        width = self.ctx.content_width() - 2 * (ds.CARD_PAD_X + 1)
        thin = scroll_table((Col("細管", 1.6, True), Col("最低過冷", 1), Col("摩擦", 1.1), Col("流速", 1), Col("COP", 0.8), Col("判定", 1.6, True)),
                            liquid_rows(study, gas_id, fmt), width, 620, on={SIZE_IDS.index(liquid_id)})
        thick = scroll_table((Col("粗管", 1.6, True), Col("摩擦", 1.1), Col("流速", 1), Col("COP", 0.8), Col("增加功率", 1.1), Col("判定", 1.6, True)),
                             gas_rows(study, liquid_id, fmt), width, 620, on={SIZE_IDS.index(gas_id)})
        shared = [[size_label(size_id), *(tag(*SHARED[value]) for value in row)] for size_id, row in zip(SIZE_IDS, shared_matrix(result), strict=True)]
        grid = table((Col("細管＼粗管", 1.2, True), *(Col(size_label(s), 1, True) for s in SIZE_IDS)), shared, on={SIZE_IDS.index(liquid_id)})
        return [card("細管（過冷液）", thin, sub=f"粗管固定 {size_label(gas_id)}"),
                card("粗管（熱氣）", thick, sub=f"細管固定 {size_label(liquid_id)}"),
                card("冷暖共用檢查", grid, hint("現場只有一組管子，兩種模式都要通過。熱氣管的壓降與流速只提醒，不淘汰管徑。要換管徑，請切到冷房檢視，在 25 組矩陣套用。"))]

    # ----- 性能與沿程分析 -----
    def _analysis(self, _result, combo) -> list[ft.Control]:
        if not isinstance(combo, HeatingCombination):
            return [hint("這組管徑沒有有效的暖房循環：不顯示沿程資料。")]
        fmt = self.ctx.fmt
        gas = self.line == "gas"
        line = combo.gas if gas else combo.liquid
        spec = comparison.profile_spec(line, self.metric, "hot_gas" if gas else "liquid", fmt)
        width = self.ctx.content_width() - 2 * (ds.CARD_PAD_X + 1)
        rows = [[line_name(x), fmt.pressure_difference(x.dp_friction_pa, 2), fmt.pressure_difference(x.dp_elbows_pa, 2),
                 fmt.pressure_difference(x.dp_elevation_pa, 2), fmt.pressure_difference(x.dp_total_pa, 2), fmt.velocity(x.max_velocity_m_s),
                 fmt.delta_t(x.min_margin_k)] for x in (combo.gas, combo.liquid)]
        cols = (Col("管路", 1, True), Col("直管", 1), Col("彎頭", 1), Col("高差", 1), Col("總壓差", 1), Col("最高流速", 1), Col("最低過冷／過熱", 1.2))
        legend = [legend_item(s.name, getattr(C, color)) for s, color in zip(spec.series, PROFILE_COLORS)]
        return [card("兩管壓降組成", table(cols, rows), sub="高差為負值表示往下流、壓力回升"),
                card("沿程剖面", ft.Row([seg((("gas", "熱氣管"), ("liquid", "細管")), self.line, self._pick("line"), True),
                                         seg(METRICS, self.metric, self._pick("metric"), True)], spacing=8, wrap=True),
                     hint("流向：壓縮機 → 室外段 → 室內機" if gas else "流向：室內機 → 室外段 → 膨脹閥"),
                     *([ft.Row(legend, wrap=True)] if len(legend) > 1 else []),
                     render_scene(line_scene(spec, width, 300, PROFILE_COLORS, x_range=(0.0, spec.xs[-1]), margins={"r": 24})), sub=line_name(line))]
