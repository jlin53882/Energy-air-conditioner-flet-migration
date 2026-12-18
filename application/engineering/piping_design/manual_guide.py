"""手算與查表：R32 十六步與教材範例的逐步說明。

每一步列出「公式、代入、結果、資料來源」；數值來自目前研究結果（與主計算相同的模型），獨立驗算見
:mod:`.verification`。R32 手算鎖定固定案例：L = 15 m（水平 10 m＋垂直 5 m）、室內機在上、液管 2 分、
吸氣管 4 分；改變輸入時不會悄悄換案例。
"""

from __future__ import annotations

from dataclasses import dataclass

from domain.engineering.piping_design.inputs import PipeSelection, StudyConditions
from domain.engineering.piping_design.results import ValidCombination
from domain.engineering.piping_design.study import StudyResult

from .presentation import Fmt

LOCKED_CONDITIONS = StudyConditions(total_length_m=15.0, vertical_length_m=5.0)
LOCKED_SELECTION = PipeSelection("acr_1_4", "acr_1_2")
CASE_KEYS = ("r32", "ex192", "ex194")
CASE_LABELS = {"r32": "R32 手算（16 步）", "ex192": "教材 Ex 19-2（R134a 吸氣管）", "ex194": "教材 Ex 19-4（R12 液管）"}


@dataclass(frozen=True)
class ManualStep:
    """一個手算步驟。"""

    number: int
    title: str
    formula: str
    substitution: str
    result: str
    source: str


def r32_steps(study: StudyResult, fmt: Fmt) -> list[ManualStep]:
    """R32 十六步手算（研究需以 :data:`LOCKED_CONDITIONS` 與鎖定管徑計算）。

參數：
    study: 以鎖定條件計算的結果。
    fmt: 格式化器。

回傳：
    步驟清單；鎖定組合無效時為空清單。"""
    combo = study.combination(LOCKED_SELECTION.liquid_size_id, LOCKED_SELECTION.suction_size_id)
    if not isinstance(combo, ValidCombination):
        return []
    b, cyc = study.boundary, combo.cycle
    perf, liq, suc = cyc.performance, combo.liquid, combo.suction
    s = cyc.states
    first_liq = liq.profile[1]
    base = study.baseline.cycle.performance
    return [
        ManualStep(1, "飽和壓力", "P_e = P_sat(T_e)，P_c = P_sat(T_c)", "T_e = 7 °C，T_c = 45 °C",
                   f"P_e = {fmt.absolute_pressure(b.evaporating_pressure_pa)}，P_c = {fmt.absolute_pressure(b.condensing_pressure_pa)}", "CoolProp R32"),
        ManualStep(2, "狀態 4（冷凝器出口）", "h₄ = h(P_c, T_c − SC₄)", "SC₄ = 5 K",
                   f"h₄ = {fmt.enthalpy(b.state4.enthalpy_j_kg)}，ρ = {fmt.density(b.state4.density_kg_m3)}", "CoolProp R32"),
        ManualStep(3, "狀態 8（蒸發器出口）", "h₈ = h(P_e, T_e + SH₈)", "SH₈ = 5 K",
                   f"h₈ = {fmt.enthalpy(b.state8.enthalpy_j_kg)}", "CoolProp R32"),
        ManualStep(4, "液管淨高差", "Z = z_室內機 − z_室外機", "室內機在上，垂直段 5 m", f"Z = {fmt.length(b.net_height_m)}", "輸入"),
        ManualStep(5, "狀態 5 比焓（位能）", "h₅ = h₄ − g·Z", f"g = 9.80665 m/s²，Z = {fmt.length(b.net_height_m)}",
                   f"h₅ = {fmt.enthalpy(b.h5_j_kg)}", "能量平衡（絕熱、忽略動能）"),
        ManualStep(6, "節流", "h₆ = h₇ = h₅", "等焓節流", f"h₆ = h₇ = {fmt.enthalpy(s['6'].enthalpy_j_kg)}", "能量平衡"),
        ManualStep(7, "質量流率", "ṁ = Q_e / (h₈ − h₇)", f"Q_e = {fmt.power(5000.0)}",
                   f"ṁ = {fmt.mass_flow(perf.mass_flow_kg_s)}", "能量平衡"),
        ManualStep(8, "液管第一小段（水平）", "Re = ρ·v·D/μ；f（Darcy）", f"D = {fmt.diameter(liq.tube.inner_diameter_m)}",
                   f"v = {fmt.velocity(first_liq.velocity_m_s)}，Re = {first_liq.reynolds:.0f}，f = {first_liq.darcy_factor:.4f}", "Colebrook／層流 64/Re"),
        ManualStep(9, "液管壓降", "ΔP = ΔP_直管 + ΔP_彎頭 + ΔP_靜壓", "逐小段累加",
                   f"{fmt.pressure_difference(liq.dp_friction_pa, 2)} + {fmt.pressure_difference(liq.dp_elbows_pa, 2)} + {fmt.pressure_difference(liq.dp_elevation_pa, 2)} = {fmt.pressure_difference(liq.dp_total_pa, 2)}",
                   "Darcy–Weisbach；彎頭 Le/D = 30"),
        ManualStep(10, "液管最低過冷度", "SC_min = min(T_sat(P) − T)", "沿程各點",
                   f"SC_min = {fmt.delta_t(liq.min_margin_k)}，位置 {fmt.length(liq.min_margin_position_m)}", "CoolProp R32"),
        ManualStep(11, "狀態 5 壓力", "P₅ = P_c − ΔP_液管", "", f"P₅ = {fmt.absolute_pressure(liq.outlet_pressure_pa)}", "—"),
        ManualStep(12, "吸氣管壓降", "ΔP = ΔP_直管 + ΔP_彎頭 + ΔP_靜壓", "逐小段累加（靜壓帶號）",
                   f"{fmt.pressure_difference(suc.dp_friction_pa, 2)} + {fmt.pressure_difference(suc.dp_elbows_pa, 2)} + {fmt.pressure_difference(suc.dp_elevation_pa, 2)} = {fmt.pressure_difference(suc.dp_total_pa, 2)}",
                   "Darcy–Weisbach"),
        ManualStep(13, "狀態 1（壓縮機入口）", "h₁ = h₈ + g·Z；P₁ = P_e − ΔP_吸氣管", "", f"h₁ = {fmt.enthalpy(s['1'].enthalpy_j_kg)}，P₁ = {fmt.absolute_pressure(s['1'].pressure_pa)}", "能量平衡"),
        ManualStep(14, "等熵壓縮", "s₂ = s₁；h₂ = h(P_c, s₁)", "ηis = 100%", f"h₂ = {fmt.enthalpy(s['2'].enthalpy_j_kg)}", "CoolProp R32"),
        ManualStep(15, "功率與 COP", "W = ṁ(h₂ − h₁)；Q_c = ṁ(h₂ − h₄)；COP = Q_e / W", "",
                   f"W = {fmt.power(perf.compressor_power_w)}，Q_c = {fmt.power(perf.heat_rejection_w)}，COP = {perf.cop:.4f}", "能量平衡"),
        ManualStep(16, "與無管路基準比較", "ΔCOP = (COP − COP₀) / COP₀", f"COP₀ = {base.cop:.4f}",
                   f"ΔCOP = {combo.delta_cop_percent:+.2f}%（有高差時 COP 可高於基準，不能當驗證條件）", "無管路基準"),
    ]


def textbook_steps(case: str) -> list[ManualStep]:
    """教材範例的步驟說明（數值為教材與歷史驗算的記錄值，頁碼待核對）。

參數：
    case: ``ex192`` 或 ``ex194``。

回傳：
    步驟清單。"""
    if case == "ex192":
        rows = [
            ("查單位壓降", "教材圖表查單位壓降", "R134a 吸氣管 5 K 差", "教材 0.9 psi/100 ft；本工具 0.847（−5.9%）"),
            ("流速", "v = ṁ / (ρA)", "", "教材 1850 ft/min；本工具 1875 ft/min"),
            ("質量流率", "每冷凍噸的 ṁ", "", "教材 3.3 lb/min/RT；本工具 3.286"),
            ("等效長度", "L_e 加入管長", "Le = 125 ft", "總壓降 教材 1.125 vs 本工具 1.059 psi"),
            ("敏感度", "粗糙度改變", "光滑管／0.01 mm", "0.819／0.97 psi/100 ft"),
        ]
    else:
        rows = [
            ("摩擦壓降", "ΔP_f", "R12 液管", "教材印刷 1.00；自行推算 1.08；純模型 0.906；混搭使用教材摩擦表值"),
            ("靜壓", "ΔP_z = ρ g Z", "", "教材印刷 11.0；自行推算 10.94；模型 10.951 psi"),
            ("總壓降", "ΔP_f + ΔP_z", "", "教材 12.0；自行推算 12.02；純模型 11.857（−1.19%）；混搭 12.031（+0.26%）"),
            ("最低過冷度", "SC_min", "", "教材約 7 °F；模型 6.73 °F"),
            ("物性核對", "P_sat、ρ", "", "131.6 vs 131.62 psia；78.8 vs 78.85 lb/ft³"),
        ]
    return [ManualStep(i + 1, t, f, sub, res, "教材與歷史驗算（頁碼待核對）") for i, (t, f, sub, res) in enumerate(rows)]
