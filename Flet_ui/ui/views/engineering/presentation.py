"""工程建模與驗證頁的顯示格式（純函式，不匯入 Flet）。

只做「顯示」：數值格式、依欄位名稱決定顯示單位（溫度、壓力、比焓用專案既有的
:class:`~domain.units.converter.CanonicalUnitConverter` 換算；功率 W → kW 為顯示縮放）。
不含任何工程公式；所有數值都來自模型結果或 Trace。
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

from application.engineering.glossary import STATUS_TERMS, TERMS, field_label
from domain.number_text import equals, plain
from domain.units.converter import CanonicalUnitConverter

_CONVERTER = CanonicalUnitConverter()

STATUS_LABELS = {"success": "成功", "partial": "部分結果", "failed": "失敗", "pass": "通過", "fail": "未通過", "pending": "待驗證",
                 "complete": "完整", "undefined": "不適用／無法定義", "stale": "參數已變更，需重新計算", "outside": "超出適用範圍",
                 "conditional": "條件式結果", True: "通過", False: "未通過"}
SOURCE_LABELS = {"A": "A 實測", "B": "B 原廠", "C": "C 歷史設計", "L": "L 文獻推估", "D": "D 理論推算", "E": "E 研究假設", "F": "F 未知"}
DISCLAIMER = "理論工程建模與計算驗證，非實機性能認證；示範參數不是實機參數。"

# 溫差（K）而非絕對溫度的欄位名稱片段
_DELTA_HINTS = ("approach", "drop", "superheat", "subcooling", "lmtd", "error", "glide", "delta", "dt", "rise", "_sh_", "_sc_")
_ABS_TEMP = re.compile(r"(^t_|^te_k$|^tc_k$|temperature|inlet|outlet|tank|ambient|sink|_in_k$|_out_k$|^t[a-z]*_k$)")

LABELS: dict[str, str] = {
    "Te_k": "蒸發溫度 Te", "Tc_k": "冷凝溫度 Tc", "m_r_kg_s": "冷媒流率 ṁ_r", "Q_e_cycle_w": "冷量 Q_e（冷媒側）",
    "Q_c_cycle_w": "排熱 Q_c（冷媒側）", "Q_e_hx_w": "蒸發器水側熱量", "Q_c_hx_w": "冷凝器二次側熱量", "W_r_w": "冷媒側壓縮功 W_r",
    "P_comp_el_w": "壓縮機電功率", "Q_fcu_w": "FCU 熱量", "pressure_ratio": "壓縮比", "T_discharge_k": "排氣溫度",
    "eta_v": "容積效率 η_v", "frequency_hz": "頻率", "evap_effectiveness": "蒸發器有效度 ε", "cond_effectiveness": "冷凝器有效度 ε",
    "cold_tank_net_w": "冰水桶淨熱", "hot_tank_net_w": "熱水桶淨熱", "cold_tank_dTdt_K_per_h": "冰水桶溫升率",
    "hot_tank_dTdt_K_per_h": "熱水桶溫升率", "T_cold_tank_k": "冰水桶溫度", "T_cond_in_k": "冷凝器進水／進風",
    "T_cond_out_k": "冷凝器出水／出風", "T_evap_water_in_k": "蒸發器進水", "T_evap_water_out_k": "蒸發器出水",
    "T_fcu_water_out_k": "FCU 出水", "T_fcu_air_out_k": "FCU 出風", "T_cw_after_pump_k": "冰水泵後水溫",
    "evaporating_pressure_pa": "蒸發壓力", "condensing_pressure_pa": "冷凝壓力", "refrigerating_effect_j_kg": "冷凍效果 q_e",
    "compressor_work_j_kg": "比壓縮功 w", "heat_rejection_j_kg": "比排熱 q_c", "cop_cycle_cooling": "循環 COP（冷）",
    "cop_cycle_heating": "循環 COP（熱）", "mass_flow_kg_s": "質量流率", "refrigeration_capacity_w": "冷凍能力",
    "compressor_power_w": "壓縮功率", "heat_rejection_w": "排熱量", "suction_volume_flow_m3_s": "吸氣體積流率",
    "discharge_temperature_k": "排氣溫度", "evaporator_inlet_temperature_k": "蒸發器入口溫度", "energy_residual_w": "能量殘差",
    "velocity_m_s": "流速", "reynolds": "雷諾數 Re", "regime": "流態", "friction_factor": "摩擦係數 f", "dp_friction_pa": "摩擦壓降",
    "dp_minor_pa": "局部壓降", "dp_elevation_pa": "高差壓降", "dp_total_pa": "總壓降", "dp_acceleration_pa": "加速壓降",
    "saturation_temperature_drop_k": "飽和溫度降 ΔT_sat", "area_m2": "截面積", "volume_m3": "內容積", "mass_kg": "冷媒質量",
    "ua_w_k": "UA", "capacity_rate_w_k": "二次側熱容率 C", "ntu": "NTU", "effectiveness": "有效度 ε", "heat_w": "熱量",
    "secondary_inlet_k": "二次側進口", "secondary_outlet_k": "二次側出口", "refrigerant_temperature_k": "冷媒溫度",
    "approach_k": "接近溫差", "electric_power_w": "電功率", "refrigerant_power_w": "冷媒側功率", "loss_to_ambient_w": "散熱損失",
    "speed_rev_s": "轉速", "suction_density_kg_m3": "吸氣密度", "suction_enthalpy_j_kg": "吸氣比焓",
    "discharge_enthalpy_j_kg": "排氣比焓", "isentropic_discharge_enthalpy_j_kg": "等熵排氣比焓", "within_confirmed_range": "在確認範圍內",
    "head_m": "揚程", "hydraulic_power_w": "水力功率", "apparent_power_va": "視在功率", "real_power_w": "實功率",
    "electric_power_from_efficiency_w": "由效率推得電功率", "volume_flow_m3_s": "體積流率", "inlet_enthalpy_j_kg": "入口比焓",
    "outlet_pressure_pa": "出口壓力", "outlet_temperature_k": "出口溫度", "outlet_quality": "出口乾度", "lever_rule_quality": "槓桿法則乾度",
    "total_heat_w": "全熱", "sensible_heat_w": "顯熱", "latent_heat_w": "潛熱", "condensate_kg_s": "凝結水量",
    "water_side_heat_w": "水側熱量", "water_to_air_ratio": "水側／空氣側比", "coil_condition": "盤管狀態",
    "known_subtotal_kg": "已知小計", "status": "狀態", "statement": "結論", "lmtd_k": "LMTD", "correction_factor": "修正係數 F",
    "inlet_quality": "入口乾度", "outlet_quality_tp": "出口乾度", "reliable": "可靠", "message": "說明",
}


def fmt(value: Any, digits: int = 6) -> str:
    """數值格式（None／非有限 → 未知；布林 → 是／否）。

參數：
    value: 值。
    digits: 有效位數。

回傳：
    字串。"""
    if value is None:
        return "未知"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return plain(value, digits) if math.isfinite(value) else "未知"
    if isinstance(value, (list, tuple)):
        return "、".join(fmt(v, digits) for v in value) if value else "—"
    return str(value)


def fmt_equals(value: Any, digits: int = 6) -> str:
    """「符號 = 值」的值部分：接近 0 的數值寫成「≈ 0」（見 domain.number_text.equals），其餘為「= 」加 :func:`fmt`。"""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return equals(value, digits)
    return f"= {fmt(value, digits)}"


def is_delta_temperature(key: str) -> bool:
    """欄位是否為溫差（K）。

參數：
    key: 欄位名稱。

回傳：
    布林。"""
    low = key.lower()
    return any(h in low for h in _DELTA_HINTS)


def quantity(key: str, value: Any, digits: int = 5) -> tuple[str, str]:
    """依欄位名稱決定顯示值與單位（SI 結果 → 工程常用單位）。

參數：
    key: 欄位名稱（例如 ``Te_k``、``dp_total_pa``）。
    value: SI 值。
    digits: 有效位數。

回傳：
    (顯示值, 單位)。"""
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value is None or not math.isfinite(value):
        return fmt(value, digits), ""
    low = key.lower()
    for suffix, unit in (("_m3_kg", "m³/kg"), ("_kg_kg", "kg/kg"), ("_per_hz", "")):
        if low.endswith(suffix):  # 複合單位先判斷，避免被一般字尾（_kg、_hz）誤判
            return fmt(value, digits), unit
    if low.endswith("_k_per_h"):
        return fmt(value, digits), "K/h"
    if low.endswith("_w_k"):
        return fmt(value, digits), "W/K"
    if low.endswith("_j_kgk"):
        return fmt(_CONVERTER.convert_from_si("S", value, "kJ/(kg.K)"), digits), "kJ/(kg·K)"
    if low.endswith("_j_kg"):
        return fmt(_CONVERTER.convert_from_si("H", value, "kJ/kg"), digits), "kJ/kg"
    if low.endswith("_pa"):
        return fmt(_CONVERTER.convert_from_si("P", value, "kPa"), digits), "kPa"
    if low.endswith("_k"):
        if is_delta_temperature(low) or not _ABS_TEMP.search(low):
            return fmt(value, digits), "K"
        return fmt(_CONVERTER.convert_from_si("T", value, "°C"), digits), "°C"
    if low.endswith("_w"):
        return fmt(value / 1000.0, digits), "kW"  # 顯示縮放 W → kW
    if low.endswith("_va"):
        return fmt(value, digits), "VA"
    for suffix, unit in (("_kg_s", "kg/s"), ("_m3_s", "m³/s"), ("_m_s", "m/s"), ("_kg_m3", "kg/m³"), ("_m2", "m²"), ("_m3", "m³"),
                         ("_kg", "kg"), ("_hz", "Hz"), ("_rev_s", "rev/s"), ("_m", "m"), ("_c", "°C"), ("_kw", "kW")):
        if low.endswith(suffix) and (suffix != "_c" or low.startswith("t")):  # _c 只用於溫度鍵（Te_C、T_dis_C）
            return fmt(value, digits), unit
    return fmt(value, digits), ""


def pct(ratio: Any, digits: int = 3) -> str:
    """比例（已由模型算出的無因次比值）以百分比顯示；只做顯示縮放，不做工程計算。

參數：
    ratio: 比值或 None。
    digits: 有效位數。

回傳：
    字串（None 顯示為「—」或 fmt 的空值格式）。"""
    if not isinstance(ratio, (int, float)) or isinstance(ratio, bool):
        return fmt(None, digits)
    return fmt(ratio * 100.0, digits)


def is_absolute_temperature(param: Mapping[str, Any]) -> bool:
    """參數是否為絕對溫度（SI 單位 K 且符號以 T 開頭；SH、SC、LMTD 等溫差不算）。

參數：
    param: 參數欄位（含 si_unit、symbol）。

回傳：
    布林。"""
    sym = str(param.get("symbol") or "")
    return param.get("si_unit") == "K" and sym.startswith("T") and not sym.startswith("ΔT")


def to_display_value(param: Mapping[str, Any], si_value: Any) -> float | None:
    """SI 數值 → 顯示值（絕對溫度換算為 °C；其他單位不變）。

參數：
    param: 參數欄位。
    si_value: SI 數值（None 或非有限值 → None）。

回傳：
    顯示值或 None。"""
    if not isinstance(si_value, (int, float)) or isinstance(si_value, bool) or not math.isfinite(si_value):
        return None
    if is_absolute_temperature(param):
        return _CONVERTER.convert_from_si("T", si_value, "°C")
    return float(si_value)


def to_display(param: Mapping[str, Any]) -> tuple[float | None, str]:
    """參數的目前值與顯示單位（只有絕對溫度顯示 °C，其餘一律 SI；無因次的「1」不顯示單位）。

參數：
    param: 參數欄位。

回傳：
    (顯示值或 None, 單位)。"""
    unit = "°C" if is_absolute_temperature(param) else str(param.get("si_unit") or "")
    if unit == "1":
        unit = ""
    return to_display_value(param, param.get("si_value")), unit


def to_si(param: Mapping[str, Any], value: float | None) -> float | None:
    """顯示值 → 儲存用 SI 值（絕對溫度 °C → K；None 維持未知）。

參數：
    param: 參數欄位。
    value: 輸入的顯示值（None = 未知）。

回傳：
    SI 數值或 None。"""
    if value is None:
        return None
    if is_absolute_temperature(param):
        return _CONVERTER.convert_to_si("T", value, "°C")
    return value


def label(key: str) -> str:
    """欄位中文名稱（無對照時回傳原名）。

參數：
    key: 欄位名稱。

回傳：
    字串。"""
    found = field_label(key)  # 術語登錄表優先（唯一來源）；舊表只作為尚未登錄欄位的備援
    if found:
        return found
    return LABELS.get(key, key)


def status_label(status: Any) -> str:
    """狀態的中文名稱（術語登錄表的狀態術語優先）。

參數：
    status: 狀態鍵。

回傳：
    字串。"""
    tid = STATUS_TERMS.get(status) if isinstance(status, str) else None
    if tid and tid in TERMS:
        return TERMS[tid].zh
    return STATUS_LABELS.get(status, str(status))


def quantity_rows(data: dict[str, Any], keys: list[str] | None = None, digits: int = 5) -> list[list[str]]:
    """字典 → [名稱, 值, 單位, 欄位] 列（只取純量）。

參數：
    data: 結果字典。
    keys: 指定欄位（None = 全部純量）。
    digits: 有效位數。

回傳：
    列清單。"""
    rows = []
    for key in keys or list(data):
        if key not in data:
            continue
        value = data[key]
        if isinstance(value, (dict, list)):
            continue
        shown, unit = quantity(key, value, digits)
        rows.append([label(key), shown, unit, key])
    return rows


def flatten(data: Any, prefix: str = "", limit: int = 5000) -> list[tuple[str, Any]]:
    """巢狀結果攤平成 (路徑, 純量) 清單（完整結果檢視用）。

參數：
    data: 結果。
    prefix: 路徑前綴。
    limit: 最多筆數。

回傳：
    清單。"""
    out: list[tuple[str, Any]] = []

    def walk(node: Any, path: str) -> None:
        if len(out) >= limit:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(node, list) and node and isinstance(node[0], (dict, list)):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")
        else:
            out.append((path, node))

    walk(data, prefix)
    return out


def cop_row(cop: dict[str, Any]) -> list[str]:
    """COP 結果 → 表格列（邊界、值、狀態、分子、分母項、未含項）。

參數：
    cop: CopResult 的 JSON 形式。

回傳：
    列。"""
    terms = "＋".join(t["name"] for t in cop.get("terms", [])) or "—"
    status = "完整" if cop.get("status") == "complete" else "部分邊界"
    return [cop.get("boundary", ""), fmt(cop.get("value"), 4), status, cop.get("numerator_label", ""), terms,
            "、".join(cop.get("missing", [])) or "—"]
