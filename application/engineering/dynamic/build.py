"""由參數登錄與情境文件建立動態情境（Scenario）。

- 參數：第一階段參數快照（``examples/engineering_phase1/parameters.json``）＋第二階段新增參數
  （``examples/engineering_phase2/parameters.json``）。兩者 ID 不可重複；第二階段不覆寫第一階段的值。
- 情境文件（``dynamic-scenario/1.0``）只有資料：時間、控制、模型選項、參數覆寫與時間表。
  參數覆寫經 ``ParameterRegistry.with_value`` 建立新 registry，來源改為研究假設並保留原值。
- 輸入指紋 = 模型版本＋合併後參數＋情境文件的正規化 JSON 之 SHA-256。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import fields, replace
from typing import Any

from application.engineering.cases import fingerprint
from domain.engineering.dynamic import moist_air as psy
from domain.engineering.dynamic.control import ControlConfig
from domain.engineering.dynamic.plant import (
    MODEL_ID,
    MODEL_VERSION,
    Controls,
    FcuDry,
    FcuWet,
    PlantSpec,
    PumpSpec,
    RefMode,
    RoomSpec,
    State,
)
from domain.engineering.dynamic.simulate import MAX_STEPS, MIN_DT_S, STATE_RANGE_K, Scenario, Schedule
from domain.engineering.dynamic.wet_coil import CoilParameters
from domain.engineering.equipment import CompressorSpec
from domain.engineering.parameters import Parameter, ParameterRegistry, SourceType
from domain.number_text import plain

SCENARIO_SCHEMA_VERSION = "dynamic-scenario/1.0"
DYNAMIC_MODEL_VERSION = f"{MODEL_ID}/{MODEL_VERSION}"
# 控制設定欄位 → 參數 ID（情境文件未覆寫時的預設來源）
CONTROL_PARAMETERS = {
    "cold_on_k": "P2.CTRL.COLD_ON", "cold_off_k": "P2.CTRL.COLD_OFF", "min_off_s": "P2.CTRL.MIN_OFF",
    "hot_limit_k": "P2.CTRL.HOT_LIMIT", "hot_return_k": "P2.CTRL.HOT_RETURN", "cold_limit_k": "P2.CTRL.COLD_LIMIT",
    "cold_return_k": "P2.CTRL.COLD_RETURN", "mode_dwell_s": "P2.CTRL.MODE_DWELL", "hot_on_k": "P2.CTRL.HOT_ON",
    "hot_off_k": "P2.CTRL.HOT_OFF", "vfd_min_hz": "P.CMP.F_MIN", "vfd_max_hz": "P.CMP.F_MAX", "vfd_kp_hz_per_k": "P2.VFD.KP",
    "vfd_ti_s": "P2.VFD.TI", "vfd_rate_hz_per_s": "P2.VFD.RATE", "fixed_frequency_hz": "P.CMP.FREQ_DEMO",
    "limit_condensing_k": "P2.LIMIT.TC", "limit_discharge_k": "P2.LIMIT.TD", "limit_freeze_k": "P.FREEZE.WARN",
    "limit_lift_k": "P2.LIMIT.LIFT", "envelope_te_min_k": "P2.ENV.TE_MIN", "envelope_te_max_k": "P2.ENV.TE_MAX",
    "envelope_tc_min_k": "P2.ENV.TC_MIN",
    "room_setpoint_k": "P2.ROOM.SETPOINT",
}


class ScenarioError(ValueError):
    """情境文件不合法。"""


def merge_parameters(phase1: Mapping[str, Any], phase2: Mapping[str, Any]) -> dict[str, Any]:
    """合併兩階段參數文件（ID 重複即拒絕；第二階段不覆寫第一階段）。

參數：
    phase1: 第一階段參數文件（快照）。
    phase2: 第二階段新增參數文件。

回傳：
    合併後的參數文件（不含文獻附錄）。

引發：
    ScenarioError：ID 重複時。"""
    ids = {p["parameter_id"] for p in phase1["parameters"]}
    clash = [p["parameter_id"] for p in phase2["parameters"] if p["parameter_id"] in ids]
    if clash:
        raise ScenarioError(f"第二階段參數 ID 與第一階段重複：{', '.join(clash)}")
    return {"schema_version": phase1["schema_version"], "case_kind": phase1.get("case_kind", "theoretical_demo"),
            "parameters": [*phase1["parameters"], *phase2["parameters"]]}


def scenario_fingerprint(parameters: Mapping[str, Any], doc: Mapping[str, Any]) -> str:
    """輸入指紋。"""
    return fingerprint(DYNAMIC_MODEL_VERSION, {"parameters": parameters["parameters"]}, dict(doc))


# 參數的物理條件：研究覆寫可以超出「登錄範圍」（研究外推，會標示），但不可違反這裡的條件。
# 效率與功率因數：(0, 1]。功率因數 0 表示泵在送水卻完全不耗實功率；大於 1 表示實功率大於視在功率。
UNIT_INTERVAL_OPEN = frozenset({"P.CMP.ETA_IS_DEMO", "P.CMP.ETA_IS_IDEAL", "P.CMP.ETA_V_DEMO", "P.CMP.ETA_EM_DEMO", "P.PUMP.PF",
                                "P.PUMP.PF_SCENARIO", "P.PUMP.ETA"})
RELATIVE_HUMIDITY = frozenset({"P.FCU.AIR_RH_DEMO", "P.T811.AIR_IN_RH", "P.T811.AIR_OUT_RH", "P2.ROOM.RH0", "P2.OUT.RH"})
ZERO_ALLOWED_UNITS = frozenset({"W", "VA", "m", "s", "Pa"})  # 沒有負載、沒有揚程、沒有延遲都是合法情境
ZERO_ALLOWED = frozenset({"P.CYC.SH_DEMO", "P.CYC.SC_DEMO", "P.TANK.UA", "P2.ROOM.UA", "P2.ROOM.OUTDOOR_AIR", "P.HOT.LOAD_UA_DEMO",
                          "P2.FCU.WATER_EXP", "P2.LOAD.MOISTURE"})
# 濕空氣公式（ASHRAE 飽和壓力式）的溫度範圍
AIR_TEMPERATURE_K = (173.15, 473.15)


EXTRAPOLATION = "研究外推："  # 參數備註中標示「超出登錄範圍」的開頭


def _finite(x: Any) -> bool:
    return not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x)


def check_override(p: Parameter, value: Any) -> None:
    """覆寫值的物理條件（None＝改為未知，允許；由讀取它的公式決定是否缺值）。"""
    if value is None:
        return
    where = f"overrides.{p.parameter_id}（{p.name}）"
    unit = "" if p.si_unit == "1" else f" {p.si_unit}"
    if not _finite(value):
        raise ScenarioError(f"{where} 需要有限的數值（單位 {p.si_unit}）：{value!r}")
    if p.parameter_id in UNIT_INTERVAL_OPEN:
        ok, rule = 0 < value <= 1, "大於 0 且不超過 1（無因次比例，不是百分比）"
    elif p.parameter_id in RELATIVE_HUMIDITY:
        ok, rule = 0 <= value <= 1, "在 0–1 之間（相對濕度比例，不是百分比；65% 要寫 0.65）"
    elif p.si_unit in ZERO_ALLOWED_UNITS or p.parameter_id in ZERO_ALLOWED:
        ok, rule = value >= 0, f"不小於 0{unit}"
    else:
        ok, rule = value > 0, f"大於 0{unit}"
    if not ok:
        raise ScenarioError(f"{where} = {plain(value)}{unit} 違反物理條件：必須{rule}。研究覆寫不可繞過這個條件。")


def range_note(p: Parameter, value: float | None) -> str | None:
    """覆寫值超出登錄範圍時的說明（研究外推）；在範圍內或沒有登錄範圍時為 None。"""
    if value is None or (p.lower is None and p.upper is None):
        return None
    if (p.lower is None or value >= p.lower) and (p.upper is None or value <= p.upper):
        return None
    low, high = ("未登錄" if x is None else plain(x) for x in (p.lower, p.upper))
    return (f"{EXTRAPOLATION}{p.parameter_id}（{p.name}）= {plain(value)} {p.si_unit}，超出登錄範圍 {low}–{high} {p.si_unit}"
            f"（依據：{p.bounds_basis}）。物理上允許，但沒有資料支持")


def apply_overrides(registry: ParameterRegistry, overrides: Mapping[str, float | None], reason: str) -> ParameterRegistry:
    """套用參數覆寫（來源改為研究假設，保留原值與原登錄範圍）。

違反物理條件的值直接拒絕；超出登錄範圍但物理上合法的值照常執行，並在參數備註寫明是研究外推。"""
    for pid, value in overrides.items():
        original = registry.parameters.get(pid)
        if original is None:
            raise ScenarioError(f"overrides 有未登錄的參數：{pid}")
        check_override(original, value)
        registry = registry.with_value(pid, value, reason=reason, source_type=SourceType.ASSUMPTION)
        note = range_note(original, value)
        if note is None:  # 仍在登錄範圍內：上下界照舊保留
            kept = replace(registry.parameters[pid], lower=original.lower, upper=original.upper, bounds_basis=original.bounds_basis)
        else:  # 登錄範圍不能掛在範圍外的值上（Parameter 會拒絕），原範圍寫在備註
            kept = replace(registry.parameters[pid], notes="；".join(x for x in (original.notes, note) if x))
        registry.parameters[pid] = kept
    return registry


def extrapolations(registry: ParameterRegistry) -> tuple[str, ...]:
    """這個情境有哪些參數覆寫超出登錄範圍（研究外推）。"""
    return tuple(p.notes[p.notes.index(EXTRAPOLATION):] for p in registry.parameters.values() if EXTRAPOLATION in p.notes)


def build_plant(reg: ParameterRegistry, doc: Mapping[str, Any]) -> PlantSpec:
    """由參數與情境選項建立設備規格。"""
    v, opt = reg.value, reg.optional
    comp = CompressorSpec(v("P.CMP.VD"), v("P.CMP.REV_PER_HZ"), v("P.CMP.ETA_V_DEMO"), v("P.CMP.ETA_IS_DEMO"),
                          v("P.CMP.ETA_EM_DEMO"), (v("P.CMP.F_MIN"), v("P.CMP.F_MAX")))
    pf = opt("P.PUMP.PF_SCENARIO") if doc.get("pump_pf", "scenario") == "scenario" else opt("P.PUMP.PF")
    apparent = ((40.0, v("P2.PUMP.S40")), (50.0, v("P2.PUMP.S50")), (60.0, v("P.PUMP.S60")))
    cold_pump = PumpSpec(((20.0, v("P2.PUMP.FLOW_20HZ")), (30.0, v("P2.PUMP.FLOW_30HZ")), (40.0, v("P.CW.FLOW_40HZ")),
                          (50.0, v("P.CW.FLOW_50HZ")), (60.0, v("P.CW.FLOW_60HZ"))), apparent, pf, v("P.PUMP.HEAD_RATED"))
    # 熱水泵沒有實測：流量取額定（只有 60 Hz 一點）、電力沿用冰水泵 60 Hz 情境值（與第一階段相同的研究假設）
    hot_pump = PumpSpec(((60.0, v("P.HW.FLOW_RATED")),), ((60.0, v("P.PUMP.S60")),), pf, v("P.HPUMP.HEAD_RATED"))
    mass = v("P.TANK.VOLUME") * v("P.W.RHO")
    fcu_model = doc.get("fcu_model", "wet")
    if fcu_model == "dry":
        fcu: FcuDry | FcuWet = FcuDry(v("P.FCU.UA_DEMO"), v("P.FCU.AIR_FLOW_DEMO"), v("P.FCU.CP_MA_DEMO"))
        fan = opt("P.FCU.FAN_POWER")
    elif fcu_model == "wet":
        r = v("P2.FCU.A_TO_B")
        scale = float(doc.get("fcu_air_flow_factor", 1.0))
        b = CoilParameters("B", v("P2.FCU.B.AIR_FLOW") * scale, v("P2.FCU.B.UA_AIR") * scale ** float(doc.get("fcu_air_ua_exponent", 0.0)),
                           v("P2.FCU.B.UA_WATER"), v("P2.FCU.B.WATER_RATED"), v("P2.FCU.WATER_EXP"))
        a = CoilParameters("A", b.air_flow_kg_s * r, b.air_side_ua_w_k * r, b.water_side_ua_w_k * r, b.rated_water_flow_kg_s * r,
                           b.water_flow_exponent)
        fcu = FcuWet(tuple(c for c in (a, b) if c.name in doc.get("fcu_units", ("A", "B"))))
        fan_b = opt("P2.FCU.B.FAN")  # 盤管 A 的風機功率依能力比等比縮放（假設）；未知時整項未知
        fan = None if fan_b is None else fan_b * sum(1.0 if c.name == "B" else r for c in fcu.coils)
    else:
        raise ScenarioError(f"不支援的 FCU 模型：{fcu_model}")
    room = None
    if doc.get("room", False):
        room = RoomSpec(v("P2.ROOM.C"), v("P2.ROOM.UA"), v("P2.ROOM.VOLUME"), v("P2.ROOM.MOISTURE_BUFFER"), v("P2.ROOM.OUTDOOR_AIR"))
    exponent = doc.get("evaporator_ua_flow_exponent")
    return PlantSpec(
        fluid=doc.get("fluid", "R410A"), reference_state=doc.get("reference_state", "ASHRAE"), superheat_k=v("P.CYC.SH_DEMO"),
        subcooling_k=v("P.CYC.SC_DEMO"), compressor=comp, evaporator_ua_w_k=v("P.EVAP.UA"), condenser_ua_w_k=v("P.COND.UA"),
        outdoor_ua_w_k=v("P.OUT.UA"), outdoor_air_flow_kg_s=v("P.OUT.AIR_FLOW"), air_cp_j_kgk=v("P.AIR.CP"), water_cp_j_kgk=v("P.W.CP"),
        cold_pump=cold_pump, hot_pump=hot_pump, cold_tank_mass_kg=mass * float(doc.get("tank_mass_factor", 1.0)),
        hot_tank_mass_kg=mass * float(doc.get("tank_mass_factor", 1.0)), cold_tank_ua_w_k=v("P.TANK.UA"),
        hot_tank_ua_w_k=v("P.TANK.UA"), fcu=fcu, freeze_warning_k=v("P.FREEZE.WARN"), hot_load_ua_w_k=v("P.HOT.LOAD_UA_DEMO"),
        hot_load_sink_k=v("P.HOT.LOAD_SINK_DEMO"), fcu_fan_power_w=fan, outdoor_fan_power_w=opt("P.OUT.FAN_POWER"),
        other_power_w=None,  # 控制器、待機、變頻器損失沒有資料：未知，不以 0 代入
        room=room, evaporator_ua_flow_exponent=exponent,
        evaporator_rated_flow_kg_s=v("P.CW.FLOW_60HZ") if exponent is not None else None,
        suction_penalty_k=float(doc.get("suction_penalty_k", 0.0)), discharge_penalty_k=float(doc.get("discharge_penalty_k", 0.0)))


def _schedule(value: Any, name: str = "時間表") -> Schedule:
    if isinstance(value, Mapping):
        points = tuple((float(t), float(x)) for t, x in value.get("points", ()))
        kind = value.get("kind", "step")
        if kind not in ("step", "linear"):
            raise ScenarioError(f"{name} 的 kind 只能是 step 或 linear：{kind!r}")
        if not points or any(b[0] <= a[0] for a, b in zip(points, points[1:])):
            raise ScenarioError(f"{name} 需要至少一個時間點，且時間必須嚴格遞增。")
        if not all(math.isfinite(x) for point in points for x in point):
            raise ScenarioError(f"{name} 含非有限值。")
        return Schedule(points, kind)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ScenarioError(f"{name} 需要有限的數值或時間表：{value!r}")
    return Schedule.constant(float(value))


# 情境文件允許的欄位（其餘視為錯字，不靜默忽略）
DOC_KEYS = frozenset({
    "schema_version", "scenario_id", "title", "purpose", "duration_s", "dt_s", "method", "overrides", "control", "limits", "initial",
    "manual", "pump_pf", "fcu_model", "fcu_air_flow_factor", "fcu_air_ua_exponent", "fcu_units", "room", "evaporator_ua_flow_exponent",
    "fluid", "reference_state", "tank_mass_factor", "suction_penalty_k", "discharge_penalty_k", "outdoor_k", "outdoor_rh", "ambient_k",
    "air_in_k", "air_in_rh", "fcu_on", "hot_load_on", "internal_sensible_w", "moisture_gain_kg_s", "sensor_invalid", "setpoint_k"})
INITIAL_KEYS = frozenset({"cold_tank_k", "hot_tank_k", "room_k", "room_rh"})
MANUAL_KEYS = frozenset({"compressor_on", "frequency_hz", "mode", "cold_pump_hz", "hot_pump_hz", "fcu_on", "hot_load_on"})


def validate_document(doc: Mapping[str, Any]) -> None:
    """檢查情境文件的欄位名稱、型別與範圍（不合法時拋 ScenarioError 並點名欄位）。"""
    def unknown(mapping: Any, allowed: frozenset[str], where: str) -> None:
        if not isinstance(mapping, Mapping):
            raise ScenarioError(f"{where} 必須是物件。")
        extra = sorted(set(mapping) - allowed)
        if extra:
            raise ScenarioError(f"{where} 有未知欄位：{', '.join(extra)}")

    def number(mapping: Mapping[str, Any], key: str, where: str, *, low: float | None = None, strict: bool = False) -> None:
        if key not in mapping or mapping[key] is None:
            return
        x = mapping[key]
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            raise ScenarioError(f"{where}{key} 需要有限的數值：{x!r}")
        if low is not None and (x <= low if strict else x < low):
            raise ScenarioError(f"{where}{key} 必須{'大於' if strict else '不小於'} {plain(low)}：{x!r}")

    unknown(doc, DOC_KEYS, "情境文件")
    unknown(doc.get("initial", {}), INITIAL_KEYS, "initial")
    unknown(doc.get("manual", {}), MANUAL_KEYS, "manual")
    unknown(doc.get("overrides", {}), frozenset(doc.get("overrides", {})) if isinstance(doc.get("overrides", {}), Mapping) else frozenset(),
            "overrides")
    for key in ("room", "limits"):
        if key in doc and not isinstance(doc[key], bool):
            raise ScenarioError(f"{key} 必須是 true 或 false：{doc[key]!r}")
    if doc.get("pump_pf", "scenario") not in ("scenario", "measured"):
        raise ScenarioError(f"pump_pf 只能是 scenario 或 measured：{doc.get('pump_pf')!r}")
    for key in ("fcu_air_flow_factor", "tank_mass_factor"):
        number(doc, key, "", low=0.0, strict=True)
    for key in ("suction_penalty_k", "discharge_penalty_k", "fcu_air_ua_exponent", "evaporator_ua_flow_exponent"):
        number(doc, key, "", low=0.0)
    units = doc.get("fcu_units", ("A", "B"))
    if not isinstance(units, (list, tuple)) or not units or set(units) - {"A", "B"}:
        raise ScenarioError(f"fcu_units 需要是 A、B 的非空清單：{units!r}")
    for key, value in doc.get("initial", {}).items():
        number(doc["initial"], key, "initial.")
        if key == "room_rh" and value is not None and not 0 <= value <= 1:
            raise ScenarioError(f"initial.room_rh 必須在 0–1 之間（相對濕度比例，不是百分比；65% 要寫 0.65）：{value!r}")
        if key in STATE_RANGE_K and value is not None and not STATE_RANGE_K[key][0] <= value <= STATE_RANGE_K[key][1]:
            raise ScenarioError(f"initial.{key} 超出模型範圍 {plain(STATE_RANGE_K[key][0])}–{plain(STATE_RANGE_K[key][1])} K：{value!r}")
    manual = doc.get("manual", {})
    for key in ("frequency_hz", "cold_pump_hz", "hot_pump_hz"):
        number(manual, key, "manual.", low=0.0)
    for pair in doc.get("sensor_invalid", ()):
        if not (isinstance(pair, (list, tuple)) and len(pair) == 2 and pair[0] < pair[1]):
            raise ScenarioError(f"sensor_invalid 的每一段需要是 [開始, 結束]，且開始早於結束：{pair!r}")


LIMIT_FIELDS = ("limit_condensing_k", "limit_discharge_k", "limit_freeze_k", "limit_lift_k", "envelope_te_min_k", "envelope_te_max_k",
                "envelope_tc_min_k")


def validate_control(c: ControlConfig) -> None:
    """控制設定的範圍與一致性。"""
    def fail(text: str) -> None:
        raise ScenarioError(f"控制設定不合理：{text}")

    if c.service not in ("cooling", "heating", "dual"):
        fail(f"service 只能是 cooling、heating、dual：{c.service!r}")
    if c.strategy not in ("fixed", "vfd"):
        fail(f"strategy 只能是 fixed、vfd：{c.strategy!r}")
    for name in ("min_off_s", "min_on_s", "mode_dwell_s", "sample_s", "vfd_ti_s", "vfd_deadband_k", "room_band_k", "cold_pump_hz",
                 "hot_pump_hz"):
        x = getattr(c, name)
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0:
            fail(f"{name} 必須是不小於 0 的有限數值：{x!r}")
    for name in ("fixed_frequency_hz", "vfd_min_hz", "vfd_max_hz", "vfd_rate_hz_per_s"):
        x = getattr(c, name)
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0:
            fail(f"{name} 必須是大於 0 的有限數值：{x!r}")
    for name in ("cold_on_k", "cold_off_k", "hot_on_k", "hot_off_k", "hot_limit_k", "hot_return_k", "cold_limit_k", "cold_return_k",
                 "vfd_target_k", "room_setpoint_k", "vfd_kp_hz_per_k"):
        x = getattr(c, name)
        if not _finite(x) or x <= 0:
            fail(f"{name} 必須是大於 0 的有限數值（單位 {'Hz/K' if name == 'vfd_kp_hz_per_k' else 'K'}）：{x!r}")
    for name in LIMIT_FIELDS:
        x = getattr(c, name)
        if x is not None and (isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0):
            fail(f"{name} 必須是大於 0 的有限數值（單位 K），或 null 表示不設這項限制：{x!r}")
    if c.vfd_min_hz > c.vfd_max_hz:
        fail("vfd_min_hz 不可大於 vfd_max_hz")
    if c.cold_on_k <= c.cold_off_k:
        fail("冷房啟動溫度 cold_on_k 必須高於停機溫度 cold_off_k")
    if c.hot_on_k >= c.hot_off_k:
        fail("供熱啟動溫度 hot_on_k 必須低於停機溫度 hot_off_k")
    if c.hot_return_k > c.hot_limit_k or c.cold_return_k < c.cold_limit_k:
        fail("流路回復溫度必須在限制溫度的回復側（hot_return_k ≤ hot_limit_k、cold_return_k ≥ cold_limit_k）")


def build_control(reg: ParameterRegistry, doc: Mapping[str, Any]) -> ControlConfig:
    """控制設定：預設值來自參數登錄，情境文件 ``control`` 可逐欄覆寫（覆寫值屬該情境的研究設定）。"""
    base = {name: reg.optional(pid) for name, pid in CONTROL_PARAMETERS.items()}
    names = {f.name for f in fields(ControlConfig)}
    over = dict(doc.get("control", {}))
    unknown = set(over) - names
    if unknown:
        raise ScenarioError(f"控制設定有未知欄位：{', '.join(sorted(unknown))}")
    if not doc.get("limits", True):
        base.update({"limit_condensing_k": None, "limit_discharge_k": None, "limit_freeze_k": None, "limit_lift_k": None})
    return replace(ControlConfig(), **{**{k: x for k, x in base.items() if x is not None or k.startswith(("limit_", "envelope_"))}, **over})


def build_scenario(parameters: Mapping[str, Any], doc: Mapping[str, Any]) -> tuple[Scenario, ParameterRegistry]:
    """建立情境。

參數：
    parameters: 合併後的參數文件。
    doc: 情境文件。

回傳：
    (Scenario, 套用覆寫後的 registry)。

引發：
    ScenarioError：schema 或欄位不合法時。"""
    if doc.get("schema_version") != SCENARIO_SCHEMA_VERSION:
        raise ScenarioError(f"不支援的情境 schema：{doc.get('schema_version')!r}")
    validate_document(doc)
    # 時間設定在建立時就檢查，讓「存檔前驗證」與「執行」看到同一個錯誤（不等到積分才失敗）
    try:
        duration, dt = float(doc["duration_s"]), float(doc.get("dt_s", 10.0))
    except (KeyError, TypeError, ValueError) as exc:
        raise ScenarioError(f"模擬時間或步長不是數值：{exc}") from None
    if not (duration > 0 and dt > 0 and math.isfinite(duration) and math.isfinite(dt)):  # NaN 也會落在這裡
        raise ScenarioError("步長與模擬時間必須是有限的正數。")
    if abs(round(duration / dt) * dt - duration) > 1e-9 * duration:
        raise ScenarioError("模擬時間必須是步長的整數倍。")
    if round(duration / dt) > MAX_STEPS or dt < MIN_DT_S:
        raise ScenarioError("時間步數不可超過 100 萬步、步長不可小於 0.000001 秒（1 微秒）。")
    if doc.get("method", "heun") not in ("heun", "euler"):
        raise ScenarioError(f"不支援的積分法：{doc.get('method')}")
    reg = ParameterRegistry.from_dict({"schema_version": parameters["schema_version"], "case_kind": parameters["case_kind"],
                                       "parameters": parameters["parameters"]})
    reg = apply_overrides(reg, doc.get("overrides", {}), f"情境 {doc['scenario_id']} 的研究覆寫")
    v = reg.value
    plant = build_plant(reg, doc)
    control = build_control(reg, doc)
    validate_control(control)
    init = doc.get("initial", {})
    room_k = init.get("room_k", v("P2.ROOM.T0")) if plant.room is not None else None
    room_w = psy.humidity_ratio(room_k, init.get("room_rh", v("P2.ROOM.RH0"))) if room_k is not None else None
    state = State(init.get("cold_tank_k", v("P2.COLD.T0")), init.get("hot_tank_k", v("P2.HOT.T0")), room_k, room_w)
    manual = None
    if "manual" in doc:
        m = doc["manual"]
        manual = Controls(bool(m.get("compressor_on", True)), float(m.get("frequency_hz", v("P.CMP.FREQ_DEMO"))), RefMode(m.get("mode", "dual")),
                          float(m.get("cold_pump_hz", 60.0)), float(m.get("hot_pump_hz", 60.0)), bool(m.get("fcu_on", True)),
                          bool(m.get("hot_load_on", False)))
    scn = Scenario(
        scenario_id=doc["scenario_id"], title=doc.get("title", ""), plant=plant, control=control, duration_s=float(doc["duration_s"]),
        dt_s=float(doc.get("dt_s", 10.0)), initial=state, outdoor_k=_schedule(doc.get("outdoor_k", v("P2.OUT.T")), "outdoor_k"),
        outdoor_rh=_schedule(doc.get("outdoor_rh", v("P2.OUT.RH")), "outdoor_rh"), ambient_k=_schedule(doc.get("ambient_k", v("P.AMB.T")), "ambient_k"),
        air_in_k=_schedule(doc.get("air_in_k", v("P.FCU.AIR_IN_DEMO")), "air_in_k"), air_in_rh=_schedule(doc.get("air_in_rh", v("P.FCU.AIR_RH_DEMO")), "air_in_rh"),
        fcu_on=_schedule(doc.get("fcu_on", 1.0), "fcu_on"), hot_load_on=_schedule(doc.get("hot_load_on", 0.0), "hot_load_on"),
        internal_sensible_w=_schedule(doc.get("internal_sensible_w", 0.0), "internal_sensible_w"), moisture_gain_kg_s=_schedule(doc.get("moisture_gain_kg_s", 0.0), "moisture_gain_kg_s"),
        method=doc.get("method", "heun"), manual=manual,
        sensor_invalid=tuple((float(a), float(b)) for a, b in doc.get("sensor_invalid", ())), purpose=doc.get("purpose", ""))
    _check_setpoint(doc, control)
    _check_ranges(scn)
    _check_pumps(scn)
    _check_switch_times(scn)
    return scn, reg


def _check_setpoint(doc: Mapping[str, Any], control: ControlConfig) -> None:
    """情境文件頂層的 setpoint_k 只能與控制設定相同：評估和控制用同一個室溫目標。

兩邊不同時，恆溫器照 control.room_setpoint_k 開關 FCU，服務品質卻對另一個目標計算；
而且兩次執行的控制設定相同，比較時看不出評估目標不同。"""
    target = doc.get("setpoint_k")
    if target is None:
        return
    if not _finite(target):
        raise ScenarioError(f"setpoint_k 需要有限的數值（單位 K）：{target!r}")
    if abs(target - control.room_setpoint_k) > 1e-9:
        raise ScenarioError(f"setpoint_k = {plain(target, 7)} K 與控制用的室溫設定 control.room_setpoint_k = "
                            f"{plain(control.room_setpoint_k, 7)} K 不同：評估與控制必須用同一個目標，請只改 control.room_setpoint_k。")


def _check_ranges(scn: Scenario) -> None:
    """時間表每個時間點的物理範圍。"""
    for name, (low, high), unit in (("outdoor_rh", (0.0, 1.0), "比例（0–1，不是百分比）"), ("air_in_rh", (0.0, 1.0), "比例（0–1，不是百分比）"),
                                    ("fcu_on", (0.0, 1.0), "0＝關、1＝開"), ("hot_load_on", (0.0, 1.0), "0＝關、1＝開"),
                                    ("outdoor_k", AIR_TEMPERATURE_K, "K"), ("air_in_k", AIR_TEMPERATURE_K, "K"),
                                    ("ambient_k", AIR_TEMPERATURE_K, "K")):
        for t, value in getattr(scn, name).points:
            if not low <= value <= high:
                raise ScenarioError(f"{name} 在 {plain(t)} s 的值 {plain(value)} 超出允許範圍 {plain(low, 5)}–{plain(high, 5)}（{unit}）")


def _check_pumps(scn: Scenario) -> None:
    """水泵頻率要有流量資料；情境一定會用到的水路不可設成停泵。

手動固定工況依實際流路判斷。監督控制時只看設定能不能走到那個水路：板式蒸發器與 FCU 都要冰水；
純冷房、不做熱回收、也沒有熱水負載時用不到熱水泵。"""
    c, m, plant = scn.control, scn.manual, scn.plant
    fcu = any(x >= 0.5 for _, x in scn.fcu_on.points)
    load = any(x >= 0.5 for _, x in scn.hot_load_on.points)
    if m is not None:
        where, cold_hz, hot_hz = "manual", m.cold_pump_hz, m.hot_pump_hz
        need_cold = (m.fcu_on and fcu) or (m.compressor_on and m.mode is not RefMode.HEAT_AIR)
        need_hot = m.hot_load_on or load or (m.compressor_on and m.mode is not RefMode.COOL_AIR)
    else:
        where, cold_hz, hot_hz = "control", c.cold_pump_hz, c.hot_pump_hz
        need_cold = True
        need_hot = c.service != "cooling" or c.heat_recovery or load
    for key, label, hz, pump, needed in (("cold_pump_hz", "冰水泵", cold_hz, plant.cold_pump, need_cold),
                                         ("hot_pump_hz", "熱水泵", hot_hz, plant.hot_pump, need_hot)):
        low, high = pump.flow_by_hz[0][0], pump.flow_by_hz[-1][0]
        span = f"{plain(low)} Hz" if low == high else f"{plain(low)}–{plain(high)} Hz"
        if hz == 0:
            if needed:
                raise ScenarioError(f"{where}.{key} = 0 Hz：這個情境需要{label}通水，不可設為停泵（有流量資料的頻率：{span}）。"
                                    "只有用不到這個水路的情境才可以停泵")
        elif not low <= hz <= high:
            raise ScenarioError(f"{where}.{key} = {plain(hz)} Hz 沒有流量資料：{label}只支援 {span}，不外插流量")


SCHEDULE_FIELDS = ("outdoor_k", "outdoor_rh", "ambient_k", "air_in_k", "air_in_rh", "fcu_on", "hot_load_on", "internal_sensible_w",
                   "moisture_gain_kg_s")


def _check_switch_times(scn: Scenario) -> None:
    """階梯時間表在模擬時間內的切換點必須落在時間步上。

切換點落在一個時間步的中間時，那一步用的是整步都還沒切換（或整步都已切換）的值，誤差與步長成正比，
而且不會因為用了 Heun 而變小；所以直接拒絕，請使用者把切換時間或步長對齊。線性時間表沒有這個問題。"""
    for name in SCHEDULE_FIELDS:
        for t in getattr(scn, name).switch_times():
            steps = t / scn.dt_s
            if 0.0 < t < scn.duration_s and abs(steps - round(steps)) > 1e-9 * max(1.0, steps):
                raise ScenarioError(f"{name} 的切換時間 {plain(t)} s 不是步長 {plain(scn.dt_s)} s 的整數倍；請把切換時間或步長對齊"
                                    "（階梯時間表的切換點落在時間步中間時，那一步的結果會有與步長成正比的誤差）。")


def used_parameters(reg: ParameterRegistry) -> list[Parameter]:
    """建立情境時實際讀取的參數（來源追溯用）。"""
    return [reg.parameters[pid] for pid in sorted(reg.accessed) if pid in reg.parameters]
