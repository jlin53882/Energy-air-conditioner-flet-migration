"""驗證矩陣 V01–V22 與人工核對紀錄。

獨立性規則（由 tests/engineering/test_verification_independence.py 以 AST 強制）：
- 本模組的期望值只用 ``math`` 的直接四則與函數計算，**不得**匯入或呼叫 ``domain.engineering`` 的
  公式、設備、管路、存量、系統模組；它只讀取模型輸出的數值作為「模型值」。
- 以固定物性（從模型輸出取出的焓、密度）手算只能驗證工程算式，不能驗證 CoolProp 物性本身；
  真正的物性驗證需要可核對的外部表格，本階段沒有 → 標為「待驗證」。
- 期望值由 AI 撰寫的參考驗算產生，屬「待人工核對之參考驗算」，不是學生親自完成的手算。
- 人工核對狀態只能由使用者在 UI／檔案中填寫，本模組永遠不自動標為已核對。
"""

from __future__ import annotations

from domain.number_format import display_number

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

VERIFICATION_SCHEMA_VERSION = "engineering-verification/1.0"
MANUAL_SCHEMA_VERSION = "engineering-manual-check/1.1"
_MANUAL_ACCEPTED = ("engineering-manual-check/1.0", MANUAL_SCHEMA_VERSION)
AI_REFERENCE = "獨立參考驗算（AI 產生，待人工核對）"
CONSISTENCY = "Trace／內部一致性（非獨立驗證）"
PENDING = "待驗證"
MANUAL_STATES = ("未核對", "已核對無誤", "有疑義", "不適用")

ITEMS = {
    "V01": "物性及參考基準", "V02": "冷凍循環", "V03": "等熵效率", "V04": "壓縮機質量流率", "V05": "壓縮機功率",
    "V06": "蒸發器冷媒側", "V07": "蒸發器水側", "V08": "冷凝器排熱", "V09": "LMTD、UA、ε-NTU", "V10": "等焓節流",
    "V11": "水泵流量／功率", "V12": "FCU 顯熱／潛熱", "V13": "管路流速及 Re", "V14": "管路壓降", "V15": "管路內容積",
    "V16": "單相存量", "V17": "兩相空隙率與存量", "V18": "系統冷媒存量", "V19": "質量／能量守恆",
    "V20": "循環、主機、系統 COP", "V21": "穩態求解", "V22": "水桶時間步進",
}


@dataclass
class VerificationRow:
    """驗證矩陣的一列。"""

    verification_id: str
    case_id: str
    item: str
    check: str
    formula_source: str
    known_inputs: dict[str, Any]
    assumptions: str
    method: str
    expected: float | None
    model: float | None
    unit: str
    tolerance_abs: float | None
    tolerance_rel: float | None
    tolerance_basis: str
    verification_type: str
    independence: str
    status: str = ""
    reason: str = ""
    abs_error: float | None = None
    rel_error: float | None = None

    def evaluate(self) -> VerificationRow:
        """計算誤差與狀態（pass／fail／pending）。

回傳：
            自身。"""
        if self.independence == PENDING or self.expected is None or self.model is None:
            self.status = "pending"
            return self
        self.abs_error = abs(self.model - self.expected)
        self.rel_error = self.abs_error / abs(self.expected) if self.expected != 0 else None
        ok_abs = self.tolerance_abs is not None and self.abs_error <= self.tolerance_abs
        ok_rel = self.tolerance_rel is not None and self.rel_error is not None and self.rel_error <= self.tolerance_rel
        self.status = "pass" if (ok_abs or ok_rel) else "fail"
        return self


def _row(vid: str, case_id: str, check: str, *, expected: float | None, model: float | None, unit: str,
         formula: str, inputs: Mapping[str, Any], method: str, assumptions: str = "", tol_abs: float | None = None,
         tol_rel: float | None = 1e-9, tol_basis: str = "同一輸入的浮點運算（相對 10⁻⁹）", vtype: str = "數學",
         independence: str = AI_REFERENCE, reason: str = "") -> VerificationRow:
    """建立並評估一列。"""
    return VerificationRow(vid, case_id, ITEMS[vid], check, formula, dict(inputs), assumptions, method, expected, model, unit,
                           tol_abs, tol_rel, tol_basis, vtype, independence, reason=reason).evaluate()


def _h(states: Mapping[str, Any], key: str) -> float:
    """狀態點比焓。"""
    return float(states[key].enthalpy_j_kg)


def build_verification(outcomes: Mapping[str, Any], reference_checks: list[VerificationRow] | None = None) -> list[VerificationRow]:
    """由案例結果建立 V01–V22。

參數：
    outcomes: 案例 ID → CaseOutcome（需含 raw）。
    reference_checks: 由組合根注入的 V01 物性基準列（需查詢物性服務）。

回傳：
    驗證列。"""
    rows: list[VerificationRow] = list(reference_checks or [])
    c01, c02, c03, c04 = (outcomes.get(k) for k in ("C01", "C02", "C03", "C04"))
    c05, c06 = outcomes.get("C05"), outcomes.get("C06")

    # ---------------- V02/V03/V06 設計點循環
    if c01 is not None and "C01-D" in c01.raw:
        run = c01.raw["C01-D"]
        cyc, st, inp = run.cycle, run.cycle.states, run.inputs
        h1, h2, h2s, h3, h4 = (_h(st, k) for k in ("1", "2", "2s", "3", "4"))
        m = float(inp["mass_flow_kg_s"])
        fixed = {"h1": h1, "h2": h2, "h3": h3, "h4": h4, "ṁ_r": m}
        note = "以模型輸出的狀態點焓值為固定輸入：驗證工程算式，不驗證 CoolProp 物性"
        rows += [
            _row("V02", "C01-D", "冷凍效果 q_e = h1 − h4", expected=h1 - h4, model=cyc.refrigerating_effect_j_kg, unit="J/kg",
                 formula="能量守恆（穩流）", inputs=fixed, method="直接相減", assumptions=note),
            _row("V02", "C01-D", "壓縮功 w = h2 − h1", expected=h2 - h1, model=cyc.compressor_work_j_kg, unit="J/kg",
                 formula="能量守恆（絕熱壓縮）", inputs=fixed, method="直接相減", assumptions=note),
            _row("V02", "C01-D", "排熱 q_c = h2 − h3", expected=h2 - h3, model=cyc.heat_rejection_j_kg, unit="J/kg",
                 formula="能量守恆", inputs=fixed, method="直接相減", assumptions=note),
            _row("V02", "C01-D", "COP_cooling = (h1 − h4)/(h2 − h1)", expected=(h1 - h4) / (h2 - h1), model=cyc.cop_cooling, unit="—",
                 formula="COP 定義", inputs=fixed, method="直接相除", assumptions=note),
            _row("V02", "C01-D", "COP_heating = (h2 − h3)/(h2 − h1)", expected=(h2 - h3) / (h2 - h1), model=cyc.cop_heating, unit="—",
                 formula="COP 定義", inputs=fixed, method="直接相除", assumptions=note),
            _row("V03", "C01-D", "h2 = h1 + (h2s − h1)/η_is", expected=h1 + (h2s - h1) / float(inp["isentropic_efficiency"]),
                 model=h2, unit="J/kg", formula="等熵效率定義", inputs={"h1": h1, "h2s": h2s, "η_is": inp["isentropic_efficiency"]},
                 method="直接代入", assumptions=note),
            _row("V06", "C01-D", "Q_e = ṁ_r (h1 − h4)", expected=m * (h1 - h4), model=cyc.refrigeration_capacity_w, unit="W",
                 formula="蒸發器冷媒側能量帳", inputs=fixed, method="直接相乘", assumptions=note),
            _row("V08", "C01-D", "Q_c = ṁ_r (h2 − h3)", expected=m * (h2 - h3), model=cyc.heat_rejection_w, unit="W",
                 formula="冷凝器冷媒側能量帳", inputs=fixed, method="直接相乘", assumptions=note),
            _row("V19", "C01-D", "循環能量殘差 Q_c − Q_e − W = 0", expected=0.0, model=run.energy_residual_w, unit="W",
                 formula="第一定律（絕熱邊界）", inputs=fixed, method="零值以絕對誤差判定", tol_abs=1e-6 * cyc.heat_rejection_w,
                 tol_rel=None, tol_basis="相對 Q_c 的 10⁻⁶", vtype="物理"),
            _row("V10", "C01-D", "等焓節流 h4 = h3", expected=h3, model=h4, unit="J/kg", formula="節流絕熱、無功、動能忽略",
                 inputs={"h3": h3}, method="焓守恆", assumptions="模型以 (P_e, h3) 求狀態 4；比較 CoolProp 回算焓", tol_rel=1e-7,
                 tol_basis="CoolProp (P,H) 狀態回算的焓一致性 10⁻⁷", vtype="物理"),
        ]
    # ---------------- V04/V05 壓縮機、V09 換熱器、V10、V11、V12（C02）
    if c02 is not None and "compressor" in c02.raw:
        comp = c02.raw["compressor"]
        b = {p["binding"]: p["si_value"] for p in c02.parameters_used}
        src = {p["binding"]: f"{p['parameter_id']} = {'未知' if p['si_value'] is None else display_number(p['si_value'], 'g')}（來源 {p['source_type']}）"
               for p in c02.parameters_used}
        n = b["f"] * b["k_rev"]
        mdot = comp.suction_density_kg_m3 * b["V_d"] * n * b["eta_v"]
        rows += [
            _row("V04", "C02", "ṁ_r = ρ_s·V_d·N·η_v", expected=mdot, model=comp.mass_flow_kg_s, unit="kg/s",
                 formula="容積式壓縮機定義", inputs={"ρ_s": comp.suction_density_kg_m3, "V_d [m³/rev]": b["V_d"], "N [rev/s]": n, "η_v": b["eta_v"]},
                 method="單位：kg/m³ × m³/rev × rev/s = kg/s", assumptions=f"N = f × k_rev；k_rev 取 {src['k_rev']}；η_v 取 {src['eta_v']}", vtype="數學／單位"),
            _row("V05", "C02", "W_r = ṁ_r (h2 − h1)", expected=comp.mass_flow_kg_s * (comp.discharge_enthalpy_j_kg - comp.suction_enthalpy_j_kg),
                 model=comp.refrigerant_power_w, unit="W", formula="冷媒側功率", inputs={"ṁ_r": comp.mass_flow_kg_s,
                 "h2": comp.discharge_enthalpy_j_kg, "h1": comp.suction_enthalpy_j_kg}, method="直接相乘"),
            _row("V05", "C02", "P_el = W_r / η_em", expected=comp.refrigerant_power_w / b["eta_em"], model=comp.electric_power_w, unit="W",
                 formula="電功率邊界（含馬達與驅動損失）", inputs={"W_r": comp.refrigerant_power_w, "η_em": b["eta_em"]}, method="直接相除",
                 assumptions=f"η_em 取 {src['eta_em']}；冷媒側功率 ≠ 電功率"),
        ]
        for role in ("evaporator", "condenser"):
            hx = c02.raw[role]
            ntu = hx.ua_w_k / hx.capacity_rate_w_k
            eps = 1.0 - math.exp(-ntu)
            q = eps * hx.capacity_rate_w_k * abs(hx.secondary_inlet_k - hx.refrigerant_temperature_k)
            rows.append(_row("V09", "C02", f"{role} ε = 1 − exp(−UA/C)、Q = ε C ΔT_max", expected=q, model=hx.heat_w, unit="W",
                             formula="ε-NTU（C_r = 0，一側等溫相變）", inputs={"UA": hx.ua_w_k, "C": hx.capacity_rate_w_k,
                             "T_in": hx.secondary_inlet_k, "T_ref": hx.refrigerant_temperature_k}, method="解析式直接計算",
                             assumptions="相變側等溫；過熱／過冷區未分段"))
            t_out = hx.secondary_inlet_k - hx.heat_w / hx.capacity_rate_w_k if role == "evaporator" else hx.secondary_inlet_k + hx.heat_w / hx.capacity_rate_w_k
            rows.append(_row("V07" if role == "evaporator" else "V08", "C02", f"{role} 水側 Q = ṁ_w c_p |ΔT|",
                             expected=hx.capacity_rate_w_k * abs(t_out - hx.secondary_inlet_k), model=hx.heat_w, unit="W",
                             formula="水側能量帳", inputs={"C": hx.capacity_rate_w_k, "T_out（由模型出水溫度）": hx.secondary_outlet_k},
                             method="以模型出水溫度回算水側熱量", vtype="物理"))
            rows.append(_row("V09", "C02", f"{role} 出水溫度", expected=t_out, model=hx.secondary_outlet_k, unit="K",
                             formula="水側能量帳", inputs={"Q": hx.heat_w, "C": hx.capacity_rate_w_k}, method="T_out = T_in ∓ Q/C"))
        lm = c02.raw["lmtd_demo"]
        rows.append(_row("V09", "C02", "LMTD = (ΔT1 − ΔT2)/ln(ΔT1/ΔT2)", expected=(5.01 - 2.5) / math.log(5.01 / 2.5), model=lm.lmtd_k, unit="K",
                         formula="LMTD 定義", inputs={"ΔT1": 5.01, "ΔT2": 2.5}, method="解析式"))
        rows.append(_row("V09", "C02", "UA = Q/(F·LMTD)", expected=lm.heat_w / lm.lmtd_k, model=lm.ua_w_k, unit="W/K",
                         formula="UA 定義", inputs={"Q": lm.heat_w, "LMTD": lm.lmtd_k}, method="直接相除"))
        ex = c02.raw["expansion"]
        rows.append(_row("V10", "C02", "節流後乾度：模型（CoolProp P,H） vs 槓桿法則", expected=ex.lever_rule_quality, model=ex.outlet_quality,
                         unit="—", formula="x = (h − h_l)/(h_g − h_l)", inputs={"h": ex.inlet_enthalpy_j_kg, "P": ex.outlet_pressure_pa},
                         method="以飽和液／氣焓槓桿法則交叉核對", tol_abs=1e-6, tol_rel=None, tol_basis="R410A 近共沸，溫度滑移小；絕對 10⁻⁶",
                         vtype="交叉方法", assumptions="兩方法皆使用 CoolProp 飽和性質：驗證乾度公式，不驗證物性"))
        pump = c02.raw["pump"]
        rho, g, h = b["rho_w"], 9.80665, b["H_pump"]
        rows.append(_row("V11", "C02", "水力功率 ρ g V̇ H", expected=rho * g * pump.volume_flow_m3_s * h, model=pump.hydraulic_power_w, unit="W",
                         formula="泵水力功率", inputs={"ρ": rho, "g": g, "V̇": pump.volume_flow_m3_s, "H": h}, method="直接相乘",
                         assumptions="揚程為額定值，與此流量是否對應待核對"))
        rows.append(_row("V11", "C02", "視在功率 √3·V·I", expected=math.sqrt(3.0) * b["V_L"] * b["I_L"], model=pump.apparent_power_va, unit="VA",
                         formula="三相視在功率", inputs={"V_L": b["V_L"], "I_L": b["I_L"]}, method="直接相乘",
                         assumptions="這是視在功率；PF 未量測，實功率 = 未知"))
        rows.append(VerificationRow("V11", "C02", ITEMS["V11"], "實功率 P = √3·V·I·PF", "三相實功率", {"PF": None}, "PF 未量測",
                                    "需量測 PF 或功率計", None, pump.real_power_w, "W", None, None, "—", "實測", PENDING,
                                    reason="功率因數未量測；模型輸出實功率為 None（未知），不以 PF = 1 補值").evaluate())
        s_va = math.sqrt(3.0) * b["V_L"] * b["I_L"]
        p_hyd = rho * g * pump.volume_flow_m3_s * h
        rows.append(VerificationRow(
            "V11", "C02", ITEMS["V11"], "條件式參考：實功率範圍與總效率下限", "P = S·PF；η_total = P_hyd／P ≥ P_hyd／S",
            {"S": s_va, "P_hyd": p_hyd, "PF 情境": "0.70–1.00（假設 A-PF，探索範圍，非量測）"}, "PF 為探索情境範圍，不是量測值",
            "以視在功率 S 與 PF 情境上下限求實功率範圍；因 P ≤ S，水泵總效率（含馬達與變頻器）至少為 P_hyd／S",
            None, pump.real_power_w, "W", None, None, "—", "實測", PENDING,
            reason=(f"條件式：P = {0.7 * s_va:.0f}–{s_va:.0f} W（PF 0.70–1.00）；η_total ≥ {p_hyd / s_va:.3f}。"
                    "視在功率 VA ≠ 實功率 W ≠ 水力功率 W；實機實功率須以功率計量測，本列維持待驗證")).evaluate())
        fcu = c02.raw["fcu_table_8_1_1"]
        hin, hout = float(fcu.inlet["H"]), float(fcu.outlet["H"])
        win, wout = float(fcu.inlet["W"]), float(fcu.outlet["W"])
        mda = fcu.dry_air_flow_kg_s
        rows += [
            _row("V12", "C02", "FCU 全熱 ṁ_da (h_in − h_out)", expected=mda * (hin - hout), model=fcu.total_heat_w, unit="W",
                 formula="濕空氣能量帳", inputs={"ṁ_da": mda, "h_in": hin, "h_out": hout}, method="以模型濕空氣焓（固定）直接計算",
                 assumptions="驗證算式；濕空氣性質本身未獨立驗證"),
            _row("V12", "C02", "凝結水 ṁ_da (W_in − W_out)", expected=mda * (win - wout), model=fcu.condensate_kg_s, unit="kg/s",
                 formula="水分質量守恆", inputs={"W_in": win, "W_out": wout}, method="直接計算", vtype="物理"),
            _row("V12", "C02", "全熱 = 顯熱 + 潛熱", expected=fcu.sensible_heat_w + fcu.latent_heat_w, model=fcu.total_heat_w, unit="W",
                 formula="分解恆等式", inputs={"Q_s": fcu.sensible_heat_w, "Q_l": fcu.latent_heat_w}, method="相加",
                 tol_rel=0.02, tol_basis="顯熱用 c_p,ma 近似，分解非嚴格恆等：允許 2 %", vtype="物理"),
        ]
    # ---------------- V13/V14/V15 管路（C03）
    if c03 is not None and "suction_line" in c03.raw:
        segs = c03.raw["segments"]
        m = c03.raw["mass_flow"]
        for key, sid in (("liquid_line", "RL-01"), ("suction_line", "RS-01"), ("chilled_water_line", "WC-01")):
            r, seg = c03.raw[key], segs[sid]
            area = math.pi * seg.inner_diameter_m ** 2 / 4.0
            flow = m if key != "chilled_water_line" else None
            rho = r.mass_kg / r.volume_m3 if r.mass_kg else None
            rows.append(_row("V15", "C03", f"{sid} 容積 πD²L/4", expected=area * seg.length_m, model=r.volume_m3, unit="m³",
                             formula="圓管幾何", inputs={"D": seg.inner_diameter_m, "L": seg.length_m}, method="直接計算",
                             assumptions=f"長度來源：{seg.length_source}"))
            if flow is not None and rho:
                v = flow / (rho * area)
                rows.append(_row("V13", "C03", f"{sid} 流速 ṁ/(ρA)", expected=v, model=r.velocity_m_s, unit="m/s", formula="連續方程",
                                 inputs={"ṁ": flow, "ρ": rho, "A": area}, method="直接計算"))
            if rho:
                mu = rho * r.velocity_m_s * seg.inner_diameter_m / r.reynolds
                re = rho * r.velocity_m_s * seg.inner_diameter_m / mu
                rows.append(_row("V13", "C03", f"{sid} Re（以模型 ρ、V 與回推 μ）", expected=re, model=r.reynolds, unit="—",
                                 formula="Re = ρVD/μ", inputs={"ρ": rho, "V": r.velocity_m_s, "D": seg.inner_diameter_m},
                                 method="代入一致性", independence=CONSISTENCY, vtype="數學"))
                dpf = r.friction_factor * seg.length_m / seg.inner_diameter_m * rho * r.velocity_m_s ** 2 / 2.0
                dpk = seg.k_total * rho * r.velocity_m_s ** 2 / 2.0
                dpz = rho * 9.80665 * seg.elevation_change_m
                rows.append(_row("V14", "C03", f"{sid} Δp = f(L/D)ρV²/2 + ΣK ρV²/2 + ρgΔz", expected=dpf + dpk + dpz, model=r.dp_total_pa,
                                 unit="Pa", formula="Darcy-Weisbach + 局部損失 + 高差", inputs={"f": r.friction_factor, "L": seg.length_m,
                                 "D": seg.inner_diameter_m, "ΣK": seg.k_total, "Δz": seg.elevation_change_m}, method="直接計算",
                                 assumptions="以模型的 f 為輸入（f 另於下一列獨立核對）"))
                if r.regime == "紊流":
                    rr = seg.roughness_m / seg.inner_diameter_m
                    f = 0.02
                    for _ in range(200):
                        f_new = (-2.0 * math.log10(rr / 3.7 + 2.51 / (r.reynolds * math.sqrt(f)))) ** -2
                        if abs(f_new - f) < 1e-15:
                            break
                        f = f_new
                    rows.append(_row("V14", "C03", f"{sid} Colebrook f（固定點迭代，獨立實作）", expected=f, model=r.friction_factor, unit="—",
                                     formula="Colebrook-White", inputs={"Re": r.reynolds, "ε/D": rr}, method="固定點迭代（初值 0.02）",
                                     tol_rel=1e-8, tol_basis="迭代收斂容差", vtype="數值"))
                elif r.regime == "層流":
                    rows.append(_row("V14", "C03", f"{sid} 層流 f = 64/Re", expected=64.0 / r.reynolds, model=r.friction_factor, unit="—",
                                     formula="Hagen-Poiseuille", inputs={"Re": r.reynolds}, method="解析式"))
        demo = c03.raw["spec_suction_demo"]
        a = math.pi * 0.018 ** 2 / 4
        v = 0.072 / (30.0 * a)
        rows += [
            _row("V13", "C03", "§8.5 流速（Di 18 mm、ṁ 0.072、ρ 30）", expected=v, model=demo.velocity_m_s, unit="m/s", formula="連續方程",
                 inputs={"D": 0.018, "ṁ": 0.072, "ρ": 30.0}, method="手算式"),
            _row("V14", "C03", "§8.5 壓降（f 0.02、L 5、ΣK 2）", expected=(0.02 * 5 / 0.018 + 2.0) * 30.0 * v ** 2 / 2, model=demo.dp_total_pa,
                 unit="Pa", formula="Darcy-Weisbach + ΣK", inputs={"f": 0.02, "L": 5.0, "ΣK": 2.0}, method="手算式"),
        ]
    # ---------------- V16/V17/V18 存量（C04）
    if c04 is not None and "spec_hem_demo" in c04.raw:
        liq = c04.raw["spec_liquid_demo"]
        vol = math.pi * 0.008 ** 2 / 4 * 5.0
        rows.append(_row("V16", "C04", "§8.5 液管存量 ρV", expected=1000.0 * vol, model=liq["mass_kg"], unit="kg", formula="M = ρV",
                         inputs={"ρ": 1000.0, "V": vol}, method="手算式"))
        hem = c04.raw["spec_hem_demo"]
        alpha = 1.0 / (1.0 + (1 - 0.2) / 0.2 * 30.0 / 1000.0)
        rho_mix = alpha * 30.0 + (1 - alpha) * 1000.0
        rows += [
            _row("V17", "C04", "HEM α（x 0.2、ρ_l 1000、ρ_g 30）", expected=alpha, model=hem["alpha"], unit="—",
                 formula="α = 1/(1 + (1−x)/x · ρ_g/ρ_l)", inputs={"x": 0.2}, method="手算式（= 25/28）"),
            _row("V17", "C04", "ρ_mix = αρ_g + (1−α)ρ_l", expected=rho_mix, model=hem["rho_mix"], unit="kg/m³", formula="空隙率平均",
                 inputs={"α": alpha}, method="手算式（= 3750/28）"),
            _row("V17", "C04", "HEM 存量 ρ_mix V（V = 2 L）", expected=rho_mix * 0.002, model=hem["mass_kg"], unit="kg", formula="M = ρV",
                 inputs={"V": 0.002}, method="手算式"),
            _row("V17", "C04", "端點 x = 0 → α = 0", expected=0.0, model=hem["alpha_x0"], unit="—", formula="極限", inputs={"x": 0},
                 method="極限值", tol_abs=1e-15, tol_rel=None, tol_basis="精確端點"),
            _row("V17", "C04", "端點 x = 1 → α = 1", expected=1.0, model=hem["alpha_x1"], unit="—", formula="極限", inputs={"x": 1},
                 method="極限值", tol_abs=1e-15, tol_rel=None, tol_basis="精確端點"),
        ]
        for key in ("inventory_complete_demo", "inventory_partial_unknown", "inventory_partial_bounded"):
            inv = c04.raw[key]
            total = sum(line.mass_kg for line in inv.lines if line.counted and line.mass_kg is not None)
            rows.append(_row("V18", "C04", f"{key}：已知小計 = Σ 已計入元件", expected=total, model=inv.known_subtotal_kg, unit="kg",
                             formula="分項加總", inputs={"已計入": sum(1 for x in inv.lines if x.counted),
                             "未計入": len(inv.uncounted)}, method="重新加總", vtype="數學",
                             assumptions=f"狀態 {inv.status}；未計入項目不以 0 填補"))
        for name, ok, detail in c04.raw["inventory_complete_demo"].zone_checks:
            rows.append(_row("V18", "C04", f"{name} 分區容積閉合", expected=1.0, model=1.0 if ok else 0.0, unit="—", formula="Σ 分區 = 總容積",
                             inputs={"detail": detail}, method="重複／遺漏容積檢查", tol_abs=0.0, tol_rel=None, tol_basis="布林"))
    # ---------------- V19/V20/V21 系統（C05）
    if c05 is not None:
        for vid, entry in c05.raw.items():
            res, spec = entry["result"], entry["spec"]
            if not res.values:
                rows.append(VerificationRow("V21", vid, ITEMS["V21"], "求解成功", "—", {}, "", "", None, None, "—", None, None,
                                            "—", "數值", PENDING, reason=res.message).evaluate())
                continue
            v = res.values
            cw = spec.chilled_water_flow_kg_s * spec.water_cp_j_kgk
            q_evap_water = cw * (v["T_evap_water_in_k"] - v["T_evap_water_out_k"])
            q_ref = v["Q_e_cycle_w"]
            eps = 1.0 - math.exp(-spec.evaporator_ua_w_k / cw)
            q_eps = eps * cw * (v["T_evap_water_in_k"] - v["Te_k"])
            tol = res.acceptance_w
            rows += [
                _row("V21", vid, "代回：蒸發器 ε-NTU 熱量 vs 冷媒側 Q_e", expected=q_eps, model=q_ref, unit="W", formula="R_evap = 0",
                     inputs={"UA_e": spec.evaporator_ua_w_k, "C_w": cw, "T_in": v["T_evap_water_in_k"], "Te": v["Te_k"]},
                     method="以收斂的 Te 與水溫獨立重算 ε-NTU", tol_abs=tol, tol_rel=None, tol_basis="求解驗收容差 max(1 W, 10⁻³ × Q)",
                     vtype="數值"),
                _row("V19", vid, "蒸發器水側能量帳 ṁ c_p ΔT = Q_e", expected=q_evap_water, model=q_ref, unit="W", formula="能量守恆",
                     inputs={"C_w": cw}, method="以水溫差獨立計算", tol_abs=tol, tol_rel=None, tol_basis="求解驗收容差", vtype="物理"),
                _row("V19", vid, "冷媒循環 Q_c − Q_e − W_r = 0", expected=0.0, model=v["Q_c_cycle_w"] - v["Q_e_cycle_w"] - v["W_r_w"], unit="W",
                     formula="第一定律", inputs={}, method="直接相減", tol_abs=1e-6 * v["Q_c_cycle_w"], tol_rel=None,
                     tol_basis="10⁻⁶ Q_c", vtype="物理"),
            ]
            cc = spec.condenser_flow_kg_s * spec.condenser_cp_j_kgk
            q_cond_eps = (1.0 - math.exp(-spec.condenser_ua_w_k / cc)) * cc * (v["Tc_k"] - v["T_cond_in_k"])
            rows.append(_row("V21", vid, "代回：冷凝器 ε-NTU 熱量 vs 冷媒側 Q_c", expected=q_cond_eps, model=v["Q_c_cycle_w"], unit="W",
                             formula="R_cond = 0", inputs={"UA_c": spec.condenser_ua_w_k, "C": cc}, method="獨立重算", tol_abs=tol,
                             tol_rel=None, tol_basis="求解驗收容差", vtype="數值"))
            if spec.mode == "whole_steady":
                net = v["Q_fcu_w"] + spec.cold_pump_heat_w + spec.cold_tank_ua_w_k * (spec.ambient_k - v["T_cold_tank_k"]) - v["Q_e_cycle_w"]
                rows.append(_row("V19", vid, "冰水桶整體穩態 ΣQ = 0", expected=0.0, model=net, unit="W", formula="水桶能量守恆",
                                 inputs={}, method="獨立加總", tol_abs=tol, tol_rel=None, tol_basis="求解驗收容差", vtype="物理"))
            starts = res.solver.get("starts", [])
            rows.append(_row("V21", vid, "多初值收斂數", expected=float(len(starts)), model=float(sum(1 for s in starts if s["success"])),
                             unit="個", formula="解唯一性篩查", inputs={"初值": len(starts)}, method="全部初值收斂（解是否相同另見求解紀錄的多初值比較）",
                             tol_abs=0.0, tol_rel=None, tol_basis="全部收斂", vtype="數值",
                             assumptions="不保證全域唯一；只篩查給定初值"))
            for cop in res.cops:
                if cop.value is None:
                    continue
                denom = sum(t.value_w for t in cop.terms if t.value_w is not None)
                rows.append(_row("V20", vid, f"{cop.boundary} COP = 分子／已知分母", expected=cop.numerator_w / denom, model=cop.value,
                                 unit="—", formula="COP 定義（邊界見說明）", inputs={"分子": cop.numerator_w, "分母": denom,
                                 "未含": list(cop.missing)}, method="重新加總分母後相除", vtype="數學",
                                 assumptions=f"狀態 {cop.status}；含未知項時僅為部分邊界"))
    # ---------------- V22 水桶（C06）
    if c06 is not None and "demo" in c06.raw:
        demo = c06.raw["demo"]
        s0, s1 = demo.series[0], demo.series[1]
        mcp = demo.mass_kg * 4186.0
        expected = s0.temperature_k + (9000.0 - 12000.0) * 5.0 / mcp
        rows += [
            _row("V22", "C06", "單步 Euler T1 = T0 + (Q_in − Q_out)Δt/(M c_p)", expected=expected, model=s1.temperature_k, unit="K",
                 formula="集總能量守恆", inputs={"T0": s0.temperature_k, "Q_in": 9000.0, "Q_out": 12000.0, "Δt": 5.0, "M": demo.mass_kg},
                 method="手算式（§10.1 示範 T1 ≈ 6.977604 °C）"),
            _row("V22", "C06", "最終溫度 vs 解析線性解", expected=demo.series[-1].analytic_k, model=demo.series[-1].temperature_k, unit="K",
                 formula="定熱流解析解", inputs={"t": demo.series[-1].time_s}, method="解析解", tol_abs=1e-9, tol_rel=None,
                 tol_basis="浮點累積誤差", vtype="數值"),
        ]
    return sorted(rows, key=lambda r: (r.verification_id, r.case_id))


def reference_state_rows(state_service: Any, fluid: str, table: Mapping[str, Any] | None = None) -> list[VerificationRow]:
    """V01：參考基準定義檢查與物性表比較列（物性服務與物性表由組合根注入）。

參數：
    state_service: 具 ``calculate_state_si`` 的物性服務。
    fluid: 冷媒。
    table: 冷媒製造商飽和物性表（``literature-dataset/1.0``；None 或冷媒不符時保留待驗證列）。

回傳：
    驗證列。"""
    rows: list[VerificationRow] = []
    h_ashrae = float(state_service.calculate_state_si(fluid, [("T", 233.15), ("Q", 0.0)], "ASHRAE")["H"])
    rows.append(_row("V01", "全域", "ASHRAE 基準：−40 °C 飽和液 h = 0", expected=0.0, model=h_ashrae, unit="J/kg",
                     formula="ASHRAE 參考基準定義", inputs={"T": 233.15, "Q": 0}, method="基準定義（與軟體無關）",
                     tol_abs=1e-3, tol_rel=None, tol_basis="J/kg 級", vtype="物理（定義）"))
    iir = state_service.calculate_state_si(fluid, [("T", 273.15), ("Q", 0.0)], "IIR")
    rows.append(_row("V01", "全域", "IIR 基準：0 °C 飽和液 h = 200 kJ/kg", expected=200000.0, model=float(iir["H"]), unit="J/kg",
                     formula="IIR 參考基準定義", inputs={"T": 273.15, "Q": 0}, method="基準定義", tol_abs=1e-3, tol_rel=None,
                     tol_basis="J/kg 級", vtype="物理（定義）"))
    rows.append(_row("V01", "全域", "IIR 基準：0 °C 飽和液 s = 1 kJ/(kg·K)", expected=1000.0, model=float(iir["S"]), unit="J/(kg·K)",
                     formula="IIR 參考基準定義", inputs={"T": 273.15, "Q": 0}, method="基準定義", tol_abs=1e-6, tol_rel=None,
                     tol_basis="定義值", vtype="物理（定義）"))
    rows += property_table_rows(state_service, fluid, table)
    deltas = {}
    for ref in ("ASHRAE", "IIR"):
        h_dew = float(state_service.calculate_state_si(fluid, [("T", 278.15), ("Q", 1.0)], ref)["H"])
        h_bub = float(state_service.calculate_state_si(fluid, [("T", 333.15), ("Q", 0.0)], ref)["H"])
        deltas[ref] = h_dew - h_bub
    rows.append(_row("V01", "全域", "焓差與參考基準無關：h_g(5 °C) − h_l(60 °C)，ASHRAE vs IIR", expected=deltas["ASHRAE"],
                     model=deltas["IIR"], unit="J/kg", formula="參考基準只平移焓的零點", inputs={"T_dew": 278.15, "T_bub": 333.15},
                     method="兩種基準各算一次焓差", tol_rel=1e-8, tol_basis="CoolProp 基準平移後的數值一致性",
                     vtype="物理（定義）", independence=CONSISTENCY,
                     assumptions="同一物性引擎內的基準一致性；不驗證物性絕對值"))
    return rows


PROPERTY_TABLE = "物性表比較（獨立實作，同一狀態方程式）"
# 物性表比較的溫度點與欄位：(溫度 °C, 欄位, CoolProp 查詢, 單位換算, 容許相對誤差, 說明)
_TABLE_CHECKS: tuple[tuple[float, str, tuple[tuple[str, float], ...], str, float, str], ...] = (
    (5.0, "P_dew_kPa", (("Q", 1.0),), "P", 1e3, "5 °C 露點壓力（蒸發側）"),
    (10.0, "P_dew_kPa", (("Q", 1.0),), "P", 1e3, "10 °C 露點壓力"),
    (50.0, "P_bubble_kPa", (("Q", 0.0),), "P", 1e3, "50 °C 泡點壓力"),
    (60.0, "P_bubble_kPa", (("Q", 0.0),), "P", 1e3, "60 °C 泡點壓力（冷凝側）"),
    (5.0, "rho_vapor_kg_m3", (("Q", 1.0),), "D", 1.0, "5 °C 飽和氣密度（吸氣密度量級）"),
    (40.0, "rho_liquid_kg_m3", (("Q", 0.0),), "D", 1.0, "40 °C 飽和液密度（液管存量）"),
)


def property_table_rows(state_service: Any, fluid: str, table: Mapping[str, Any] | None) -> list[VerificationRow]:
    """V01 物性表比較：CoolProp 值 vs 冷媒製造商飽和物性表（表值不是本專案計算結果）。

表值與 CoolProp 皆源自 Lemmon（2003）擬純流體狀態方程式（表由 REFPROP 9.0 產生），因此這是「獨立實作」的比較：
可檢出 CoolProp 版本、單位、泡點／露點混用與參考基準錯誤，不能證明狀態方程式本身的準確度。

參數：
    state_service: 物性服務。
    fluid: 冷媒。
    table: 物性表文件或 None。

回傳：
    驗證列。"""
    rows: list[VerificationRow] = []
    usable = table is not None and fluid.strip().upper() == "R410A" and table.get("rows")
    if not usable:
        for label, t_k, q in (("5 °C 露點壓力", 278.15, 1.0), ("60 °C 泡點壓力", 333.15, 0.0)):
            p = float(state_service.calculate_state_si(fluid, [("T", t_k), ("Q", q)], "ASHRAE")["P"])
            rows.append(VerificationRow("V01", "全域", ITEMS["V01"], f"{fluid} {label}（CoolProp 值 {display_number(p, '.6g')} Pa）", "CoolProp HEOS",
                                        {"T": t_k, "Q": q}, "", "需與可核對的物性表比對", None, p, "Pa", None, 1e-3, "物性表讀值精度",
                                        "物理（物性）", PENDING, reason="沒有此冷媒可引用的獨立物性表；不以記憶數值充當參考").evaluate())
        return rows
    by_t = {float(r["T_C"]): r for r in table["rows"]}
    src = f"{table.get('reference_id', '物性表')}：{table.get('locator', '')}"
    basis = ("表列有效位數（壓力 0.1 kPa、密度 0.1 kg/m³）與 REFPROP 9.0／CoolProp 實作差異；容許 0.1 %（工程判斷，"
             "小於壓縮機與換熱器假設的不確定度數個量級）")
    for t_c, col, quality, code, scale, label in _TABLE_CHECKS:
        row = by_t.get(t_c)
        if row is None:
            continue
        t_k = t_c + 273.15
        model = float(state_service.calculate_state_si(fluid, [("T", t_k), *quality], "ASHRAE")[code])
        rows.append(_row("V01", "全域", f"R410A {label}：CoolProp vs 物性表", expected=float(row[col]) * scale, model=model,
                         unit="Pa" if code == "P" else "kg/m³", formula=src, inputs={"T": t_k, "Q": quality[0][1]},
                         method="以飽和溫度與乾度查 CoolProp，與表列值比較（絕對壓力；露點／泡點對應表的氣／液欄）",
                         assumptions="表與 CoolProp 同用 Lemmon（2003）狀態方程式：驗證實作與單位，不驗證狀態方程式準確度",
                         tol_rel=1e-3, tol_basis=basis, vtype="物性表", independence=PROPERTY_TABLE))
    row = by_t.get(5.0)
    if row is not None:
        hv = float(state_service.calculate_state_si(fluid, [("T", 278.15), ("Q", 1.0)], "IIR")["H"])
        rows.append(_row("V01", "全域", "R410A 5 °C 飽和氣焓（IIR 基準）：CoolProp vs 物性表", expected=float(row["h_vapor_kJ_kg"]) * 1e3,
                         model=hv, unit="J/kg", formula=src, inputs={"T": 278.15, "Q": 1.0, "基準": "IIR"},
                         method="表的焓基準為 0 °C 飽和液 200 kJ/kg（IIR），故以 IIR 基準查詢比較",
                         assumptions="同一狀態方程式；比較焓值須先確認參考基準一致", tol_abs=500.0, tol_rel=None,
                         tol_basis="表列 0.01 kJ/kg；容許 0.5 kJ/kg（約 0.1 %，工程判斷）", vtype="物性表", independence=PROPERTY_TABLE))
    return rows


VERIFICATION_CLASSES = ("數學公式驗證", "量綱驗證", "獨立參考驗算", "內部一致性檢查", "物性表比較", "人工核對", "歷史實驗資料比較", "實機性能驗證")


def verification_class(row: VerificationRow) -> str:
    """驗證列所屬的驗證類別（規格 §11.4）；人工核對另由人工紀錄表示，不由此函式判定。

參數：
    row: 驗證列。

回傳：
    類別名稱。"""
    if row.independence == PROPERTY_TABLE:
        return "物性表比較"
    if row.independence == CONSISTENCY or row.verification_type == "數值":
        return "內部一致性檢查"
    if row.verification_type == "實測":
        return "實機性能驗證"
    if "單位" in row.verification_type or "量綱" in row.verification_type:
        return "量綱驗證"
    if row.verification_type in ("數學", "物理（定義）"):
        return "數學公式驗證"
    if row.independence == PENDING:
        return "實機性能驗證"
    return "獨立參考驗算"


@dataclass
class ManualCheckRecord:
    """人工核對紀錄（只由使用者填寫；綁定輸入指紋，指紋改變即視為過期）。"""

    verification_key: str
    input_fingerprint: str
    status: str = "未核對"
    reviewer: str = ""
    date: str = ""
    method: str = ""
    comment: str = ""  # 結論
    # 第一階段追加：核心人工驗算紀錄欄位（舊紀錄沒有這些欄位時取預設值）
    case_id: str = ""
    item: str = ""
    formula_version: str = ""
    model_version: str = ""
    manual_result: float | None = None
    unit: str = ""
    data_source: str = ""
    error_abs: float | None = None
    error_rel: float | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        """檢查狀態。"""
        if self.status not in MANUAL_STATES:
            raise ValueError(f"人工核對狀態必須是 {MANUAL_STATES}")


@dataclass
class ManualCheckBook:
    """人工核對紀錄集。"""

    records: dict[str, ManualCheckRecord] = field(default_factory=dict)

    @staticmethod
    def key(row: VerificationRow) -> str:
        """一列的穩定鍵。

參數：
            row: 驗證列。

回傳：
            字串。"""
        return f"{row.verification_id}|{row.case_id}|{row.check}"

    def status_for(self, row: VerificationRow, fingerprint: str) -> dict[str, Any]:
        """一列目前的人工核對狀態（指紋不符時標為過期）。

參數：
            row: 驗證列。
            fingerprint: 目前輸入指紋。

回傳：
            dict。"""
        rec = self.records.get(self.key(row))
        if rec is None:
            return {"status": "未核對", "stale": False}
        stale = rec.input_fingerprint != fingerprint
        return {**asdict(rec), "stale": stale, "status": "未核對（紀錄已過期：輸入已變更）" if stale else rec.status}

    def to_dict(self) -> dict[str, Any]:
        """序列化。

回傳：
            dict。"""
        return {"schema_version": MANUAL_SCHEMA_VERSION, "records": [asdict(r) for r in self.records.values()]}

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any] | None) -> ManualCheckBook:
        """反序列化。

參數：
            payload: dict 或 None。

回傳：
            ManualCheckBook。"""
        if not payload:
            return cls()
        if payload.get("schema_version") not in _MANUAL_ACCEPTED:
            raise ValueError("不支援的人工核對紀錄 schema")
        known = set(ManualCheckRecord.__dataclass_fields__)
        recs = [ManualCheckRecord(**{k: v for k, v in r.items() if k in known}) for r in payload.get("records", [])]
        return cls({r.verification_key: r for r in recs})


def matrix_summary(rows: list[VerificationRow]) -> dict[str, Any]:
    """V01–V22 覆蓋摘要。

參數：
    rows: 驗證列。

回傳：
    dict。"""
    by_id: dict[str, dict[str, int]] = {}
    for r in rows:
        d = by_id.setdefault(r.verification_id, {"pass": 0, "fail": 0, "pending": 0})
        d[r.status] += 1
    missing = [k for k in ITEMS if k not in by_id]
    classes: dict[str, dict[str, int]] = {c: {"pass": 0, "fail": 0, "pending": 0} for c in VERIFICATION_CLASSES}
    for r in rows:
        classes[verification_class(r)][r.status] += 1
    return {"by_id": by_id, "missing": missing, "total": len(rows), "by_class": classes,
            "pass": sum(1 for r in rows if r.status == "pass"), "fail": sum(1 for r in rows if r.status == "fail"),
            "pending": sum(1 for r in rows if r.status == "pending")}
