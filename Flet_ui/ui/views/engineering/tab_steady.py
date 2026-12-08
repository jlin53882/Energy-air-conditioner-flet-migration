"""06 穩態求解：邊界條件、設備共同運轉點、質量守恆、能量平衡、COP（依邊界）與求解紀錄（C05，模型 B）。

版面順序（所有設備頁一致）：摘要 KPI → 物理意義與限制 → 參數與來源（收合）→ 公式與圖表 → 進階結果（收合或完整模式）。
"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.glossary import VARIANT_GUIDE
from application.engineering.interpretation import energy_flow

from ...theme import TOKENS
from .collapsible import collapsible_card
from .comparison_view import steady_summary
from .context import EngineeringTab
from .explain import explanation_card, field_info, info_button, interpretation_view
from .parameter_table import ParameterTable
from .presentation import cop_row, fmt, label, quantity, quantity_rows
from .widgets import FigureSlot, FullResultView, PagedTable, button, caption, card, chips, kpi, kv_table, stale_notice, text, warnings_block

MODE_LABELS = {"quasi_steady": "準穩態（固定水桶溫度）", "whole_steady": "整體穩態（水桶能量殘差為零）"}
SIDE_LABELS = {"water": "水冷", "air": "氣冷"}
BOUNDARY_KEYS = ("fluid", "reference_state", "mode", "condenser_side", "superheat_k", "subcooling_k", "frequency_hz", "evaporator_ua_w_k",
                 "chilled_water_flow_kg_s", "condenser_ua_w_k", "condenser_flow_kg_s", "condenser_inlet_k", "cold_tank_k", "ambient_k",
                 "cold_tank_ua_w_k", "hot_tank_ua_w_k", "hot_load_ua_w_k", "hot_load_sink_k", "tank_mass_kg", "cold_pump_heat_w", "hot_pump_heat_w")
ENERGY_KEYS = ("Q_e_cycle_w", "Q_e_hx_w", "Q_c_cycle_w", "Q_c_hx_w", "W_r_w", "P_comp_el_w", "Q_fcu_w", "Q_cold_pump_heat_w",
               "Q_cold_tank_ambient_w", "Q_hot_load_w", "Q_hot_tank_loss_w", "cold_tank_net_w", "cold_tank_dTdt_K_per_h", "hot_tank_net_w",
               "hot_tank_dTdt_K_per_h")
PRINCIPLE = (
    "穩態求解以設備模型與邊界條件聯立求蒸發溫度 Te、冷凝溫度 Tc（整體穩態另含水桶溫度），使各設備的冷媒流率與能量收支一致。",
    "準穩態固定水桶溫度，整體穩態要求水桶能量殘差為零；兩者分開列出，不混用。",
    "COP 依邊界分別計算：含未知電力項時只為部分邊界，不以 0 填補。系統 COP 分子只含 FCU 乾盤管顯熱，不是總冷房能力。",
)


class SteadyTab(EngineeringTab):
    """穩態求解。"""

    key, title, icon = "steady", "穩態求解", ft.Icons.HUB_OUTLINED
    cases = ("C05",)

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self.variant = "C05-WQ"
        self.show_params = False
        self.show_solver = False

    def _set(self, attr: str, value: Any) -> None:
        setattr(self, attr, value)
        self.touch()

    def _section(self, key: str, title: str, *controls: ft.Control, icon: ft.IconData | None = None) -> ft.Control:
        """預設收合的區塊（展開狀態跨重建保留）。"""
        return collapsible_card(title, *controls, section_key=f"steady:{key}", open_sections=self.ctx.open_sections, icon=icon)

    def _solver(self, solver: dict[str, Any]) -> ft.Control:
        starts = solver.get("starts", [])
        rows = [[str(i + 1), fmt(st.get("start")), st.get("method", ""), "是" if st.get("success") else "否", fmt(st.get("x")),
                 str(st.get("nfev", "")), st.get("message", "")] for i, st in enumerate(starts)]
        evals: list[list[str]] = []
        if self.show_solver:
            for i, st in enumerate(starts):
                for j, ev in enumerate(st.get("evaluations", [])):
                    evals.append([f"{i + 1}.{j + 1}", fmt(ev.get("x"), 8), fmt(ev.get("residual_scaled"), 6), ev.get("error") or ""])
        return card("D. 完整求解紀錄", caption("每列是一組初值的求解結果；展開後的「函數評估」是求解器計算殘差的每個試探點（含線搜尋與數值微分），"
                                     "不是被接受的迭代步。"), caption(f"未知數 {', '.join(solver.get('unknowns', []))}；尺度 {fmt(solver.get('scale_w'))} W。{solver.get('note', '')}"),
                    PagedTable(["初值", "初值向量", "方法", "收斂", "解（無因次）", "nfev", "訊息"], rows, [40, 160, 200, 40, 200, 50, 260]),
                    button("隱藏函數評估" if self.show_solver else "顯示每次函數評估（按需載入）", lambda _e: self._set("show_solver", not self.show_solver),
                           icon=ft.Icons.LIST_ALT),
                    *([PagedTable(["評估", "x", "殘差（無因次）", "錯誤"], evals, [60, 260, 260, 200], page_size=30)] if self.show_solver else []),
                    icon=ft.Icons.MANAGE_SEARCH)

    def _params(self, spec: dict[str, Any]) -> list[ft.Control]:
        """參數與來源：邊界條件、壓縮機參數與 C05 參數表（按需顯示）。"""
        boundary = [[k, *quantity(k, spec.get(k), 5)] for k in BOUNDARY_KEYS if k in spec]
        boundary = [[k, MODE_LABELS.get(str(v), SIDE_LABELS.get(str(v), v)), u] for k, v, u in boundary]
        comp = spec.get("compressor", {})
        return [PagedTable(["項目", "值", "單位"], boundary, [220, 200, 80], page_size=60),
                caption("壓縮機：" + "、".join(f"{k} {fmt(v, 5)}" for k, v in comp.items())),
                button("隱藏參數" if self.show_params else "顯示參數表", lambda _e: self._set("show_params", not self.show_params), icon=ft.Icons.TUNE),
                *([ParameterTable(self.ctx, ("C05",), show_filters=True)] if self.show_params else [])]

    def _advanced(self, entry: dict[str, Any], interp: list[Any]) -> list[ft.Control]:
        """進階結果：工程解讀、COP 表、警示；完整模式另含共同運轉點、能量平衡、求解紀錄與原始結果。"""
        res = entry["result"]
        out: list[ft.Control] = [
            card("C. 工程解讀", caption("以下由固定規則依實際結果產生（不使用 AI 服務）；資料不足時直接說明無法判定。"),
                 interpretation_view(interp, full=self.full), icon=ft.Icons.PSYCHOLOGY_ALT_OUTLINED),
            steady_summary(self.ctx, self.variant, self.touch),
            card("工程適用性（與數值收斂分開）",
                 *([caption(f"超出適用範圍：{n}", color=TOKENS.warning) for n in res.get("applicability_notes", [])]
                   or [caption("在模型適用範圍內（仍未經實機驗證）。")]), icon=ft.Icons.RULE),
            card("COP（依邊界）", PagedTable(["邊界", "COP", "狀態", "分子", "分母項", "未含項（未知）"], [cop_row(c) for c in res.get("cops", [])],
                                             [60, 70, 80, 220, 300, 220]),
                 ft.Row([caption("COP 邊界說明"), info_button(self.ctx, "COP_CYCLE"), info_button(self.ctx, "COP_UNIT"),
                         info_button(self.ctx, "COP_SYSTEM")], spacing=2), icon=ft.Icons.SPEED),
            card("警示", warnings_block(res.get("warnings", [])), icon=ft.Icons.WARNING_AMBER_OUTLINED),
        ]
        if not self.full:
            return [*out, caption("共同運轉點、殘差、完整求解紀錄與原始結果請切換到「完整工程」模式查看。")]
        return [*out,
                card("共同運轉點（解）", PagedTable(["未知數", "解", "單位"], [[k, *quantity(k, v, 8)] for k, v in res.get("unknowns", {}).items()],
                                             [180, 160, 80]),
                     PagedTable(["殘差方程", "殘差", "單位", "驗收門檻 W"], [[k, fmt(v, 4), "W", fmt(res.get("acceptance_w"), 4)]
                                                                      for k, v in res.get("residuals_w", {}).items()], [180, 140, 60, 120]),
                     kv_table(quantity_rows(res.get("values", {}), ["Te_k", "Tc_k", "m_r_kg_s", "pressure_ratio", "T_discharge_k", "eta_v",
                                                                      "evap_effectiveness", "cond_effectiveness", "T_cold_tank_k", "T_cond_in_k",
                                                                      "T_evap_water_in_k", "T_evap_water_out_k", "T_cond_out_k", "T_fcu_water_out_k",
                                                                      "T_fcu_air_out_k"])), icon=ft.Icons.HUB_OUTLINED),
                card("能量平衡與質量守恆", kv_table(quantity_rows(res.get("values", {}), list(ENERGY_KEYS))),
                     PagedTable(["檢查", "結果", "說明"], [[c[0], "通過" if c[1] else "未通過", c[2]] for c in res.get("checks", [])],
                                [200, 70, 560]), icon=ft.Icons.BALANCE),
                self._solver(res.get("solver", {})),
                FullResultView(entry, f" {self.variant} 完整結果")]

    def render(self) -> list[ft.Control]:
        s = self.session
        head = [caption("模型 B：以設備模型與邊界條件聯立求 Te、Tc（整體穩態另含水桶溫度）。")]
        if (n := stale_notice(self.ctx, ("C05",))) is not None:
            params = card("C05 參數", button("隱藏參數" if self.show_params else "顯示參數表", lambda _e: self._set("show_params", not self.show_params),
                                             icon=ft.Icons.TUNE),
                          *([ParameterTable(self.ctx, ("C05",), show_filters=True)] if self.show_params else []), icon=ft.Icons.TUNE)
            return [*head, n, steady_summary(self.ctx, self.variant, self.touch), params]
        r = s.case_results("C05") or {}
        if self.variant not in r:
            self.variant = next(iter(r))
        entry = r[self.variant]
        res = entry["result"]
        interp = (s.interpretation_bundle().get("c05") or {}).get(self.variant, [])
        variant_name = VARIANT_GUIDE.get(self.variant, (entry["label"], ""))
        return [
            chips([(k, f"{k} {VARIANT_GUIDE.get(k, (k, ''))[0]}") for k in r], self.variant, lambda v: self._set("variant", v)),
            caption(f"{variant_name[0]}：{variant_name[1]}。{res.get('message', '')}"),
            self._summary(res),
            card("物理意義與限制", *head,
                 explanation_card("穩態求解在算什麼", PRINCIPLE, terms=("TE", "TC", "QUASI", "STEADY", "COP_SYSTEM"), ctx=self.ctx,
                                  icon=ft.Icons.SCHOOL_OUTLINED),
                 caption("系統 COP 分子只含 FCU 乾盤管顯熱，不是總冷房能力。"), icon=ft.Icons.RULE),
            self._section("params", "參數與來源", *self._params(entry["spec"]), icon=ft.Icons.TUNE),
            self._energy_flow(entry),
            card("公式與圖表", FigureSlot(self.ctx, "C05_cop"), caption("COP 圖表依 C05 有效結果產生並快取。"), icon=ft.Icons.SHOW_CHART),
            self._section("advanced", "進階結果", *self._advanced(entry, interp), icon=ft.Icons.MANAGE_SEARCH),
        ]

    def _summary(self, res: dict[str, Any]) -> ft.Control:
        """摘要 KPI（每個數值旁有說明按鈕；COP 依邊界分開，缺項顯示未知）。"""
        v = res.get("values", {})
        tiles: list[ft.Control] = []
        for key in ("Te_k", "Tc_k", "m_r_kg_s", "Q_e_cycle_w", "Q_c_cycle_w", "P_comp_el_w", "W_r_w", "Q_fcu_w", "cold_tank_net_w", "hot_tank_net_w"):
            if key not in v:
                continue
            shown, unit = quantity(key, v[key], 4)
            tiles.append(ft.Row([kpi(label(key), shown, unit), field_info(self.ctx, key)], spacing=0, tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.START))
        for c in res.get("cops", []):
            if c.get("boundary") in ("循環", "主機", "系統", "雙效"):
                note = {"complete": "完整邊界（非實測）", "partial": "部分結果：含未知項未計"}.get(c.get("status"), "無法定義：缺少必要項（不以 0 填補）")
                term = {"循環": "COP_CYCLE", "主機": "COP_UNIT", "系統": "COP_SYSTEM", "雙效": "COP_DUAL"}[c["boundary"]]
                shown = fmt(c.get("value"), 4) if c.get("value") is not None else "未知"
                tiles.append(ft.Row([kpi(f"{c['boundary']} COP", shown, "—", note=note), info_button(self.ctx, term)],
                                    spacing=0, tight=True, vertical_alignment=ft.CrossAxisAlignment.START))
        state = "數值收斂" if res.get("success") else "數值求解失敗"
        scope = "；超出模型適用範圍" if res.get("applicability") == "outside" else ""
        return card("A. 主要結果摘要", ft.Row(tiles, wrap=True) if tiles else caption("目前資料不足，無法判定。"),
                    ft.Row([caption(f"求解狀態：{state}{scope}", color=TOKENS.error if not res.get("success") else
                                    (TOKENS.warning if scope else TOKENS.text_secondary)), info_button(self.ctx, "CONVERGE"),
                            info_button(self.ctx, "APPLICABILITY")], spacing=2),
                    icon=ft.Icons.SUMMARIZE_OUTLINED)

    def _energy_flow(self, entry: dict[str, Any]) -> ft.Control:
        """系統能量流向（標示每一項屬於哪個邊界；未知功率不以 0 顯示）。"""
        rows = []
        for r in energy_flow(entry):
            shown, unit = quantity("x_w", r["value_w"], 4)
            rows.append([r["item"], shown, unit if r["value_w"] is not None else "", r["boundary"], r["note"]])
        return card("B. 系統能量流向", caption("能量守恆：冷凝器排熱 ≈ 蒸發器吸熱 ＋ 冷媒側壓縮功；電力項只進入各自的 COP 邊界。「未知」表示沒有可靠資料，不是 0。"),
                    PagedTable(["項目", "數值", "單位", "所屬邊界", "說明"], rows, [220, 90, 50, 150, 380]) if rows
                    else text("目前資料不足，無法判定（求解失敗或尚未計算）。"), icon=ft.Icons.MOVING)
