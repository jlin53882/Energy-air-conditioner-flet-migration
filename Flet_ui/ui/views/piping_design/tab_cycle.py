"""冷凍循環模型：輸入表單、八狀態點與循環性能（含無管路基準）。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.input_form import FIELDS, parse_form, to_form, unit_of
from application.engineering.piping_design.presentation import DASH, failure_message, state_rows
from application.engineering.piping_design.session import JobState
from domain.engineering.piping_design.common import IndoorPosition, PipingDesignInputError
from domain.engineering.piping_design.results import ValidCombination

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, button, caption, kpi, panel, text
from .context import PipingTab

POSITIONS = ((IndoorPosition.ABOVE, "室內機在上"), (IndoorPosition.BELOW, "室內機在下"))


class CycleTab(PipingTab):
    """冷凍循環模型任務區。"""

    key = "cycle"
    label = "冷凍循環模型"

    def __init__(self, ctx) -> None:
        """建立（表單欄位保存在實例，重繪時保留使用者尚未套用的輸入）。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        super().__init__(ctx)
        self.values: dict[str, str] = {}
        self.errors: dict[str, str] = {}
        self.position = ctx.session.conditions.indoor_position
        self.system = ctx.fmt.system

    # ----- 表單 -----
    def _sync(self) -> None:
        """單位改變或條件被載入時，把表單重設為目前條件。"""
        if not self.values or self.system != self.ctx.fmt.system or not self.ctx.form_dirty:
            self.values = to_form(self.ctx.session.conditions, self.ctx.fmt.system)
            self.position = self.ctx.session.conditions.indoor_position
            self.system = self.ctx.fmt.system

    def _on_change(self, key: str, value: str) -> None:
        self.values[key] = value
        self.ctx.form_dirty.add(key)

    def apply(self, _event=None) -> bool:
        """解析表單並更新目前條件（不計算）。

回傳：
    是否成功。"""
        session = self.ctx.session
        parsed, errors = parse_form(self.values, self.ctx.fmt.system, session.conditions, self.position,
                                    frozenset(self.ctx.form_dirty) | self._position_dirty())
        self.errors = errors
        if parsed is None:
            self.ctx.refresh()
            return False
        session.set_conditions(parsed)
        self.ctx.form_dirty.clear()
        return True

    def _position_dirty(self) -> frozenset[str]:
        return frozenset({"vertical"}) if self.position != self.ctx.session.conditions.indoor_position else frozenset()

    def calculate(self, _event=None) -> None:
        """套用輸入並開始計算。"""
        if self.apply():
            try:
                self.ctx.request_run()
            except PipingDesignInputError as error:
                self.ctx.notify(str(error))

    def _field(self, spec) -> ft.Control:
        field = ft.TextField(
            label=f"{spec.label}（{unit_of(spec, self.ctx.fmt.system)}）", value=self.values.get(spec.key, ""),
            error=self.errors.get(spec.key), helper=spec.hint or None, dense=True, width=210,
            on_change=lambda e, k=spec.key: self._on_change(k, e.control.value), on_submit=self.calculate)
        return field

    def _position_selector(self) -> ft.Control:
        def pick(position: IndoorPosition) -> None:
            self.position = position
            self.ctx.form_dirty.add("vertical")
            self.ctx.refresh()

        return ft.Row([ft.Chip(label=text(label, size=TOKENS.caption), selected=self.position == pos,
                                                          on_click=lambda _e, p=pos: pick(p)) for pos, label in POSITIONS],
                      spacing=TOKENS.spacing_sm)

    def _form(self) -> ft.Control:
        busy = self.ctx.session.job_state in (JobState.RUNNING, JobState.CANCELLING)
        running = self.ctx.session.job_state == JobState.RUNNING
        controls = [self._field(spec) for spec in FIELDS]
        ratio = self.ctx.session.conditions.vertical_ratio
        actions = ft.Row([
            button("計算", self.calculate, icon=ft.Icons.PLAY_ARROW_ROUNDED, primary=True, disabled=busy),
            button("取消", lambda _e: self.ctx.request_cancel(), icon=ft.Icons.STOP_CIRCLE_OUTLINED, disabled=not running),
        ], spacing=TOKENS.spacing_sm)
        return panel(
            "研究條件", ft.Row(controls, wrap=True, spacing=TOKENS.spacing_sm, run_spacing=TOKENS.spacing_sm),
            self._position_selector(), caption(f"垂直比例（衍生）：{ratio:.1%}。固定假設：R32、ηis 100%、粗糙度 0.0015 mm、"
                                                f"每管 4 個彎頭（Le/D = 30）、200 段。"),
            actions, note="單位跟隨頁首的 SI／IP 切換")

    # ----- 結果 -----
    def _results(self) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        result = session.result
        if result is None:
            return self.no_result()
        base = result.baseline.cycle
        combo = session.current_combination()
        cards = [kpi("無管路基準 COP", fmt.number(base.performance.cop, 3), "", note="管長、彎頭、高差皆為 0"),
                 kpi("研究質量流率 ṁ", fmt.mass_flow(result.boundary.mass_flow_study_kg_s)),
                 kpi("蒸發／冷凝壓力", f"{fmt.pressure(result.boundary.evaporating_pressure_pa)}／{fmt.pressure(result.boundary.condensing_pressure_pa)}")]
        parts: list[ft.Control] = [ft.Row(cards, wrap=True, spacing=TOKENS.spacing_sm)]
        if isinstance(combo, ValidCombination):
            perf = combo.cycle.performance
            parts.append(ft.Row([
                kpi("目前組合 COP", fmt.number(perf.cop, 3), "", note=f"ΔCOP {fmt.percent(combo.delta_cop_percent)}"),
                kpi("壓縮機功率", fmt.power(perf.compressor_power_w)), kpi("排熱量", fmt.power(perf.heat_rejection_w))],
                wrap=True, spacing=TOKENS.spacing_sm))
            parts.append(panel("八個狀態點", PagedTable(
                ["點", "位置", "壓力", "溫度", "比焓", "密度", "相態", "來源"], state_rows(combo.cycle, fmt),
                [30, 170, 90, 90, 100, 100, 130, 260]), note="2≡3、6≡7；2、3 為等熵壓縮出口"))
        else:
            parts.append(panel("目前管徑組合無法計算", caption(
                failure_message(combo, fmt) if combo is not None else DASH),
                note="沒有 COP、功與下游狀態；請到「管路配置與選型」換管徑"))
        return ft.Column(parts, spacing=TOKENS.spacing_md)

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        self._sync()
        banner = self.stale_banner()
        return ft.Column([*([banner] if banner else []), self._form(), self._results()], spacing=TOKENS.spacing_md,
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
