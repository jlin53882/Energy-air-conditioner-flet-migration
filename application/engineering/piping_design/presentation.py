"""顯示格式與表格資料（不含 Flet）。SI／IP 為純顯示：切換單位不重算、不使結果過期。

UI 只能呼叫這裡取得字串與表格列；所有單位換算集中在 :mod:`domain.units.engineering_units`。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import StrEnum

from domain.engineering.piping_design.catalog import SIZE_IDS, catalog_entry
from domain.engineering.piping_design.common import (
    HEATING_LIQUID_ROLE, HOT_GAS_ROLE, DataMissing, FailureCode, IndoorPosition, Metering,
)
from domain.engineering.piping_design.results import (
    InvalidCombination, LineSolution, PipedCycle, StatePoint, ValidCombination,
)
from domain.engineering.piping_design.study import StudyResult
from domain.thermodynamics.state_service import DESIGN_BLENDS
from domain.units import engineering_units as eu

from .plain import plain_number

DASH = "—"
PRESSURE_UNITS = (("auto", "隨單位系統"), ("kPa", "kPa"), ("psi", "psi"), ("kgcm2", "kg/cm²"), ("bar", "bar"))


def to_unit_system(name: str) -> UnitSystem:
    """把全域單位名稱（SI／Imperial）或內部名稱（SI／IP）轉成 UnitSystem。

參數：
    name: 單位系統名稱。

回傳：
    UnitSystem；不認得時為 SI。"""
    return UnitSystem.IP if name in ("Imperial", "IP") else UnitSystem.SI


class UnitSystem(StrEnum):
    """顯示單位系統。"""

    SI = "SI"
    IP = "IP"


def _finite(value: float | None) -> bool:
    return value is not None and math.isfinite(value)


@dataclass(frozen=True)
class Fmt:
    """依單位系統格式化數值。None 或非有限值一律顯示「—」，不顯示 NaN。"""

    system: UnitSystem = UnitSystem.SI
    pressure_unit: str = "auto"
    """``auto``（SI 用 kPa、IP 用 psi）、``kPa``、``psi``、``kgcm2``、``bar``；只影響顯示。"""

    @property
    def ip(self) -> bool:
        """是否為 IP。

回傳：
    布林。"""
        return self.system == UnitSystem.IP

    def temperature(self, kelvin: float | None) -> str:
        """絕對溫度。

參數：
    kelvin: 溫度（K）。

回傳：
    帶單位字串。"""
        if not _finite(kelvin):
            return DASH
        return f"{eu.kelvin_to_fahrenheit(kelvin):.2f} °F" if self.ip else f"{eu.kelvin_to_celsius(kelvin):.2f} °C"

    def temperature_value(self, kelvin: float) -> tuple[float, str]:
        """絕對溫度的數值與單位（繪圖用）。

參數：
    kelvin: 溫度（K）。

回傳：
    (數值, 單位字串)。"""
        return (eu.kelvin_to_fahrenheit(kelvin), "°F") if self.ip else (eu.kelvin_to_celsius(kelvin), "°C")

    def delta_t(self, kelvin: float | None) -> str:
        """溫差（過冷度、過熱度）。

參數：
    kelvin: 溫差（K）。

回傳：
    帶單位字串；IP 為 °F（溫差）。"""
        if not _finite(kelvin):
            return DASH
        return f"{eu.delta_k_to_delta_f(kelvin):.2f} °F(Δ)" if self.ip else f"{kelvin:.2f} K"

    def _pressure_unit(self) -> str:
        if self.pressure_unit != "auto":
            return self.pressure_unit
        return "psi" if self.ip else "kPa"

    def _pressure_text(self, pascal: float, digits: int, absolute: bool) -> str:
        unit = self._pressure_unit()
        if unit == "psi":
            return f"{eu.pa_to_psi(pascal):.{digits + 2}f} {'psia' if absolute else 'psi'}"
        if unit == "kgcm2":
            return f"{eu.pa_to_kgf_cm2(pascal):.{digits + 2}f} kg/cm²{'(abs)' if absolute else ''}"
        if unit == "bar":
            return f"{eu.pa_to_bar(pascal):.{digits + 2}f} bar{'(abs)' if absolute else ''}"
        return f"{pascal / 1000.0:.{digits}f} kPa{'(abs)' if absolute else ''}"

    def absolute_pressure(self, pascal: float | None, digits: int = 1) -> str:
        """絕對壓力（單位後標 abs／psia，不減大氣壓）。

參數：
    pascal: 絕對壓力（Pa）。
    digits: 小數位。

回傳：
    帶單位字串。"""
        return DASH if not _finite(pascal) else self._pressure_text(pascal, digits, True)

    def pressure_difference(self, pascal: float | None, digits: int = 1) -> str:
        """壓差（ΔP = P_in − P_out，可為負）。

參數：
    pascal: 壓差（Pa）。
    digits: 小數位。

回傳：
    帶單位字串。"""
        return DASH if not _finite(pascal) else self._pressure_text(pascal, digits, False)

    def pressure_axis(self) -> tuple[float, str]:
        """圖表壓力軸：kPa 換算到目前顯示單位的倍率與單位文字。

回傳：
    (倍率, 單位文字)。"""
        unit = self._pressure_unit()
        if unit == "psi":
            return eu.pa_to_psi(1000.0), "psia"
        if unit == "kgcm2":
            return eu.pa_to_kgf_cm2(1000.0), "kg/cm²(abs)"
        if unit == "bar":
            return eu.pa_to_bar(1000.0), "bar(abs)"
        return 1.0, "kPa(abs)"

    pressure = pressure_difference  # 舊名稱＝壓差；絕對壓力請用 absolute_pressure

    def length(self, meter: float | None) -> str:
        """長度。

參數：
    meter: 長度（m）。

回傳：
    帶單位字串。"""
        if not _finite(meter):
            return DASH
        return f"{eu.m_to_ft(meter):.2f} ft" if self.ip else f"{meter:.2f} m"

    def length_value(self, meter: float) -> tuple[float, str]:
        """長度的數值與單位。

參數：
    meter: 長度（m）。

回傳：
    (數值, 單位字串)。"""
        return (eu.m_to_ft(meter), "ft") if self.ip else (meter, "m")

    def length_unit(self) -> str:
        """長度單位標籤。

回傳：
    ``m`` 或 ``ft``。"""
        return self.length_value(0.0)[1]

    def diameter(self, meter: float | None) -> str:
        """管徑。

參數：
    meter: 直徑（m）。

回傳：
    SI 用 mm，IP 用 in。"""
        if not _finite(meter):
            return DASH
        return f"{eu.m_to_in(meter):.3f} in" if self.ip else f"{meter * 1000.0:.2f} mm"

    def velocity(self, m_s: float | None) -> str:
        """流速。

參數：
    m_s: 流速（m/s）。

回傳：
    帶單位字串（IP 為 ft/min）。"""
        if not _finite(m_s):
            return DASH
        return f"{eu.m_s_to_ft_min(m_s):.0f} ft/min" if self.ip else f"{m_s:.2f} m/s"

    def pressure_difference_value(self, pascal: float) -> tuple[float, str]:
        """壓差的數值與單位標籤（繪圖用；顯示單位由壓力單位設定決定）。

參數：
    pascal: 壓差（Pa）。

回傳：
    (數值, 單位字串)。"""
        unit = self._pressure_unit()
        if unit == "psi":
            return eu.pa_to_psi(pascal), "psi"
        if unit == "kgcm2":
            return eu.pa_to_kgf_cm2(pascal), "kg/cm²"
        if unit == "bar":
            return eu.pa_to_bar(pascal), "bar"
        return pascal / 1000.0, "kPa"

    def velocity_value(self, m_s: float) -> tuple[float, str]:
        """流速的數值與單位。

參數：
    m_s: 流速（m/s）。

回傳：
    (數值, 單位字串)。"""
        return (eu.m_s_to_ft_min(m_s), "ft/min") if self.ip else (m_s, "m/s")

    def delta_t_value(self, kelvin: float) -> tuple[float, str]:
        """溫差的數值與單位。

參數：
    kelvin: 溫差（K）。

回傳：
    (數值, 單位字串)。"""
        return (eu.delta_k_to_delta_f(kelvin), "°F(Δ)") if self.ip else (kelvin, "K")

    def mass_flow_value(self, kg_s: float) -> tuple[float, str]:
        """質量流率的數值與單位。

參數：
    kg_s: 質量流率（kg/s）。

回傳：
    (數值, 單位字串)。"""
        return (eu.kg_s_to_lb_min(kg_s), "lb/min") if self.ip else (kg_s * 1000.0, "g/s")

    def mass_flow(self, kg_s: float | None) -> str:
        """質量流率。

參數：
    kg_s: 質量流率（kg/s）。

回傳：
    帶單位字串。"""
        if not _finite(kg_s):
            return DASH
        return f"{eu.kg_s_to_lb_min(kg_s):.3f} lb/min" if self.ip else f"{kg_s * 1000.0:.3f} g/s"

    def power(self, watt: float | None) -> str:
        """功率。

參數：
    watt: 功率（W）。

回傳：
    帶單位字串（SI 用 kW，IP 用 BTU/h）。"""
        if not _finite(watt):
            return DASH
        return f"{eu.w_to_btu_h(watt):.0f} BTU/h" if self.ip else f"{watt / 1000.0:.3f} kW"

    def enthalpy(self, j_kg: float | None) -> str:
        """比焓。

參數：
    j_kg: 比焓（J/kg）。

回傳：
    帶單位字串。"""
        if not _finite(j_kg):
            return DASH
        return f"{eu.j_kg_to_btu_lb(j_kg):.2f} BTU/lb" if self.ip else f"{j_kg / 1000.0:.2f} kJ/kg"

    def entropy(self, j_kg_k: float | None) -> str:
        """比熵。

參數：
    j_kg_k: 比熵（J/(kg·K)）。

回傳：
    帶單位字串。"""
        if not _finite(j_kg_k):
            return DASH
        return f"{eu.j_kg_k_to_btu_lb_r(j_kg_k):.4f} BTU/(lb·°R)" if self.ip else f"{j_kg_k / 1000.0:.4f} kJ/(kg·K)"

    def density(self, kg_m3: float | None) -> str:
        """密度。

參數：
    kg_m3: 密度（kg/m³）。

回傳：
    帶單位字串。"""
        if not _finite(kg_m3):
            return DASH
        return f"{eu.kg_m3_to_lb_ft3(kg_m3):.2f} lb/ft³" if self.ip else f"{kg_m3:.2f} kg/m³"

    def percent(self, value: float | None, digits: int = 2) -> str:
        """百分比（輸入已是百分數）。

參數：
    value: 百分數。
    digits: 小數位。

回傳：
    帶正負號字串。"""
        return DASH if not _finite(value) else f"{value:+.{digits}f}%"

    def number(self, value: float | None, digits: int = 3) -> str:
        """一般數值。

參數：
    value: 數值。
    digits: 小數位。

回傳：
    字串。"""
        return DASH if not _finite(value) else f"{value:.{digits}f}"



# ----- 不使用 e 記號的數值文字 -----
_SUPERSCRIPT = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")


def sci(value: float | None, digits: int = 2) -> str:
    """以「a × 10ⁿ」表示的數值（不使用 e 記號；一般大小的數照常顯示）。

參數：
    value: 數值。
    digits: 有效位數。

回傳：
    字串；非有限值回傳破折號。"""
    if not _finite(value):
        return DASH
    if value == 0:
        return "0"
    if 1e-3 <= abs(value) < 1e6:
        return plain_number(value, digits)
    mantissa, exponent = f"{value:.{max(digits - 1, 0)}e}".split("e")
    return f"{mantissa} × 10{str(int(exponent)).translate(_SUPERSCRIPT)}"


ENERGY_CLOSURE_REL = 1e-9


def energy_closed(residual_w: float, scale_w: float) -> bool:
    """能量平衡是否封閉：殘差不超過 ``1e-9 × 規模``（規模取 Q_e、W 中較大者，至少 1 W）。"""
    return abs(residual_w) <= energy_tolerance_w(scale_w)


def energy_tolerance_w(scale_w: float) -> float:
    """能量平衡殘差的容許值（W）：``1e-9 × 規模``，規模至少 1 W。"""
    return ENERGY_CLOSURE_REL * max(1.0, abs(scale_w))


def relative_error(value: float, reference: float) -> float:
    """相對誤差 |value − reference| / |reference|。"""
    return abs(value - reference) / abs(reference)


def share_of(value: float, top: float) -> float:
    """``value`` 占 ``top`` 的比例（0～1，top 為 0 時回 0）。"""
    return 0.0 if top == 0 else max(0.0, value / top)


def sci_or_zero(value: float | None, tolerance: float, digits: int = 2) -> str:
    """絕對值在容許值內顯示「≈ 0」，否則用 sci。

參數：
    value: 數值。
    tolerance: 容許值（同單位）。
    digits: 有效位數。

回傳：
    字串。"""
    if not _finite(value):
        return DASH
    return "≈ 0" if abs(value) <= tolerance else sci(value, digits)

PHASE_TEXT = {"liquid": "過冷液", "gas": "過熱蒸氣", "twophase": "兩相", "supercritical": "超臨界",
              "supercritical_gas": "過熱蒸氣", "supercritical_liquid": "超臨界液體"}


# ----- 狀態與原因 -----
STATUS_LABELS = {
    "valid": "可計算", "flash": "閃蒸", "saturation": "飽和邊界", "missing": "資料不足",
    "failure": "求解失敗", "invalid": "物理無效", "pending": "尚未計算", "stale": "已過期",
    "oil_ok": "達到參考值", "oil_below": "未達參考值", "na": "不適用（無吸氣上升段）",
}
FAILURE_TEXT = {
    FailureCode.LIQUID_FLASH: "液管閃蒸（已進入兩相）", FailureCode.SATURATION_LIMIT: "入口在飽和邊界",
    FailureCode.SUCTION_NOT_VAPOR: "吸氣管失去單相蒸氣", FailureCode.NONPOSITIVE_PRESSURE: "壓力降到非正值",
    FailureCode.INVALID_EXPANSION_PRESSURE: "膨脹閥可用壓差不足", FailureCode.PROPERTY_OUT_OF_RANGE: "物性超出範圍",
    FailureCode.CHOKED_FLOW: "細管流速過高（接近壅塞）",
    FailureCode.NUMERICAL_FAILURE: "數值求解失敗", FailureCode.DATA_MISSING: "資料不足",
}


HEATING_FAILURE_TEXT = {(HOT_GAS_ROLE, FailureCode.SUCTION_NOT_VAPOR): "熱氣開始凝結",
                        (HEATING_LIQUID_ROLE, FailureCode.LIQUID_FLASH): "細管閃蒸（已進入兩相）"}


def is_outdoor(conditions) -> bool:
    """膨脹閥是否在室外機（細管內為兩相流）。"""
    return conditions.metering == Metering.OUTDOOR


def thin_name(conditions) -> str:
    """較細那條管的名稱：室外節流時裡面是兩相冷媒，不稱液管。"""
    return "細管" if is_outdoor(conditions) else "液管"


def metering_label(conditions) -> str:
    """膨脹閥位置的顯示名稱。"""
    return "室外機膨脹" if is_outdoor(conditions) else "室內機膨脹"


HEATING_NAMES = {HEATING_LIQUID_ROLE: "細管", HOT_GAS_ROLE: "熱氣管"}


def line_name(line) -> str:
    """單條管路結果的管名。"""
    if line.role in HEATING_NAMES:
        return HEATING_NAMES[line.role]
    return "吸氣管" if line.role != "liquid" else "細管" if line.two_phase else "液管"


def side_name(combo: InvalidCombination) -> str:
    """無效組合中失效的管名。"""
    if combo.side in HEATING_NAMES:
        return HEATING_NAMES[combo.side]
    return "吸氣管" if combo.side != "liquid" else "細管" if getattr(combo.cause, "two_phase", False) else "液管"


def thin_check(line: LineSolution, fmt: Fmt) -> tuple[str, str, str]:
    """選細管時看的指標：(名稱, 數值, 補充)。液管看沿程最低過冷度，兩相細管看占用多少膨脹閥壓差。"""
    if line.two_phase:
        return "細管占可用壓差", f"{line.dp_share * 100:.1f}%", f"（上限 {line.max_dp_share:.0%}）"
    return "液管最低 SC", fmt.delta_t(line.min_margin_k), f" @ {fmt.length(line.min_margin_position_m)}"


def status_of(result) -> str:
    """把單條管路或組合結果歸類成顯示狀態鍵。

參數：
    result: LineSolution、LineEvent 子類別、DataMissing 或組合結果。

回傳：
    STATUS_LABELS 的鍵。"""
    if isinstance(result, ValidCombination | LineSolution):
        return "valid"
    if isinstance(result, InvalidCombination):
        return status_of(result.cause)
    if isinstance(result, DataMissing):
        return "missing"
    code = getattr(result, "code", None)
    if code == FailureCode.LIQUID_FLASH:
        return "flash"
    if code == FailureCode.SATURATION_LIMIT:
        return "saturation"
    if code in (FailureCode.NONPOSITIVE_PRESSURE, FailureCode.SUCTION_NOT_VAPOR, FailureCode.INVALID_EXPANSION_PRESSURE,
                FailureCode.CHOKED_FLOW):
        return "invalid"
    return "failure"


def failure_message(result, fmt: Fmt) -> str:
    """失敗或缺資料的完整說明（含位置與原因）。

參數：
    result: LineEvent 子類別、DataMissing 或 InvalidCombination。
    fmt: 格式化器。

回傳：
    說明字串。"""
    if isinstance(result, InvalidCombination):
        side = side_name(result)
        return f"{side}無效：{failure_message(result.cause, fmt)}"
    if isinstance(result, DataMissing):
        return f"{result.reason}（缺少：{'、'.join(result.missing_fields)}；來源 {result.source_id}）"
    code = getattr(result, "code", None)
    where = f"，位置 {fmt.length(result.position_m)}" if _finite(getattr(result, "position_m", None)) else ""
    text = HEATING_FAILURE_TEXT.get((getattr(result, "role", ""), code)) or FAILURE_TEXT.get(code, "無效")
    return f"{text}{where}。{getattr(result, 'message', '')}"


def size_label(size_id: str) -> str:
    """管徑顯示名稱。

參數：
    size_id: 管徑 ID。

回傳：
    例如「2 分 1/4 in」。"""
    entry = catalog_entry(size_id)
    return f"{entry.label} {entry.nominal_label}"


# ----- 25 組矩陣 -----
MATRIX_METRICS = {
    "cop": "COP", "delta_cop": "ΔCOP（相對無管路）", "dp_liquid": "液管總壓降", "dp_suction": "吸氣管總壓降",
    "min_sc": "液管最低過冷度", "velocity": "吸氣管最大流速",
    "riser_vmin": "吸氣上升段最低流速", "oil_flow": "回油最低質量流率需求", "oil_ratio": "回油需求比例",
}
THIN_METRIC_LABELS = {"dp_liquid": "細管總壓降", "min_sc": "細管占可用壓差"}


def metric_label(metric: str, conditions) -> str:
    """矩陣指標名稱；室外節流時細管改看占用的膨脹閥壓差。"""
    return (THIN_METRIC_LABELS if is_outdoor(conditions) else {}).get(metric, MATRIX_METRICS[metric])


METRIC_GROUPS = (
    ("效能", ("cop", "delta_cop")),
    ("壓降與流速", ("dp_liquid", "dp_suction", "min_sc", "velocity")),
    ("回油", ("riser_vmin", "oil_flow", "oil_ratio")),
)
OIL_METRICS = ("riser_vmin", "oil_flow", "oil_ratio")
OIL_REFERENCES = (
    (7.62, "7.62 m/s（主要，Kaisai 手冊）"),
    (6.0, "6.0 m/s（ASHRAE 敏感度對照）"),
    (8.0, "8.0 m/s（延伸情境，Danfoss 頁碼待核對）"),
)


def oil_assessment_at(combo: ValidCombination, reference_m_s: float):
    """取出某參考流速的回油評估（只讀既有結果，不重新求解）。

參數：
    combo: 有效組合。
    reference_m_s: 參考流速（m/s）。

回傳：
    (OilReturnAssessment 或 None, ThresholdAssessment 或 None)。"""
    oil = combo.suction.oil_return
    if oil is None or not oil.applicable:
        return oil, None
    return oil, next((x for x in oil.thresholds if abs(x.threshold_m_s - reference_m_s) < 1e-9), None)


@dataclass(frozen=True)
class MatrixCell:
    """矩陣一格。``text`` 是主要顯示；``status`` 決定顏色與是否可選。"""

    liquid_id: str
    suction_id: str
    status: str
    text: str
    detail: str
    shade: float | None = None
    """0～1：同一指標有數值的格子中的相對大小（深淺用）；無數值為 None。"""
    symbol: str = ""
    """狀態符號（✓ 達到、! 未達、× 無效），不只靠顏色表示。"""


def matrix_cells(result: StudyResult, metric: str, fmt: Fmt, stale: bool = False,
                 oil_ref: float = 7.62) -> list[list[MatrixCell]]:
    """25 組矩陣（列＝液管、欄＝吸氣管）。過期時所有格子標為過期，不顯示數值。

參數：
    result: 研究結果。
    metric: MATRIX_METRICS 的鍵。
    fmt: 格式化器。
    stale: 結果是否已過期。
    oil_ref: 回油指標使用的參考流速（m/s）。

回傳：
    5×5 的格子。"""
    rows: list[list[MatrixCell]] = []
    for liquid_id in SIZE_IDS:
        row = []
        for suction_id in SIZE_IDS:
            combo = result.combination(liquid_id, suction_id)
            status = status_of(combo)
            if stale:
                row.append(MatrixCell(liquid_id, suction_id, "stale", DASH, "輸入已變更，請重新計算。"))
            elif isinstance(combo, ValidCombination) and metric in OIL_METRICS:
                row.append(_oil_cell(liquid_id, suction_id, combo, metric, oil_ref, fmt))
            elif isinstance(combo, ValidCombination):
                row.append(MatrixCell(liquid_id, suction_id, status, _metric_text(combo, metric, fmt), ""))
            else:
                row.append(MatrixCell(liquid_id, suction_id, status, STATUS_LABELS[status], failure_message(combo, fmt),
                                      symbol="×" if status in ("invalid", "flash", "saturation", "failure") else ""))
        rows.append(row)
    return _shaded(result, rows, metric, oil_ref, stale)


def _metric_number(combo: ValidCombination, metric: str, oil_ref: float) -> float | None:
    if metric in OIL_METRICS:
        oil, item = oil_assessment_at(combo, oil_ref)
        if oil is None or not oil.applicable or item is None:
            return None
        return {"riser_vmin": oil.min_riser_velocity_m_s, "oil_flow": item.minimum_mass_flow_kg_s,
                "oil_ratio": item.demand_ratio}[metric]
    return {"cop": combo.cycle.performance.cop, "delta_cop": combo.delta_cop_percent,
            "dp_liquid": combo.liquid.dp_total_pa, "dp_suction": combo.suction.dp_total_pa,
            "min_sc": combo.liquid.dp_share if combo.liquid.two_phase else combo.liquid.min_margin_k,
            "velocity": combo.suction.max_velocity_m_s}[metric]


def _shaded(result: StudyResult, rows: list[list[MatrixCell]], metric: str, oil_ref: float, stale: bool):
    """為有數值的格子補上相對深淺（0～1）與達標符號。"""
    if stale:
        return rows
    values: dict[tuple[str, str], float] = {}
    for row in rows:
        for cell in row:
            combo = result.combination(cell.liquid_id, cell.suction_id)
            if isinstance(combo, ValidCombination):
                number = _metric_number(combo, metric, oil_ref)
                if number is not None:
                    values[(cell.liquid_id, cell.suction_id)] = number
    low, high = (min(values.values()), max(values.values())) if values else (0.0, 0.0)
    out = []
    for row in rows:
        new_row = []
        for cell in row:
            number = values.get((cell.liquid_id, cell.suction_id))
            if number is None:
                new_row.append(cell)
                continue
            share = 0.5 if high == low else (number - low) / (high - low)
            symbol = {"oil_ok": "✓", "oil_below": "!"}.get(cell.status, "")
            new_row.append(replace(cell, shade=share, symbol=symbol))
        out.append(new_row)
    return out


def oil_ratio_text(combo: ValidCombination, ref: float) -> str:
    """回油需求比例的顯示文字；不適用時為「不適用」。

參數：
    combo: 有效組合。
    ref: 參考流速（m/s）。

回傳：
    例如 ``85.0%`` 或 ``不適用``。"""
    oil, item = oil_assessment_at(combo, ref)
    if oil is None or not oil.applicable or item is None:
        return "不適用"
    return f"{item.demand_ratio * 100.0:.1f}%"


def _oil_cell(liquid_id: str, suction_id: str, combo: ValidCombination, metric: str, ref: float, fmt: Fmt) -> MatrixCell:
    oil, item = oil_assessment_at(combo, ref)
    if oil is None or not oil.applicable or item is None:
        reason = oil.reason if oil is not None else "沒有回油評估"
        return MatrixCell(liquid_id, suction_id, "na", "不適用", f"{reason}；不是 0，也不是回油失敗。")
    status = "oil_ok" if item.met else "oil_below"
    if metric == "riser_vmin":
        text = fmt.velocity(oil.min_riser_velocity_m_s)
    elif metric == "oil_flow":
        text = fmt.mass_flow(item.minimum_mass_flow_kg_s)
    else:
        text = f"{item.demand_ratio * 100.0:.1f}%"
    detail = (f"參考 {fmt.velocity(ref)}：最低流量需求 {fmt.mass_flow(item.minimum_mass_flow_kg_s)}，"
              f"需求比例 {item.demand_ratio * 100.0:.1f}%（{STATUS_LABELS[status]}）。僅為流速篩查，非實機回油保證。")
    return MatrixCell(liquid_id, suction_id, status, text, detail)


def _metric_text(combo: ValidCombination, metric: str, fmt: Fmt) -> str:
    if metric == "cop":
        return fmt.number(combo.cycle.performance.cop, 3)
    if metric == "delta_cop":
        return fmt.percent(combo.delta_cop_percent)
    if metric == "dp_liquid":
        return fmt.pressure_difference(combo.liquid.dp_total_pa)
    if metric == "dp_suction":
        return fmt.pressure_difference(combo.suction.dp_total_pa)
    if metric == "min_sc":
        return thin_check(combo.liquid, fmt)[1]
    return fmt.velocity(combo.suction.max_velocity_m_s)


# ----- 狀態點、管路與比較表 -----
def _margin_text(key: str, cycle: PipedCycle, fmt: Fmt, conditions, combo) -> str:
    """過熱度／過冷度（只在有明確定義的狀態顯示；其餘為 N/A，不填數值）。"""
    point = cycle.states[key]
    if point.quality is not None:
        return "N/A（兩相區）"
    margin = None
    kind = ""
    if key == "4":
        kind, margin = "SC", conditions.subcooling_k
    elif key == "8":
        kind, margin = "SH", conditions.superheat_k
    elif key in ("2", "3"):
        kind, margin = "SH", point.temperature_k - cycle.condensing_dew_temperature_k
    elif key == "5" and conditions.metering == Metering.OUTDOOR:
        kind, margin = "SC", conditions.subcooling_k
    elif key == "5" and combo is not None and combo.liquid.profile:
        kind, margin = "SC", combo.liquid.profile[-1].margin_k
    elif key == "1" and combo is not None and combo.suction.profile:
        kind, margin = "SH", combo.suction.profile[-1].margin_k
    if margin is None:
        return "N/A"
    return f"{kind} {fmt.delta_t(margin)}"


def state_rows(cycle: PipedCycle, fmt: Fmt, conditions=None, combo=None) -> list[list[str]]:
    """八狀態點表（P、T、h、s、ρ、相態、乾度、過熱／過冷度）。

乾度只在兩相區顯示；過熱／過冷度只在有定義的點顯示，其餘為 N/A，不用數值填滿。

參數：
    cycle: 循環。
    fmt: 格式化器。
    conditions: 研究條件（提供 SC₄、SH₈、T_c；省略時不顯示過熱／過冷度）。
    combo: 有效組合（提供 SC₅、SH₁ 的沿程末點）。

回傳：
    表格列（編號、名稱、P、T、h、s、ρ、相態、乾度、過熱／過冷、來源）。"""
    rows = []
    for key in ("1", "2", "3", "4", "5", "6", "7", "8"):
        point: StatePoint = cycle.states[key]
        quality = DASH if point.quality is None else f"{point.quality:.4f}"
        margin = "N/A" if conditions is None else _margin_text(key, cycle, fmt, conditions, combo)
        rows.append([
            key, point.label, fmt.absolute_pressure(point.pressure_pa), fmt.temperature(point.temperature_k),
            fmt.enthalpy(point.enthalpy_j_kg), fmt.entropy(point.entropy_j_kg_k), fmt.density(point.density_kg_m3),
            PHASE_TEXT.get(point.phase, point.phase) or DASH, quality if point.quality is not None else "N/A", margin, point.source,
        ])
    return rows


def fluid_label(fluid: str) -> str:
    """冷媒顯示名稱；混合冷媒標示研究級。"""
    return f"{fluid}（混合冷媒・研究級）" if fluid in DESIGN_BLENDS else fluid


SECTION_LABELS = {"horizontal": "水平段", "vertical": "垂直段", "riser": "上升段", "drop": "下降段"}


def route_text(conditions, fmt: Fmt) -> str:
    """管路路徑的一句話：總長、垂直長度與室內機位置；多段路徑改列段數與淨高差。"""
    length = fmt.length(conditions.total_length_m)
    if not conditions.route:
        return f"L {length}、垂直 {fmt.length(conditions.vertical_length_m)}（{position_label(conditions.indoor_position)}）"
    net = conditions.net_height_m
    return f"L {length}、{len(conditions.route)} 段管路、淨高差 {'+' if net >= 0 else '−'}{fmt.length(abs(net))}"


def route_short(conditions, fmt: Fmt) -> str:
    """狀態列用的管路簡稱。"""
    if conditions.route:
        return route_text(conditions, fmt).replace("、", "・")
    where = "室內機在上" if conditions.indoor_position == IndoorPosition.ABOVE else "室內機在下"
    return f"L {fmt.length(conditions.total_length_m)}・垂直 {fmt.length(conditions.vertical_length_m)} {where}"


def share_change(line: LineSolution, reference: LineSolution) -> str:
    """兩條細管占可用壓差的差（百分點）。"""
    return f"{(line.dp_share - reference.dp_share) * 100:+.1f} 個百分點"


def profile_ranges(line: LineSolution) -> list[tuple[str, float, float]]:
    """沿程連續區段：(區段, 起點 m, 終點 m)。"""
    ranges: list[tuple[str, float, float]] = []
    for before, here in zip(line.profile, line.profile[1:], strict=False):
        if ranges and ranges[-1][0] == here.section:
            ranges[-1] = (here.section, ranges[-1][1], here.position_m)
        else:
            ranges.append((here.section, before.position_m, here.position_m))
    return ranges


def conditions_summary(conditions, liquid_id: str | None, suction_id: str | None, fmt: Fmt) -> str:
    """結果對應工況的一行摘要（狀態列用；與目前表單無關）。

參數：
    conditions: 結果所屬的研究條件。
    liquid_id: 液管管徑 ID。
    suction_id: 吸氣管管徑 ID。
    fmt: 格式化器。

回傳：
    摘要文字。"""
    pipes = "" if liquid_id is None else f"；{thin_name(conditions)} {size_label(liquid_id)}／吸氣管 {size_label(suction_id)}"
    return (f"{metering_label(conditions)}、{route_text(conditions, fmt)}、"
            f"SC {fmt.delta_t(conditions.subcooling_k)}、SH {fmt.delta_t(conditions.superheat_k)}{pipes}")


def pressure_budget_rows(line: LineSolution, fmt: Fmt) -> list[list[str]]:
    """壓降分解（直管摩擦、彎頭、靜壓；靜壓帶號）。

參數：
    line: 管路結果。
    fmt: 格式化器。

回傳：
    表格列。"""
    return [
        ["直管摩擦", fmt.pressure_difference(line.dp_friction_pa, 2)],
        ["彎頭等效長度", fmt.pressure_difference(line.dp_elbows_pa, 2)],
        ["靜壓（正＝壓力下降；負＝壓力回升）", fmt.pressure_difference(line.dp_elevation_pa, 2)],
        *([["加速（汽化使流速增加）", fmt.pressure_difference(line.dp_acceleration_pa, 2)]] if line.two_phase else []),
        ["總壓降", fmt.pressure_difference(line.dp_total_pa, 2)],
    ]


def suction_comparison_rows(result: StudyResult, liquid_id: str, fmt: Fmt) -> list[list[str]]:
    """固定液管、並列五種吸氣管（不給推薦）。

參數：
    result: 研究結果。
    liquid_id: 固定的液管管徑。
    fmt: 格式化器。

回傳：
    表格列：管徑、狀態、COP、ΔCOP、摩擦、靜壓、最大流速、最低流量需求比例。"""
    rows = []
    for suction_id in SIZE_IDS:
        combo = result.combination(liquid_id, suction_id)
        label = size_label(suction_id)
        if not isinstance(combo, ValidCombination):
            rows.append([label, STATUS_LABELS[status_of(combo)], DASH, DASH, DASH, DASH, DASH, DASH])
            continue
        suction = combo.suction
        oil = suction.oil_return
        ratio = DASH
        if oil is not None and oil.applicable:
            main = next((t for t in oil.thresholds if abs(t.threshold_m_s - 7.62) < 1e-9), oil.thresholds[0])
            ratio = f"{main.demand_ratio * 100.0:.0f}%"
        elif oil is not None:
            ratio = "不適用"
        rows.append([
            label, "可計算", fmt.number(combo.cycle.performance.cop, 3), fmt.percent(combo.delta_cop_percent),
            fmt.pressure_difference(suction.dp_friction_with_elbows_pa, 2), fmt.pressure_difference(suction.dp_elevation_pa, 2),
            fmt.velocity(suction.max_velocity_m_s), ratio,
        ])
    return rows


def minimum_liquid_size(result: StudyResult) -> str | None:
    """整段不閃蒸的最小液管尺寸（只看液管本身是否全程過冷）。

參數：
    result: 研究結果。

回傳：
    管徑 ID；沒有任何可用尺寸時為 None。"""
    for size_id in SIZE_IDS:
        if isinstance(result.liquid_lines[size_id], LineSolution):
            return size_id
    return None


def oil_rows(line: LineSolution, fmt: Fmt) -> list[list[str]]:
    """回油評估表。

參數：
    line: 吸氣管結果。
    fmt: 格式化器。

回傳：
    表格列。"""
    oil = line.oil_return
    if oil is None:
        return []
    rows = [["適用性", oil.reason]]
    if oil.applicable:
        for item in oil.thresholds:
            rows.append([
                f"門檻 {fmt.velocity(item.threshold_m_s)}",
                f"最低質量流率 {fmt.mass_flow(item.minimum_mass_flow_kg_s)}，為研究基準的 {item.demand_ratio * 100.0:.0f}%"
                f"（{'已達' if item.met else '未達'}）",
            ])
    if oil.horizontal_velocity is not None:
        low, high = 3.5, 20.0
        rows.append(["水平段流速（僅供參考）",
                     f"{fmt.velocity(oil.horizontal_velocity.min_m_s)}–{fmt.velocity(oil.horizontal_velocity.max_m_s)}"
                     f"；一般參考範圍 {fmt.velocity(low)}–{fmt.velocity(high)}"])
    if oil.descending_velocity is not None:
        rows.append(["下降段流速（只報流速）",
                     f"{fmt.velocity(oil.descending_velocity.min_m_s)}–{fmt.velocity(oil.descending_velocity.max_m_s)}"])
    return rows


def position_label(position: IndoorPosition) -> str:
    """室內機位置的顯示名稱。

參數：
    position: 位置。

回傳：
    中文名稱。"""
    return "室內機在上（細管上升、吸氣管下降）" if position == IndoorPosition.ABOVE else "室內機在下（吸氣管上升）"


@dataclass(frozen=True)
class WaterfallBar:
    """壓降瀑布的一條：``start``／``end`` 為 0～1 的相對位置（同一張圖共用刻度）。"""

    label: str
    note: str
    start: float
    end: float
    value_text: str
    kind: str  # friction / elbow / static / acceleration / total


def pressure_waterfall(line: LineSolution, fmt: Fmt) -> list[WaterfallBar]:
    """壓降組成的累計瀑布（直管摩擦→彎頭→靜壓→總壓降；靜壓回升時往左退）。

參數：
    line: 管路結果。
    fmt: 格式化器。

回傳：
    四條 WaterfallBar；位置已依整體最小與最大值換算成 0～1。"""
    parts = [("直管摩擦", "", "friction", line.dp_friction_pa), ("彎頭等效長度", "", "elbow", line.dp_elbows_pa),
             ("靜壓", "正＝壓力下降；負＝回升", "static", line.dp_elevation_pa)]
    if line.two_phase:
        parts.append(("加速", "汽化使流速增加", "acceleration", line.dp_acceleration_pa))
    spans, running = [], 0.0
    for _label, _note, _kind, value in parts:
        spans.append((running, running + value))
        running += value
    spans.append((0.0, running))
    low = min(0.0, *(min(a, b) for a, b in spans))
    high = max(max(a, b) for a, b in spans)
    scale = (high - low) or 1.0
    bars = []
    for (label, note, kind, value), (a, b) in zip(parts, spans):
        bars.append(WaterfallBar(label, note, (min(a, b) - low) / scale, (max(a, b) - low) / scale,
                                 fmt.pressure_difference(value, 2), kind))
    bars.append(WaterfallBar("總壓降", "", (spans[-1][0] - low) / scale, (spans[-1][1] - low) / scale,
                             fmt.pressure_difference(line.dp_total_pa, 2), "total"))
    return bars


def shade_weight(shade: float) -> float:
    """矩陣底色的主色權重（樣稿 ``color-mix(pr n%, sf)``，n＝8～42）。

參數：
    shade: 0～1 的相對大小。

回傳：
    0.08～0.42。"""
    return (8 + shade * 34) / 100
