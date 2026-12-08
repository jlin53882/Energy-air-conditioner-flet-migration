"""04 管路設計：冷媒與水側管段、管徑、長度、流速、雷諾數、壓降、反向選管與最大長度（C03）。

版面順序（所有設備頁一致）：摘要 KPI → 物理意義與限制 → 參數與來源（收合）→ 公式與圖表 → 進階結果（收合或完整模式）。
"""

from __future__ import annotations

from typing import Any

import flet as ft

from ...theme import TOKENS
from .collapsible import collapsible_card
from .context import EngineeringTab
from .explain import explanation_card, interpretation_view
from .parameter_table import ParameterTable
from .presentation import fmt, quantity
from .widgets import FigureSlot, FullResultView, PagedTable, button, caption, card, kpi, stale_notice, warnings_block

SEGMENTS = (("liquid_line", "液管"), ("suction_line", "吸氣管"), ("discharge_line", "排氣管"), ("chilled_water_line", "冰水管"),
            ("spec_suction_demo", "吸氣管（指定 f 示範）"))


def _q(key: str, value: Any) -> str:
    shown, unit = quantity(key, value, 4)
    return f"{shown} {unit}".strip()


class PipingTab(EngineeringTab):
    """管路設計。"""

    key, title, icon = "piping", "管路設計", ft.Icons.LINEAR_SCALE
    cases = ("C03",)

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self.show_params = False

    def _toggle(self, _e: Any) -> None:
        self.show_params = not self.show_params
        self.touch()

    def _section(self, key: str, title: str, *controls: ft.Control, icon: ft.IconData | None = None) -> ft.Control:
        """預設收合的區塊（展開狀態跨重建保留）。"""
        return collapsible_card(title, *controls, section_key=f"piping:{key}", open_sections=self.ctx.open_sections, icon=icon)

    def _summary(self, r: dict[str, Any]) -> ft.Control:
        """摘要 KPI：吸氣管流速、總壓降、飽和溫度降 ΔT_sat、最大允許長度（來源 C03 單相段；未知顯示未知）。"""
        suc = r.get("suction_line", {})
        note = "來源：C03 管路計算（單相段 Darcy-Weisbach＋Colebrook／64/Re）"
        tiles: list[ft.Control] = []
        for title, data, key in (("吸氣管流速 v", suc, "velocity_m_s"), ("吸氣管總壓降 Δp", suc, "dp_total_pa"),
                                 ("吸氣管 ΔT_sat", suc, "saturation_temperature_drop_k"), ("吸氣管最大允許長度 L", r, "suction_max_length_m")):
            value = data.get(key)
            if value is None:
                tiles.append(kpi(title, "未知", note=note, tag="未知（結果未提供此項）"))
            else:
                shown, unit = quantity(key, value, 4)
                tiles.append(kpi(title, shown, unit, note=note))
        return card("摘要 KPI（吸氣管為主）", ft.Row(tiles, wrap=True, spacing=TOKENS.spacing_sm),
                    caption("ΔT_sat 越大，壓縮機實際吸氣壓力越低，冷量與 COP 下降；未知值不以 0 代替。"), icon=ft.Icons.SUMMARIZE_OUTLINED)

    def render(self) -> list[ft.Control]:
        s = self.session
        head = caption("單相管段：Darcy-Weisbach＋Colebrook／64/Re；兩相管段：均相流（條件式估算）。管長、K 值為示範情境。")
        learn = explanation_card("管路設計在算什麼", [
            "流速 = 體積流率 ÷ 截面積。流速太低：吸氣管與排氣管可能回油不良；流速太高：壓降、噪音與沖蝕增加。",
            "壓降 = 摩擦壓降（Darcy-Weisbach，f 由 Re 與粗糙度決定）＋ 局部壓降（彎頭、閥件 K 值）＋ 高差壓降。",
            "冷媒管的壓降會換算成飽和溫度降 ΔT_sat：吸氣管 ΔT_sat 越大，壓縮機實際吸氣壓力越低，冷量與 COP 下降。",
            "管路內容積會傳給冷媒存量（C04）；液管內容積對存量影響最大。",
        ], terms=("VEL", "RE", "F_DARCY", "DP_F", "DP_MINOR", "DT_SAT", "OIL_RETURN"), ctx=self.ctx, icon=ft.Icons.SCHOOL_OUTLINED)
        principle = card("物理意義與限制", head, learn, icon=ft.Icons.RULE)
        params = self._section("params", "參數與來源（C03 管徑、長度、粗糙度、局部損失）",
                               button("隱藏參數" if self.show_params else "顯示參數表", self._toggle, icon=ft.Icons.TUNE),
                               *([ParameterTable(self.ctx, ("C03",), show_filters=False)] if self.show_params else []), icon=ft.Icons.TUNE)
        if (n := stale_notice(self.ctx, ("C03",))) is not None:
            return [n, principle, params]
        r = s.case_results("C03") or {}
        rows, warns = [], []
        for key, name in SEGMENTS:
            seg = r.get(key)
            if not seg:
                continue
            rows.append([name, seg["segment_id"], _q("area_m2", seg["area_m2"]), _q("volume_m3", seg["volume_m3"]),
                         _q("velocity_m_s", seg["velocity_m_s"]), fmt(seg["reynolds"], 6), seg["regime"], fmt(seg["friction_factor"], 4),
                         _q("dp_friction_pa", seg["dp_friction_pa"]), _q("dp_minor_pa", seg["dp_minor_pa"]),
                         _q("dp_elevation_pa", seg["dp_elevation_pa"]), _q("dp_total_pa", seg["dp_total_pa"]),
                         _q("saturation_temperature_drop_k", seg["saturation_temperature_drop_k"])])
            warns += seg.get("warnings", [])
        tp = r.get("two_phase_line", {})
        profile = [[str(p["index"]), _q("p_in_pa", p["p_in_pa"]), _q("p_out_pa", p["p_out_pa"]), fmt(p["x"], 5), fmt(p["rho_h"], 5),
                    fmt(p["dp_f"], 5), fmt(p["dp_a"], 5), fmt(p["dp_z"], 5)] for p in tp.get("profile", [])]
        sizing = r.get("suction_sizing", {})
        size_rows = [[x["label"], _q("inner_diameter_m", x["inner_diameter_m"]), _q("velocity_m_s", x["velocity_m_s"]),
                      _q("dp_total_pa", x["dp_total_pa"]), "可行" if x["feasible"] else "不可行", x["reason"] or "—"] for x in sizing.get("rows", [])]
        infeasible = r.get("suction_sizing_infeasible", {})
        scan = [[p["scenario"], _q("length_m", p["length_m"]), p["diameter_label"], _q("velocity_m_s", p["velocity_m_s"]),
                 _q("dp_total_pa", p["dp_total_pa"]), _q("mass_kg", p["mass_kg"])] for p in r.get("suction_scan", [])]
        cp = r.get("coupling") or {}
        coupling = card("管路與冷凍循環的耦合狀態", caption(f"計算依據：{cp.get('source_case', '—')}"),
                        *[caption("・" + cp[k]) for k in ("cycle_pressure_drop", "not_c05", "cop_effect", "water_flow") if cp.get(k)],
                        icon=ft.Icons.LINK_OFF) if cp else caption("")
        interp = s.interpretation_bundle().get("piping")
        return [
            self._summary(r),
            principle,
            coupling,
            params,
            card("公式與圖表", card("管段計算結果", PagedTable(["管段", "ID", "截面積", "內容積", "流速", "Re", "流態", "f", "摩擦 Δp", "局部 Δp", "高差 Δp", "總 Δp", "ΔT_sat"],
                                                          rows, [100, 50, 85, 85, 72, 68, 80, 52, 78, 74, 74, 74, 70]),
                                 warnings_block(sorted(set(warns)))),
                 FigureSlot(self.ctx, "C03_scan"), caption("掃描圖表依 C03 有效結果產生並快取。"), icon=ft.Icons.SHOW_CHART),
            self._section("advanced", "進階結果",
                          card("管路工程解讀", interpretation_view([interp] if interp else [], full=self.full), icon=ft.Icons.PSYCHOLOGY_ALT_OUTLINED),
                          card(f"兩相管段 {tp.get('segment_id', '')}（均相流）", caption(f"{tp.get('message', '')}；可靠：{fmt(tp.get('reliable'))}；"
                                                                            f"總 Δp {_q('dp_total_pa', tp.get('dp_total_pa'))}；"
                                                                            f"乾度 {fmt(tp.get('inlet_quality'), 5)} → {fmt(tp.get('outlet_quality'), 5)}"),
                               PagedTable(["分段", "P_in", "P_out", "x", "ρ_h [kg/m³]", "Δp_f [Pa]", "Δp_a [Pa]", "Δp_z [Pa]"], profile,
                                          [40, 110, 110, 80, 100, 90, 90, 90]), icon=ft.Icons.BUBBLE_CHART_OUTLINED),
                          card("反向設計：吸氣管選管與最大長度", caption(sizing.get("message", "")),
                               PagedTable(["管規", "內徑", "流速", "總 Δp", "判定", "理由"], size_rows, [120, 100, 100, 100, 60, 260]),
                               caption(f"最大允許長度（吸氣管）：{_q('length_m', r.get('suction_max_length_m'))}；"
                                       f"嚴格條件情境：{infeasible.get('message', '—')}"), icon=ft.Icons.SWAP_VERT),
                          card("吸氣管情境掃描", PagedTable(["情境", "管長", "管規", "流速", "總 Δp", "冷媒質量"], scan, [120, 80, 120, 100, 100, 100]),
                               icon=ft.Icons.SHOW_CHART),
                          *([FullResultView(r, " C03 完整結果")] if self.full else []), icon=ft.Icons.MANAGE_SEARCH),
        ]
