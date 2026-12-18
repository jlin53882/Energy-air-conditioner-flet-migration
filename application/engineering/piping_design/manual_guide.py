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

from .plain import plain_number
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


# ----- 互動核對：使用者自己手算的答案 vs 領域層參考值（參考值不四捨五入、不被答案覆蓋）-----
@dataclass(frozen=True)
class ManualCheck:
    """一個可填答案的核對項（答案一律用此處標明的單位；參考值為未四捨五入的 SI 換算值）。"""

    step: int
    label: str
    unit: str
    reference: float
    tolerance_rel: float
    """通過的相對容差（R32 鎖定案例為 1%，屬提案值；教材案例 ±10%，沿用既有推導規則）。"""
    source: str

    @property
    def tolerance_percent(self) -> float:
        """容差（%）。"""
        return self.tolerance_rel * 100.0


@dataclass(frozen=True)
class AnswerCheck:
    """核對結果。``status``：empty／invalid／pass／fail。"""

    status: str
    message: str
    absolute_error: float | None = None
    relative_error: float | None = None


def evaluate_answer(check: ManualCheck, text: str) -> AnswerCheck:
    """比較使用者答案與參考值。

零參考值不做相對誤差（不除以零）；非數值、非有限值不算通過；空白不算通過也不算失敗。

參數：
    check: 核對項。
    text: 使用者輸入。

回傳：
    AnswerCheck。"""
    import math

    if not text.strip():
        return AnswerCheck("empty", "尚未填寫")
    try:
        value = float(text)
    except ValueError:
        return AnswerCheck("invalid", "請輸入數值（不要含單位）")
    if not math.isfinite(value):
        return AnswerCheck("invalid", "請輸入有限數值")
    absolute = abs(value - check.reference)
    relative = None if check.reference == 0 else absolute / abs(check.reference)
    allowed = check.tolerance_rel * abs(check.reference)
    passed = absolute <= allowed if check.reference != 0 else absolute == 0
    rel_text = "—（參考值為 0，不計相對誤差）" if relative is None else f"{relative * 100.0:.3f}%"
    return AnswerCheck("pass" if passed else "fail",
                       f"絕對誤差 {plain_number(absolute, 4)} {check.unit}；相對誤差 {rel_text}；容差 ±{check.tolerance_rel * 100:.1f}%",
                       absolute, relative)


def r32_checks(study: StudyResult) -> list[ManualCheck]:
    """R32 鎖定案例的可填核對項（參考值取自求解結果）。

參數：
    study: 以鎖定條件計算的結果。

回傳：
    核對項；鎖定組合無效時為空清單。"""
    combo = study.combination(LOCKED_SELECTION.liquid_size_id, LOCKED_SELECTION.suction_size_id)
    if not isinstance(combo, ValidCombination):
        return []
    b, s, perf = study.boundary, combo.cycle.states, combo.cycle.performance
    liq, suc = combo.liquid, combo.suction
    tol = 0.01
    return [
        ManualCheck(1, "蒸發壓力 P_e（絕對）", "kPa", b.evaporating_pressure_pa / 1000.0, tol, "CoolProp R32"),
        ManualCheck(1, "冷凝壓力 P_c（絕對）", "kPa", b.condensing_pressure_pa / 1000.0, tol, "CoolProp R32"),
        ManualCheck(2, "狀態 4 比焓 h₄", "kJ/kg", b.state4.enthalpy_j_kg / 1000.0, tol, "CoolProp R32"),
        ManualCheck(3, "狀態 8 比焓 h₈", "kJ/kg", b.state8.enthalpy_j_kg / 1000.0, tol, "CoolProp R32"),
        ManualCheck(5, "狀態 5 比焓 h₅", "kJ/kg", b.h5_j_kg / 1000.0, tol, "能量平衡"),
        ManualCheck(7, "質量流率 ṁ", "g/s", perf.mass_flow_kg_s * 1000.0, tol, "能量平衡"),
        ManualCheck(9, "液管總壓差（P_in − P_out）", "kPa", liq.dp_total_pa / 1000.0, 0.05, "Darcy–Weisbach 逐段累加"),
        ManualCheck(10, "液管最低過冷度", "K", liq.min_margin_k, 0.05, "CoolProp R32"),
        ManualCheck(12, "吸氣管總壓差（P_in − P_out）", "kPa", suc.dp_total_pa / 1000.0, 0.05, "Darcy–Weisbach 逐段累加"),
        ManualCheck(14, "狀態 2 比焓 h₂", "kJ/kg", s["2"].enthalpy_j_kg / 1000.0, tol, "s₂ = s₁"),
        ManualCheck(15, "COP", "—", perf.cop, tol, "能量平衡"),
    ]


def textbook_checks(case: str) -> list[ManualCheck]:
    """教材範例的可填核對項（參考值為教材印刷值，容差沿用既有 ±10% 推導；頁碼待核對）。

參數：
    case: ``ex192`` 或 ``ex194``。

回傳：
    核對項。"""
    source = "教材印刷值（頁碼待核對）"
    if case == "ex192":
        return [ManualCheck(1, "單位壓降", "psi/100 ft", 0.9, 0.10, source),
                ManualCheck(2, "流速", "ft/min", 1850.0, 0.10, source),
                ManualCheck(3, "質量流率", "lb/min/RT", 3.3, 0.10, source)]
    return [ManualCheck(1, "摩擦壓降", "psi", 1.00, 0.10, source), ManualCheck(2, "靜壓", "psi", 11.0, 0.10, source),
            ManualCheck(3, "總壓降", "psi", 12.0, 0.10, source), ManualCheck(4, "最低過冷度", "°F", 7.0, 0.10, source)]


# ----- 版面分組與教材比較（教材數值為歷史驗算記錄，頁碼待核對；不是以目前輸入重算）-----
R32_SECTIONS = (
    ("狀態點", "飽和壓力，冷凝器與蒸發器出口", (1, 2, 3)),
    ("高差、節流與質量流率", "先用能量平衡求 h₅、h₇、ṁ", (4, 5, 6, 7)),
    ("液管壓降", "狀態 4 → 5，逐小段推進", (8, 9, 10, 11)),
    ("吸氣管段", "狀態 8 → 1，室內機在上，冷媒往下流", (12, 13)),
    ("壓縮與 COP", "等熵壓縮（ηis = 100%）", (14, 15, 16)),
)
TEXTBOOK_TOLERANCE_PERCENT = 10.0


def diff_percent(reference: float, value: float) -> float:
    """相對差異（%）：(value − reference) / reference。

參數：
    reference: 教材值。
    value: 本工具值。

回傳：
    百分比。"""
    return (value - reference) / reference * 100.0


def diff_marker(percent: float, tolerance: float = TEXTBOOK_TOLERANCE_PERCENT) -> tuple[float, float, float, bool]:
    """差異條的幾何：容差帶左右端、圓點位置（皆為 0～1 的相對位置）與是否超出容差。

零差異在正中央；刻度由容差與差異大小決定，差異大時自動拉寬。

參數：
    percent: 差異（%）。
    tolerance: 容差（%）。

回傳：
    (帶左端, 帶右端, 圓點, 超出容差)。"""
    scale = max(tolerance * 1.6, abs(percent) * 1.15)

    def place(v: float) -> float:
        return 0.5 + 0.5 * v / scale

    return place(-tolerance), place(tolerance), place(percent), abs(percent) > tolerance


@dataclass(frozen=True)
class TextbookRow:
    """Ex 19-2 的一列：教材值與本工具值並排。"""

    step: int
    item: str
    method: str
    substitution: str
    textbook: float
    tool: float
    unit: str

    @property
    def diff(self) -> float:
        """相對差異（%）。"""
        return diff_percent(self.textbook, self.tool)


EX192_ROWS = (
    TextbookRow(1, "查單位壓降", "教材圖表查值；本工具用 Darcy–Weisbach", "R134a 吸氣管，5 K 溫差", 0.9, 0.847, "psi/100 ft"),
    TextbookRow(2, "流速", "v = ṁ / (ρA)", "", 1850.0, 1875.0, "ft/min"),
    TextbookRow(3, "質量流率", "每冷凍噸的 ṁ", "每冷凍噸", 3.3, 3.286, "lb/min/RT"),
    TextbookRow(4, "等效長度後總壓降", "ΔP = ΔP₁₀₀ × (L + Le) / 100", "Le = 125 ft", 1.125, 1.059, "psi"),
)
EX192_SENSITIVITY = (("光滑管", "0.819", "psi/100 ft"), ("目前粗糙度 0.0015 mm", "0.847", "psi/100 ft"),
                     ("粗糙度 0.01 mm", "0.97", "psi/100 ft"))
EX192_SENSITIVITY_NOTE = "粗糙度從光滑到 0.01 mm，單位壓降差約 18%。"


@dataclass(frozen=True)
class Ex194Row:
    """Ex 19-4 的一列：教材印刷、自行推算、純模型、混搭（沒有的欄位為 None）。"""

    item: str
    note: str
    printed: float
    derived: float | None
    model: float
    mixed: float | None
    unit: str
    digits: int

    @property
    def model_diff(self) -> float:
        """純模型相對教材印刷值的差異（%）。"""
        return diff_percent(self.printed, self.model)

    @property
    def mixed_diff(self) -> float | None:
        """混搭相對教材印刷值的差異（%）。"""
        return None if self.mixed is None else diff_percent(self.printed, self.mixed)


EX194_ROWS = (
    Ex194Row("摩擦壓降 ΔP_f", "R12 液管", 1.00, 1.08, 0.906, 1.08, "psi", 2),
    Ex194Row("靜壓 ΔP_z = ρgZ", "", 11.0, 10.94, 10.951, 10.951, "psi", 1),
    Ex194Row("總壓降", "", 12.0, 12.02, 11.857, 12.031, "psi", 1),
    Ex194Row("最低過冷度", "", 7.0, None, 6.73, None, "°F", 0),
)
EX194_SOURCES = (("教材印刷", "書上的數字"), ("自行推算", "用教材方法重算"), ("純模型", "摩擦與靜壓都用本工具"),
                 ("混搭", "摩擦用教材表值，靜壓用本工具"))
EX194_PROPERTIES = (("P_sat", "教材 131.6 psia → 本工具 131.62 psia"), ("ρ", "教材 78.8 lb/ft³ → 本工具 78.85 lb/ft³"))
EX194_NOTE = "1.08／10.94／12.02 是我們用教材方法自行推算的數字，教材印的是 1.00／11.0／12.0。"
