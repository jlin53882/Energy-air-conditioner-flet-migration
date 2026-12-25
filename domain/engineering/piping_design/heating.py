"""暖房循環與管路：室內機是冷凝器、室外機是蒸發器，節流在室外機。

狀態點：1 壓縮機入口（≡ 室外蒸發器出口）、2 壓縮機出口（粗管入口）、3 室內機入口（粗管出口）、
4 室內機出口（細管入口）、5 膨脹閥入口（細管出口）、6 膨脹閥出口（≡ 室外蒸發器入口）。

已知 P₁ = P_e、P₃ = P₄ = P_c、狀態 1 與 4；h₃ = h₂ − gZ、h₅ = h₄ + gZ（Z 為室內機高出室外機的高差）。
排氣壓力 P₂ 要剛好讓粗管出口等於 P_c：P₂ 決定 h₂ 與 ṁ = Qh/(h₃ − h₄)，再由室外往室內推進，
P₃ 隨 P₂ 遞增，因此以上下界夾住的割線法求解。流量隨粗管改變，細管須逐組計算。
不含除霜、四通閥與機內短管壓降、風側與熱交換能力。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from domain.refrigeration.states import StateQueryError

from .catalog import SIZE_IDS, resolve_size
from .common import (
    GRAVITY, HEATING_LIQUID_ROLE, HOT_GAS_ROLE, DataMissing, FailureCode, PipingDesignInputError,
)
from .cycle import CycleAssemblyError
from .inputs import HeatingDuty, StudyConditions
from .marching import march_line
from .properties import FluidModel
from .results import (
    CombinationKey, InvalidCombination, InvalidPhysicalState, LineEvent, LineResult, LineSolution, SolverFailure,
    StatePoint,
)

LABELS = {
    "1": "壓縮機吸氣（室外蒸發器出口）", "2": "壓縮機排氣（粗管入口）", "3": "室內機入口（粗管出口）",
    "4": "室內機出口（細管入口）", "5": "膨脹閥入口（細管出口）", "6": "膨脹閥出口（室外蒸發器入口）",
}
PSI_PA = 6894.757293168
REFERENCE_HOT_GAS_DP_PA = 10 * PSI_PA
"""熱氣管壓降的提醒值：Copeland AE-104 第 18 節稱 10 psi 以內對性能影響不大。只提醒，不淘汰。"""
REFERENCE_HOT_GAS_VELOCITY_M_S = 3000 * 0.00508
"""熱氣管流速的噪音提醒值：同一文件稱 3000 ft/min 以上可能有噪音。只提醒，不淘汰。"""
MARCH_SEGMENTS = 20
"""暖房兩管都是性質變化平緩的單相流，20 段與 200 段的壓降差在 0.01% 以內；粗管要迭代，段數直接決定等待時間。"""
PRESSURE_TOLERANCE = 1e-9
"""粗管出口壓力對 P_c 的相對收斂容差。"""
MAX_ITERATIONS = 80
RAISE_FACTOR = 1.15
"""粗管算到一半就沒有壓力時，排氣壓力每次提高的倍數。"""


@dataclass(frozen=True)
class HeatingBoundary:
    """與管徑無關的暖房狀態。"""

    evaporating_pressure_pa: float
    condensing_pressure_pa: float
    state1: StatePoint
    state4: StatePoint
    net_height_m: float


@dataclass(frozen=True)
class HeatingPerformance:
    """暖房性能（SI）。"""

    mass_flow_kg_s: float
    heating_capacity_w: float
    compressor_power_w: float
    outdoor_heat_w: float
    """室外蒸發器吸熱。"""
    cop: float
    energy_balance_residual_w: float
    """Qh − 吸熱 − 壓縮功；粗管與細管的高差項互相抵銷，應為 0。"""


@dataclass(frozen=True)
class HeatingCycle:
    """六個狀態點與性能。"""

    states: dict[str, StatePoint]
    performance: HeatingPerformance


@dataclass(frozen=True)
class HeatingCombination:
    """兩管全程有效的暖房組合。"""

    key: CombinationKey
    liquid: LineSolution
    gas: LineSolution
    cycle: HeatingCycle
    delta_cop_percent: float
    extra_power_w: float
    """比無管路基準多出的壓縮功。"""


HeatingCombinationResult = HeatingCombination | InvalidCombination


@dataclass(frozen=True)
class HeatingStudy:
    """暖房的完整結果；``combinations`` 的鍵與冷房相同（細管 ID、粗管 ID）。"""

    duty: HeatingDuty
    boundary: HeatingBoundary
    baseline: HeatingCycle
    gas_lines: dict[str, LineResult]
    combinations: dict[tuple[str, str], HeatingCombinationResult]


def _point(key: str, state, source: str, coincides: str = "") -> StatePoint:
    quality = float(state["Q"])
    return StatePoint(key, LABELS[key], float(state["P"]), float(state["T"]), float(state["H"]), float(state["S"]),
                      float(state["D"]), quality if 0.0 <= quality <= 1.0 else None, str(state.get("phase", "")), source, coincides)


def solve_heating_boundary(model: FluidModel, conditions: StudyConditions, duty: HeatingDuty) -> HeatingBoundary:
    """求狀態 1、4。

引發：
    PipingDesignInputError：工況超出物性適用範圍時。"""
    try:
        evap = model.state([("T", duty.evaporating_temperature_k), ("Q", 1.0)], "暖房蒸發飽和狀態")
        cond = model.state([("T", duty.condensing_temperature_k), ("Q", 0.0)], "暖房冷凝飽和狀態")
        p_e, p_c = float(evap["P"]), float(cond["P"])
        s1 = evap if duty.superheat_k == 0 else model.state(
            [("P", p_e), ("T", duty.evaporating_temperature_k + duty.superheat_k)], "暖房壓縮機入口")
        s4 = cond if duty.subcooling_k == 0 else model.state(
            [("P", p_c), ("T", duty.condensing_temperature_k - duty.subcooling_k)], "暖房室內機出口")
    except (StateQueryError, RuntimeError, ValueError) as error:
        raise PipingDesignInputError(f"無法計算暖房 Te、Tc 的物性（可能超出 {model.fluid} 的適用範圍）：{error}") from error
    return HeatingBoundary(p_e, p_c, _point("1", s1, "輸入：P_e、T_e + SH"), _point("4", s4, "輸入：P_c、T_c − SC"),
                           conditions.net_height_m)


def _discharge(model: FluidModel, boundary: HeatingBoundary, efficiency: float, p2_pa: float):
    """排氣壓力 → 排氣狀態。"""
    h1 = boundary.state1.enthalpy_j_kg
    ideal = model.state([("P", p2_pa), ("S", boundary.state1.entropy_j_kg_k)], "暖房等熵壓縮出口")
    if efficiency == 1:
        return ideal
    return model.state([("P", p2_pa), ("H", h1 + (float(ideal["H"]) - h1) / efficiency)], "暖房壓縮機出口")


def _mass_flow(boundary: HeatingBoundary, duty: HeatingDuty, h2: float) -> float:
    effect = h2 - GRAVITY * boundary.net_height_m - boundary.state4.enthalpy_j_kg
    if effect <= 0:
        raise CycleAssemblyError(FailureCode.NUMERICAL_FAILURE, "室內機沒有放熱，暖房循環無效。")
    return duty.capacity_w / effect


def solve_hot_gas(model: FluidModel, size_id: str, conditions: StudyConditions, duty: HeatingDuty,
                  boundary: HeatingBoundary, should_cancel: Callable[[], None] | None = None) -> LineResult:
    """求排氣壓力，使粗管出口剛好是室內機冷凝壓力。

回傳：
    LineSolution（入口即狀態 2）；內徑未核對為 DataMissing；無解為 LineEvent 子類別。"""
    tube = resolve_size(size_id)
    if isinstance(tube, DataMissing):
        return tube
    target = boundary.condensing_pressure_pa
    pressure, previous = target, None
    low = high = None
    ceiling: LineEvent | None = None  # 上界是哪一種失敗；None 表示上界是一次有效試算
    for _ in range(MAX_ITERATIONS):
        following = None
        try:
            h2 = float(_discharge(model, boundary, conditions.isentropic_efficiency, pressure)["H"])
            line = march_line(model, HOT_GAS_ROLE, tube, conditions, _mass_flow(boundary, duty, h2), pressure, h2, should_cancel)
        except CycleAssemblyError as error:
            return SolverFailure(HOT_GAS_ROLE, tube, error.code, 0.0, pressure, None, None, str(error))
        except (StateQueryError, RuntimeError, ValueError) as error:
            line = SolverFailure(HOT_GAS_ROLE, tube, FailureCode.PROPERTY_OUT_OF_RANGE, 0.0, pressure, None, None, str(error))
        if isinstance(line, LineEvent):
            wet = line.code == FailureCode.SUCTION_NOT_VAPOR
            if line.position_m <= 0 or (wet and previous is not None):
                high, ceiling = pressure, line  # 排氣一出口就凝結或超出物性範圍：壓力再高也沒有用
            else:
                low = pressure  # 壓力在途中用完：排氣壓力還不夠
        else:
            gap = line.outlet_pressure_pa - target
            if abs(gap) <= PRESSURE_TOLERANCE * target:
                return line
            if gap < 0:
                low = pressure
            else:
                high, ceiling = pressure, None
            slope = 1.0 if previous is None else (gap - previous[1]) / (pressure - previous[0])
            previous = (pressure, gap)
            following = pressure - gap / slope if slope > 0 else None
        if low is not None and high is not None:
            if high - low <= PRESSURE_TOLERANCE * target:
                break
            if following is None or not low < following < high:
                following = (low + high) / 2.0
        elif following is None:
            following = pressure * RAISE_FACTOR if high is None else pressure / RAISE_FACTOR
        pressure = following
    if ceiling is None:
        return SolverFailure(HOT_GAS_ROLE, tube, FailureCode.NUMERICAL_FAILURE, 0.0, pressure, None, None, "排氣壓力的試算沒有收斂。")
    if ceiling.code == FailureCode.SUCTION_NOT_VAPOR:
        return replace(ceiling, message="維持此暖房能力所需的排氣壓力下，壓縮機出口的冷媒已開始凝結，不是單相熱氣。")
    return SolverFailure(HOT_GAS_ROLE, tube, ceiling.code, 0.0, pressure, None, None,
                         "熱氣管壓降過大：要維持此暖房能力，排氣壓力須超出此冷媒可計算的範圍。")


def assemble(model: FluidModel, conditions: StudyConditions, duty: HeatingDuty, boundary: HeatingBoundary,
             p2_pa: float, p5_pa: float) -> HeatingCycle:
    """以排氣壓力與膨脹閥入口壓力組成六狀態點循環。

引發：
    CycleAssemblyError：膨脹閥沒有壓差可用，或物性無法計算時。"""
    if p5_pa <= boundary.evaporating_pressure_pa:
        raise CycleAssemblyError(FailureCode.INVALID_EXPANSION_PRESSURE, "膨脹閥入口壓力不高於室外蒸發壓力，無法節流。")
    lift = GRAVITY * boundary.net_height_m
    h1, h4 = boundary.state1.enthalpy_j_kg, boundary.state4.enthalpy_j_kg
    h5 = h4 + lift
    try:
        s2 = _discharge(model, boundary, conditions.isentropic_efficiency, p2_pa)
        h2 = float(s2["H"])
        s3 = s2 if p2_pa == boundary.condensing_pressure_pa and lift == 0 else model.state(
            [("P", boundary.condensing_pressure_pa), ("H", h2 - lift)], "暖房室內機入口")
        s5 = model.state([("P", p5_pa), ("H", h5)], "暖房膨脹閥入口")
        s6 = model.state([("P", boundary.evaporating_pressure_pa), ("H", h5)], "暖房膨脹閥出口")
    except (StateQueryError, RuntimeError, ValueError) as error:
        raise CycleAssemblyError(FailureCode.PROPERTY_OUT_OF_RANGE, f"無法完成暖房循環物性：{error}") from error
    if h2 <= h1:
        raise CycleAssemblyError(FailureCode.NUMERICAL_FAILURE, "壓縮功不為正，暖房循環無效。")
    if h1 <= h5:
        raise CycleAssemblyError(FailureCode.NUMERICAL_FAILURE, "室外機沒有吸熱（節流前比焓不低於壓縮機入口），暖房循環無效。")
    flow = _mass_flow(boundary, duty, h2)
    heating, power, absorbed = flow * (h2 - lift - h4), flow * (h2 - h1), flow * (h1 - h5)
    states = {
        "1": boundary.state1, "2": _point("2", s2, "由粗管推進求得 P₂；等熵效率"),
        "3": _point("3", s3, "P_c、h₃ = h₂ − gZ"), "4": boundary.state4,
        "5": _point("5", s5, "細管推進：h₅ = h₄ + gZ、P₅"), "6": _point("6", s6, "P_e、h₆ = h₅（等焓節流）"),
    }
    return HeatingCycle(states, HeatingPerformance(flow, heating, power, absorbed, heating / power, heating - absorbed - power))


def _combine(model: FluidModel, conditions: StudyConditions, duty: HeatingDuty, boundary: HeatingBoundary,
             baseline: HeatingCycle, key: CombinationKey, gas: LineResult,
             should_cancel: Callable[[], None] | None) -> HeatingCombinationResult:
    if not isinstance(gas, LineSolution):
        return InvalidCombination(key, HOT_GAS_ROLE, gas)
    tube = resolve_size(key.liquid_size_id)
    if isinstance(tube, DataMissing):
        return InvalidCombination(key, HEATING_LIQUID_ROLE, tube)
    liquid = march_line(model, HEATING_LIQUID_ROLE, tube, conditions, gas.mass_flow_kg_s, boundary.condensing_pressure_pa,
                        boundary.state4.enthalpy_j_kg, should_cancel)
    if not isinstance(liquid, LineSolution):
        return InvalidCombination(key, HEATING_LIQUID_ROLE, liquid)
    try:
        cycle = assemble(model, conditions, duty, boundary, gas.inlet_pressure_pa, liquid.outlet_pressure_pa)
    except CycleAssemblyError as error:
        kind = InvalidPhysicalState if error.code == FailureCode.INVALID_EXPANSION_PRESSURE else SolverFailure
        return InvalidCombination(key, HEATING_LIQUID_ROLE, kind(
            HEATING_LIQUID_ROLE, tube, error.code, liquid.profile[-1].position_m, liquid.outlet_pressure_pa,
            liquid.outlet_enthalpy_j_kg, liquid.outlet_margin_k, str(error)))
    base = baseline.performance
    return HeatingCombination(key, liquid, gas, cycle, (cycle.performance.cop / base.cop - 1) * 100.0,
                              cycle.performance.compressor_power_w - base.compressor_power_w)


def solve_heating(model: FluidModel, conditions: StudyConditions,
                  should_cancel: Callable[[], None] | None = None) -> HeatingStudy:
    """25 組管徑的暖房循環。

引發：
    PipingDesignInputError：沒有暖房工況，或工況不合理時。"""
    duty = conditions.heating
    if duty is None:
        raise PipingDesignInputError("沒有暖房工況")
    boundary = solve_heating_boundary(model, conditions, duty)
    conditions = replace(conditions, segments=min(conditions.segments, max(MARCH_SEGMENTS, 2 * len(conditions.route))))
    flat = replace(boundary, net_height_m=0.0)
    try:
        baseline = assemble(model, conditions, duty, flat, boundary.condensing_pressure_pa, boundary.condensing_pressure_pa)
    except CycleAssemblyError as error:
        raise PipingDesignInputError(f"暖房工況無法形成有效循環：{error}") from error
    gas_lines = {sid: solve_hot_gas(model, sid, conditions, duty, boundary, should_cancel) for sid in SIZE_IDS}
    combinations = {
        (liquid_id, gas_id): _combine(model, conditions, duty, boundary, baseline, CombinationKey(liquid_id, gas_id),
                                      gas_lines[gas_id], should_cancel)
        for liquid_id in SIZE_IDS for gas_id in SIZE_IDS
    }
    return HeatingStudy(duty, boundary, baseline, gas_lines, combinations)


def hot_gas_notices(line: LineSolution) -> tuple[str, ...]:
    """熱氣管只提醒、不淘汰的條件（以摩擦壓降與最高流速判斷）。"""
    notices = []
    if line.dp_friction_with_elbows_pa > REFERENCE_HOT_GAS_DP_PA:
        notices.append("壓降偏大")
    if line.max_velocity_m_s > REFERENCE_HOT_GAS_VELOCITY_M_S:
        notices.append("流速偏高")
    return tuple(notices)
