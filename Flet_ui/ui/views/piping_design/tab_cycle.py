"""冷凍循環模型：輸入表單、八狀態點與循環性能（含無管路基準）。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.input_form import (
    FIELDS, convert_value, geometry_preview, parse_form, slider_percent, to_form, unit_of, vertical_text_from_ratio,
)
from application.engineering.piping_design.presentation import (
    DASH, PRESSURE_UNITS, failure_message, position_label, size_label,
)
from application.engineering.piping_design.session import Freshness, JobState
from domain.engineering.piping_design.common import IndoorPosition, PipingDesignInputError
from domain.engineering.piping_design.results import ValidCombination

from ...theme import TOKENS
from ..engineering.widgets import button, caption, chips, panel, text
from .context import PipingTab
from .tab_cycle_diagram import DiagramPanel

POSITIONS = ((IndoorPosition.ABOVE, "室內機在上"), (IndoorPosition.BELOW, "室內機在下"))


class CycleTab(PipingTab):
    """冷凍循環模型任務區。"""

    key = "cycle"
    label = "冷凍循環模型"

    def __init__(self, ctx) -> None:
        """建立（草稿保存在實例：切頁、切單位都保留，載入案例才重設）。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        super().__init__(ctx)
        self.values: dict[str, str] = {}
        self.errors: dict[str, str] = {}
        self.position = ctx.session.conditions.indoor_position
        self.system = ctx.fmt.system
        self._seen = None
        self.diagram = DiagramPanel(ctx)
        self.editing = False

    # ----- 草稿 -----
    def _reset_draft(self) -> None:
        session = self.ctx.session
        self.values = to_form(session.conditions, self.ctx.fmt.system)
        self.position = session.conditions.indoor_position
        self.system = self.ctx.fmt.system
        self.errors = {}
        self.ctx.form_dirty.clear()
        session.mark_draft(False)
        self._seen = session.conditions

    def _sync(self) -> None:
        """第一次顯示，或條件被載入／提交後（與已看過的不同且沒有未提交草稿）重設表單。"""
        if not self.values or (self._seen is not self.ctx.session.conditions and not self.ctx.session.draft_dirty):
            self._reset_draft()

    def convert_units(self, old, new) -> None:
        """切換顯示單位：把草稿欄位換算成新單位（無法解析的文字原樣保留並標示）。

參數：
    old: 舊單位系統。
    new: 新單位系統。

回傳：
    無。"""
        if not self.values:
            self.system = new
            return
        for key in list(self.values):
            converted = convert_value(key, self.values[key], old, new)
            if converted is None:
                self.errors[key] = "請輸入數值（單位已切換，原文字保留）"
            else:
                self.values[key] = converted
        self.system = new

    def _mark(self) -> None:
        self.ctx.session.mark_draft(True)
        self.ctx.refresh_status()

    def _on_change(self, key: str, value: str) -> None:
        self.values[key] = value
        self.ctx.form_dirty.add(key)
        self.errors.pop(key, None)
        self._mark()

    def discard(self, _event=None) -> None:
        """放棄未提交的編輯並還原為已提交條件。"""
        self._reset_draft()
        self.ctx.notify("已放棄未提交的修改。")
        self.ctx.refresh()

    def apply(self, _event=None) -> bool:
        """解析草稿並提交為目前條件（不計算）。

回傳：
    是否成功；失敗時草稿保留並標示欄位錯誤。"""
        self._sync()
        session = self.ctx.session
        dirty = frozenset(self.ctx.form_dirty) | (
            frozenset({"vertical"}) if self.position != session.conditions.indoor_position else frozenset())
        parsed, errors = parse_form(self.values, self.ctx.fmt.system, session.conditions, self.position, dirty)
        self.errors = errors
        if parsed is None:
            self.ctx.refresh()
            return False
        session.set_conditions(parsed)
        self._reset_draft()
        return True

    def calculate(self, _event=None) -> None:
        """提交草稿並開始計算（Ctrl+Enter 與按鈕共用）。"""
        if self.apply():
            try:
                self.ctx.request_run()
            except PipingDesignInputError as error:
                self.ctx.notify(str(error))
                self.ctx.refresh()

    # ----- 表單 -----
    def _field(self, spec) -> ft.Control:
        return ft.TextField(
            label=f"{spec.label}（{unit_of(spec, self.ctx.fmt.system)}）", value=self.values.get(spec.key, ""),
            error=self.errors.get(spec.key), helper=spec.hint or None, dense=True, width=210,
            on_change=lambda e, k=spec.key: self._on_change(k, e.control.value), on_submit=self.calculate)

    def _position_selector(self) -> ft.Control:
        def pick(position: IndoorPosition) -> None:
            self.position = position
            self.ctx.form_dirty.add("vertical")
            self._mark()
            self.ctx.refresh()

        return chips(tuple((pos.value, label) for pos, label in POSITIONS), self.position.value,
                     lambda value: pick(IndoorPosition(value)))

    def _geometry(self) -> ft.Control:
        fmt = self.ctx.fmt
        preview = geometry_preview(self.values, fmt.system, self.position)
        if preview is None:
            return caption("幾何預覽：總長與垂直長度需為有效數值，且 0 ≤ 垂直 ≤ 總長。")

        def on_slide(event) -> None:
            text_value = vertical_text_from_ratio(self.values, fmt.system, float(event.control.value))
            if text_value is not None:
                self.values["vertical"] = text_value
                self.ctx.form_dirty.add("vertical")
                self.errors.pop("vertical", None)
                self._mark()

        slider = ft.Slider(min=0, max=100, divisions=20, value=slider_percent(preview["ratio"]), label="{value}%",
                           on_change_end=lambda e: (on_slide(e), self.ctx.refresh()), width=320)
        net = fmt.length(abs(preview["net_height_m"]))
        sign = "＋" if preview["net_height_m"] > 0 else ("－" if preview["net_height_m"] < 0 else "")
        return ft.Column([
            ft.Row([caption("垂直比例"), slider, caption(f"{preview['ratio']:.1%}（滑桿每 5%；精確值請輸入垂直長度）")],
                   vertical_alignment=ft.CrossAxisAlignment.CENTER, wrap=True),
            caption(f"水平 {fmt.length(preview['horizontal_m'])}＋垂直 {fmt.length(preview['vertical_m'])}；"
                    f"淨高差 Z = {sign}{net}（{position_label(self.position)}）"),
        ], spacing=2)

    def _pressure_unit_selector(self) -> ft.Control:
        def pick(value: str) -> None:
            self.ctx.pressure_unit = value
            self.ctx.refresh()

        return ft.Row([caption("壓力單位"), chips(PRESSURE_UNITS, self.ctx.pressure_unit, pick)],
                      vertical_alignment=ft.CrossAxisAlignment.CENTER, wrap=True)

    def _form(self, closable: bool = False) -> ft.Control:
        session = self.ctx.session
        busy = session.job_state in (JobState.RUNNING, JobState.CANCELLING)
        running = session.job_state == JobState.RUNNING
        actions = ft.Row([
            button("計算", self.calculate, icon=ft.Icons.PLAY_ARROW_ROUNDED, primary=True, disabled=busy),
            button("放棄修改", self.discard, icon=ft.Icons.UNDO, disabled=not session.draft_dirty),
            button("取消計算", lambda _e: self.ctx.request_cancel(), icon=ft.Icons.STOP_CIRCLE_OUTLINED, disabled=not running),
            *([button("收起", self._close_editor)] if closable else []),
        ], spacing=TOKENS.spacing_sm, wrap=True)
        draft_note = (text("有未提交的修改：按「計算」提交；提交前所有結果視為過期，不能匯出或儲存。",
                           size=TOKENS.caption, color=TOKENS.warning) if session.draft_dirty else caption(" "))
        return panel(
            "研究條件", ft.Row([self._field(spec) for spec in FIELDS], wrap=True, spacing=TOKENS.spacing_sm,
                              run_spacing=TOKENS.spacing_sm),
            self._position_selector(), self._geometry(),
            caption("固定假設：R32、ηis 100%、粗糙度 0.0015 mm、每管 4 個彎頭（Le/D = 30）、200 段。"),
            draft_note, actions, note="單位跟隨頁首的 SI／Imperial 切換")

    # ----- 結果 -----
    def _summary(self) -> ft.Control:
        """已計算的條件收成一行摘要（真下標）。"""
        c, fmt = self.ctx.session.conditions, self.ctx.fmt
        sel = self.ctx.session.selection

        def item(label: str, value: str) -> ft.TextSpan:
            return ft.TextSpan(f"{label}{value}　　", style=ft.TextStyle(size=TOKENS.body, weight=ft.FontWeight.W_600))

        items = [item("Qₑ：", fmt.power(c.capacity_w)), item("Tₑ：", fmt.temperature(c.evaporating_temperature_k)),
                 item("T_c：", fmt.temperature(c.condensing_temperature_k)), item("SH₈：", fmt.delta_t(c.superheat_k)),
                 item("SC₄：", fmt.delta_t(c.subcooling_k)),
                 item("管長：", f"{fmt.length(c.total_length_m)}（垂直 {fmt.length(c.vertical_length_m)}）"),
                 item("位置：", position_label(c.indoor_position)),
                 item("液管：", size_label(sel.liquid_size_id)), item("吸氣管：", size_label(sel.suction_size_id))]
        return panel("研究條件", ft.Text(spans=items, selectable=True),
                     ft.Row([button("編輯條件", self._open_editor, icon=ft.Icons.EDIT_OUTLINED)]),
                     note="已計算的條件；單位跟隨頁首的 SI／Imperial 切換")

    def _open_editor(self, _event=None) -> None:
        self.editing = True
        self.ctx.refresh()

    def _close_editor(self, _event=None) -> None:
        self.editing = False
        self.ctx.refresh()

    def _results(self) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        result = session.result
        if result is None:
            return self.no_result()
        base = result.baseline.cycle
        combo = session.current_combination()
        cards: list[ft.Control] = []
        if isinstance(combo, ValidCombination):
            perf = combo.cycle.performance
            cards += [self.ctx.kpi("目前組合 COP", fmt.number(perf.cop, 3),
                                   f"無管路基準 {fmt.number(base.performance.cop, 3)}，ΔCOP {fmt.percent(combo.delta_cop_percent)}", fill=True),
                      self.ctx.kpi("壓縮機功率 W", fmt.power(perf.compressor_power_w), fill=True),
                      self.ctx.kpi("排熱量 Q_c", fmt.power(perf.heat_rejection_w), fill=True)]
        else:
            cards.append(self.ctx.kpi("無管路基準 COP", fmt.number(base.performance.cop, 3), "管長、彎頭、高差皆為 0", fill=True))
        cards += [self.ctx.kpi("研究質量流率 ṁ", fmt.mass_flow(result.boundary.mass_flow_study_kg_s), fill=True),
                  self.ctx.kpi("蒸發壓力 Pₑ", fmt.absolute_pressure(result.boundary.evaporating_pressure_pa), fill=True),
                  self.ctx.kpi("冷凝壓力 P_c", fmt.absolute_pressure(result.boundary.condensing_pressure_pa), fill=True)]
        parts: list[ft.Control] = [self._pressure_unit_selector(),
                                   ft.Row(cards, spacing=TOKENS.spacing_sm)]
        if isinstance(combo, ValidCombination):
            parts.append(self.diagram.render())
        else:
            parts.append(panel("目前管徑組合無法計算", caption(
                failure_message(combo, fmt) if combo is not None else DASH),
                note="沒有 COP、功與下游狀態，也不拿無管路基準的數值補上；請到「管路配置與選型」換管徑"))
        return ft.Column(parts, spacing=TOKENS.spacing_md)

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        self._sync()
        banner = self.stale_banner()
        session = self.ctx.session
        collapsed = (session.result is not None and not self.editing and not session.draft_dirty
                     and session.freshness == Freshness.FRESH)
        return ft.Column([*([banner] if banner else []), self._summary() if collapsed else self._form(self.editing),
                          self._results()], spacing=TOKENS.spacing_md,
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
