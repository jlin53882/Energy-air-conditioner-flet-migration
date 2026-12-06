"""03 設備模型：冷凍循環（C01，模型 A）與壓縮機、蒸發器、冷凝器、膨脹裝置、水泵、FCU 的獨立計算（C02）。"""

from __future__ import annotations

from typing import Any

import flet as ft

from .context import EngineeringTab
from .parameter_editor import ParameterEditor
from .presentation import fmt, quantity, quantity_rows
from .widgets import FigureSlot, FullResultView, PagedTable, button, caption, card, chips, kv_table, stale_notice, warnings_block

DEVICES = (("cycle", "冷凍循環"), ("compressor", "壓縮機"), ("evaporator", "蒸發器"), ("condenser", "冷凝器"), ("expansion", "膨脹裝置"),
           ("pump", "水泵"), ("fcu", "FCU"))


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

    def _cycle(self) -> list[ft.Control]:
        if (n := stale_notice(self.ctx, ("C01",))) is not None:
            return [n]
        res = self.session.case_results("C01") or {}
        variants = list(res)
        if self.variant not in res:
            self.variant = variants[0]
        r = res[self.variant]
        states = [[st["key"], st["label"], *[" ".join(quantity(k, st[k], 6)) for k in ("pressure_pa", "temperature_k", "enthalpy_j_kg",
                                                                                     "entropy_j_kgk", "density_kg_m3")],
                   fmt(st["quality"], 4), st["phase"]] for st in r["states"]]
        checks = [[c[0], "通過" if c[1] else "未通過", c[2]] for c in r["checks"]]
        return [
            chips([(v, v) for v in variants], self.variant, lambda v: self._set("variant", v)),
            caption(f"{r['label']}。{r['kind_note']}"),
            card("狀態點", PagedTable(["點", "位置", "P", "T", "h", "s", "ρ", "乾度", "相態"], states, [30, 120, 110, 100, 110, 120, 110, 60, 100]),
                 icon=ft.Icons.TIMELINE),
            card("循環性能", kv_table(quantity_rows(r["summary"])), icon=ft.Icons.SPEED),
            card("檢查", PagedTable(["項目", "結果", "說明"], checks, [160, 70, 520]), warnings_block(r["warnings"]), icon=ft.Icons.RULE),
            card("P-h／T-s 圖（重用既有熱力圖模組）", ft.Row([FigureSlot(self.ctx, "C01_ph", width=560), FigureSlot(self.ctx, "C01_ts", width=560)],
                                                       wrap=True), caption("圖表為 C01-D；同一組有效結果只產生一次。"), icon=ft.Icons.SHOW_CHART),
        ]

    def _device(self, key: str) -> list[ft.Control]:
        if (n := stale_notice(self.ctx, ("C02",))) is not None:
            return [n]
        res = self.session.case_results("C02") or {}
        if key == "fcu":
            f = res.get("fcu_table_8_1_1", {})
            states = [[name, *[fmt(f[side].get(k), 6) for k in ("Tdb", "Twb", "Tdp", "RH", "W", "H")]] for side, name in (("inlet", "進風"), ("outlet", "出風"))
                      if side in f]
            return [card("FCU（表 8.1.1 指定狀態，濕空氣服務）", PagedTable(["狀態", "Tdb [K]", "Twb [K]", "Tdp [K]", "RH [—]", "W [kg/kg]", "h [J/kg]"],
                                                                     states, [60, 90, 90, 90, 70, 100, 100]),
                         kv_table(quantity_rows(f)), warnings_block(f.get("warnings", [])), icon=ft.Icons.AIR)]
        if key == "condenser":
            blocks = [card("冷凝器 ε-NTU", kv_table(quantity_rows(res.get("condenser", {}))), warnings_block(res.get("condenser", {}).get("warnings", [])),
                           icon=ft.Icons.WHATSHOT_OUTLINED),
                      card("設計點 UA（Q = UA·F·LMTD 反推，校正用途）",
                           kv_table([*quantity_rows(res.get("lmtd_demo", {})),
                                     ["設計 UA（H1 重算）", *quantity("condenser_design_ua_w_k", res.get("condenser_design_ua_w_k"))]]),
                           icon=ft.Icons.CALCULATE_OUTLINED)]
            return blocks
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
        body = self._cycle() if self.device == "cycle" else self._device(self.device)
        case_id = "C01" if self.device == "cycle" else "C02"
        full: list[ft.Control] = []
        if s.case_validity(case_id) == "valid":
            full = [FullResultView(s.case_results(case_id), f" {case_id} 完整結果")]
        params: list[ft.Control] = [ParameterEditor(self.ctx, (case_id,), show_filters=False)] if self.show_params else []
        return [
            ft.Row([chips(DEVICES, self.device, lambda v: self._set("device", v)),
                    button(f"計算 {case_id}", lambda _e: self.ctx.request_run((case_id,)), icon=ft.Icons.PLAY_ARROW_ROUNDED,
                           disabled=s.running)], wrap=True),
            caption("每個設備為獨立模型；循環為指定設計點（模型 A），不代表設備已匹配。共同運轉點見「穩態求解」。"),
            *body, *full,
            card(f"{case_id} 參數", button("隱藏參數" if self.show_params else "顯示並修改本頁參數", lambda _e: self._set("show_params", not self.show_params),
                                          icon=ft.Icons.TUNE), *params, icon=ft.Icons.TUNE),
        ]
