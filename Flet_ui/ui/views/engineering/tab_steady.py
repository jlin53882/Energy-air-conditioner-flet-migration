"""06 穩態求解：邊界條件、設備共同運轉點、質量守恆、能量平衡、COP（依邊界）與求解紀錄（C05，模型 B）。"""

from __future__ import annotations

from typing import Any

import flet as ft

from .context import EngineeringTab
from .parameter_editor import ParameterEditor
from .presentation import cop_row, fmt, quantity, quantity_rows
from .widgets import FigureSlot, FullResultView, PagedTable, button, caption, card, chips, kv_table, stale_notice, warnings_block

MODE_LABELS = {"quasi_steady": "準穩態（固定水桶溫度）", "whole_steady": "整體穩態（水桶能量殘差為零）"}
SIDE_LABELS = {"water": "水冷", "air": "氣冷"}
BOUNDARY_KEYS = ("fluid", "reference_state", "mode", "condenser_side", "superheat_k", "subcooling_k", "frequency_hz", "evaporator_ua_w_k",
                 "chilled_water_flow_kg_s", "condenser_ua_w_k", "condenser_flow_kg_s", "condenser_inlet_k", "cold_tank_k", "ambient_k",
                 "cold_tank_ua_w_k", "hot_tank_ua_w_k", "hot_load_ua_w_k", "hot_load_sink_k", "tank_mass_kg", "cold_pump_heat_w", "hot_pump_heat_w")
ENERGY_KEYS = ("Q_e_cycle_w", "Q_e_hx_w", "Q_c_cycle_w", "Q_c_hx_w", "W_r_w", "P_comp_el_w", "Q_fcu_w", "Q_cold_pump_heat_w",
               "Q_cold_tank_ambient_w", "Q_hot_load_w", "Q_hot_tank_loss_w", "cold_tank_net_w", "cold_tank_dTdt_K_per_h", "hot_tank_net_w",
               "hot_tank_dTdt_K_per_h")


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

    def _solver(self, solver: dict[str, Any]) -> ft.Control:
        starts = solver.get("starts", [])
        rows = [[str(i + 1), fmt(st.get("start")), st.get("method", ""), "是" if st.get("success") else "否", fmt(st.get("x")),
                 str(st.get("nfev", "")), st.get("message", "")] for i, st in enumerate(starts)]
        evals: list[list[str]] = []
        if self.show_solver:
            for i, st in enumerate(starts):
                for j, ev in enumerate(st.get("evaluations", [])):
                    evals.append([f"{i + 1}.{j + 1}", fmt(ev.get("x"), 8), fmt(ev.get("residual_scaled"), 6), ev.get("error") or ""])
        return card("求解紀錄", caption(f"未知數 {', '.join(solver.get('unknowns', []))}；尺度 {fmt(solver.get('scale_w'))} W。{solver.get('note', '')}"),
                    PagedTable(["初值", "初值向量", "方法", "收斂", "解（無因次）", "nfev", "訊息"], rows, [40, 160, 200, 40, 200, 50, 260]),
                    button("隱藏函數評估" if self.show_solver else "顯示每次函數評估（按需載入）", lambda _e: self._set("show_solver", not self.show_solver),
                           icon=ft.Icons.LIST_ALT),
                    *([PagedTable(["評估", "x", "殘差（無因次）", "錯誤"], evals, [60, 260, 260, 200], page_size=30)] if self.show_solver else []),
                    icon=ft.Icons.MANAGE_SEARCH)

    def render(self) -> list[ft.Control]:
        s = self.session
        head = [ft.Row([button("計算 C05", lambda _e: self.ctx.request_run(("C05",)), icon=ft.Icons.PLAY_ARROW_ROUNDED, disabled=s.running)]),
                caption("模型 B：以設備模型與邊界條件聯立求 Te、Tc（整體穩態另含水桶溫度）。準穩態與整體穩態分開；COP 依邊界分別計算，"
                        "含未知電力項時只為部分邊界，不以 0 填補。")]
        params = card("C05 參數", button("隱藏參數" if self.show_params else "顯示並修改運轉點參數", lambda _e: self._set("show_params", not self.show_params),
                                         icon=ft.Icons.TUNE),
                      *([ParameterEditor(self.ctx, ("C05",), show_filters=True)] if self.show_params else []), icon=ft.Icons.TUNE)
        if (n := stale_notice(self.ctx, ("C05",))) is not None:
            return [*head, n, params]
        r = s.case_results("C05") or {}
        if self.variant not in r:
            self.variant = next(iter(r))
        entry = r[self.variant]
        res, spec = entry["result"], entry["spec"]
        boundary = [[k, *quantity(k, spec.get(k), 5)] for k in BOUNDARY_KEYS if k in spec]
        boundary = [[k, MODE_LABELS.get(str(v), SIDE_LABELS.get(str(v), v)), u] for k, v, u in boundary]
        comp = spec.get("compressor", {})
        unknowns = [[k, *quantity(k, v, 8)] for k, v in res.get("unknowns", {}).items()]
        residuals = [[k, fmt(v, 4), "W", fmt(res.get("acceptance_w"), 4)] for k, v in res.get("residuals_w", {}).items()]
        checks = [[c[0], "通過" if c[1] else "未通過", c[2]] for c in res.get("checks", [])]
        return [
            *head,
            chips([(k, k) for k in r], self.variant, lambda v: self._set("variant", v)),
            caption(f"{entry['label']}：{res.get('message', '')}"),
            card("工程適用性（與數值收斂分開）",
                 *([caption(f"超出適用範圍：{n}") for n in res.get("applicability_notes", [])]
                   or [caption("在模型適用範圍內（仍未經實機驗證）。")]),
                 caption("系統 COP 分子只含 FCU 乾盤管顯熱，不是總冷房能力。"), icon=ft.Icons.RULE),
            card("邊界條件", PagedTable(["項目", "值", "單位"], boundary, [220, 200, 80], page_size=60),
                 caption("壓縮機：" + "、".join(f"{k} {fmt(v, 5)}" for k, v in comp.items())), icon=ft.Icons.BORDER_OUTER),
            card("共同運轉點（解）", PagedTable(["未知數", "解", "單位"], unknowns, [180, 160, 80]),
                 PagedTable(["殘差方程", "殘差", "單位", "驗收門檻 W"], residuals, [180, 140, 60, 120]),
                 kv_table(quantity_rows(res.get("values", {}), ["Te_k", "Tc_k", "m_r_kg_s", "pressure_ratio", "T_discharge_k", "eta_v",
                                                                  "evap_effectiveness", "cond_effectiveness", "T_cold_tank_k", "T_cond_in_k",
                                                                  "T_evap_water_in_k", "T_evap_water_out_k", "T_cond_out_k", "T_fcu_water_out_k",
                                                                  "T_fcu_air_out_k"])), icon=ft.Icons.HUB_OUTLINED),
            card("能量平衡與質量守恆", kv_table(quantity_rows(res.get("values", {}), list(ENERGY_KEYS))),
                 PagedTable(["檢查", "結果", "說明"], checks, [200, 70, 560]), icon=ft.Icons.BALANCE),
            card("COP（依邊界）", PagedTable(["邊界", "COP", "狀態", "分子", "分母項", "未含項（未知）"], [cop_row(c) for c in res.get("cops", [])],
                                             [60, 70, 80, 220, 300, 220]),
                 FigureSlot(self.ctx, "C05_cop"), icon=ft.Icons.SPEED),
            self._solver(res.get("solver", {})),
            card("警示", warnings_block(res.get("warnings", [])), icon=ft.Icons.WARNING_AMBER_OUTLINED),
            FullResultView(entry, f" {self.variant} 完整結果"), params,
        ]
