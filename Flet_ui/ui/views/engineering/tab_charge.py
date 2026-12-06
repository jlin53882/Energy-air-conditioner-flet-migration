"""05 冷媒存量：元件內容積、單相冷媒、兩相空隙率、換熱器分段存量與系統總冷媒量（C04）。"""

from __future__ import annotations

from typing import Any

import flet as ft

from .context import EngineeringTab
from .parameter_editor import ParameterEditor
from .presentation import fmt, quantity
from .widgets import FigureSlot, FullResultView, PagedTable, button, caption, card, chips, kv_table, stale_notice

INVENTORIES = (("inventory_complete_demo", "完整示範（全部容積已知）"), ("inventory_partial_unknown", "殼體與儲液器未知"),
               ("inventory_partial_bounded", "只有儲液器未知（上下限）"))


def _q(key: str, value: Any) -> str:
    shown, unit = quantity(key, value, 4)
    return f"{shown} {unit}".strip()


class ChargeTab(EngineeringTab):
    """冷媒存量。"""

    key, title, icon = "charge", "冷媒存量", ft.Icons.WATER_DROP_OUTLINED
    cases = ("C04",)

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self.inventory = INVENTORIES[0][0]
        self.show_params = False

    def _set(self, attr: str, value: Any) -> None:
        setattr(self, attr, value)
        self.touch()

    def render(self) -> list[ft.Control]:
        s = self.session
        head = [ft.Row([button("計算 C04（必要時含 C01、C03）", lambda _e: self.ctx.request_run(("C04",)), icon=ft.Icons.PLAY_ARROW_ROUNDED,
                               disabled=s.running)]),
                caption("存量 = Σ ρ×V；兩相區以均相密度、乾度沿容積線性變化（情境假設）。冷媒質量流率與存量為不同物理量。")]
        params = card("C04 容積與存量參數", button("隱藏參數" if self.show_params else "顯示並修改存量參數",
                                                 lambda _e: self._set("show_params", not self.show_params), icon=ft.Icons.TUNE),
                      *([ParameterEditor(self.ctx, ("C04",), show_filters=False)] if self.show_params else []), icon=ft.Icons.TUNE)
        if (n := stale_notice(self.ctx, ("C04",))) is not None:
            return [*head, n, params]
        r = s.case_results("C04") or {}
        inv = r.get(self.inventory, {})
        lines = [[x["item_id"], x["component"], x["kind"], _q("volume_m3", x["volume_m3"]), _q("mean_density_kg_m3", x["mean_density_kg_m3"]),
                  _q("mass_kg", x["mass_kg"]), "是" if x["counted"] else "否", x.get("reason") or "—"] for x in inv.get("lines", [])]
        zone = [[z[0], "通過" if z[1] else "未通過", z[2]] for z in inv.get("zone_checks", [])]
        rng = inv.get("conditional_range_kg")
        hem = r.get("spec_hem_demo", {})
        return [
            *head,
            card("規格書示範：單相與兩相空隙率", kv_table([["單相液管示範 V", *quantity("volume_m3", r.get("spec_liquid_demo", {}).get("volume_m3"))],
                                                           ["單相液管示範 m", *quantity("mass_kg", r.get("spec_liquid_demo", {}).get("mass_kg"))],
                                                           ["均相空隙率 α", fmt(hem.get("alpha"), 6), "—"],
                                                           ["均相密度 ρ_mix", fmt(hem.get("rho_mix"), 6), "kg/m³"],
                                                           ["α(x=0)／α(x=1)", f"{fmt(hem.get('alpha_x0'))}／{fmt(hem.get('alpha_x1'))}", "—"],
                                                           ["兩相示範 m", *quantity("mass_kg", hem.get("mass_kg"))]]), icon=ft.Icons.SCIENCE_OUTLINED),
            card("系統存量（分項與分段）", chips(INVENTORIES, self.inventory, lambda v: self._set("inventory", v)),
                 caption(inv.get("statement", "")),
                 caption(f"已知小計 {_q('known_subtotal_kg', inv.get('known_subtotal_kg'))}；狀態 {'完整' if inv.get('status') == 'complete' else '部分結果'}"
                         + (f"；條件式範圍 {fmt(rng[0], 4)}–{fmt(rng[1], 4)} kg" if rng else "")
                         + (f"；未計入：{'、'.join(map(str, inv.get('uncounted', [])))}" if inv.get("uncounted") else "")),
                 PagedTable(["ID", "元件", "類型", "容積", "平均密度", "質量", "計入", "說明"], lines, [70, 150, 90, 100, 110, 90, 40, 300]),
                 PagedTable(["分區容積檢查", "結果", "說明"], zone, [120, 70, 460]), icon=ft.Icons.WATER_DROP_OUTLINED),
            self._system(r.get("system_inventory")),
            card("存量分布圖", FigureSlot(self.ctx, "C04_inventory"), icon=ft.Icons.BAR_CHART),
            caption(str(r.get("mass_flow_vs_inventory_note", ""))),
            FullResultView(r, " C04 完整結果"), params,
        ]

    @staticmethod
    def _system(si: Any) -> ft.Control:
        """整台系統冷媒清冊（與簡化迴路分開）。"""
        if not si:
            return caption("沒有系統清冊資料。")
        rng = si.get("bounded_range_kg")
        rows = [[x["name"], x["presence"], x["in_operating_flow"], x["volume_basis"], _q("mass_kg", x["mass_kg"]),
                 "是" if x["counted"] else "否", x["note"] or "—"] for x in si.get("rows", [])]
        return card("整台系統冷媒清冊（簡化迴路 ≠ 整台系統）", caption(si.get("statement", "")),
                    caption(f"系統總存量可確認：{'是（條件式）' if si.get('total_confirmable') else '否'}；有依據的上下限："
                            + (f"{fmt(rng[0], 4)}–{fmt(rng[1], 4)} kg" if rng else "無（部分元件沒有上下限）")),
                    PagedTable(["元件", "存在狀態", "運轉流路", "容積", "質量", "計入", "說明"], rows, [220, 200, 200, 120, 90, 40, 320]),
                    caption("資料缺口：" + "；".join(map(str, si.get("data_gaps", [])))), icon=ft.Icons.INVENTORY_2_OUTLINED)
