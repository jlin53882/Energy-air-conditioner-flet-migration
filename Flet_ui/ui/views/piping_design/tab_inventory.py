"""冷媒存量：管路模型存量、原廠追加量、整機假設存量三張分開的卡片（不相加、不互相校正）。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.inventory_view import (
    BRANDS, CUSTOM_FIELDS, CUSTOM_KEY, FIXED_NOTE, VOLUME_FIELDS, ChargeInputs, component_results, component_rows, oem_report, pipe_rows, rules_of,
)
from application.engineering.piping_design.presentation import size_label, thin_name

from ..engineering.widgets import safe_update
from . import spec as ds
from .context import PipingTab
from .kit import callout, card, field, hint, seg, txt
from .kit_table import Col, pill, table
from .spec import C

FIELD_W = 132


class InventoryTab(PipingTab):
    """冷媒存量任務區。"""

    key = "inventory"
    label = "冷媒存量"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.brand = ""
        self.seen = ctx.session.charge
        self.oem, self.components = ft.Container(), ft.Container()
        self.notes: dict[str, ft.Text] = {}

    # ----- 輸入 -----
    def _set(self, group: str, key: str, text: str) -> None:
        """改一格：只更新錯誤字樣與兩塊結果。重建整頁會讓輸入格失去游標。"""
        session = self.ctx.session
        self.seen = session.charge = session.charge.with_value(group, key, text)
        self._fill()
        for control in (*self.notes.values(), self.oem, self.components):
            safe_update(control)
        self.ctx.refresh_status()

    def _pick_brand(self, brand: str) -> None:
        self.brand = brand
        self._pick_rule(CUSTOM_KEY if brand == CUSTOM_KEY else "")

    def _pick_rule(self, key: str) -> None:
        charge = self.ctx.session.charge
        self.seen = self.ctx.session.charge = ChargeInputs(key, charge.custom, charge.volumes_l)
        self.ctx.refresh()

    def _field(self, group: str, key: str, label: str, unit: str) -> ft.Control:
        note = self.notes[key] = txt("", 11, C.er)
        entry = field(label, getattr(self.ctx.session.charge, group).get(key, ""), unit, lambda text: self._set(group, key, text))
        return ft.Container(ft.Column([entry, note], spacing=2, tight=True), width=FIELD_W)

    # ----- 結果 -----
    def _fill(self) -> None:
        session, fmt = self.ctx.session, self.ctx.fmt
        errors = session.charge.errors()
        for key, note in self.notes.items():
            note.value = errors.get(key, "")
        sizes = session.selection.liquid_size_id, session.selection.suction_size_id
        if any(key in errors for key, _name, _unit in CUSTOM_FIELDS):
            self.oem.content = hint("請先更正上面的數值。", C.er)
        else:
            report = oem_report(session.charge, session.result, *sizes, fmt)
            self.oem.content = hint("請選擇品牌與室外機型號。清單沒有的機型，選「自行輸入」填說明書上的數值。") if report is None else self._oem_result(report)
        if any(key in errors for key, _name in VOLUME_FIELDS):
            self.components.content = hint("請先更正上面的數值。", C.er)
        else:
            self.components.content = self._component_result(component_results(session.charge, session.result))

    def _oem_result(self, report) -> ft.Control:
        kind, message = report.status
        look = {"ok": ("info", "i", C.lo), "w": ("w", "!", C.wa), "er": ("er", "×", C.er)}[kind]
        facts = [ft.Row([ft.Container(txt(name, ds.TABLE, C.mu), width=90), ft.Container(txt(value, ds.TABLE, C.ink), expand=True)], spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.START) for name, value in report.facts]
        return ft.Column([callout(look[0], look[1], txt(message, 13, look[2])), *(hint(note) for note in report.assessment.notes), *facts],
                         spacing=6, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    def _component_result(self, results) -> ft.Control:
        if not results:
            return hint("還沒有填任何容積，因此不顯示整機估算。空白代表未知，不會當成 0；確定沒有的元件請填 0。")
        cols = (Col("元件", 2, True), *(Col(mode, 1) for mode in results))
        rows = component_rows(results, self.ctx.fmt)
        return ft.Column([table(cols, rows, on={len(rows) - 1}),
                          hint("假設熱交換器整段都是兩相、乾度隨容積線性變化。不含連接管、過冷區、過熱區與潤滑油中的冷媒。")], spacing=6, tight=True)

    # ----- 卡片 -----
    def _pipe_card(self) -> ft.Control:
        session = self.ctx.session
        sizes = session.selection.liquid_size_id, session.selection.suction_size_id
        cols = (Col("模式", 0.7, True), Col("細管", 1.2), Col("粗管", 1), Col("兩管", 1.2))
        return card("① 管路模型存量", table(cols, pipe_rows(session.result, *sizes, self.ctx.fmt)),
                    hint(f"{thin_name(session.result.conditions)} {size_label(sizes[0])}／粗管 {size_label(sizes[1])}。這是指定工況下管內的冷媒，不是充填量。"),
                    hint("兩相細管列出兩個估計：氣液同速（較低）到 Zivi 滑移（較高）；兩者都未經家用小管徑實驗驗證。"), gap=6)

    def _oem_card(self) -> ft.Control:
        charge = self.ctx.session.charge
        brand = charge.rule_key.split("|")[0] or self.brand
        parts: list[ft.Control] = [ft.Row([seg(tuple((b, b) for b in BRANDS), brand, self._pick_brand, True)])]
        if brand == CUSTOM_KEY:
            parts += [ft.Row([self._field("custom", key, label, unit) for key, label, unit in CUSTOM_FIELDS], wrap=True, spacing=10, run_spacing=6,
                             vertical_alignment=ft.CrossAxisAlignment.START), hint("依說明書填寫；沒寫的留空，會顯示待核對。管徑與冷媒不核對。")]
        elif brand:
            parts.append(ft.Row([pill(rule.model.removesuffix(" 機種"), rule.key == charge.rule_key, lambda _e, k=rule.key: self._pick_rule(k))
                                 for rule in rules_of(brand)], wrap=True, spacing=6, run_spacing=6))
        return card("② 原廠追加量", *parts, self.oem, gap=10, sub="依室外機型號")

    def _component_card(self) -> ft.Control:
        fields = ft.Row([self._field("volumes_l", key, label, "L") for key, label in VOLUME_FIELDS], wrap=True, spacing=10, run_spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.START)
        return card("③ 整機假設存量", fields, self.components, gap=10, sub="填入冷媒側內容積才會估算")

    def render(self) -> ft.Control:
        """建立內容。"""
        if self.ctx.session.result is None:
            return self.no_result()
        if self.seen is not self.ctx.session.charge:  # 載入了別的案例：不沿用前一案例選到一半的品牌
            self.brand, self.seen = "", self.ctx.session.charge
        self.notes = {}
        banner = self.stale_banner()
        cards = [self._pipe_card(), self._oem_card(), self._component_card()]
        self._fill()
        return ft.Column([*([banner] if banner else []), callout("w", "!", txt(f"三種數量意義不同，不可相加。{FIXED_NOTE}", 13, C.wa)), *cards],
                         spacing=ds.VIEW_GAP, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
