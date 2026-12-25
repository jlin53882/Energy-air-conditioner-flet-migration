"""獨立驗算與歷史驗證證據。

本檔**不匯入被驗證的模型**（``domain.engineering``），也不直接匯入 CoolProp（物性函式由組合根注入，
形式同 ``CoolProp.PropsSI``）：以 CoolProp 與自己的簡單方法（Heun 預測校正、
Colebrook 不動點）重算，再與研究結果比較。結果以純資料（dict／數值）傳入。

證據分類（不得混標）：
- ``textbook``：教材印刷值。
- ``self_derived``：以教材輸入自行推算的值。
- ``model``：本工具模型的值（CoolProp 物性）。
- ``mixed``：教材摩擦表值＋CoolProp 靜壓。
頁碼目前標為「待核對」，不影響計算。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from collections.abc import Callable

G = 9.80665
Props = Callable[..., float]
"""形式同 ``CoolProp.CoolProp.PropsSI`` 的物性函式。"""


@dataclass(frozen=True)
class Check:
    """一項驗算。"""

    name: str
    expected: float
    actual: float
    tolerance: float
    unit: str
    note: str = ""

    @property
    def error(self) -> float:
        """相對誤差（期望值為 0 時用絕對誤差）。

回傳：
    誤差。"""
        scale = abs(self.expected) if abs(self.expected) > 1e-12 else 1.0
        return abs(self.actual - self.expected) / scale

    @property
    def passed(self) -> bool:
        """是否在容許誤差內。

回傳：
    布林。"""
        return self.error <= self.tolerance


def _friction(reynolds: float, rel_roughness: float) -> float:
    """Darcy 摩擦係數（層流 64/Re；紊流 Colebrook 不動點；轉捩區線性內插，與共識一致）。"""
    def colebrook(re: float) -> float:
        f = 0.25 / math.log10(rel_roughness / 3.7 + 5.74 / re**0.9) ** 2
        for _ in range(100):
            new = (-2.0 * math.log10(rel_roughness / 3.7 + 2.51 / (re * math.sqrt(f)))) ** -2
            if abs(new - f) < 1e-14:
                return new
            f = new
        return f

    if reynolds < 2300:
        return 64.0 / reynolds
    if reynolds > 4000:
        return colebrook(reynolds)
    laminar, turbulent = 64.0 / 2300.0, colebrook(4000.0)
    return laminar + (turbulent - laminar) * (reynolds - 2300.0) / 1700.0


def independent_baseline_cop(CP: Props, fluid: str, te_k: float, tc_k: float, sh_k: float, sc_k: float, eta: float = 1.0) -> dict[str, float]:
    """無管路基準：直接以 CoolProp 計算，不經任何工具模型。

參數：
    CP: 物性函式（同 PropsSI）。
    fluid: 流體。
    te_k: 蒸發溫度。
    tc_k: 冷凝溫度。
    sh_k: 過熱度。
    sc_k: 過冷度。
    eta: 等熵效率。

回傳：
    dict：p_e、p_c、h4、h8、h2、cop。"""
    p_e = CP("P", "T", te_k, "Q", 1, fluid)
    p_c = CP("P", "T", tc_k, "Q", 0, fluid)
    h4 = CP("H", "P", p_c, "T", tc_k - sc_k, fluid) if sc_k > 0 else CP("H", "P", p_c, "Q", 0, fluid)
    t8 = te_k + sh_k
    h8 = CP("H", "P", p_e, "T", t8, fluid) if sh_k > 0 else CP("H", "P", p_e, "Q", 1, fluid)
    s8 = CP("S", "P", p_e, "H", h8, fluid)
    h2s = CP("H", "P", p_c, "S", s8, fluid)
    h2 = h8 + (h2s - h8) / eta
    return {"p_e": p_e, "p_c": p_c, "h4": h4, "h8": h8, "h2": h2, "cop": (h8 - h4) / (h2 - h8)}


Leg = tuple[float, float, float, float]
"""一段管路：(長度, 高差, 彎頭數, ΣK)。"""


def route_legs(conditions: dict[str, Any]) -> list[Leg]:
    """由條件字典列出由室外往室內的各段；兩段式的彎頭依長度比例分配。"""
    if conditions.get("route"):
        return [(s["length_m"], s["dz_m"], s["elbows"], s["loss_k"]) for s in conditions["route"]]
    total, vertical = conditions["total_length_m"], conditions["vertical_length_m"]
    z = vertical if conditions["indoor_position"] == "above" else -vertical
    turns = conditions["elbows_per_line"] / total
    return [(total - vertical, 0.0, turns * (total - vertical), 0.0), (vertical, z, turns * vertical, 0.0)]


def independent_line_drop(CP: Props, fluid: str, role: str, p_in: float, h_in: float, mdot: float, d_m: float, roughness_m: float,
                          legs: list[Leg], le_over_d: float,
                          steps_per_leg: int = 300) -> dict[str, float]:
    """以 Heun（預測校正）沿程重算一條管路的壓降。

參數：
    CP: 物性函式（同 PropsSI）。
    fluid: 流體。
    role: ``liquid`` 或 ``suction``（只影響單相說明）。
    p_in: 入口壓力。
    h_in: 入口比焓。
    mdot: 質量流率。
    d_m: 內徑。
    roughness_m: 粗糙度。
    legs: 依流向的 (長度, 高差, 彎頭數, ΣK) 清單，高差向上為正。
    le_over_d: 彎頭 Le/D。
    steps_per_leg: 每段分幾步。

回傳：
    dict：p_out、dp_total、dp_friction（含彎頭）、dp_elevation。"""
    area = math.pi * d_m**2 / 4.0
    rel = roughness_m / d_m
    p, h = p_in, h_in
    friction_sum = elevation_sum = 0.0

    def local(pressure: float, enthalpy: float) -> tuple[float, float]:
        rho = CP("D", "P", pressure, "H", enthalpy, fluid)
        mu = CP("V", "P", pressure, "H", enthalpy, fluid)
        return rho, mu

    def rate(pressure: float, enthalpy: float, dl: float, dz: float, turns: float, k: float) -> tuple[float, float]:
        rho, mu = local(pressure, enthalpy)
        v = mdot / (rho * area)
        re = rho * v * d_m / mu
        f = _friction(re, rel)
        dyn = rho * v * v / 2.0
        fr = f * dl / d_m * dyn + f * le_over_d * turns * dyn + k * dyn
        return fr, rho * G * dz

    for length, *others in legs:
        if length <= 0:
            continue
        dl = length / steps_per_leg
        dz, turns, k = (value / steps_per_leg for value in others)
        for _ in range(steps_per_leg):
            fr1, el1 = rate(p, h, dl, dz, turns, k)
            h_next = h - G * dz
            fr2, el2 = rate(p - fr1 - el1, h_next, dl, dz, turns, k)
            fr, el = (fr1 + fr2) / 2.0, (el1 + el2) / 2.0
            p -= fr + el
            h = h_next
            friction_sum += fr
            elevation_sum += el
    return {"p_out": p, "dp_total": p_in - p, "dp_friction": friction_sum, "dp_elevation": elevation_sum}


def independent_thin_drop(CP: Props, fluid: str, p_out: float, h_out: float, mdot: float, d_m: float, roughness_m: float,
                          legs: list[Leg], le_over_d: float,
                          steps_per_leg: int = 150) -> dict[str, float]:
    """室外節流細管的獨立算法：由蒸發器入口反向積分均相流動量方程的微分式，密度直接用 CoolProp 兩相閃蒸。

    −dP(1 + G²·∂v/∂P) = f·G²·v/(2D)·dL(1 + 彎頭) + g·dz/v + G²·∂v/∂h·dh，dh = −g·dz；以 Heun 法推進。

參數：與 ``independent_line_drop`` 相同，但 ``p_out``、``h_out`` 是細管出口。

回傳：
    dict：dp_total、dp_friction（含彎頭）。"""
    flux = mdot / (math.pi * d_m**2 / 4.0)

    def volume(p: float, h: float) -> float:
        return 1.0 / CP("D", "P", p, "H", h, fluid)

    def slope(p: float, h: float, rise: float, turns: float, k: float) -> tuple[float, float]:
        """每公尺（往上游）的壓力增量與其中的摩擦部分。"""
        x = CP("Q", "P", p, "H", h, fluid)
        mu = 1.0 / (x / CP("V", "P", p, "Q", 1, fluid) + (1.0 - x) / CP("V", "P", p, "Q", 0, fluid))
        v = volume(p, h)
        friction = flux**2 * v / 2.0 * (_friction(flux * d_m / mu, roughness_m / d_m) * (1.0 / d_m + le_over_d * turns) + k)
        v_p = (volume(p * 1.0005, h) - volume(p * 0.9995, h)) / (p * 0.001)
        v_h = (volume(p, h + 50.0) - volume(p, h - 50.0)) / 100.0
        factor = 1.0 / (1.0 + flux**2 * v_p)
        return (friction + G * rise / v - flux**2 * v_h * G * rise) * factor, friction

    p, h, friction_sum = p_out, h_out, 0.0
    for length, *others in reversed(legs):
        if length <= 0:
            continue
        dl, per_metre = length / steps_per_leg, [value / length for value in others]
        rise = per_metre[0]
        for _ in range(steps_per_leg):
            a, fa = slope(p, h, *per_metre)
            h += G * rise * dl
            b, fb = slope(p + a * dl, h, *per_metre)
            p += (a + b) / 2.0 * dl
            friction_sum += (fa + fb) / 2.0 * dl
    return {"dp_total": p - p_out, "dp_friction": friction_sum}


def verify_study(CP: Props, conditions: dict[str, Any], liquid_id_inner_m: float, suction_id_inner_m: float, result: dict[str, float]) -> list[Check]:
    """以獨立方法驗算一個管徑組合。

參數：
    CP: 物性函式（同 PropsSI）。
    conditions: ``StudyConditions.to_dict()``。
    liquid_id_inner_m: 液管內徑。
    suction_id_inner_m: 吸氣管內徑。
    result: 研究結果（鍵：cop、liquid_dp_pa、suction_dp_pa、liquid_friction_pa、suction_friction_pa、
        mass_flow_kg_s、baseline_cop）。

回傳：
    驗算清單。"""
    fluid = conditions["fluid"]
    base = independent_baseline_cop(CP, fluid, conditions["evaporating_temperature_k"], conditions["condensing_temperature_k"],
                                    conditions["superheat_k"], conditions["subcooling_k"], conditions["isentropic_efficiency"])
    legs = route_legs(conditions)
    z = sum(leg[1] for leg in legs)
    mdot = conditions["capacity_w"] / (base["h8"] - base["h4"] + G * z)
    outdoor = conditions.get("metering") == "outdoor"
    thin_args = (mdot, liquid_id_inner_m, conditions["roughness_m"], legs, conditions["elbow_le_over_d"])
    thin = "細管" if outdoor else "液管"
    if outdoor:
        liquid = independent_thin_drop(CP, fluid, base["p_e"], base["h4"] - G * z, *thin_args)
    else:
        liquid = independent_line_drop(CP, fluid, "liquid", base["p_c"], base["h4"], *thin_args)
    suction = independent_line_drop(
        CP, fluid, "suction", base["p_e"], base["h8"], mdot, suction_id_inner_m, conditions["roughness_m"],
        [(length, -dz, turns, k) for length, dz, turns, k in reversed(legs)], conditions["elbow_le_over_d"])
    p1 = suction["p_out"]
    h1 = base["h8"] + G * z
    s1 = CP("S", "P", p1, "H", h1, fluid)
    h2 = h1 + (CP("H", "P", base["p_c"], "S", s1, fluid) - h1) / conditions["isentropic_efficiency"]
    h5 = base["h4"] - G * z
    cop = (base["h8"] - h5) / (h2 - h1)
    return [
        Check("基準 COP（無管路）", base["cop"], result["baseline_cop"], 1e-9, "—", "CoolProp 直接計算"),
        Check("質量流率 ṁ", mdot, result["mass_flow_kg_s"], 1e-9, "kg/s"),
        Check(thin + "總壓降", liquid["dp_total"], result["liquid_dp_pa"], 2e-3, "Pa",
              "動量方程微分式 vs 分段動量平衡" if outdoor else "Heun 預測校正 vs 中點 RK2"),
        Check("吸氣管總壓降", suction["dp_total"], result["suction_dp_pa"], 2e-3, "Pa"),
        Check(thin + "含彎頭摩擦壓降", liquid["dp_friction"], result["liquid_friction_pa"], 2e-3, "Pa"),
        Check("吸氣管含彎頭摩擦壓降", suction["dp_friction"], result["suction_friction_pa"], 2e-3, "Pa"),
        Check("循環 COP", cop, result["cop"], 1e-5, "—"),
    ]


# ----- 歷史驗證證據（教材與外部資料；頁碼待核對）-----
@dataclass(frozen=True)
class Evidence:
    """一項歷史資料。"""

    case: str
    item: str
    value: float
    unit: str
    category: str
    source: str
    page_status: str = "待核對"


HISTORICAL: tuple[Evidence, ...] = (
    Evidence("ex19-2", "單位壓降（教材）", 0.9, "psi/100 ft", "textbook", "教材 Ex 19-2（R134a 吸氣管）"),
    Evidence("ex19-2", "單位壓降（模型）", 0.847, "psi/100 ft", "model", "r32-calc/validation.csv，CoolProp 8.1.0"),
    Evidence("ex19-2", "單位壓降（光滑管）", 0.819, "psi/100 ft", "model", "r32-calc/validation.csv"),
    Evidence("ex19-2", "單位壓降（ε = 0.01 mm）", 0.97, "psi/100 ft", "model", "r32-calc/validation.csv"),
    Evidence("ex19-2", "含 Le 125 ft 總壓降（教材）", 1.125, "psi", "textbook", "教材 Ex 19-2"),
    Evidence("ex19-2", "含 Le 125 ft 總壓降（模型）", 1.059, "psi", "model", "r32-calc/validation.csv"),
    Evidence("ex19-2", "流速（教材）", 1850.0, "ft/min", "textbook", "教材 Ex 19-2"),
    Evidence("ex19-2", "流速（模型）", 1875.0, "ft/min", "model", "r32-calc/validation.csv"),
    Evidence("ex19-4", "摩擦壓降（教材印刷）", 1.00, "psi", "textbook", "教材 Ex 19-4（R12 液管）"),
    Evidence("ex19-4", "靜壓（教材印刷）", 11.0, "psi", "textbook", "教材 Ex 19-4"),
    Evidence("ex19-4", "總壓降（教材印刷）", 12.0, "psi", "textbook", "教材 Ex 19-4"),
    Evidence("ex19-4", "摩擦壓降（自行推算）", 1.08, "psi", "self_derived", "以教材輸入自行推算"),
    Evidence("ex19-4", "靜壓（自行推算）", 10.94, "psi", "self_derived", "以教材輸入自行推算"),
    Evidence("ex19-4", "總壓降（自行推算）", 12.02, "psi", "self_derived", "以教材輸入自行推算"),
    Evidence("ex19-4", "摩擦壓降（純模型）", 0.906, "psi", "model", "r32-calc/validation.csv"),
    Evidence("ex19-4", "靜壓（純模型）", 10.951, "psi", "model", "r32-calc/validation.csv"),
    Evidence("ex19-4", "總壓降（純模型）", 11.857, "psi", "model", "r32-calc/validation.csv（與教材 12.0 差 −1.19%）"),
    Evidence("ex19-4", "總壓降（混搭）", 12.031, "psi", "mixed", "教材摩擦表值＋CoolProp 靜壓（+0.26%）"),
    Evidence("ex19-4", "最低過冷度（教材）", 7.0, "°F", "textbook", "教材 Ex 19-4"),
    Evidence("ex19-4", "最低過冷度（模型）", 6.73, "°F", "model", "r32-calc/validation.csv"),
)
CATEGORY_LABELS = {"textbook": "教材印刷值", "self_derived": "自行推算", "model": "本工具模型", "mixed": "混搭"}
