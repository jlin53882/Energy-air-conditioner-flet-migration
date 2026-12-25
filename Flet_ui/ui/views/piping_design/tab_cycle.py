"""冷凍循環模型：輸入表單、八狀態點與循環性能（含無管路基準）。"""

from __future__ import annotations

from dataclasses import replace

import flet as ft

from application.engineering.piping_design.auto_liquid import auto_liquid_notice
from application.engineering.piping_design.heating_view import heating_summary
from application.engineering.piping_design.plain import grouped
from application.engineering.piping_design.input_form import (
    FIELDS, convert_value, geometry_preview, parse_form, slider_percent, to_form, unit_of, vertical_text_from_ratio,
)
from application.engineering.piping_design.presentation import (
    DASH, PRESSURE_UNITS, failure_message, fluid_label, metering_label, route_text, size_label, thin_name,
)
from application.engineering.piping_design.session import Freshness, JobState
from domain.engineering.piping_design.common import IndoorPosition, PipingDesignInputError
from domain.engineering.piping_design.results import ValidCombination

from application.engineering.piping_design.loop_scene import geometry_scene

from ..engineering.widgets import safe_update
from . import spec as ds
from .kit import W5, button, callout, card, hint, kpi, kpi_row, mixed, rich, seg, tag, txt
from .context import PipingTab
from .scene_view import render_scene
from .spec import C
from .units import compact_size, split_unit
from .tab_cycle_diagram import DiagramPanel
from .tab_heating import HeatingForm, HeatingPanel
from .tab_route import RouteEditor

POSITIONS = ((IndoorPosition.ABOVE, "在上"), (IndoorPosition.BELOW, "在下"))
LABELS = {"capacity": "冷凍能力 Q<sub>e</sub>", "te": "蒸發溫度 T<sub>e</sub>", "tc": "冷凝溫度 T<sub>c</sub>",
          "sh": "過熱度 SH<sub>8</sub>", "sc": "過冷度 SC<sub>4</sub>", "length": "單程總長 L", "vertical": "垂直段長度"}
HINTS = {"tc": "須低於臨界溫度", "sh": "蒸發器出口", "sc": "冷凝器出口", "vertical": "比例由此推得"}
THERMAL = ("capacity", "te", "tc", "sh", "sc")
GEOMETRY = ("length", "vertical")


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
        self.fluid = ctx.session.conditions.fluid
        self.position = ctx.session.conditions.indoor_position
        self.metering = ctx.session.conditions.metering
        self.route = RouteEditor(self)
        self.heating = HeatingForm(self)
        self.heating_panel = HeatingPanel(ctx)
        self.system = ctx.fmt.system
        self._seen = None
        self.diagram = DiagramPanel(ctx)
        self.editing = False

    # ----- 草稿 -----
    def _reset_draft(self) -> None:
        session = self.ctx.session
        self.values = to_form(session.conditions, self.ctx.fmt.system)
        self.fluid = session.conditions.fluid
        self.position = session.conditions.indoor_position
        self.metering = session.conditions.metering
        self.route.reset()
        self.heating.reset()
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
        self.route.convert(old, new)
        self.heating.convert(old, new)
        self.system = new

    def _mark(self) -> None:
        self.ctx.session.mark_draft(True)
        self.ctx.refresh_status()

    def _on_change(self, key: str, value: str) -> None:
        self.values[key] = value
        self.ctx.form_dirty.add(key)
        self.errors.pop(key, None)
        self._mark()

    def _edit_fluid(self, event) -> None:
        self.fluid = event.control.value or ""
        self.errors.pop("fluid", None)
        if event.control.error:
            event.control.error = None
            safe_update(event.control)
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
        route, route_error = self.route.parse()
        parsed, errors = parse_form(self.values, self.ctx.fmt.system, session.conditions, self.position, dirty, route)
        if route_error:
            errors["route"] = route_error
        try:
            fluid = session.provider.resolve_design_fluid(self.fluid)
        except ValueError as error:
            errors["fluid"] = str(error)
        duty, heating_ok = self.heating.parse()
        self.errors = errors
        if not heating_ok or parsed is None or errors:
            self.ctx.refresh()
            return False
        session.set_conditions(replace(parsed, fluid=fluid, metering=self.metering, heating=duty))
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
    def _field(self, spec, width: float) -> ft.Control:
        key = spec.key
        dirty = key in self.ctx.form_dirty
        error = self.errors.get(key)
        entry = ft.TextField(value=self.values.get(key, ""), dense=True, border=ft.InputBorder.NONE, expand=True,
                             content_padding=ft.Padding.symmetric(vertical=0, horizontal=0), text_size=14,
                             text_style=ft.TextStyle(font_family=ds.MONO, size=14, color=C.ink), cursor_color=C.pr,
                             on_change=lambda e, k=key: self._on_change(k, e.control.value), on_submit=self.calculate)
        frame = ft.Container(ft.Row([entry, txt(unit_of(spec, self.ctx.fmt.system), 12, C.mu, no_wrap=True)], spacing=4,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                             height=36, padding=ft.Padding.symmetric(horizontal=8), bgcolor=C.was if dirty else C.sf,
                             border=ft.Border.all(1, C.er if error else C.wa if dirty else C.bd2),
                             border_radius=ft.BorderRadius.all(6))
        note: list[ft.Control] = []
        if error:
            note.append(txt(error, 11, C.er))
        elif dirty:
            note.append(txt("已提交 " + self._committed(key), 11, C.wa))
        elif key in HINTS:
            note.append(txt(HINTS[key], 11, C.mu))
        return ft.Container(ft.Column([rich(LABELS[key], 12, C.ink2), frame, *note], spacing=3, tight=True), width=width)

    def _committed(self, key: str) -> str:
        return to_form(self.ctx.session.conditions, self.ctx.fmt.system).get(key, "")

    def _fields(self, keys, half: float) -> ft.Control:
        columns = max(1, int((half + 10) // 128))
        width = (half - (columns - 1) * 10) / columns
        specs = [s for s in FIELDS if s.key in keys]
        return ft.Row([self._field(s, width) for s in specs], wrap=True, spacing=10, run_spacing=10,
                      vertical_alignment=ft.CrossAxisAlignment.START)

    def _position(self) -> ft.Control:
        def pick(value: str) -> None:
            self.position = IndoorPosition(value)
            self.ctx.form_dirty.add("vertical")
            self._mark()
            self.ctx.refresh()

        return ft.Column([txt("室內機位置", 12, C.ink2), seg(tuple((p.value, label) for p, label in POSITIONS),
                                                          self.position.value, pick)], spacing=3, tight=True)

    def _geometry(self, half: float) -> ft.Control:
        fmt = self.ctx.fmt
        preview = geometry_preview(self.values, fmt.system, self.position)
        if preview is None:
            return hint("幾何預覽：總長與垂直長度需為有效數值，且 0 ≤ 垂直 ≤ 總長。")

        def on_slide(event) -> None:
            text_value = vertical_text_from_ratio(self.values, fmt.system, float(event.control.value))
            if text_value is not None:
                self.values["vertical"] = text_value
                self.ctx.form_dirty.add("vertical")
                self.errors.pop("vertical", None)
                self._mark()

        slider = ft.Slider(min=0, max=100, divisions=20, value=slider_percent(preview["ratio"]), active_color=C.pr,
                           on_change_end=lambda e: (on_slide(e), self.ctx.refresh()), expand=True)
        up = self.position == IndoorPosition.ABOVE
        net = fmt.length(abs(preview["net_height_m"]))
        read = ft.Column([
            rich(f"水平 {fmt.length(preview['horizontal_m'])}＋垂直 {fmt.length(preview['vertical_m'])}；"
                 f"淨高差 Z = {'＋' if up else '−'}{net}", 12.5, C.ink2),
            hint("室內機在上：細管上升、吸氣管下降（吸氣管無上升段，回油檢查不適用）" if up
                 else "室內機在下：細管下降、吸氣管上升（檢查吸氣上升段回油）")], spacing=0, tight=True)
        scene = geometry_scene(preview["horizontal_m"] + preview["vertical_m"], preview["vertical_m"], up, f"{preview['horizontal_m']:.1f} m",
                               f"{preview['vertical_m']:.1f} m")
        left = ft.Column([ft.Row([txt("垂直比例", 12, C.ink2), slider, txt(f"{preview['ratio']:.1%}", 12, C.ink, mono=True)],
                                 spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                          ft.Container(read, margin=ft.Margin.only(top=6)),
                          ft.Container(hint("滑桿每 5%；精確值請輸入垂直段長度。"), margin=ft.Margin.only(top=0))],
                         spacing=0, tight=True)
        return ft.Container(ft.Row([ft.Container(left, expand=True), render_scene(scene)], spacing=12,
                                   vertical_alignment=ft.CrossAxisAlignment.CENTER), margin=ft.Margin.only(top=10))

    def _form(self, closable: bool = False) -> ft.Control:
        session = self.ctx.session
        busy = session.job_state in (JobState.RUNNING, JobState.CANCELLING)
        running = session.job_state == JobState.RUNNING
        half = (self.ctx.content_width() - 2 * (ds.CARD_PAD_X + 1) - 22) / 2
        fluid = ft.TextField(value=self.fluid, label="冷媒設定", hint_text="輸入純冷媒名稱，或 R410A、R407C",
                             dense=True, text_size=14, color=C.ink,
                             error=self.errors.get("fluid"), disabled=busy, on_change=self._edit_fluid,
                             on_submit=self.calculate, expand=True)
        thermal = ft.Column([ft.Row([fluid, txt("例如 R32、R410A；混合冷媒 Te 為露點、Tc 為泡點", 12, C.mu)], spacing=12),
                             self._fields(THERMAL, half), *self.heating.controls(half)], spacing=8, tight=True)
        simple = [] if self.route.active else [
                              ft.Row([self._fields(GEOMETRY, half * 0.62), self._position()], spacing=10, wrap=True,
                                     vertical_alignment=ft.CrossAxisAlignment.START),
                              self._geometry(half)]
        geometry = ft.Column([self.route.switch(), *simple, *self.route.controls(half)], spacing=8, tight=True)
        form = ft.Row([ft.Container(thermal, expand=1), ft.Container(geometry, expand=1)], spacing=22,
                      vertical_alignment=ft.CrossAxisAlignment.START)
        assume = ft.Container(ft.Row([txt("固定假設", 12, C.mu), tag("η<sub>is</sub> 100%"), tag("粗糙度 0.0015 mm"),
                                      tag("彎頭 L<sub>e</sub>/D = 30" if self.route.active else "每管 4 個彎頭（L<sub>e</sub>/D = 30）"), tag("200 段")], spacing=6, wrap=True,
                                     vertical_alignment=ft.CrossAxisAlignment.CENTER),
                              border=ft.Border.only(top=ft.BorderSide(1, C.bd)), padding=ft.Padding.only(top=10),
                              margin=ft.Margin.only(top=12))
        actions = ft.Row([button("▶ 計算", self.calculate, "pri", busy, kbd="Ctrl ↵"),
                          button("↺ 放棄修改", self.discard, disabled=busy),
                          button("■ 取消計算", lambda _e: self.ctx.request_cancel(), disabled=not running),
                          *([button("收起", self._close_editor, "ghost")] if closable else []),
                          *([txt("輸入已修改，尚未計算。", 12, C.wa)] if session.draft_dirty else [])],
                         spacing=8, wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        return card("研究條件", form, assume, ft.Container(actions, margin=ft.Margin.only(top=12)),
                    sub="單位跟隨頁首的 SI／Imperial 切換")

    # ----- 結果 -----
    def _summary(self) -> ft.Control:
        """已計算的條件收成一行摘要（真下標）。"""
        c, fmt = self.ctx.session.conditions, self.ctx.fmt
        sel = self.ctx.session.selection

        def item(label: str, value: str) -> ft.Control:
            return ft.Row([rich(label, 13.5, C.ink2), txt("：", 13.5, C.ink2), mixed(value, 13.5, C.ink, W5)], spacing=0,
                          tight=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)

        def size(size_id: str) -> str:
            return compact_size(size_label(size_id))
        values = to_form(c, fmt.system)
        number = {spec.key: f"{grouped(values[spec.key])} {unit_of(spec, fmt.system)}" for spec in FIELDS}

        heating = self.ctx.heating_on
        duty = number | {s.key: f"{grouped(t)} {unit_of(s, fmt.system)}" for s, t in heating_summary(c.heating, fmt.system)} if heating else number
        names = ("Q<sub>h</sub>", "SH", "SC") if heating else ("Q<sub>e</sub>", "SH<sub>8</sub>", "SC<sub>4</sub>")

        items = [item("冷媒", fluid_label(c.fluid)), item(names[0], duty["capacity"]), item("T<sub>e</sub>", duty["te"]),
                 item("T<sub>c</sub>", duty["tc"]), item(names[1], duty["sh"]), item(names[2], duty["sc"]),
                 *([item("管路", route_text(c, fmt))] if c.route else [
                 item("管長", f"{number['length']}（水平 {fmt.length(c.total_length_m - c.vertical_length_m)}"
                              f"＋垂直 {number['vertical']}）"),
                 item("位置", f"{'室內機在上' if c.indoor_position == IndoorPosition.ABOVE else '室內機在下'}，Z = "
                              f"{'+' if c.indoor_position == IndoorPosition.ABOVE else '−'}{number['vertical']}")]),
                 item("膨脹閥", metering_label(c)), item(thin_name(c), size(sel.liquid_size_id)), item("熱氣管" if heating else "吸氣管", size(sel.suction_size_id))]
        return card("研究條件", ft.Row(items, wrap=True, spacing=22, run_spacing=6,
                                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    sub="已計算的條件", right=button("編輯條件", self._open_editor))

    def _open_editor(self, _event=None) -> None:
        self.editing = True
        self.ctx.refresh()

    def _close_editor(self, _event=None) -> None:
        self.editing = False
        self.ctx.refresh()

    def _kpis(self, result, combo) -> ft.Control:
        fmt = self.ctx.fmt
        base = result.baseline.cycle
        cards: list[ft.Control] = []
        if isinstance(combo, ValidCombination):
            perf = combo.cycle.performance
            delta = combo.delta_cop_percent
            note = ft.Row([txt(f"無管路基準 {fmt.number(base.performance.cop, 3)}（管長、彎頭、高差皆為 0），", 12, C.mu),
                           txt(f"ΔCOP {fmt.percent(delta)}", 12, C.hi if delta < 0 else C.ok)], wrap=True, spacing=0, tight=True)
            cards += [kpi("目前組合 COP", fmt.number(perf.cop, 3), "", note, main=True),
                      kpi("壓縮機功率 W", *split_unit(fmt.power(perf.compressor_power_w))),
                      kpi("排熱量 Q<sub>c</sub>", *split_unit(fmt.power(perf.heat_rejection_w)))]
        else:
            cards.append(kpi("無管路基準 COP", fmt.number(base.performance.cop, 3), "", "管長、彎頭、高差皆為 0"))
        cards += [kpi("研究質量流率 ṁ", *split_unit(fmt.mass_flow(result.boundary.mass_flow_study_kg_s))),
                  kpi("蒸發壓力 P<sub>e</sub>", *split_unit(fmt.absolute_pressure(result.boundary.evaporating_pressure_pa))),
                  kpi("冷凝壓力 P<sub>c</sub>", *split_unit(fmt.absolute_pressure(result.boundary.condensing_pressure_pa)))]
        return kpi_row(*cards)

    def _results(self) -> ft.Control:
        session = self.ctx.session
        result = session.result
        if result is None:
            return self.no_result()
        if self.ctx.heating_on:
            return self.heating_panel.render(self.key)
        combo = session.current_combination()
        fmt = self.ctx.fmt
        sel = session.selection

        def pick(value: str) -> None:
            self.ctx.pressure_unit = value
            self.ctx.refresh()

        head = ft.Row([txt("結果", ds.H2, C.ink, W5),
                       ft.Container(txt(f"{result.conditions.fluid}　{thin_name(result.conditions)} {compact_size(size_label(sel.liquid_size_id))}／吸氣管 "
                           f"{compact_size(size_label(sel.suction_size_id))}（換管徑到「管路配置與選型」）", 12, C.mu), expand=True),
                       txt("壓力單位", 12, C.mu),
                       seg(PRESSURE_UNITS, self.ctx.pressure_unit, pick, True)], spacing=12,
                      vertical_alignment=ft.CrossAxisAlignment.CENTER)
        parts: list[ft.Control] = [head]
        notice = auto_liquid_notice(session, fmt)
        if notice is not None:
            kind = notice[0] if notice[0] in ("er", "w") else "info"
            parts.append(callout(kind, {"er": "×", "w": "!", "info": "i"}[kind],
                                 txt(notice[1], 13, {"er": C.er, "w": C.wa, "info": C.lo}[kind])))
        parts.append(self._kpis(result, combo))
        if isinstance(combo, ValidCombination):
            from .design_help import sizing_card
            parts.append(sizing_card(session, combo, fmt))
            parts.append(self.diagram.render())
        else:
            parts.append(card(None, ft.Row([txt("目前管徑組合無法計算", ds.H2, C.ink, W5), tag("物理無效", "er")], spacing=12),
                              ft.Container(callout("er", "×", rich(failure_message(combo, fmt) if combo is not None else DASH, 13, C.er)),
                                           margin=ft.Margin.only(top=10)),
                              ft.Container(txt("沒有 COP、功與下游狀態，也不拿無管路基準的數值補上。", 12, C.mu),
                                           margin=ft.Margin.only(top=8)),
                              ft.Container(button("到「管路配置與選型」換管徑", lambda _e: self.ctx.select_tab("pipe"), "pri"),
                                           margin=ft.Margin.only(top=6))))
        return ft.Column(parts, spacing=ds.VIEW_GAP, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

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
                          self._results()], spacing=ds.VIEW_GAP, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
