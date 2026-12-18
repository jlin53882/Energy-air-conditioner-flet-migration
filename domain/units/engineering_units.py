"""工程顯示單位換算（SI ↔ IP）。純顯示：計算與儲存一律使用 SI，切換單位不得重算。

溫度與溫差分開處理：溫度要加減偏移，溫差只乘比例（5 K = 9 °R = 9 °F 的差）。
"""

from __future__ import annotations

PA_PER_PSI = 6894.757293168
PA_PER_KGF_CM2 = 98066.5
PA_PER_BAR = 100000.0
M_PER_FT = 0.3048
M_PER_IN = 0.0254
W_PER_BTU_H = 0.29307107
W_PER_RT = 3516.8528420667
KG_PER_LB = 0.45359237
J_PER_KG_PER_BTU_LB = 2326.0
MIN_PER_S = 60.0


def kelvin_to_celsius(value: float) -> float:
    """K → °C。

參數：
    value: 絕對溫度（K）。

回傳：
    攝氏溫度。"""
    return value - 273.15


def celsius_to_kelvin(value: float) -> float:
    """°C → K。

參數：
    value: 攝氏溫度。

回傳：
    絕對溫度（K）。"""
    return value + 273.15


def kelvin_to_fahrenheit(value: float) -> float:
    """K → °F。

參數：
    value: 絕對溫度（K）。

回傳：
    華氏溫度。"""
    return value * 9.0 / 5.0 - 459.67


def fahrenheit_to_kelvin(value: float) -> float:
    """°F → K。

參數：
    value: 華氏溫度。

回傳：
    絕對溫度（K）。"""
    return (value + 459.67) * 5.0 / 9.0


def delta_k_to_delta_f(value: float) -> float:
    """溫差 K → °F（= °R 的差）：只乘比例，不加偏移。

參數：
    value: 溫差（K）。

回傳：
    華氏溫差。"""
    return value * 9.0 / 5.0


def delta_f_to_delta_k(value: float) -> float:
    """溫差 °F → K。

參數：
    value: 華氏溫差。

回傳：
    溫差（K）。"""
    return value * 5.0 / 9.0


def pa_to_psi(value: float) -> float:
    """Pa → psi。

參數：
    value: 壓力（Pa）。

回傳：
    psi。"""
    return value / PA_PER_PSI


def psi_to_pa(value: float) -> float:
    """psi → Pa。

參數：
    value: 壓力（psi）。

回傳：
    Pa。"""
    return value * PA_PER_PSI


def m_to_ft(value: float) -> float:
    """m → ft。

參數：
    value: 長度（m）。

回傳：
    ft。"""
    return value / M_PER_FT


def ft_to_m(value: float) -> float:
    """ft → m。

參數：
    value: 長度（ft）。

回傳：
    m。"""
    return value * M_PER_FT


def m_to_in(value: float) -> float:
    """m → in。

參數：
    value: 長度（m）。

回傳：
    in。"""
    return value / M_PER_IN


def m_s_to_ft_min(value: float) -> float:
    """m/s → ft/min。

參數：
    value: 流速（m/s）。

回傳：
    ft/min。"""
    return value / M_PER_FT * MIN_PER_S


def ft_min_to_m_s(value: float) -> float:
    """ft/min → m/s。

參數：
    value: 流速（ft/min）。

回傳：
    m/s。"""
    return value * M_PER_FT / MIN_PER_S


def kg_s_to_lb_min(value: float) -> float:
    """kg/s → lb/min。

參數：
    value: 質量流率（kg/s）。

回傳：
    lb/min。"""
    return value / KG_PER_LB * MIN_PER_S


def w_to_btu_h(value: float) -> float:
    """W → BTU/h。

參數：
    value: 功率（W）。

回傳：
    BTU/h。"""
    return value / W_PER_BTU_H


def w_to_rt(value: float) -> float:
    """W → 冷凍噸（RT）。

參數：
    value: 功率（W）。

回傳：
    RT。"""
    return value / W_PER_RT


def j_kg_to_btu_lb(value: float) -> float:
    """J/kg → BTU/lb。

參數：
    value: 比焓（J/kg）。

回傳：
    BTU/lb。"""
    return value / J_PER_KG_PER_BTU_LB


def kg_m3_to_lb_ft3(value: float) -> float:
    """kg/m³ → lb/ft³。

參數：
    value: 密度（kg/m³）。

回傳：
    lb/ft³。"""
    return value * M_PER_FT**3 / KG_PER_LB


def pa_to_kgf_cm2(value: float) -> float:
    """Pa → kgf/cm²（工程大氣壓，壓差與絕對壓力共用比例）。

參數：
    value: 壓力或壓差（Pa）。

回傳：
    kgf/cm²。"""
    return value / PA_PER_KGF_CM2


def pa_to_bar(value: float) -> float:
    """Pa → bar。

參數：
    value: 壓力或壓差（Pa）。

回傳：
    bar。"""
    return value / PA_PER_BAR


def m2_to_in2(value: float) -> float:
    """m² → in²。

參數：
    value: 面積（m²）。

回傳：
    in²。"""
    return value / (M_PER_IN * M_PER_IN)


def j_kg_k_to_btu_lb_r(value: float) -> float:
    """J/(kg·K) → BTU/(lb·°R)。

參數：
    value: 比熵（J/(kg·K)）。

回傳：
    BTU/(lb·°R)。"""
    return value / 4186.8
