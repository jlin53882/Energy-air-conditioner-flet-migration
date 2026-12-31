"""工具箱的顯示換算。輸入案例與求解結果不隨使用者顯示偏好改寫。"""

from math import isfinite
from . import engineering_units as eu

SYSTEMS = ("SI", "Imperial")
GAL_L = 3.785411784
WATER_PA = 249.08891
BTU_PER_KWH = 1000 / eu.W_PER_BTU_H
CFM_PER_CMH = 1 / (60 * eu.M_PER_FT**3)

# 一般物理量預設使用公制，保留行業慣用、計費與無因次單位。
IP = {
    "kg/m³": ("lb/ft³", eu.M_PER_FT**3 / eu.KG_PER_LB),
    "m²/s": ("ft²/s", 1 / eu.M_PER_FT**2),
    "μPa·s": ("lb/(ft·s)", 1e-6 * eu.M_PER_FT / eu.KG_PER_LB),
    "mPa·s": ("lb/(ft·s)", 1e-3 * eu.M_PER_FT / eu.KG_PER_LB),
    "kJ/(kg·K)": ("Btu/(lb·°F)", eu.j_kg_to_btu_lb(1000) / 1.8),
    "mN/m": ("lbf/ft", 1e-3 * eu.M_PER_FT / (eu.KG_PER_LB * 9.80665)),
    "mm": ("in", eu.m_to_in(0.001)),
    "m": ("ft", eu.m_to_ft(1)),
    "m²": ("ft²", eu.m_to_ft(1) ** 2),
    "m³": ("ft³", eu.m_to_ft(1) ** 3),
    "m³/h": ("CFM", CFM_PER_CMH),
    "L": ("US gal", 1 / GAL_L),
    "L/min": ("US gpm", 1 / GAL_L),
    "m/s": ("FPM", eu.m_s_to_ft_min(1)),
    "kg": ("lb", 1 / eu.KG_PER_LB),
    "kg/s": ("lb/min", eu.kg_s_to_lb_min(1)),
    "kg/h": ("lb/h", 1 / eu.KG_PER_LB),
    "kg/d": ("lb/d", 1 / eu.KG_PER_LB),
    "kg CO₂e": ("lb CO₂e", 1 / eu.KG_PER_LB),
    "Pa": ("psi", eu.pa_to_psi(1)),
    "kPa": ("psi", eu.pa_to_psi(1000)),
    "MPa": ("psia", eu.pa_to_psi(1e6)),
    "Pa/m": ("psi/100 ft", eu.pa_to_psi(100 * eu.M_PER_FT)),
    "K": ("Δ°F", eu.delta_k_to_delta_f(1)),
    "K·h": ("°F·h", 1.8),
    "kWh/K·d": ("kWh/(°F·d)", 1 / 1.8),
    "kJ/kg": ("Btu/lb", eu.j_kg_to_btu_lb(1000)),
    "kJ/kg乾空氣": ("Btu/lb乾空氣", eu.j_kg_to_btu_lb(1000)),
    "m³/kg乾空氣": ("ft³/lb乾空氣", eu.KG_PER_LB / eu.M_PER_FT**3),
    "g/kg乾空氣": ("gr/lb乾空氣", 7),
    "kW": ("Btu/h", BTU_PER_KWH),
    "W": ("Btu/h", eu.w_to_btu_h(1)),
    "W/m": ("Btu/(h·ft)", eu.w_to_btu_h(eu.M_PER_FT)),
    "kWhₜₕ": ("Btu", BTU_PER_KWH),
    "kWh/d": ("Btu/d", BTU_PER_KWH),
}
SI = {
    "in": ("mm", 25.4),
    "FPM": ("m/s", eu.ft_min_to_m_s(1)),
    "CFM": ("m³/h", 1 / CFM_PER_CMH),
    "inWG/100 ft": ("Pa/m", WATER_PA / (100 * eu.M_PER_FT)),
}
# 物理意義優先於同名單位。Kv 與 Cv 的基準壓差分別為 1 bar 和 1 psi。
SPECIAL = {
    ("absolute", "kPa"): ("psia", eu.pa_to_psi(1000)),
    ("water", "m³/h"): ("US gpm", 1000 / 60 / GAL_L),
    ("water", "m/s"): ("ft/s", 1 / eu.M_PER_FT),
    ("kv", "m³/h"): ("Cv", 1000 / 60 / GAL_L * (eu.PA_PER_PSI / 100000) ** 0.5),
    ("gas", "m/s"): ("ft/s", 1 / eu.M_PER_FT),
    ("air", "Pa"): ("inWG", 1 / WATER_PA),
    ("air", "Pa/m"): ("inWG/100 ft", 100 * eu.M_PER_FT / WATER_PA),
    ("absolute", "Pa"): ("psia", eu.pa_to_psi(1)),
    ("shaft", "kW"): ("hp", 1000 / 745.699871582),
    ("electric", "kW"): ("kW", 1),
    ("heat", "kWh"): ("Btu", BTU_PER_KWH),
}


def display(value, unit, system, kind=""):
    """換算純數值。帶單位的無解訊息只變更單位，不嘗試解析字串。"""
    if system not in SYSTEMS:
        raise ValueError("不支援的輸出單位系統。")
    if system == "SI":
        target, scale = SI.get(unit, (unit, 1))
    elif unit == "°C":
        target, scale = "°F", 1.8
    else:
        target, scale = SPECIAL.get((kind, unit), IP.get(unit, (unit, 1)))
    if isinstance(value, str):
        return value, target
    number = value * scale + (32 if unit == "°C" and system == "Imperial" else 0)
    if not isfinite(number):
        raise ValueError("顯示數值超出範圍。")
    return number, target
