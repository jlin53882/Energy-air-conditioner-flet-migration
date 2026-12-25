"""暖房的表單解析與顯示文字；計算在 :mod:`domain.engineering.piping_design.heating`。"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from domain.engineering.piping_design.catalog import SIZE_IDS
from domain.engineering.piping_design.common import PipingDesignInputError
from domain.engineering.piping_design.heating import (
    REFERENCE_HOT_GAS_DP_PA, REFERENCE_HOT_GAS_VELOCITY_M_S, HeatingCombination, HeatingStudy, hot_gas_notices,
)
from domain.engineering.piping_design.inputs import HeatingDuty
from domain.engineering.piping_design.results import (
    MIN_SC_K, REFERENCE_SC_K, LineSolution, ValidCombination, design_issues,
)
from domain.engineering.piping_design.study import StudyResult

from .input_form import FieldSpec, _display_of_si, _from_display
from .plain import plain_number
from .presentation import DASH, PHASE_TEXT, Fmt, UnitSystem, failure_message, size_label

HEATING_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("capacity", "暖房能力 Qh", "kW", "BTU/h", "指定值，不是某外氣溫度下的能力"),
    FieldSpec("te", "室外蒸發溫度 Te", "°C", "°F", "混合冷媒為露點"),
    FieldSpec("tc", "室內冷凝溫度 Tc", "°C", "°F", "混合冷媒為泡點"),
    FieldSpec("sh", "過熱度 SH", "K", "°F(Δ)", "壓縮機入口"),
    FieldSpec("sc", "過冷度 SC", "K", "°F(Δ)", "室內機出口"),
)
_ATTRIBUTES = {"capacity": "capacity_w", "te": "evaporating_temperature_k", "tc": "condensing_temperature_k",
               "sh": "superheat_k", "sc": "subcooling_k"}
_ERROR_KEYS = (("Qh", "capacity"), ("Te", "te"), ("SH", "sh"), ("SC", "sc"), ("Tc", "tc"))


def heating_form(duty: HeatingDuty, system: UnitSystem) -> dict[str, str]:
    """暖房工況 → 表單文字（目前單位）。"""
    return {key: plain_number(_display_of_si(key, getattr(duty, name), system == UnitSystem.IP)) for key, name in _ATTRIBUTES.items()}


def heating_summary(duty: HeatingDuty, system: UnitSystem) -> list[tuple[FieldSpec, str]]:
    """已提交工況的 (欄位, 文字)。"""
    values = heating_form(duty, system)
    return [(spec, values[spec.key]) for spec in HEATING_FIELDS]


def parse_heating(values: dict[str, str], system: UnitSystem, base: HeatingDuty,
                  dirty: set[str]) -> tuple[HeatingDuty | None, dict[str, str]]:
    """表單文字 → 暖房工況；沒改過的欄位沿用 ``base`` 的 SI 值，避免顯示取捨造成數值漂移。

回傳：
    (工況或 None, 欄位錯誤)。"""
    numbers, errors = {}, {}
    for key, name in _ATTRIBUTES.items():
        if key not in dirty:
            numbers[name] = getattr(base, name)
            continue
        try:
            number = float(values.get(key, ""))
        except ValueError:
            number = math.nan
        if math.isfinite(number):
            numbers[name] = _from_display(key, number, system == UnitSystem.IP)
        else:
            errors[key] = "請輸入數值"
    if errors:
        return None, errors
    duty = HeatingDuty(**numbers)
    try:
        duty.validate()
    except PipingDesignInputError as error:
        message = str(error)
        return None, {next((key for mark, key in _ERROR_KEYS if mark in message), "capacity"): message}
    return duty, {}


def convert_heating(values: dict[str, str], exact: dict[str, float], dirty: set[str], old: UnitSystem,
                    new: UnitSystem) -> tuple[dict[str, str], dict[str, float]]:
    """切換顯示單位：回傳 (改過的欄位在新單位的文字, 各欄位的 SI 原值)。

``exact`` 記住第一次換算前的 SI 值，來回切換不會累積捨入；無法解析的文字原樣保留。"""
    texts, kept = {}, {}
    for key in dirty:
        si = exact.get(key)
        if si is None:
            try:
                si = _from_display(key, float(values[key]), old == UnitSystem.IP)
            except ValueError:
                si = math.nan
        if math.isfinite(si):
            kept[key] = si
            texts[key] = plain_number(_display_of_si(key, si, new == UnitSystem.IP), 6)
        else:
            texts[key] = values[key]
    return texts, kept


def with_exact(base: HeatingDuty, exact: dict[str, float]) -> HeatingDuty:
    """把記住的 SI 原值放回工況。"""
    return replace(base, **{_ATTRIBUTES[key]: value for key, value in exact.items()})


def heating_warning(result: StudyResult, liquid_id: str, gas_id: str, fmt: Fmt) -> str:
    """冷房畫面用：這組管徑在暖房不合格時的說明；合格或沒有暖房時為空字串。"""
    study = result.heating
    if study is None or heating_accepts(study, liquid_id, gas_id):
        return ""
    return "暖房不合格：" + heating_notice(study, liquid_id, gas_id, fmt)[1]


# ----- 管徑判定 -----
def heating_accepts(study: HeatingStudy, liquid_id: str, gas_id: str) -> bool:
    """暖房是否接受這組管徑：循環有效，且細管沿程保留過冷裕量。熱氣管的壓降與流速只提醒。"""
    combo = study.combinations[(liquid_id, gas_id)]
    return isinstance(combo, HeatingCombination) and not design_issues(combo.liquid, None)


def cooling_accepts(result: StudyResult, liquid_id: str, suction_id: str) -> bool:
    """冷房是否接受這組管徑（與自動選型相同的條件）。"""
    combo = result.combination(liquid_id, suction_id)
    return (isinstance(combo, ValidCombination) and result.suction_limit_pa is not None and not design_issues(combo.liquid, None)
            and not design_issues(combo.suction, result.suction_limit_pa))


def shared_matrix(result: StudyResult) -> list[list[str]]:
    """每組管徑冷暖是否都可用；列＝細管、欄＝粗管。值為 both／cooling／heating／none。"""
    names = {(True, True): "both", (True, False): "cooling", (False, True): "heating", (False, False): "none"}
    return [[names[cooling_accepts(result, i, j), heating_accepts(result.heating, i, j)] for j in SIZE_IDS] for i in SIZE_IDS]


# ----- 顯示 -----
@dataclass(frozen=True)
class HeatingKpi:
    """一張數值卡：名稱、含單位的數值、附註。"""

    label: str
    value: str
    note: str = ""


def heating_kpis(study: HeatingStudy, combo: HeatingCombination, fmt: Fmt) -> list[HeatingKpi]:
    """暖房主要數值。"""
    perf, base = combo.cycle.performance, study.baseline.performance
    return [
        HeatingKpi("暖房 COP", fmt.number(perf.cop, 3), f"無管路基準 {fmt.number(base.cop, 3)}，差 {fmt.percent(combo.delta_cop_percent)}"),
        HeatingKpi("壓縮機理論功率", fmt.power(perf.compressor_power_w), f"管路與高差使功率變化 {fmt.power(combo.extra_power_w)}"),
        HeatingKpi("質量流率", fmt.mass_flow(perf.mass_flow_kg_s)),
        HeatingKpi("室外吸熱", fmt.power(perf.outdoor_heat_w), "暖房能力減壓縮功"),
        HeatingKpi("膨脹閥前過冷", fmt.delta_t(combo.liquid.profile[-1].margin_k), f"沿程最低 {fmt.delta_t(combo.liquid.min_margin_k)}"),
    ]


def heating_notice(study: HeatingStudy, liquid_id: str, gas_id: str, fmt: Fmt) -> tuple[str, str]:
    """目前管徑在暖房的判定：(ok／w／er, 說明)。"""
    combo = study.combinations[(liquid_id, gas_id)]
    if not isinstance(combo, HeatingCombination):
        return "er", failure_message(combo, fmt)
    if design_issues(combo.liquid, None):
        return "w", f"細管沿程最低過冷 {fmt.delta_t(combo.liquid.min_margin_k)}，須高於 {fmt.delta_t(MIN_SC_K)}。暖房不建議使用這組管徑。"
    notes = []
    if combo.liquid.min_margin_k < REFERENCE_SC_K:
        notes.append(f"細管最低過冷 {fmt.delta_t(combo.liquid.min_margin_k)}，低於參考值 {fmt.delta_t(REFERENCE_SC_K)}，管長或高差增加時可能閃蒸")
    gas = hot_gas_notices(combo.gas)
    if "壓降偏大" in gas:
        notes.append(f"熱氣管摩擦 {fmt.pressure_difference(combo.gas.dp_friction_with_elbows_pa)}，"
                     f"超過參考值 {fmt.pressure_difference(REFERENCE_HOT_GAS_DP_PA)}，壓縮功會增加")
    if "流速偏高" in gas:
        notes.append(f"熱氣管流速 {fmt.velocity(combo.gas.max_velocity_m_s)}，超過參考值 "
                     f"{fmt.velocity(REFERENCE_HOT_GAS_VELOCITY_M_S)}，可能有噪音")
    return ("w", "。".join(notes) + "。") if notes else ("ok", "這組管徑在暖房可用：細管全程過冷，熱氣管壓降與流速都在參考值內。")


def _flag(ok: bool, notices: tuple[str, ...] = ()) -> str:
    return "、".join(notices) or "符合" if ok else "過冷裕量不足"


def liquid_rows(study: HeatingStudy, gas_id: str, fmt: Fmt) -> list[list[str]]:
    """固定粗管，五種細管的比較列：管徑、最低過冷、摩擦、流速、COP、判定。"""
    rows = []
    for size_id in SIZE_IDS:
        combo = study.combinations[(size_id, gas_id)]
        if isinstance(combo, HeatingCombination):
            line = combo.liquid
            low = ("過冷低於參考值",) if line.min_margin_k < REFERENCE_SC_K else ()
            rows.append([size_label(size_id), fmt.delta_t(line.min_margin_k), fmt.pressure_difference(line.dp_friction_with_elbows_pa),
                         fmt.velocity(line.max_velocity_m_s), fmt.number(combo.cycle.performance.cop, 3),
                         _flag(not design_issues(line, None), low)])
        else:
            rows.append([size_label(size_id), DASH, DASH, DASH, DASH, failure_message(combo, fmt)])
    return rows


def gas_rows(study: HeatingStudy, liquid_id: str, fmt: Fmt) -> list[list[str]]:
    """固定細管，五種粗管的比較列：管徑、摩擦、流速、COP、增加功率、判定。"""
    rows = []
    for size_id in SIZE_IDS:
        line, combo = study.gas_lines[size_id], study.combinations[(liquid_id, size_id)]
        if not isinstance(line, LineSolution):
            rows.append([size_label(size_id), DASH, DASH, DASH, DASH, failure_message(line, fmt)])
            continue
        valid = isinstance(combo, HeatingCombination)
        rows.append([size_label(size_id), fmt.pressure_difference(line.dp_friction_with_elbows_pa), fmt.velocity(line.max_velocity_m_s),
                     fmt.number(combo.cycle.performance.cop, 3) if valid else DASH,
                     fmt.power(combo.extra_power_w) if valid else DASH, _flag(True, hot_gas_notices(line))])
    return rows


def heating_state_rows(study: HeatingStudy, combo: HeatingCombination, fmt: Fmt) -> list[list[str]]:
    """六狀態點表：編號、位置、P、T、h、s、相態、乾度、過熱／過冷、來源。"""
    margins = {"1": ("SH", study.duty.superheat_k), "2": ("SH", combo.gas.profile[0].margin_k), "3": ("SH", combo.gas.profile[-1].margin_k),
               "4": ("SC", study.duty.subcooling_k), "5": ("SC", combo.liquid.profile[-1].margin_k)}
    rows = []
    for key, p in combo.cycle.states.items():
        kind, value = margins.get(key, ("", None))
        rows.append([key, p.label, fmt.absolute_pressure(p.pressure_pa), fmt.temperature(p.temperature_k), fmt.enthalpy(p.enthalpy_j_kg),
                     fmt.entropy(p.entropy_j_kg_k), PHASE_TEXT.get(p.phase, p.phase) or DASH,
                     "N/A" if p.quality is None or kind else f"{p.quality:.4f}", "N/A" if value is None else f"{kind} {fmt.delta_t(value)}", p.source])
    return rows
