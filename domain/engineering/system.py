"""WP5 模型 B：設備共同運轉點（穩態冷房）。

拓樸（冰水側為歷史候選串聯順序，排熱側二選一，皆為「示範拓樸」）：

    冰水桶 → 冰水泵 → FCU → 板式蒸發器 → 冰水桶
    排熱側 water：熱水桶 → 熱水泵 → 板式冷凝器 → 熱水桶（可選示範熱水用戶負載）
    排熱側 air  ：室外空氣 → 室外換熱器（氣冷冷凝）→ 大氣

研究模式：
- ``quasi_steady``：冰水桶（及熱水桶）溫度固定為邊界；求 Te、Tc。蒸發器取熱與 FCU 負載不必相等，
  回報水桶淨熱量與溫度變化率——不是整個系統的穩態。
- ``whole_steady``：水桶溫度也是未知數，以水桶能量殘差 = 0 閉合（含泵熱、桶體熱損等已納入項目）。

未知數與方程（自由度）：
- 基本：未知 Te、Tc；方程 R_e = Q_e,cycle − Q_e,HX = 0、R_c = Q_c,cycle − Q_c,HX = 0。
- 整體穩態另加：未知 T_cold，方程 R_cold = Q_FCU + Q_pump,c + Q_amb,c − Q_e,cycle = 0；
  水冷時另加 T_hot 與 R_hot = Q_c,cycle + Q_pump,h − Q_load,h − Q_loss,h = 0。

求解：變數轉換 Te = T_e,in − exp(z₁)、Tc = T_c,in + exp(z₂)（保證溫度方向合理），殘差以熱量尺度
無因次化，SciPy ``root``（hybr）求解，失敗時以 ``least_squares`` 重試；多組初值檢查解的一致性。
零管路壓降（設備端口＝管路端口）；管路壓降與存量為後處理，未耦合入循環。
"""

from __future__ import annotations

from domain.number_text import equals, plain
import math
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
from scipy import optimize

from domain.refrigeration.vapor_compression import VaporCompressionInputs, solve_vapor_compression_cycle

from . import formulas as F
from .cycle import FormulaRecorder
from .cop import CopResult, PowerTerm, compute_cop, dual_effect_cop
from .equipment import CompressorSpec, compressor_operating_point, fcu_dry_coil, phase_change_hx
from .properties import TracedPropertyProvider
from .trace import CalculationStep, CalculationTrace, NullTrace, StepKind, TracedValue


@dataclass(frozen=True)
class FcuSpec:
    """乾盤管 FCU（顯熱 ε-NTU）參數。"""

    ua_w_k: float
    air_flow_kg_s: float
    air_cp_j_kgk: float
    air_in_k: float
    air_dew_point_k: float
    fan_power_w: float | None


@dataclass(frozen=True)
class SystemSpec:
    """系統共同運轉點輸入（SI）。"""

    fluid: str
    reference_state: str
    superheat_k: float
    subcooling_k: float
    compressor: CompressorSpec
    frequency_hz: float
    evaporator_ua_w_k: float
    chilled_water_flow_kg_s: float
    water_cp_j_kgk: float
    fcu: FcuSpec
    condenser_side: str  # water | air
    condenser_ua_w_k: float
    condenser_flow_kg_s: float
    condenser_cp_j_kgk: float
    condenser_inlet_k: float | None  # air：室外進風；water quasi：熱水桶溫度
    cold_tank_k: float | None  # quasi：固定冰水桶溫度
    mode: str  # quasi_steady | whole_steady
    cold_pump_heat_w: float = 0.0
    hot_pump_heat_w: float = 0.0
    cold_tank_ua_w_k: float = 0.0
    hot_tank_ua_w_k: float = 0.0
    ambient_k: float = 303.15
    hot_load_ua_w_k: float | None = None  # 示範熱水用戶負載 UA（whole_steady 水冷必填）
    hot_load_sink_k: float | None = None
    tank_mass_kg: float = 160.0
    freeze_warning_k: float = 277.15
    cold_pump_power_w: float | None = None
    hot_pump_power_w: float | None = None
    outdoor_fan_power_w: float | None = None
    other_power_w: float | None = 0.0


@dataclass(frozen=True)
class SolverSettings:
    """數值與工程容許值。"""

    heat_scale_w: float = 10_000.0
    absolute_tolerance_w: float = 1.0
    relative_tolerance: float = 1e-3
    starts: tuple[tuple[float, float, float, float], ...] = ((5.0, 5.0, 10.0, 40.0), (2.0, 10.0, 7.0, 35.0), (10.0, 2.0, 14.0, 45.0))
    xtol: float = 1e-12


@dataclass(frozen=True)
class SystemResult:
    """共同運轉點結果。"""

    success: bool
    mode: str
    condenser_side: str
    message: str
    unknowns: dict[str, float] = field(default_factory=dict)
    residuals_w: dict[str, float] = field(default_factory=dict)
    acceptance_w: float = 0.0
    values: dict[str, float | None] = field(default_factory=dict)
    cops: tuple[CopResult, ...] = ()
    checks: tuple[tuple[str, bool, str], ...] = ()
    warnings: tuple[str, ...] = ()
    solver: dict[str, Any] = field(default_factory=dict)
    # 工程適用性與數值收斂分開：within＝在模型適用範圍內；outside＝數值解保留為探索情境（未通過完整物理驗收）
    applicability: str = "within"
    applicability_notes: tuple[str, ...] = ()

    @property
    def engineering_valid(self) -> bool:
        """數值驗收通過且在模型適用範圍內。"""
        return self.success and self.applicability == "within"


class _Evaluation:
    """一次殘差評估的所有中間結果。"""

    def __init__(self) -> None:
        """建立。"""
        self.values: dict[str, float] = {}
        self.residuals: dict[str, float] = {}
        self.warnings: list[str] = []
        self.compressor: Any = None
        self.cycle: Any = None


@dataclass(frozen=True)
class RefrigerantSide:
    """給定 Te、Tc 時冷媒側四個設備的結果（穩態共同運轉點與第二階段動態模型共用）。"""

    compressor: Any
    cycle: Any
    evaporator: Any
    condenser: Any

    @property
    def cooling_w(self) -> float:
        """冷媒側冷量 Q_e,cycle。"""
        return float(self.cycle.refrigeration_capacity_w)

    @property
    def heat_rejection_w(self) -> float:
        """冷媒側排熱 Q_c,cycle。"""
        return float(self.cycle.heat_rejection_w)

    @property
    def residuals_w(self) -> tuple[float, float]:
        """(R_evap, R_cond) = 循環熱量 − 換熱器熱量。"""
        return self.cooling_w - self.evaporator.heat_w, self.heat_rejection_w - self.condenser.heat_w


def refrigerant_side(
    properties: TracedPropertyProvider, trace: CalculationTrace, *, fluid: str, reference_state: str,
    compressor: CompressorSpec, frequency_hz: float, superheat_k: float, subcooling_k: float, evaporating_k: float,
    condensing_k: float, evaporator_ua_w_k: float, evaporator_flow_kg_s: float, evaporator_cp_j_kgk: float,
    evaporator_inlet_k: float, condenser_ua_w_k: float, condenser_flow_kg_s: float, condenser_cp_j_kgk: float,
    condenser_inlet_k: float, condenser_medium: str = "水", evaporator_medium: str = "水",
    freeze_warning_k: float | None = None, suction_penalty_k: float = 0.0, discharge_penalty_k: float = 0.0,
) -> RefrigerantSide:
    """在指定 Te、Tc 下計算壓縮機、冷媒循環、蒸發器與冷凝器（唯一實作）。

第一階段 ``solve_operating_point`` 與第二階段動態模型的每步準穩態運轉點都呼叫本函式，
因此兩者在相同邊界下的冷媒側數值必然相同。

參數：
    properties: 物性服務。
    trace: 演算紀錄。
    fluid、reference_state: 冷媒與參考基準。
    compressor、frequency_hz、superheat_k、subcooling_k: 壓縮機與循環設定。
    evaporating_k、condensing_k: 蒸發（露點）與冷凝（泡點）溫度。
    evaporator_*、condenser_*: 二次流體側 UA、質量流率、比熱與進口溫度。
    condenser_medium、evaporator_medium: 二次流體名稱（水／空氣）。
    freeze_warning_k: 蒸發器出水防凍警示（空氣側為 None）。
    suction_penalty_k、discharge_penalty_k: 吸氣、排氣管壓降的等效飽和溫度差（預設 0＝設備端口即壓縮機端口，
        第一階段一律為 0）。大於 0 時壓縮機與循環用壓縮機端口的飽和溫度（Te − Δ、Tc + Δ），換熱器仍用自身的
        Te、Tc；管內視為等溫（過熱度、過冷度隨之加大），所以 Q_c,cycle = Q_e,cycle + W_r 仍成立。

回傳：
    RefrigerantSide。

引發：
    ValueError：Tc 未高於 Te 至少 1 K，或設備模型拒絕輸入時。"""
    if suction_penalty_k < 0 or discharge_penalty_k < 0:
        raise ValueError("管路等效飽和溫度差不可為負")
    hx_te, hx_tc = evaporating_k, condensing_k
    # 加 0.0 不改變浮點值：未指定管路壓降時與第一階段逐位元相同
    te, tc = evaporating_k - suction_penalty_k, condensing_k + discharge_penalty_k
    superheat_k, subcooling_k = superheat_k + suction_penalty_k, subcooling_k + discharge_penalty_k
    if tc <= te + 1.0:
        raise ValueError("Tc 必須高於 Te（至少 1 K）")
    comp = compressor_operating_point(properties, compressor, fluid=fluid, reference_state=reference_state,
                                      evaporating_k=te, condensing_k=tc, superheat_k=superheat_k,
                                      frequency_hz=frequency_hz, trace=trace)
    with trace.group("冷媒循環（以壓縮機流率為獨立輸入）", "Q_e,cycle = ṁ_r(h1 − h4)、Q_c,cycle = ṁ_r(h2 − h3)"):
        cycle = solve_vapor_compression_cycle(properties, VaporCompressionInputs(
            fluid, te, tc, superheat_k, subcooling_k, compressor.eta_is,
            mass_flow_kg_s=comp.mass_flow_kg_s, reference_state=reference_state),
            recorder=FormulaRecorder(trace, {"m_r": "壓縮機模型 ṁ_r"}))
    evap = phase_change_hx(role="evaporator", ua_w_k=evaporator_ua_w_k, mass_flow_kg_s=evaporator_flow_kg_s,
                           cp_j_kgk=evaporator_cp_j_kgk, secondary_inlet_k=evaporator_inlet_k,
                           refrigerant_temperature_k=hx_te, trace=trace, freeze_warning_k=freeze_warning_k,
                           medium=evaporator_medium)
    cond = phase_change_hx(role="condenser", ua_w_k=condenser_ua_w_k, mass_flow_kg_s=condenser_flow_kg_s,
                           cp_j_kgk=condenser_cp_j_kgk, secondary_inlet_k=condenser_inlet_k,
                           refrigerant_temperature_k=hx_tc, trace=trace, medium=condenser_medium)
    return RefrigerantSide(comp, cycle, evap, cond)


# 試探點的物理範圍（超出即拒絕，不送入 exp 與物性服務；避免 OverflowError 與超出 CoolProp 範圍的查詢）
APPROACH_BOUNDS_K = (1e-3, 80.0)  # 蒸發／冷凝 approach |T_secondary,in − T_sat|
COLD_TANK_TRIAL_BOUNDS_K = (263.15, 323.15)
HOT_TANK_TRIAL_BOUNDS_K = (273.15, 368.15)


class TrialPointRejected(ValueError):
    """求解器試探點超出物理範圍（明確拒絕，不是物性或程式錯誤）。"""


def _check_trial_point(u: dict[str, float]) -> None:
    """檢查試探點是否有限且在物理範圍內。

參數：
    u: 未知數名稱 → 值。

引發：
    TrialPointRejected：非有限或超出範圍時。"""
    for name, value in u.items():
        if not math.isfinite(value):
            raise TrialPointRejected(f"試探點 {name} = {value!r} 非有限值")
    lo, hi = (math.log(b) for b in APPROACH_BOUNDS_K)
    for name in ("z_evap", "z_cond"):
        if not lo <= u[name] <= hi:
            raise TrialPointRejected(f"試探點 {name} {equals(u[name], 4)} 超出 approach 範圍 {plain(APPROACH_BOUNDS_K[0])}–{plain(APPROACH_BOUNDS_K[1])} K")
    for name, (lo_k, hi_k) in (("T_cold", COLD_TANK_TRIAL_BOUNDS_K), ("T_hot", HOT_TANK_TRIAL_BOUNDS_K)):
        if name in u and not lo_k <= u[name] <= hi_k:
            raise TrialPointRejected(f"試探點 {name} = {u[name] - 273.15:.3f} °C 超出範圍 {plain(lo_k - 273.15)}–{plain(hi_k - 273.15)} °C")


def _unknown_names(spec: SystemSpec) -> list[str]:
    """未知數名稱。"""
    names = ["z_evap", "z_cond"]
    if spec.mode == "whole_steady":
        names.append("T_cold")
        if spec.condenser_side == "water":
            names.append("T_hot")
    return names


def _validate(spec: SystemSpec) -> None:
    """檢查輸入閉合條件。"""
    if spec.mode not in ("quasi_steady", "whole_steady"):
        raise ValueError(f"模式不合法：{spec.mode}")
    if spec.condenser_side not in ("water", "air"):
        raise ValueError(f"排熱側不合法：{spec.condenser_side}")
    if spec.mode == "quasi_steady":
        if spec.cold_tank_k is None or spec.condenser_inlet_k is None:
            raise ValueError("準穩態需要固定的冰水桶溫度與冷凝側進口溫度。")
    else:
        if spec.condenser_side == "air" and spec.condenser_inlet_k is None:
            raise ValueError("整體穩態氣冷需要室外進風溫度。")
        if spec.condenser_side == "water" and (spec.hot_load_ua_w_k is None or spec.hot_load_sink_k is None):
            raise ValueError("整體穩態水冷需要熱水側負載（hot_load_ua_w_k 與 hot_load_sink_k）才能閉合；否則熱水桶無穩態。")
    for name in ("evaporator_ua_w_k", "chilled_water_flow_kg_s", "condenser_ua_w_k", "condenser_flow_kg_s", "frequency_hz"):
        value = getattr(spec, name)
        if not (math.isfinite(value) and value > 0):
            raise ValueError(f"{name} 必須為正有限值。")


def _evaluate(spec: SystemSpec, x: np.ndarray, properties: TracedPropertyProvider, trace: CalculationTrace) -> _Evaluation:
    """在未知數 x 下計算所有設備與殘差（寫入 trace；呼叫端決定是否抑制）。"""
    ev = _Evaluation()
    names = _unknown_names(spec)
    u = dict(zip(names, (float(v) for v in x)))
    _check_trial_point(u)
    t_cold = u.get("T_cold", spec.cold_tank_k)
    if spec.condenser_side == "water":
        t_cond_in = u.get("T_hot", spec.condenser_inlet_k)
    else:
        t_cond_in = spec.condenser_inlet_k
    assert t_cold is not None and t_cond_in is not None
    # 冰水路：桶 → 泵（泵熱）→ FCU → 蒸發器
    cp_w = spec.water_cp_j_kgk
    m_cw = spec.chilled_water_flow_kg_s
    t_after_pump = F.HX_TOUT.evaluate(trace, title="冰水泵出口溫度（泵熱進入水）", T_in=t_cold, Q=-spec.cold_pump_heat_w,
                                      m_w=m_cw, cp=cp_w)
    fcu = fcu_dry_coil(ua_w_k=spec.fcu.ua_w_k, air_flow_kg_s=spec.fcu.air_flow_kg_s, air_cp_j_kgk=spec.fcu.air_cp_j_kgk,
                       air_in_k=spec.fcu.air_in_k, air_dew_point_k=spec.fcu.air_dew_point_k, water_flow_kg_s=m_cw,
                       water_cp_j_kgk=cp_w, water_in_k=t_after_pump, trace=trace)
    t_evap_in = fcu.water_outlet_k
    te = t_evap_in - math.exp(u["z_evap"])
    tc = t_cond_in + math.exp(u["z_cond"])
    trace.add(CalculationStep(step_id="", kind=StepKind.NOTE, title="未知數還原",
                              purpose="Te = T_e,in − exp(z_evap)；Tc = T_c,in + exp(z_cond)",
                              outputs=[TracedValue("Te", te, "K"), TracedValue("Tc", tc, "K"),
                                       TracedValue("T_e,in", t_evap_in, "K"), TracedValue("T_c,in", t_cond_in, "K")]))
    side = refrigerant_side(
        properties, trace, fluid=spec.fluid, reference_state=spec.reference_state, compressor=spec.compressor,
        frequency_hz=spec.frequency_hz, superheat_k=spec.superheat_k, subcooling_k=spec.subcooling_k, evaporating_k=te,
        condensing_k=tc, evaporator_ua_w_k=spec.evaporator_ua_w_k, evaporator_flow_kg_s=m_cw, evaporator_cp_j_kgk=cp_w,
        evaporator_inlet_k=t_evap_in, condenser_ua_w_k=spec.condenser_ua_w_k, condenser_flow_kg_s=spec.condenser_flow_kg_s,
        condenser_cp_j_kgk=spec.condenser_cp_j_kgk, condenser_inlet_k=t_cond_in,
        condenser_medium="水" if spec.condenser_side == "water" else "空氣", freeze_warning_k=spec.freeze_warning_k)
    comp, cycle, evap, cond = side.compressor, side.cycle, side.evaporator, side.condenser
    qe_cycle, qc_cycle = side.cooling_w, side.heat_rejection_w
    ev.residuals["R_evap"] = qe_cycle - evap.heat_w
    ev.residuals["R_cond"] = qc_cycle - cond.heat_w
    q_amb_c = spec.cold_tank_ua_w_k * (spec.ambient_k - t_cold)
    if spec.mode == "whole_steady":
        ev.residuals["R_cold_tank"] = fcu.heat_w + spec.cold_pump_heat_w + q_amb_c - qe_cycle
    q_load_h = q_loss_h = None
    if spec.condenser_side == "water":
        q_loss_h = spec.hot_tank_ua_w_k * (t_cond_in - spec.ambient_k)
        if spec.hot_load_ua_w_k is not None and spec.hot_load_sink_k is not None:
            q_load_h = spec.hot_load_ua_w_k * (t_cond_in - spec.hot_load_sink_k)
        if spec.mode == "whole_steady":
            ev.residuals["R_hot_tank"] = qc_cycle + spec.hot_pump_heat_w - (q_load_h or 0.0) - q_loss_h
    ev.compressor, ev.cycle = comp, cycle
    ev.values.update({
        "Te_k": te, "Tc_k": tc, "T_cold_tank_k": t_cold, "T_cond_in_k": t_cond_in,
        "T_cw_after_pump_k": t_after_pump, "T_fcu_water_out_k": fcu.water_outlet_k, "T_evap_water_in_k": t_evap_in,
        "T_evap_water_out_k": evap.secondary_outlet_k, "T_cond_out_k": cond.secondary_outlet_k,
        "T_fcu_air_out_k": fcu.air_outlet_k,
        "m_r_kg_s": comp.mass_flow_kg_s, "Q_e_cycle_w": qe_cycle, "Q_c_cycle_w": qc_cycle, "Q_e_hx_w": evap.heat_w,
        "Q_c_hx_w": cond.heat_w, "W_r_w": comp.refrigerant_power_w, "P_comp_el_w": comp.electric_power_w,
        "Q_fcu_w": fcu.heat_w, "Q_cold_pump_heat_w": spec.cold_pump_heat_w, "Q_cold_tank_ambient_w": q_amb_c,
        "Q_hot_load_w": q_load_h if q_load_h is not None else math.nan,
        "Q_hot_tank_loss_w": q_loss_h if q_loss_h is not None else math.nan,
        "pressure_ratio": comp.pressure_ratio, "T_discharge_k": comp.discharge_temperature_k,
        "P_evap_pa": cycle.evaporating_pressure_pa, "P_cond_pa": cycle.condensing_pressure_pa,
        "eta_v": spec.compressor.eta_v, "frequency_hz": spec.frequency_hz,
        "q_e_j_kg": cycle.refrigerating_effect_j_kg, "w_r_j_kg": cycle.compressor_work_j_kg,
        "evap_effectiveness": evap.effectiveness, "cond_effectiveness": cond.effectiveness,
        "fcu_dry_coil_valid": 1.0 if fcu.dry_coil_valid else 0.0,
    })
    ev.warnings.extend([*comp.warnings, *evap.warnings, *cond.warnings, *fcu.warnings])
    return ev


def solve_operating_point(spec: SystemSpec, properties: TracedPropertyProvider, trace: CalculationTrace,
                          settings: SolverSettings = SolverSettings()) -> SystemResult:
    """求解設備共同運轉點並驗收（殘差、範圍、多初值一致性）。

參數：
    spec: 系統輸入。
    properties: 物性服務（trace 與本函式相同）。
    trace: 演算紀錄。
    settings: 數值設定。

回傳：
    SystemResult（失敗時 success=False 並保留原因，不輸出可信數值）。"""
    _validate(spec)
    names = _unknown_names(spec)
    label = {"quasi_steady": "固定邊界／準穩態設備運轉點", "whole_steady": "整體穩態（水桶能量殘差為零）"}[spec.mode]
    side = {"water": "水冷（板式冷凝器→熱水桶，示範拓樸）", "air": "氣冷（室外換熱器，示範拓樸）"}[spec.condenser_side]
    with trace.group(f"模型 B：{label}／{side}", "求解設備共同運轉點", unknowns=names):
        trace.note("自由度", f"未知數 {len(names)} 個：{', '.join(names)}；獨立方程 {len(names)} 個："
                   + ", ".join(["R_evap", "R_cond"] + (["R_cold_tank"] if "T_cold" in names else []) + (["R_hot_tank"] if "T_hot" in names else []))
                   + "。管路壓降未耦合（設備端口＝管路端口）。")
        evaluations: list[dict[str, Any]] = []

        def residual(x: np.ndarray) -> np.ndarray:
            """無因次殘差（失敗時回傳大殘差並記錄原因）。"""
            try:
                ev = _evaluate(spec, x, *_scratch(properties, trace))
                r = np.array([ev.residuals[k] for k in _residual_names(spec)]) / settings.heat_scale_w
                evaluations.append({"x": [float(v) for v in x], "residual_scaled": [float(v) for v in r], "error": None})
                return r
            except (ValueError, RuntimeError) as exc:
                evaluations.append({"x": [float(v) for v in x], "residual_scaled": None, "error": str(exc)})
                return np.full(len(names), 10.0)

        solutions: list[dict[str, Any]] = []
        for start in settings.starts:
            x0 = _initial_guess(start, names)
            begin = len(evaluations)
            sol = optimize.root(residual, x0, method="hybr", options={"xtol": settings.xtol})
            method = "scipy.optimize.root(hybr)"
            if not sol.success:
                ls = optimize.least_squares(residual, x0, xtol=1e-14, ftol=1e-14, gtol=1e-14)
                sol, method = ls, "scipy.optimize.least_squares(trf)"
            solutions.append({"start": list(start), "x0": [float(v) for v in x0], "method": method,
                              "success": bool(sol.success), "message": str(sol.message), "x": [float(v) for v in sol.x],
                              "nfev": int(getattr(sol, "nfev", len(evaluations) - begin)),
                              "evaluations": evaluations[begin:]})
        for s in solutions:
            s.update(_screen_candidate(spec, s, properties, trace, settings))
        good = [s for s in solutions if s["accepted"]]
        solver_data = {"unknowns": names, "scale_w": settings.heat_scale_w, "starts": solutions,
                       "note": "evaluations 為函數評估紀錄（含試探點），不是被接受的迭代步；hybr 不公開接受步序列；"
                               "SciPy success 只代表數值收斂，候選解另經物理驗收（accepted／reject_reason）"}
        if not good:
            reasons = "；".join(f"初值 {s['start']}：{s['reject_reason']}" for s in solutions)
            trace.add(_solver_step(names, solver_data, False, f"沒有候選解通過物理驗收（{reasons}）"), essential=True)
            return SystemResult(False, spec.mode, spec.condenser_side, f"求解失敗：沒有候選解通過物理驗收（{reasons}）",
                                solver=solver_data)
        best = min(good, key=lambda s: s["residual_norm"])
        spread = _solution_spread(good)
        trace.add(_solver_step(names, solver_data, True,
                               f"{sum(s['success'] for s in solutions)}/{len(solutions)} 個初值數值收斂，{len(good)} 個通過物理驗收；"
                               f"解間最大差 {spread}"), essential=True)
        with trace.group("代回最終解（完整演算）", "以收斂解重新計算全部設備與殘差"):
            ev = _evaluate(spec, np.array(best["x"]), properties, trace)
        scale = max(abs(ev.values["Q_c_cycle_w"]), abs(ev.values["Q_e_cycle_w"]))
        acceptance = max(settings.absolute_tolerance_w, settings.relative_tolerance * scale)
        checks: list[tuple[str, bool, str]] = []

        def check(title: str, ok: bool, detail: str) -> None:
            """記錄檢查。"""
            checks.append((title, ok, detail))
            trace.check(title, ok, detail)

        for key, value in ev.residuals.items():
            check(f"殘差 {key}", abs(value) <= acceptance,
                  f"|{key}| {equals(abs(value), 4)} W ≤ max({settings.absolute_tolerance_w} W, {plain(settings.relative_tolerance)} × {plain(scale, 6)} W) {equals(acceptance, 6)} W")
        v = ev.values
        check("Te < Tc", v["Te_k"] < v["Tc_k"], f"Te = {v['Te_k'] - 273.15:.4f} °C，Tc = {v['Tc_k'] - 273.15:.4f} °C")
        check("冷量與排熱為正", v["Q_e_cycle_w"] > 0 and v["Q_c_cycle_w"] > 0, "Q_e > 0、Q_c > 0")
        if len(good) >= 2:
            check("多初值解一致", spread["max_abs_K"] <= 1e-3,
                  f"通過驗收的候選解之間 Te/Tc/桶溫最大差 {plain(spread['max_abs_K'], 4)} K（{len(good)} 個）"
                  + ("" if spread["max_abs_K"] <= 1e-3 else "；可能存在多解"))
        else:
            single = "只有一組候選解通過物理驗收：無法以多初值確認解的唯一性（不宣稱多初值一致）"
            trace.note("多初值一致性", single, warnings=[single])
            ev.warnings.append(single)
        check("冰水桶溫度在模型範圍", 273.65 <= v["T_cold_tank_k"] <= 313.15, f"T_cold = {v['T_cold_tank_k'] - 273.15:.3f} °C（0.5–40 °C）")
        if spec.compressor.confirmed_frequency_hz is not None:
            lo, hi = spec.compressor.confirmed_frequency_hz
            trace.note("頻率範圍", f"{plain(spec.frequency_hz)} Hz {'在' if lo <= spec.frequency_hz <= hi else '不在'}已確認範圍 {plain(lo)}–{plain(hi)} Hz")
        # 冷媒循環能量帳（絕熱）
        r_cycle = F.CYC_RESID.evaluate(trace, title="冷媒循環能量殘差（絕熱邊界）", Q_c=v["Q_c_cycle_w"], Q_e=v["Q_e_cycle_w"], W=v["W_r_w"])
        check("冷媒循環能量守恆", abs(r_cycle) <= 1e-6 * scale, f"Q_c − Q_e − W_r {equals(r_cycle, 4)} W")
        tank_net = v["Q_fcu_w"] + spec.cold_pump_heat_w + v["Q_cold_tank_ambient_w"] - v["Q_e_cycle_w"]
        tank_rate = tank_net / (spec.tank_mass_kg * spec.water_cp_j_kgk)
        values: dict[str, float | None] = dict(v)
        values.update({"cold_tank_net_w": tank_net, "cold_tank_dTdt_K_per_h": tank_rate * 3600.0})
        if spec.mode == "quasi_steady":
            trace.note("準穩態聲明", f"冰水桶溫度為固定邊界；桶淨熱量 Q_FCU + Q_pump + Q_amb − Q_e {equals(tank_net, 6)} W，"
                       f"對應 dT/dt ≈ {plain(tank_rate * 3600, 4)} K/h（{plain(spec.tank_mass_kg)} kg）。這不是整體穩態。")
        if spec.condenser_side == "water":
            hot_net = v["Q_c_cycle_w"] + spec.hot_pump_heat_w - (0.0 if math.isnan(v["Q_hot_load_w"]) else v["Q_hot_load_w"]) - v["Q_hot_tank_loss_w"]
            values.update({"hot_tank_net_w": hot_net, "hot_tank_dTdt_K_per_h": hot_net / (spec.tank_mass_kg * spec.water_cp_j_kgk) * 3600.0})
        notes = _applicability(spec, v)
        for n in notes:
            trace.note("工程適用性", n, warnings=[n])
        cops = _cops(spec, values, trace, dry_coil_valid=bool(v["fcu_dry_coil_valid"]))
        ok = all(c[1] for c in checks)
        warnings = sorted(set(ev.warnings))
        if not ok:
            message = "數值收斂但未通過全部驗收（見檢查），結果不可視為可信"
        elif notes:
            message = "數值收斂並通過能量驗收，但超出模型適用範圍：結果僅為探索情境，未通過完整物理驗收"
        else:
            message = "數值收斂、通過能量驗收且在模型適用範圍內"
        message += f"；{label}（未經實機驗證）"
    return SystemResult(ok, spec.mode, spec.condenser_side, message,
                        unknowns={"Te_k": v["Te_k"], "Tc_k": v["Tc_k"], **({"T_cold_k": v["T_cold_tank_k"]} if "T_cold" in names else {}),
                                  **({"T_hot_k": v["T_cond_in_k"]} if "T_hot" in names else {})},
                        residuals_w=dict(ev.residuals), acceptance_w=acceptance, values=values, cops=tuple(cops),
                        checks=tuple(checks), warnings=tuple(warnings), solver=solver_data,
                        applicability="outside" if notes else "within", applicability_notes=tuple(notes))


def _applicability(spec: SystemSpec, v: dict[str, float]) -> list[str]:
    """工程適用性（與數值收斂分開）。

乾盤管條件：盤管表面最低溫度 ≥ 進風露點時不會結露。未建立表面溫度模型，採保守判斷：
以 FCU 進水溫度作為表面溫度下限，進水低於露點即視為可能結露（可能、不必然），乾盤管顯熱不是總冷房能力。

參數：
    spec: 系統輸入。
    v: 代回解的數值。
    ev: 代回解的評估。

回傳：
    超出適用範圍的說明（空清單表示在範圍內）。"""
    notes = []
    if not v["fcu_dry_coil_valid"]:
        notes.append(f"FCU 乾盤管適用範圍外：進水 {v['T_cw_after_pump_k'] - 273.15:.2f} °C 低於進風露點 "
                     f"{spec.fcu.air_dew_point_k - 273.15:.2f} °C，盤管可能結露（保守判斷；未建立盤管表面溫度模型）。"
                     "FCU 熱量只含顯熱，系統 COP 分子不是總冷房能力")
    if v["T_evap_water_out_k"] < spec.freeze_warning_k:
        notes.append(f"蒸發器出水 {v['T_evap_water_out_k'] - 273.15:.2f} °C 低於防凍警戒 {spec.freeze_warning_k - 273.15:.2f} °C")
    if spec.compressor.confirmed_frequency_hz is not None:
        lo, hi = spec.compressor.confirmed_frequency_hz
        if not lo <= spec.frequency_hz <= hi:
            notes.append(f"壓縮機頻率 {plain(spec.frequency_hz)} Hz 不在已確認範圍 {plain(lo)}–{plain(hi)} Hz")
    return notes


def _residual_names(spec: SystemSpec) -> list[str]:
    """殘差名稱（與未知數順序對應）。"""
    names = ["R_evap", "R_cond"]
    if spec.mode == "whole_steady":
        names.append("R_cold_tank")
        if spec.condenser_side == "water":
            names.append("R_hot_tank")
    return names


def _initial_guess(start: tuple[float, float, float, float], names: list[str]) -> np.ndarray:
    """初值：(蒸發 approach K, 冷凝 approach K, 冰水桶 °C, 熱水桶 °C)。"""
    guess = [math.log(start[0]), math.log(start[1])]
    if "T_cold" in names:
        guess.append(start[2] + 273.15)
    if "T_hot" in names:
        guess.append(start[3] + 273.15)
    return np.array(guess)


def _norm(r: np.ndarray) -> float:
    """殘差範數。"""
    return float(np.linalg.norm(r))


def _scratch(properties: TracedPropertyProvider, trace: CalculationTrace) -> tuple[TracedPropertyProvider, CalculationTrace]:
    """求解器試探點用的暫存 trace（不寫入正式演算書；試探點的未知數與殘差另記於 SOLVER 步驟資料）。"""
    scratch = NullTrace(f"{trace.trace_id}.iter")
    return properties.with_trace(scratch), scratch


def _screen_candidate(spec: SystemSpec, s: dict[str, Any], properties: TracedPropertyProvider, trace: CalculationTrace,
                      settings: SolverSettings) -> dict[str, Any]:
    """候選解的物理驗收（SciPy success 不等於有效工程解）。

參數：
    spec: 系統輸入。
    s: 候選解紀錄（start、success、x）。
    properties: 物性服務。
    trace: 演算紀錄（只用來建立暫存 trace）。
    settings: 數值設定。

回傳：
    accepted、reject_reason、residual_norm、temps、final_residuals_w。單一候選解失敗不影響其他候選解。"""
    out: dict[str, Any] = {"accepted": False, "reject_reason": "", "residual_norm": None, "temps": None, "final_residuals_w": None}
    if not s["success"]:
        out["reject_reason"] = f"數值未收斂（{s['message']}）"
        return out
    x = np.array(s["x"], dtype=float)
    if not np.all(np.isfinite(x)):
        out["reject_reason"] = "未知數非有限值"
        return out
    try:
        ev = _evaluate(spec, x, *_scratch(properties, trace))
    except (ValueError, RuntimeError) as exc:  # 試探點範圍、物性查詢或設備模型拒絕；只影響本候選解
        out["reject_reason"] = f"代回計算失敗：{type(exc).__name__}: {exc}"
        return out
    v = ev.values
    scale = max(abs(v["Q_c_cycle_w"]), abs(v["Q_e_cycle_w"]))
    acceptance = max(settings.absolute_tolerance_w, settings.relative_tolerance * scale)
    out["final_residuals_w"] = {k: float(r) for k, r in ev.residuals.items()}
    out["residual_norm"] = _norm(np.array(list(ev.residuals.values())) / settings.heat_scale_w)
    problems = [f"|{k}| {equals(abs(r), 4)} W > {plain(acceptance, 3)} W" for k, r in ev.residuals.items() if not abs(r) <= acceptance]
    if not v["Te_k"] < v["Tc_k"]:
        problems.append("Te ≥ Tc")
    if not (v["Q_e_cycle_w"] > 0 and v["Q_c_cycle_w"] > 0 and v["W_r_w"] > 0):
        problems.append("冷量、排熱或壓縮功不為正")
    if not 273.65 <= v["T_cold_tank_k"] <= 313.15:
        problems.append(f"冰水桶 {v['T_cold_tank_k'] - 273.15:.2f} °C 超出模型範圍 0.5–40 °C")
    out["temps"] = [v["Te_k"], v["Tc_k"], v["T_cold_tank_k"], v["T_cond_in_k"]]
    out["accepted"] = not problems
    out["reject_reason"] = "；".join(problems)
    return out


def _solution_spread(good: list[dict[str, Any]]) -> dict[str, float]:
    """通過驗收的候選解之間 Te、Tc、桶溫的最大差（K）；只有一組時 max_abs_K 為 0、count 為 1（不代表已證實一致）。"""
    arr = np.array([s["temps"] for s in good])
    return {"max_abs_K": float(np.max(arr.max(axis=0) - arr.min(axis=0))) if len(good) > 1 else 0.0, "count": len(good)}


def _solver_step(names: list[str], data: dict[str, Any], success: bool, summary: str) -> CalculationStep:
    """求解器摘要步驟。"""
    return CalculationStep(
        step_id="", kind=StepKind.SOLVER, title="非線性求解（SciPy）", purpose=summary,
        equation_text="R(x) / Q_scale = 0；x = [" + ", ".join(names) + "]",
        data={**data, "success": success},
        assumptions=["殘差以熱量尺度無因次化", "Te、Tc 以 approach 的對數為未知數，確保溫度方向合理"],
        references=["SciPy optimize.root（MINPACK hybrd）、least_squares（TRF）"],
        warnings=[] if success else [summary],
    )


def _cops(spec: SystemSpec, v: dict[str, float | None], trace: CalculationTrace, *, dry_coil_valid: bool = True) -> list[CopResult]:
    """各邊界 COP（主機、系統、循環、雙效口徑獨立）。"""
    qe = float(v["Q_e_cycle_w"])  # type: ignore[arg-type]
    results = [
        compute_cop("循環", numerator_label="Q_e,cycle（冷媒側冷量）", numerator_w=qe,
                    terms=[PowerTerm("W_r 冷媒側壓縮功", v["W_r_w"], "壓縮機模型")], trace=trace),
    ]
    unit_terms = [PowerTerm("P_comp 壓縮機電功率（含驅動）", v["P_comp_el_w"], "W_r/η_em")]
    if spec.condenser_side == "air":
        unit_terms.append(PowerTerm("P_fan,out 室外風機", spec.outdoor_fan_power_w, "原廠資料未取得" if spec.outdoor_fan_power_w is None else "參數"))
    results.append(compute_cop("主機", numerator_label="Q_e,cycle（蒸發器冷量）", numerator_w=qe, terms=unit_terms, trace=trace))
    sys_terms = [*unit_terms,
                 PowerTerm("P_pump,c 冰水泵", spec.cold_pump_power_w, "視在功率 × 假設 PF"),
                 PowerTerm("P_fan,FCU FCU 風機", spec.fcu.fan_power_w, "參數")]
    if spec.condenser_side == "water":
        sys_terms.append(PowerTerm("P_pump,h 熱水泵", spec.hot_pump_power_w, "視在功率 × 假設 PF"))
    # None = 未知（列入缺失項）；0.0 = 明確設定為零（列入分母並在說明揭露）；兩者不可混為一談
    sys_terms.append(PowerTerm("P_other 其他用電", spec.other_power_w,
                               "未知" if spec.other_power_w is None else ("明確設定為 0（研究情境）" if spec.other_power_w == 0.0 else "參數")))
    q_fcu = float(v["Q_fcu_w"])  # type: ignore[arg-type]
    fcu_label = "Q_FCU（僅 FCU 乾盤管顯熱，不含潛熱" + ("" if dry_coil_valid else "；乾盤管適用範圍外，非總冷房能力") + "）"
    results.append(compute_cop("系統", numerator_label=fcu_label, numerator_w=q_fcu, terms=sys_terms, trace=trace,
                               proxy_numerator=not dry_coil_valid))
    heat_useful = None
    if spec.condenser_side == "water" and v.get("Q_hot_load_w") is not None and not math.isnan(float(v["Q_hot_load_w"])):  # type: ignore[arg-type]
        heat_useful = float(v["Q_hot_load_w"])  # type: ignore[arg-type]
    results.append(dual_effect_cop(cooling_useful_w=q_fcu, heating_useful_w=heat_useful, terms=sys_terms, trace=trace,
                                   proxy_numerator=not dry_coil_valid))
    return results


def with_spec(spec: SystemSpec, **changes: Any) -> SystemSpec:
    """回傳修改部分欄位的 spec（敏感度用）。

參數：
    spec: 原 spec。
    changes: 欄位修改。

回傳：
    新 spec。"""
    return replace(spec, **changes)
