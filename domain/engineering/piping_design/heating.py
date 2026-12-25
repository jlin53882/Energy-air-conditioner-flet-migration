"""暖房循環與管路：室內機是冷凝器、室外機是蒸發器，節流在室外機。

狀態點：1 壓縮機入口（≡ 室外蒸發器出口）、2 壓縮機出口（粗管入口）、3 室內機入口（粗管出口）、
4 室內機出口（細管入口）、5 膨脹閥入口（細管出口）、6 膨脹閥出口（≡ 室外蒸發器入口）。

已知 P₁ = P_e、P₃ = P₄ = P_c、狀態 1 與 4；h₃ = h₂ − gZ、h₅ = h₄ + gZ（Z 為室內機高出室外機的高差）。
排氣壓力 P₂ 要剛好讓粗管出口等於 P_c：P₂ 決定 h₂ 與 ṁ = Qh/(h₃ − h₄)，再由室外往室內推進，
P₃ 隨 P₂ 遞增；先用割線法，不成功時逐段檢查能維持單相的 P₂ 範圍。流量隨粗管改變，細管須逐組計算。
不含除霜、四通閥與機內短管壓降、風側與熱交換能力。
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, replace

from domain.refrigeration.states import StateQueryError

from .catalog import SIZE_IDS, resolve_size
from .common import (
    GRAVITY, HEATING_LIQUID_ROLE, HOT_GAS_ROLE, DataMissing, FailureCode, PipingDesignInputError,
)
from .cycle import CycleAssemblyError
from .geometry import build_subsegments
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
"""暖房兩管都是性質變化平緩的單相流，20 段與 200 段的壓降差在 0.01% 以內；粗管要迭代，段數直接決定等待時間。
集中的局部損失由推進器另外細分。"""
PRESSURE_TOLERANCE = 1e-9
"""粗管出口壓力對 P_c 的相對收斂容差。"""
EDGE_TOLERANCE = 1e-13
MAX_ITERATIONS = 80
SECANT_ITERATIONS = 12
SCAN_START, SCAN_STEP, SCAN_LIMIT = 0.9, 1.02, 400
"""可行區間掃描：由 P_c 的 0.9 倍起每次提高 2%，直到超出物性範圍。"""
GAP_SAMPLES, GAP_STEP = 16, 1.05
"""每段可行區間先取樣的點數上限，以及窄區間相鄰取樣點的壓力比。"""
EDGE_ITERATIONS = 40
WET_TEXT = "維持此暖房能力所需的排氣壓力下，冷媒已開始凝結，不是單相熱氣。"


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


def _golden_peak(function: Callable[[float], float], low: float, high: float) -> float:
    """單峰函數在區間內最大值的位置（黃金分割）。"""
    ratio = (math.sqrt(5.0) - 1.0) / 2.0
    for _ in range(EDGE_ITERATIONS):
        a, b = high - ratio * (high - low), low + ratio * (high - low)
        low, high = (a, high) if function(a) < function(b) else (low, b)
    return (low + high) / 2.0


class DryRange:
    """排氣壓力的可行區間：整條粗管都能維持單相熱氣的 P₂ 範圍，與管徑無關。

    入口要單相；之後比焓只隨高差略變，壓力由 P₂ 降到 P_c，所以 h₂ 加上沿途最大下降量帶來的焓增，
    不得低於這段壓力內最高的飽和氣焓。這是必要條件，邊緣是否真的可行由實際推進判定。
    可行範圍隨冷媒而異，可能只有一小段、只在高壓側，或分成幾段，所以先掃描再逐段求解。"""

    def __init__(self, model: FluidModel, boundary: HeatingBoundary, conditions: StudyConditions) -> None:
        self.model, self.boundary, self.efficiency = model, boundary, conditions.isentropic_efficiency
        parts = build_subsegments(HOT_GAS_ROLE, conditions)
        self._gain = GRAVITY * max(0.0, parts[0].elevation_in_m - min(p.elevation_out_m for p in parts))
        self._intervals: tuple[tuple[float, float, bool], ...] | None = None
        self._dew_peak_pa: float | None = None

    def _dew(self, pressure: float) -> float:
        return self.model.saturation(pressure).h_vapor_j_kg

    def _highest_dew(self, a: float, b: float) -> float:
        """兩壓力之間最高的飽和氣焓。飽和氣焓隨壓力先升後降，只有一個峰。"""
        if self._dew_peak_pa is None:
            low = high = self.boundary.condensing_pressure_pa * SCAN_START
            try:
                while self._dew(high * SCAN_STEP) > self._dew(high):
                    low, high = high, high * SCAN_STEP
                high *= SCAN_STEP
            except (StateQueryError, RuntimeError, ValueError):
                pass
            self._dew_peak_pa = _golden_peak(self._dew, low, high)
        low, high = min(a, b), max(a, b)
        return self._dew(min(max(self._dew_peak_pa, low), high))

    def margin(self, pressure: float) -> float:
        """單相裕度（J/kg）；超出物性範圍時為 NaN。"""
        try:
            h2 = float(_discharge(self.model, self.boundary, self.efficiency, pressure)["H"])
            return min(h2 - self._dew(pressure),
                       h2 + self._gain - self._highest_dew(self.boundary.condensing_pressure_pa, pressure))
        except (StateQueryError, RuntimeError, ValueError):
            return math.nan

    def _edge(self, dry: float, wet: float) -> float:
        """可行與不可行之間的邊界，取可行側。"""
        for _ in range(EDGE_ITERATIONS):
            middle = (dry + wet) / 2.0
            if self.margin(middle) >= 0:
                dry = middle
            else:
                wet = middle
        return dry

    def intervals(self) -> tuple[tuple[float, float, bool], ...]:
        """由低到高的 (下限, 上限, 上限是否因凝結而止)。"""
        if self._intervals is None:
            grid, pressure = [], self.boundary.condensing_pressure_pa * SCAN_START
            while len(grid) < SCAN_LIMIT:
                margin = self.margin(pressure)
                if math.isnan(margin) and pressure > self.boundary.condensing_pressure_pa:
                    break
                grid.append((pressure, margin))
                pressure *= SCAN_STEP
            end = pressure
            points = []
            for k, (p, margin) in enumerate(grid):
                points.append((p, margin))
                if 0 < k < len(grid) - 1 and margin < 0 and margin >= grid[k - 1][1] and margin >= grid[k + 1][1]:
                    top = _golden_peak(self.margin, grid[k - 1][0], grid[k + 1][0])
                    if self.margin(top) >= 0:
                        points.append((top, self.margin(top)))
            points.sort()
            found, start = [], None
            for k, (p, margin) in enumerate(points):
                if margin >= 0 and start is None:
                    start = p if k == 0 else self._edge(p, points[k - 1][0])
                elif not margin >= 0 and start is not None:
                    found.append((start, self._edge(points[k - 1][0], p), True))
                    start = None
            if start is not None:
                found.append((start, self._edge(points[-1][0], end), False))
            self._intervals = tuple(found)
        return self._intervals


def solve_hot_gas(model: FluidModel, size_id: str, conditions: StudyConditions, duty: HeatingDuty,
                  boundary: HeatingBoundary, should_cancel: Callable[[], None] | None = None,
                  dry: DryRange | None = None) -> LineResult:
    """求排氣壓力，使粗管出口剛好是室內機冷凝壓力。

先由 P_c 起以割線法求解；不成功時才掃描可行區間，由低壓往高壓逐段夾根，確定沒有解才回報失敗。

參數：
    dry: 各管徑共用的可行區間；None 時自行建立。

回傳：
    LineSolution（入口即狀態 2）；內徑未核對為 DataMissing；無解為 LineEvent 子類別。"""
    tube = resolve_size(size_id)
    if isinstance(tube, DataMissing):
        return tube
    target = boundary.condensing_pressure_pa

    def march(pressure: float) -> LineSolution | LineEvent:
        try:
            h2 = float(_discharge(model, boundary, conditions.isentropic_efficiency, pressure)["H"])
            return march_line(model, HOT_GAS_ROLE, tube, conditions, _mass_flow(boundary, duty, h2), pressure, h2, should_cancel)
        except CycleAssemblyError as error:
            return SolverFailure(HOT_GAS_ROLE, tube, error.code, 0.0, pressure, None, None, str(error))
        except (StateQueryError, RuntimeError, ValueError) as error:
            return SolverFailure(HOT_GAS_ROLE, tube, FailureCode.PROPERTY_OUT_OF_RANGE, 0.0, pressure, None, None, str(error))

    pressure, previous = target, None
    for _ in range(SECANT_ITERATIONS):
        line = march(pressure)
        if isinstance(line, LineEvent):
            break
        gap = line.outlet_pressure_pa - target
        if abs(gap) <= PRESSURE_TOLERANCE * target:
            return line
        slope = 1.0 if previous is None else (gap - previous[1]) / (pressure - previous[0])
        if not slope > 0:
            break
        previous = (pressure, gap)
        pressure -= gap / slope

    dry = dry or DryRange(model, boundary, conditions)
    failure: LineEvent | None = None
    for low, high, wet_above in dry.intervals():
        found = _bracketed(march, dry, low, high, target)
        if isinstance(found, LineSolution):
            return found
        if found is not None:
            failure = failure or found
        elif wet_above:
            failure = failure or SolverFailure(
                HOT_GAS_ROLE, tube, FailureCode.SUCTION_NOT_VAPOR, 0.0, high, None, None, WET_TEXT)
        else:
            failure = failure or SolverFailure(
                HOT_GAS_ROLE, tube, FailureCode.PROPERTY_OUT_OF_RANGE, 0.0, high, None, None,
                "熱氣管壓降過大：要維持此暖房能力，排氣壓力須超出此冷媒可計算的範圍。")
    return failure or SolverFailure(HOT_GAS_ROLE, tube, FailureCode.SUCTION_NOT_VAPOR, 0.0, target, None, None, WET_TEXT)


def _bracketed(march: Callable[[float], LineSolution | LineEvent], dry: DryRange, low: float, high: float,
               target: float) -> LineSolution | LineEvent | None:
    """在一段可行區間內找最低的解：先由低往高取樣，粗管出口壓力首次夠高時，再與前一點夾根。

出口壓力接近臨界壓力時可能反轉，所以不能只看區間兩端。

回傳：
    解；物性或數值失敗時為該事件；整段區間的壓力都不夠時為 None。"""
    failure: LineEvent | None = None

    def gap_at(pressure: float) -> tuple[float | None, LineSolution | LineEvent]:
        """(出口壓力差, 結果)；不能判斷時差為 None。"""
        nonlocal failure
        line = march(pressure)
        if isinstance(line, LineSolution):
            return line.outlet_pressure_pa - target, line
        if line.code == FailureCode.NONPOSITIVE_PRESSURE:
            return -target, line
        if line.code == FailureCode.SUCTION_NOT_VAPOR:
            return None, line
        if line.position_m > 0:
            return -target, line  # 壓力在途中降到物性範圍以下，也是排氣壓力不夠
        failure = failure or line
        return None, line

    a, gap_a, short = low, None, False
    count = min(GAP_SAMPLES - 1, 2 + int(math.log(high / low) / math.log(GAP_STEP)))
    for k in range(count + 1):
        b = high if k == count else low * (high / low) ** (k / count)
        gap_b, line = gap_at(b)
        if gap_b is not None and gap_b >= 0:
            break
        short = short or gap_b is not None
        a, gap_a = b, gap_b
    else:
        return None if short else failure or line
    for count in range(MAX_ITERATIONS):
        if gap_b <= PRESSURE_TOLERANCE * target and isinstance(line, LineSolution):
            return line
        if b - a <= EDGE_TOLERANCE * target:
            break
        middle = (a + b) / 2.0
        if gap_a is not None and count % 3 != 2:  # 定期對半，避免一側遲遲不動
            middle = min(max(a - gap_a * (b - a) / (gap_b - gap_a), a + 1e-3 * (b - a)), b - 1e-3 * (b - a))
        gap, trial = gap_at(middle)
        if gap is None or gap < 0:
            if gap is not None and -gap <= PRESSURE_TOLERANCE * target and isinstance(trial, LineSolution):
                return trial
            a, gap_a = middle, gap  # 凝結只發生在低壓側的邊緣，同樣往高壓收
        else:
            b, gap_b, line = middle, gap, trial
    if failure is not None:
        return failure
    code, text = ((FailureCode.SUCTION_NOT_VAPOR, WET_TEXT) if gap_a is None
                  else (FailureCode.NUMERICAL_FAILURE, "排氣壓力的試算沒有收斂。"))
    return SolverFailure(HOT_GAS_ROLE, line.tube, code, 0.0, b, None, None, text)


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
    dry = DryRange(model, boundary, conditions)
    gas_lines = {sid: solve_hot_gas(model, sid, conditions, duty, boundary, should_cancel, dry) for sid in SIZE_IDS}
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
