"""第二階段設備模型：一個時間點的準穩態運轉點與各狀態變化率（模型 ID ``DYN2.QS``）。

拓樸（與第一階段模型 B 相同的示範拓樸；實機配管、閥位未確認）：

    冰水側  冰水桶 → 冰水泵 → FCU → 板式蒸發器 → 冰水桶
    熱水側  熱水桶 → 熱水泵 → 板式冷凝器 → 熱水桶；熱水桶另接示範熱水負載
    冷媒側  三種流路（PR17 的電磁閥流路，僅作為研究模式）：
            dual      板式蒸發器 ＋ 板式冷凝器（冷熱同時進水桶）
            cool_air  板式蒸發器 ＋ 室外換熱器冷凝（排熱到室外，不是有效熱）
            heat_air  室外換熱器蒸發 ＋ 板式冷凝器（室外取熱）

準穩態冷媒假設：每個時間點冷媒側立即達到與當時水溫、風溫、頻率對應的穩態運轉點（未知 Te、Tc，
殘差與第一階段相同）。不模擬冷媒壓力的快速瞬態、開機電流或冷媒遷移。
冷媒側四個設備一律呼叫第一階段的 :func:`domain.engineering.system.refrigerant_side`。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import numpy as np
from scipy import optimize

from .. import formulas as F
from ..equipment import STANDARD_GRAVITY, CompressorSpec, fcu_dry_coil
from ..properties import TracedPropertyProvider
from ..system import APPROACH_BOUNDS_K, SolverSettings, refrigerant_side
from ..trace import CalculationStep, CalculationTrace, NullTrace, StepKind, TracedValue
from . import formulas as DF
from . import moist_air as psy
from .wet_coil import CoilParameters, coil_performance, invariant_violations
from domain.number_text import equals, plain

MODEL_ID = "DYN2.QS"
MODEL_VERSION = "2.1.3"  # 2.1.3：流路依需求選擇、未知電能的累計欄留空、輸入檢查與 PI 單位；2.1.2：服務指標用情境的室溫帶寬、整段峰值不含期末取樣；2.1.1：階梯時間表的步末評估取左極限、終點的控制事件不計入整段指標；2.1.0：限制改以步初運轉點判斷


class RefMode(str, Enum):
    """冷媒流路（研究模式）。"""

    DUAL = "dual"
    COOL_AIR = "cool_air"
    HEAT_AIR = "heat_air"


MODE_LABELS = {RefMode.DUAL: "雙效（板式蒸發器＋板式冷凝器）", RefMode.COOL_AIR: "冷房排熱（板式蒸發器＋室外冷凝）",
               RefMode.HEAT_AIR: "室外取熱（室外蒸發＋板式冷凝器）"}


class OutOfDataRange(ValueError):
    """輸入超出資料範圍（例如泵頻率不在實測點之間）；不外插。"""


def _interpolate(table: tuple[tuple[float, float], ...], x: float, what: str) -> float:
    """在資料點範圍內線性內插；範圍外引發 OutOfDataRange。"""
    if not table:
        raise OutOfDataRange(f"{what}：沒有資料")
    if not table[0][0] - 1e-9 <= x <= table[-1][0] + 1e-9:
        raise OutOfDataRange(f"{what}：{plain(x)} Hz 不在資料範圍 {plain(table[0][0])}–{plain(table[-1][0])} Hz 內（不外插）")
    for (x0, y0), (x1, y1) in zip(table, table[1:]):
        if x <= x1 + 1e-9:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return table[-1][1]


@dataclass(frozen=True)
class PumpSpec:
    """水泵：流量與視在功率只在資料點範圍內內插；功率因數未知時實功率為未知。

    ``flow_by_hz``、``apparent_va_by_hz``：依頻率遞增的 (Hz, 值)。只有一個點時只能在該頻率運轉。
    ``rated_head_m``：額定揚程（對應 ``rated_hz``）；其他頻率的揚程以相似律 H ∝ f² 推估（探索假設）。
    """

    flow_by_hz: tuple[tuple[float, float], ...]
    apparent_va_by_hz: tuple[tuple[float, float], ...] = ()
    power_factor: float | None = None
    rated_head_m: float | None = None
    rated_hz: float = 60.0

    def flow_kg_s(self, hz: float) -> float:
        """質量流率。"""
        return _interpolate(self.flow_by_hz, hz, "水泵流量")

    def real_power_w(self, hz: float) -> float | None:
        """實功率 = 視在功率 × 功率因數；資料或功率因數缺少時為 None（未知，不以 0 或 PF = 1 代替）。"""
        if self.power_factor is None or not self.apparent_va_by_hz:
            return None
        try:
            return _interpolate(self.apparent_va_by_hz, hz, "水泵視在功率") * self.power_factor
        except OutOfDataRange:
            return None

    def heat_to_water_w(self, hz: float) -> float:
        """進入水的泵熱 = 水力功率 g·ṁ·H（揚程未知時為 0）。"""
        if self.rated_head_m is None:
            return 0.0
        return STANDARD_GRAVITY * self.flow_kg_s(hz) * self.rated_head_m * (hz / self.rated_hz) ** 2


@dataclass(frozen=True)
class FcuDry:
    """第一階段的乾盤管顯熱 ε-NTU（模型 ID ``FCU.DRY_UA``）。"""

    ua_w_k: float
    air_flow_kg_s: float
    air_cp_j_kgk: float
    model_id: str = "FCU.DRY_UA"


@dataclass(frozen=True)
class FcuWet:
    """部分乾／部分濕盤管（模型 ID ``FCU.WET_PARTIAL``）；多台並聯時水量依額定水量比例分配。"""

    coils: tuple[CoilParameters, ...]
    model_id: str = "FCU.WET_PARTIAL"

    @property
    def air_flow_kg_s(self) -> float:
        """合計乾空氣流率。"""
        return sum(c.air_flow_kg_s for c in self.coils)


@dataclass(frozen=True)
class RoomSpec:
    """單區房間（集總熱容＋含濕量）。全部為探索情境參數，不是量測值。"""

    heat_capacity_j_k: float
    envelope_ua_w_k: float
    air_volume_m3: float
    moisture_buffer_factor: float
    outdoor_air_kg_s: float
    air_density_kg_m3: float = 1.2


@dataclass(frozen=True)
class PlantSpec:
    """設備與迴路參數（SI）。None 的功率表示未知。"""

    fluid: str
    reference_state: str
    superheat_k: float
    subcooling_k: float
    compressor: CompressorSpec
    evaporator_ua_w_k: float
    condenser_ua_w_k: float
    outdoor_ua_w_k: float
    outdoor_air_flow_kg_s: float
    air_cp_j_kgk: float
    water_cp_j_kgk: float
    cold_pump: PumpSpec
    hot_pump: PumpSpec
    cold_tank_mass_kg: float
    hot_tank_mass_kg: float
    cold_tank_ua_w_k: float
    hot_tank_ua_w_k: float
    fcu: FcuDry | FcuWet
    freeze_warning_k: float
    hot_load_ua_w_k: float = 0.0
    hot_load_sink_k: float = 298.15
    fcu_fan_power_w: float | None = None
    outdoor_fan_power_w: float | None = None
    other_power_w: float | None = 0.0
    room: RoomSpec | None = None
    # 板式蒸發器 UA 對冰水流量的冪次（None＝固定 UA 基準；有值時 UA = UA_rated·(ṁ/ṁ_rated)^n，探索情境）
    evaporator_ua_flow_exponent: float | None = None
    evaporator_rated_flow_kg_s: float | None = None
    # 吸氣、排氣管壓降的等效飽和溫度差（0＝設備端口即壓縮機端口，與第一階段相同；實機管路未知，僅作條件式研究）
    suction_penalty_k: float = 0.0
    discharge_penalty_k: float = 0.0


@dataclass(frozen=True)
class State:
    """狀態變數。房間未啟用時為 None。"""

    cold_tank_k: float
    hot_tank_k: float
    room_k: float | None = None
    room_w: float | None = None

    def advanced(self, rates: dict[str, float], dt_s: float) -> State:
        """沿變化率前進 dt（預測點用）。"""
        return State(self.cold_tank_k + dt_s * rates["cold_tank_k"], self.hot_tank_k + dt_s * rates["hot_tank_k"],
                     None if self.room_k is None else self.room_k + dt_s * rates["room_k"],
                     None if self.room_w is None else self.room_w + dt_s * rates["room_w"])


@dataclass(frozen=True)
class Controls:
    """控制輸出（在一個時間步內保持不變）。"""

    compressor_on: bool
    frequency_hz: float
    mode: RefMode
    cold_pump_hz: float
    hot_pump_hz: float
    fcu_on: bool
    hot_load_on: bool = False


@dataclass(frozen=True)
class Boundary:
    """一個時間點的外界條件。``air_in_*`` 只在沒有房間模型時使用（固定進風邊界）。"""

    outdoor_k: float
    outdoor_w: float
    ambient_k: float
    air_in_k: float
    air_in_w: float
    internal_sensible_w: float = 0.0
    moisture_gain_kg_s: float = 0.0


@dataclass
class StepEval:
    """一個時間點的評估結果。``ok`` 為 False 時 ``values`` 不可用。"""

    ok: bool
    message: str = ""
    values: dict[str, float | None] = field(default_factory=dict)
    rates: dict[str, float] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    z: tuple[float, float] | None = None
    residuals_w: tuple[float, float] | None = None
    nfev: int = 0


NAN = math.nan


def _fcu(spec: PlantSpec, water_in_k: float, flow: float, air_k: float, air_w: float, trace: CalculationTrace,
         notes: list[str]) -> dict[str, float]:
    """FCU 空氣側熱量（冷房為正）與出水溫度。"""
    out = {"Q_fcu_total_w": 0.0, "Q_fcu_sensible_w": 0.0, "Q_fcu_latent_w": 0.0, "condensate_kg_s": 0.0,
           "T_fcu_water_out_k": water_in_k, "T_supply_air_k": air_k, "W_supply_air": air_w, "fcu_wet_fraction": 0.0}
    cp = spec.water_cp_j_kgk
    if isinstance(spec.fcu, FcuDry):
        if water_in_k >= air_k:
            notes.append("FCU 進水不低於進風：乾盤管冷房模型不適用，本時間點 FCU 熱量記為 0")
            return out
        r = fcu_dry_coil(ua_w_k=spec.fcu.ua_w_k, air_flow_kg_s=spec.fcu.air_flow_kg_s, air_cp_j_kgk=spec.fcu.air_cp_j_kgk,
                         air_in_k=air_k, air_dew_point_k=psy.dew_point_k(air_w), water_flow_kg_s=flow, water_cp_j_kgk=cp,
                         water_in_k=water_in_k, trace=trace)
        if not r.dry_coil_valid:
            notes.append("FCU 乾盤管適用範圍外：進水低於進風露點，盤管可能結露；熱量只含顯熱，不是總冷房能力")
        out.update({"Q_fcu_total_w": r.heat_w, "Q_fcu_sensible_w": r.heat_w, "T_fcu_water_out_k": r.water_outlet_k,
                    "T_supply_air_k": r.air_outlet_k})
        return out
    coils = spec.fcu.coils
    rated = sum(c.rated_water_flow_kg_s for c in coils)
    total = sens = lat = cond = air = t_air = w_air = wet = 0.0
    with trace.group("FCU（部分乾／部分濕盤管）", "乾區顯熱 ε-NTU ＋ 濕區焓基 ε-NTU；乾濕交界表面溫度 = 進風露點"):
        for c in coils:
            share = flow * c.rated_water_flow_kg_s / rated
            r = coil_performance(c, air_k, air_w, water_in_k, share)
            bad = invariant_violations(c, air_k, air_w, water_in_k, share, r)
            trace.add(CalculationStep(
                step_id="", kind=StepKind.NOTE, title=f"盤管 {c.name}", purpose="模型 FCU.WET_PARTIAL 的實際輸出",
                inputs=[TracedValue("T_air,in", air_k, "K"), TracedValue("W_in", air_w, "kg/kg"),
                        TracedValue("T_w,in", water_in_k, "K"), TracedValue("m_w", share, "kg/s"),
                        TracedValue("m_da", c.air_flow_kg_s, "kg/s"), TracedValue("UA_air", c.air_side_ua_w_k, "W/K"),
                        TracedValue("UA_water", c.water_side_ua_w_k, "W/K", description="額定水量下")],
                outputs=[TracedValue("Q_total", r.total_w, "W"), TracedValue("Q_sensible", r.sensible_w, "W"),
                         TracedValue("Q_latent", r.latent_w, "W"), TracedValue("m_cond", r.condensate_kg_s, "kg/s"),
                         TracedValue("T_air,out", r.air_out_k, "K"), TracedValue("W_out", r.air_out_humidity_ratio, "kg/kg"),
                         TracedValue("T_w,out", r.water_out_k, "K"), TracedValue("f_wet", r.wet_fraction, "1")],
                references=["EnergyPlus Engineering Reference, Coil:Cooling:Water（部分乾／部分濕）；Braun 焓基有效度（章節待核對）"]))
            trace.check(f"盤管 {c.name} 不變量", not bad, "空氣側焓降 = 水側得熱；0 ≤ W_out ≤ W_in；出風不超飽和；凝結水 ≥ 0；迭代收斂"
                        + ("" if not bad else f"（違反：{', '.join(bad)}）"))
            if bad:
                raise ValueError(f"濕盤管 {c.name} 違反物理不變量：{', '.join(bad)}")
            total += r.total_w
            sens += r.sensible_w
            lat += r.latent_w
            cond += r.condensate_kg_s
            air += c.air_flow_kg_s
            t_air += c.air_flow_kg_s * r.air_out_k
            w_air += c.air_flow_kg_s * r.air_out_humidity_ratio
            wet += c.air_flow_kg_s * r.wet_fraction
    out.update({"Q_fcu_total_w": total, "Q_fcu_sensible_w": sens, "Q_fcu_latent_w": lat, "condensate_kg_s": cond,
                "T_fcu_water_out_k": water_in_k + total / (flow * cp), "T_supply_air_k": t_air / air, "W_supply_air": w_air / air,
                "fcu_wet_fraction": wet / air})
    return out


def _refrigerant(spec: PlantSpec, u: Controls, b: Boundary, t_evap_water_in: float, m_cw: float, t_cond_water_in: float,
                 m_hw: float, z: tuple[float, float], properties: TracedPropertyProvider, trace: CalculationTrace) -> Any:
    """在 z = (ln 蒸發 approach, ln 冷凝 approach) 下計算冷媒側。"""
    lo, hi = (math.log(v) for v in APPROACH_BOUNDS_K)
    if not (lo <= z[0] <= hi and lo <= z[1] <= hi and math.isfinite(z[0]) and math.isfinite(z[1])):
        raise ValueError("試探點超出 approach 範圍")
    evap_air = u.mode is RefMode.HEAT_AIR
    cond_air = u.mode is RefMode.COOL_AIR
    ua_e = spec.evaporator_ua_w_k
    if spec.evaporator_ua_flow_exponent is not None and not evap_air:
        ua_e *= (m_cw / (spec.evaporator_rated_flow_kg_s or m_cw)) ** spec.evaporator_ua_flow_exponent
    t_e_in = b.outdoor_k if evap_air else t_evap_water_in
    t_c_in = b.outdoor_k if cond_air else t_cond_water_in
    te, tc = t_e_in - math.exp(z[0]), t_c_in + math.exp(z[1])
    return refrigerant_side(
        properties, trace, fluid=spec.fluid, reference_state=spec.reference_state, compressor=spec.compressor,
        frequency_hz=u.frequency_hz, superheat_k=spec.superheat_k, subcooling_k=spec.subcooling_k, evaporating_k=te,
        condensing_k=tc,
        evaporator_ua_w_k=spec.outdoor_ua_w_k if evap_air else ua_e,
        evaporator_flow_kg_s=spec.outdoor_air_flow_kg_s if evap_air else m_cw,
        evaporator_cp_j_kgk=spec.air_cp_j_kgk if evap_air else spec.water_cp_j_kgk, evaporator_inlet_k=t_e_in,
        condenser_ua_w_k=spec.outdoor_ua_w_k if cond_air else spec.condenser_ua_w_k,
        condenser_flow_kg_s=spec.outdoor_air_flow_kg_s if cond_air else m_hw,
        condenser_cp_j_kgk=spec.air_cp_j_kgk if cond_air else spec.water_cp_j_kgk, condenser_inlet_k=t_c_in,
        condenser_medium="空氣" if cond_air else "水", evaporator_medium="空氣" if evap_air else "水",
        freeze_warning_k=None if evap_air else spec.freeze_warning_k, suction_penalty_k=spec.suction_penalty_k,
        discharge_penalty_k=spec.discharge_penalty_k)


def evaluate(spec: PlantSpec, state: State, u: Controls, b: Boundary, properties: TracedPropertyProvider,
             trace: CalculationTrace, guess: tuple[float, float] | None = None,
             settings: SolverSettings = SolverSettings()) -> StepEval:
    """計算一個時間點的設備運轉點、各熱流、電功率與狀態變化率。

快速模式傳入 :class:`NullTrace`；完整模式傳入一般 trace。兩者的數值路徑完全相同（求解器試探點
一律不記錄，只有代回最終解的那一次計算寫入傳入的 trace）。

參數：
    spec: 設備參數。
    state: 狀態。
    u: 控制輸出。
    b: 外界條件。
    properties: 物性服務。
    trace: 演算紀錄。
    guess: 求解初值 z（上一時間點的解）；None 時用第一階段的多組初值。
    settings: 數值容許值（與第一階段相同）。

回傳：
    StepEval。失敗時 ``ok`` 為 False 並帶原因，不提供數值。"""
    notes: list[str] = []
    v: dict[str, float | None] = {}
    cp = spec.water_cp_j_kgk
    try:
        m_cw = spec.cold_pump.flow_kg_s(u.cold_pump_hz) if u.cold_pump_hz > 0 else 0.0
        m_hw = spec.hot_pump.flow_kg_s(u.hot_pump_hz) if u.hot_pump_hz > 0 else 0.0
        q_pump_c = spec.cold_pump.heat_to_water_w(u.cold_pump_hz) if m_cw > 0 else 0.0
        q_pump_h = spec.hot_pump.heat_to_water_w(u.hot_pump_hz) if m_hw > 0 else 0.0
    except OutOfDataRange as exc:
        return StepEval(False, str(exc))
    air_k = state.room_k if state.room_k is not None else b.air_in_k
    air_w = state.room_w if state.room_w is not None else b.air_in_w
    t_after_pump = state.cold_tank_k
    if m_cw > 0:
        t_after_pump = F.HX_TOUT.evaluate(trace, title="冰水泵出口溫度（泵熱進入水）", T_in=state.cold_tank_k, Q=-q_pump_c,
                                          m_w=m_cw, cp=cp)
    try:
        fcu = _fcu(spec, t_after_pump, m_cw, air_k, air_w, trace, notes) if (u.fcu_on and m_cw > 0) else _fcu_off(t_after_pump, air_k, air_w)
    except ValueError as exc:
        return StepEval(False, f"FCU 模型失敗：{exc}")
    t_evap_in = float(fcu["T_fcu_water_out_k"])
    t_cond_in = state.hot_tank_k  # 與第一階段相同：熱水泵熱只進熱水桶能量平衡，不另外抬高冷凝器進水溫度
    v.update({"m_cw_kg_s": m_cw, "m_hw_kg_s": m_hw, "Q_cold_pump_heat_w": q_pump_c, "Q_hot_pump_heat_w": q_pump_h,
              "T_cw_after_pump_k": t_after_pump, "T_evap_water_in_k": t_evap_in, "T_cond_water_in_k": t_cond_in,
              "T_air_in_k": air_k, "W_air_in": air_w, **fcu})
    z = residuals = None
    nfev = 0
    q_e_water = q_c_water = q_outdoor_reject = q_outdoor_source = 0.0
    off = {"Te_k": None, "Tc_k": None, "P_evap_pa": None, "P_cond_pa": None, "m_r_kg_s": 0.0, "Q_e_cycle_w": 0.0,
           "Q_c_cycle_w": 0.0, "W_r_w": 0.0, "P_comp_el_w": 0.0, "pressure_ratio": None, "T_discharge_k": None,
           "T_evap_water_out_k": t_evap_in, "T_cond_water_out_k": t_cond_in}
    if not u.compressor_on:
        v.update(off)
    else:
        needs_cold = u.mode is not RefMode.HEAT_AIR
        needs_hot = u.mode is not RefMode.COOL_AIR
        if (needs_cold and m_cw <= 0) or (needs_hot and m_hw <= 0):
            return StepEval(False, f"{MODE_LABELS[u.mode]}需要的水泵未運轉（缺流量），無法求運轉點")
        evals: list[int] = [0]

        def residual(x: np.ndarray) -> np.ndarray:
            evals[0] += 1
            try:
                side = _refrigerant(spec, u, b, t_evap_in, m_cw, t_cond_in, m_hw, (float(x[0]), float(x[1])),
                                    properties.with_trace(NullTrace()), NullTrace())
                return np.array(side.residuals_w) / settings.heat_scale_w
            except (ValueError, RuntimeError):
                return np.full(2, 10.0)

        starts = ([np.array(guess)] if guess is not None else []) + [np.log(np.array(s[:2])) for s in settings.starts]
        solved = None
        for x0 in starts:
            sol = optimize.root(residual, x0, method="hybr", options={"xtol": settings.xtol})
            try:
                side = _refrigerant(spec, u, b, t_evap_in, m_cw, t_cond_in, m_hw, (float(sol.x[0]), float(sol.x[1])),
                                    properties.with_trace(NullTrace()), NullTrace())
            except (ValueError, RuntimeError):
                continue
            scale = max(abs(side.cooling_w), abs(side.heat_rejection_w))
            accept = max(settings.absolute_tolerance_w, settings.relative_tolerance * scale)
            if all(abs(r) <= accept for r in side.residuals_w) and side.cooling_w > 0 and side.compressor.refrigerant_power_w > 0:
                solved = (float(sol.x[0]), float(sol.x[1]))
                break
        nfev = evals[0]
        if solved is None:
            return StepEval(False, f"冷媒側運轉點求解失敗（{MODE_LABELS[u.mode]}、{plain(u.frequency_hz)} Hz；"
                                   f"蒸發側進口 {(b.outdoor_k if u.mode is RefMode.HEAT_AIR else t_evap_in) - 273.15:.2f} °C、"
                                   f"冷凝側進口 {(b.outdoor_k if u.mode is RefMode.COOL_AIR else t_cond_in) - 273.15:.2f} °C）", nfev=nfev)
        z = solved
        with trace.group(f"冷媒側準穩態運轉點：{MODE_LABELS[u.mode]}", "未知 Te、Tc；R_evap = R_cond = 0（與第一階段模型 B 相同）"):
            side = _refrigerant(spec, u, b, t_evap_in, m_cw, t_cond_in, m_hw, z, properties, trace)
            residuals = side.residuals_w
            scale = max(abs(side.cooling_w), abs(side.heat_rejection_w))
            accept = max(settings.absolute_tolerance_w, settings.relative_tolerance * scale)
            for name, r in zip(("R_evap", "R_cond"), residuals):
                trace.check(f"殘差 {name}", abs(r) <= accept, f"|{name}| {equals(abs(r), 4)} W ≤ {plain(accept, 6)} W")
        comp, cyc = side.compressor, side.cycle
        notes.extend(comp.warnings)
        notes.extend(side.evaporator.warnings)
        if u.mode is RefMode.HEAT_AIR:
            q_outdoor_source = side.cooling_w
            notes.append("室外換熱器作蒸發器：UA 沿用冷凝工況推算值，未含結霜與除霜（探索情境）")
        else:
            q_e_water = side.cooling_w
        if u.mode is RefMode.COOL_AIR:
            q_outdoor_reject = side.heat_rejection_w
        else:
            q_c_water = side.heat_rejection_w
        if spec.suction_penalty_k > 0 or spec.discharge_penalty_k > 0:
            notes.append("冷媒管壓降以等效飽和溫度差代入（條件式研究；實機管路幾何未知）")
        v.update({"Te_k": side.evaporator.refrigerant_temperature_k,
                  "Tc_k": side.condenser.refrigerant_temperature_k, "P_evap_pa": cyc.evaporating_pressure_pa,
                  "P_cond_pa": cyc.condensing_pressure_pa, "m_r_kg_s": comp.mass_flow_kg_s, "Q_e_cycle_w": side.cooling_w,
                  "Q_c_cycle_w": side.heat_rejection_w, "W_r_w": comp.refrigerant_power_w, "P_comp_el_w": comp.electric_power_w,
                  "pressure_ratio": comp.pressure_ratio, "T_discharge_k": comp.discharge_temperature_k,
                  "T_evap_water_out_k": side.evaporator.secondary_outlet_k if u.mode is not RefMode.HEAT_AIR else t_evap_in,
                  "T_cond_water_out_k": side.condenser.secondary_outlet_k if u.mode is not RefMode.COOL_AIR else t_cond_in})
    # ---- 水桶與負載熱流
    with trace.group("水桶與房間能量平衡", "C·dT/dt = ΣQ_in − ΣQ_out；M_da·dW/dt = Σṁ_w"):
        q_amb_c = DF.UA_HEAT.evaluate(trace, title="冰水桶自環境得熱", UA=spec.cold_tank_ua_w_k, T_a=b.ambient_k, T_b=state.cold_tank_k)
        q_loss_h = DF.UA_HEAT.evaluate(trace, title="熱水桶散熱至環境", UA=spec.hot_tank_ua_w_k, T_a=state.hot_tank_k, T_b=b.ambient_k)
        q_load_h = 0.0
        if u.hot_load_on and spec.hot_load_ua_w_k > 0:
            q_load_h = max(0.0, DF.UA_HEAT.evaluate(trace, title="示範熱水負載取熱", UA=spec.hot_load_ua_w_k, T_a=state.hot_tank_k,
                                                    T_b=spec.hot_load_sink_k))
        q_fcu = float(fcu["Q_fcu_total_w"])
        cold_net = q_fcu + q_pump_c + q_amb_c - q_e_water
        hot_net = q_c_water + q_pump_h - q_load_h - q_loss_h
        c_cold = DF.HEAT_CAPACITY.evaluate(trace, title="冰水桶熱容量", M=spec.cold_tank_mass_kg, cp=cp)
        c_hot = DF.HEAT_CAPACITY.evaluate(trace, title="熱水桶熱容量", M=spec.hot_tank_mass_kg, cp=cp)
        rates = {"cold_tank_k": DF.TEMPERATURE_RATE.evaluate(trace, title="冰水桶溫度變化率", Q_net=cold_net, C=c_cold),
                 "hot_tank_k": DF.TEMPERATURE_RATE.evaluate(trace, title="熱水桶溫度變化率", Q_net=hot_net, C=c_hot),
                 "room_k": 0.0, "room_w": 0.0}
        v.update({"Q_cold_tank_ambient_w": q_amb_c, "Q_hot_tank_loss_w": q_loss_h, "Q_hot_load_w": q_load_h,
                  "Q_e_water_w": q_e_water, "Q_c_water_w": q_c_water, "Q_outdoor_reject_w": q_outdoor_reject,
                  "Q_outdoor_source_w": q_outdoor_source, "cold_tank_net_w": cold_net, "hot_tank_net_w": hot_net,
                  "C_cold_j_k": c_cold, "C_hot_j_k": c_hot})
        fan = spec.fcu_fan_power_w if u.fcu_on else 0.0
        if spec.room is not None and state.room_k is not None and state.room_w is not None:
            room = spec.room
            q_env = DF.UA_HEAT.evaluate(trace, title="外牆傳熱（進入室內為正）", UA=room.envelope_ua_w_k, T_a=b.outdoor_k, T_b=state.room_k)
            q_vent = DF.STREAM_HEAT.evaluate(trace, title="換氣顯熱", m=room.outdoor_air_kg_s, cp=psy.moist_air_cp(state.room_w),
                                             T_a=b.outdoor_k, T_b=state.room_k)
            fan_heat = fan if fan is not None else 0.0
            if u.fcu_on and fan is None:
                notes.append("FCU 風機功率未知：未計入房間得熱與耗電")
            room_net = q_env + q_vent + b.internal_sensible_w + fan_heat - float(fcu["Q_fcu_sensible_w"])
            m_w_vent = DF.VENT_MOISTURE.evaluate(trace, title="換氣帶入水蒸氣", m_da=room.outdoor_air_kg_s, W_a=b.outdoor_w, W_b=state.room_w)
            m_w_net = m_w_vent + b.moisture_gain_kg_s - float(fcu["condensate_kg_s"])
            m_da = room.air_volume_m3 * room.air_density_kg_m3 * room.moisture_buffer_factor
            rates["room_k"] = DF.TEMPERATURE_RATE.evaluate(trace, title="室溫變化率", Q_net=room_net, C=room.heat_capacity_j_k)
            rates["room_w"] = DF.HUMIDITY_RATE.evaluate(trace, title="室內含濕量變化率", m_w=m_w_net, M_da=m_da)
            v.update({"Q_room_envelope_w": q_env, "Q_room_vent_w": q_vent, "Q_room_internal_w": b.internal_sensible_w,
                      "room_net_w": room_net, "m_w_room_net_kg_s": m_w_net,
                      "room_rh": psy.relative_humidity(state.room_k, state.room_w)})
    # ---- 電功率（None＝未知）
    v.update({
        "P_cold_pump_w": 0.0 if m_cw <= 0 else spec.cold_pump.real_power_w(u.cold_pump_hz),
        "P_hot_pump_w": 0.0 if m_hw <= 0 else spec.hot_pump.real_power_w(u.hot_pump_hz),
        "P_fcu_fan_w": fan,
        "P_outdoor_fan_w": spec.outdoor_fan_power_w if (u.compressor_on and u.mode is not RefMode.DUAL) else 0.0,
        "P_other_w": spec.other_power_w,
        "Q_cool_useful_w": q_fcu, "Q_heat_useful_w": q_load_h,
    })
    if u.compressor_on and spec.compressor.confirmed_frequency_hz is not None:
        lo, hi = spec.compressor.confirmed_frequency_hz
        if not lo <= u.frequency_hz <= hi:
            notes.append(f"壓縮機頻率 {plain(u.frequency_hz)} Hz 不在已確認範圍 {plain(lo)}–{plain(hi)} Hz（探索情境）")
    if u.compressor_on and u.mode is not RefMode.HEAT_AIR and v["T_evap_water_out_k"] is not None and v["T_evap_water_out_k"] < spec.freeze_warning_k:
        notes.append(f"蒸發器出水低於防凍警戒 {spec.freeze_warning_k - 273.15:.1f} °C")
    return StepEval(True, "", v, rates, tuple(dict.fromkeys(notes)), z, residuals, nfev)


def _fcu_off(water_in_k: float, air_k: float, air_w: float) -> dict[str, float]:
    """FCU 停止或無水流。"""
    return {"Q_fcu_total_w": 0.0, "Q_fcu_sensible_w": 0.0, "Q_fcu_latent_w": 0.0, "condensate_kg_s": 0.0,
            "T_fcu_water_out_k": water_in_k, "T_supply_air_k": air_k, "W_supply_air": air_w, "fcu_wet_fraction": 0.0}
