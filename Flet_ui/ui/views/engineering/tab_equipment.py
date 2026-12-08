"""03 設備模型：冷凍循環（C01，模型 A）與壓縮機、蒸發器、冷凝器、膨脹裝置、水泵、FCU 的獨立計算（C02）。

版面順序（所有設備頁一致）：摘要 KPI → 物理意義與限制 → 參數與來源（收合）→ 公式與圖表 → 進階結果（收合或完整模式）。
"""

from __future__ import annotations

from typing import Any

import flet as ft

from ...theme import TOKENS
from .collapsible import collapsible_card
from .context import EngineeringTab
from .explain import explanation_card
from .parameter_table import ParameterTable
from .presentation import fmt, quantity, quantity_rows
from .widgets import FigureSlot, FullResultView, PagedTable, button, caption, card, chips, kpi, kv_table, stale_notice, warnings_block

DEVICES = (("cycle", "冷凍循環"), ("compressor", "壓縮機"), ("evaporator", "蒸發器"), ("condenser", "冷凝器"), ("expansion", "膨脹裝置"),
           ("pump", "水泵"), ("fcu", "FCU"))

SUMMARY_FIRST = ["cop_cycle_cooling", "refrigeration_capacity_w", "compressor_power_w", "heat_rejection_w", "mass_flow_kg_s"]

# 設備原理說明（段落, 相關術語）；文字為教學說明，數值一律來自模型結果
PRINCIPLES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "cycle": (("冷媒在蒸發器低壓蒸發吸熱（冷量），經壓縮機升壓升溫，在冷凝器高壓冷凝放熱（排熱），再經膨脹裝置降壓回到蒸發器。",
               "C01 的 Te、Tc 由使用者指定，不是設備耦合求得；所以 C01 的 COP 是「指定設計點的循環 COP」，不代表設備實際會在此點運轉。",
               "COP_cycle = 冷凍效果 ÷ 比壓縮功：Te 越高或 Tc 越低，壓縮比越小，COP 越高。"),
              ("TE", "TC", "SH", "SC", "QE_SPEC", "W_SPEC", "COP_CYCLE", "PR")),
    "compressor": (("壓縮機把吸氣（低壓過熱蒸氣）壓縮成高壓高溫排氣。質量流率 = 容積效率 × 理論排氣量 × 轉速 × 吸氣密度。",
                    "冷媒側功率 W_r = ṁ × (h_等熵排氣 − h_吸氣) ÷ 等熵效率；電功率 P_el = W_r ÷ 機電效率。",
                    "目前效率是相似型號壓縮機的類比資料（非本機實測）；類比擬合研究見「研究分析」。"),
                   ("VD", "ETA_V", "ETA_IS", "ETA_EM", "W_R", "P_EL", "T_DIS", "ANALOG")),
    "evaporator": (("蒸發器中冷媒近似等溫蒸發，冰水被冷卻。模型採 ε-NTU：Q = ε × C_水 × (T_水進 − Te)，ε = 1 − exp(−NTU)，NTU = UA ÷ C_水。",
                    "UA 越大、水流量越大，同樣 Te 下熱量越大；UA 為研究情境值，尚無本機實測。"),
                   ("UA", "NTU", "EPS", "C_RATE", "APPROACH", "LMTD")),
    "condenser": (("冷凝器中冷媒去過熱、冷凝、過冷，熱量交給熱水或室外空氣。模型把整體視為等溫相變 ε-NTU（未分區）。",
                   "設計點 UA 由歷史選型資料以 Q = UA·LMTD 反推，屬於校正，不是獨立驗證。"),
                  ("UA", "LMTD", "ZONE_DSH", "ZONE_COND", "ZONE_SC", "CALIB")),
    "expansion": (("膨脹裝置等焓節流：h_出 = h_進，壓力降到蒸發壓力，部分液體閃蒸成氣體（出口乾度 x）。",
                   "出口乾度越高，蒸發器可用的冷凍效果越小。"),
                  ("H", "X", "PE")),
    "pump": (("水泵水力功率 = ρ g Q H；電功率需要水泵與馬達效率或量測實功率。",
              "銘牌視在功率（VA）不是實功率（W）；功率因數 PF 未知時，水泵電功率只能是情境值。"),
             ("HEAD", "P_HYD", "ETA_PUMP", "S_VA", "P_REAL", "PF")),
    "fcu": (("FCU 以冰水冷卻空氣：盤管表面溫度低於空氣露點時會除濕（濕盤管），否則只降溫（乾盤管）。",
             "本模型的 FCU 熱量只含乾盤管顯熱；進風露點高於冰水進水溫度時，乾盤管假設不適用，結果只能作探索情境。"),
            ("TDB", "TWB", "TDP", "RH", "Q_SENS", "Q_LAT", "SHR", "DRY_COIL", "WET_COIL")),
}


class EquipmentTab(EngineeringTab):
    """設備模型。"""

    key, title, icon = "equipment", "設備模型", ft.Icons.PRECISION_MANUFACTURING_OUTLINED
    cases = ("C01", "C02")

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self.device = "cycle"
        self.variant = "C01-D"
        self.show_params = False

    def _set(self, attr: str, value: Any) -> None:
        setattr(self, attr, value)
        self.touch()

    def _section(self, key: str, title: str, *controls: ft.Control, icon: ft.IconData | None = None) -> ft.Control:
        """預設收合的區塊（展開狀態跨重建保留）。"""
        return collapsible_card(title, *controls, section_key=f"equipment:{key}", open_sections=self.ctx.open_sections, icon=icon)

    def _summary(self, title: str, data: dict[str, Any], note: str) -> ft.Control:
        """摘要 KPI（最多四項數值結果；性能指標優先，文字欄位不當成 KPI）。"""
        numeric = [k for k, v in data.items() if isinstance(v, (int, float)) and not isinstance(v, bool)]
        keys = sorted(numeric, key=lambda k: SUMMARY_FIRST.index(k) if k in SUMMARY_FIRST else len(SUMMARY_FIRST))[:4]
        tiles = [kpi(r[0], r[1], r[2]) for r in quantity_rows(data, keys)]
        return card(title, ft.Row(tiles, wrap=True, spacing=TOKENS.spacing_sm) if tiles else caption("目前資料不足，無法判定。"),
                    caption(note), icon=ft.Icons.SUMMARIZE_OUTLINED)

    def _cycle_parts(self, r: dict[str, Any]) -> list[ft.Control]:
        """冷凍循環的狀態點、循環性能與檢查（進階結果）。"""
        states = [[st["key"], st["label"], *[" ".join(quantity(k, st[k], 6)) for k in ("pressure_pa", "temperature_k", "enthalpy_j_kg",
                                                                                     "entropy_j_kgk", "density_kg_m3")],
                   fmt(st["quality"], 4), st["phase"]] for st in r["states"]]
        checks = [[c[0], "通過" if c[1] else "未通過", c[2]] for c in r["checks"]]
        return [
            caption(f"{r['label']}。{r['kind_note']}"),
            card("狀態點", PagedTable(["點", "位置", "P", "T", "h", "s", "ρ", "乾度", "相態"], states, [30, 120, 110, 100, 110, 120, 110, 60, 100]),
                 icon=ft.Icons.TIMELINE),
            card("循環性能", kv_table(quantity_rows(r["summary"])), icon=ft.Icons.SPEED),
            card("檢查", PagedTable(["項目", "結果", "說明"], checks, [160, 70, 520]), warnings_block(r["warnings"]), icon=ft.Icons.RULE),
        ]

    def _device(self, key: str, res: dict[str, Any]) -> list[ft.Control]:
        """非循環設備的進階結果（FCU、冷凝器、其他設備）。"""
        if key == "fcu":
            f = res.get("fcu_table_8_1_1", {})
            states = [[name, *[fmt(f[side].get(k), 6) for k in ("Tdb", "Twb", "Tdp", "RH", "W", "H")]] for side, name in (("inlet", "進風"), ("outlet", "出風"))
                      if side in f]
            return [card("FCU（表 8.1.1 指定狀態，濕空氣服務）", PagedTable(["狀態", "Tdb [K]", "Twb [K]", "Tdp [K]", "RH [—]", "W [kg/kg]", "h [J/kg]"],
                                                                     states, [60, 90, 90, 90, 70, 100, 100]),
                         kv_table(quantity_rows(f)), warnings_block(f.get("warnings", [])), icon=ft.Icons.AIR)]
        if key == "condenser":
            return [card("冷凝器 ε-NTU", kv_table(quantity_rows(res.get("condenser", {}))), warnings_block(res.get("condenser", {}).get("warnings", [])),
                         icon=ft.Icons.WHATSHOT_OUTLINED),
                    card("設計點 UA（Q = UA·F·LMTD 反推，校正用途）",
                         kv_table([*quantity_rows(res.get("lmtd_demo", {})),
                                   ["設計 UA（H1 重算）", *quantity("condenser_design_ua_w_k", res.get("condenser_design_ua_w_k"))]]),
                         icon=ft.Icons.CALCULATE_OUTLINED)]
        data = res.get(key, {})
        extra: list[ft.Control] = []
        if key == "expansion" and data.get("lever_rule_note"):
            extra.append(caption(data["lever_rule_note"]))
        if key == "pump":
            extra += [caption(n) for n in data.get("notes", [])]
        return [card(dict(DEVICES)[key], kv_table(quantity_rows(data)), *extra, warnings_block(data.get("warnings", [])),
                     icon=ft.Icons.SETTINGS_INPUT_COMPONENT)]

    def render(self) -> list[ft.Control]:
        s = self.session
        cycle = self.device == "cycle"
        case_id = "C01" if cycle else "C02"
        dev_name = dict(DEVICES)[self.device]
        paragraphs, terms = PRINCIPLES[self.device]
        head = [chips(DEVICES, self.device, lambda v: self._set("device", v)),
                caption("每個設備為獨立模型；循環為指定設計點（模型 A），不代表設備已匹配。共同運轉點見「穩態求解」。")]
        principle = card("物理意義與限制", explanation_card(f"{dev_name}原理", paragraphs, terms=terms, ctx=self.ctx,
                                                       icon=ft.Icons.SCHOOL_OUTLINED), icon=ft.Icons.RULE)
        params = self._section("params", f"{case_id} 參數與來源",
                               button("隱藏參數" if self.show_params else "顯示參數表", lambda _e: self._set("show_params", not self.show_params),
                                      icon=ft.Icons.TUNE),
                               *([ParameterTable(self.ctx, (case_id,), show_filters=False)] if self.show_params else []), icon=ft.Icons.TUNE)
        if (n := stale_notice(self.ctx, (case_id,))) is not None:
            return [*head, n, principle, params]
        res = s.case_results(case_id) or {}
        if cycle:
            variants = list(res)
            if self.variant not in res:
                self.variant = variants[0]
            r = res[self.variant]
            summary = self._summary(f"摘要 KPI（{self.variant}）", r["summary"],
                                    f"{r['label']}。來源：C01 {self.variant}（指定設計點，理論模型 A）")
            figures = card("公式與圖表（P-h／T-s，C01-D）", ft.Row([FigureSlot(self.ctx, "C01_ph", width=560), FigureSlot(self.ctx, "C01_ts", width=560)],
                                                               wrap=True), caption("圖表為 C01-D；同一組有效結果只產生一次。"), icon=ft.Icons.SHOW_CHART)
            advanced_body = [chips([(v, v) for v in variants], self.variant, lambda v: self._set("variant", v)), *self._cycle_parts(r)]
            full_data: Any = res
        else:
            key_data = {"fcu": "fcu_table_8_1_1", "condenser": "condenser"}.get(self.device, self.device)
            data = res.get(key_data, {}) if isinstance(res.get(key_data), dict) else {}
            summary = self._summary(f"摘要 KPI（{dev_name}）", data, f"來源：C02 理論模型（{dev_name}，獨立計算）")
            figures = caption("此設備沒有圖表；數值與警示見進階結果。")
            advanced_body = self._device(self.device, res)
            full_data = res
        full: list[ft.Control] = []
        if s.case_validity(case_id) == "valid" and self.full:
            full = [FullResultView(full_data, f" {case_id} 完整結果")]
        return [*head, summary, principle, params, figures,
                self._section("advanced", "進階結果", *advanced_body, *full, icon=ft.Icons.MANAGE_SEARCH)]
