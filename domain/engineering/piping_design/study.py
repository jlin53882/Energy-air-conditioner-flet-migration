"""研究求解：邊界 → 基準 → 液管 5 條與吸氣管 5 條各推進一次 → 25 組組合（無外層迭代）。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from math import isfinite

from domain.refrigeration.states import StateQueryError

from .catalog import SIZE_IDS, resolve_size
from .common import GRAVITY, LIQUID_ROLE, SUCTION_ROLE, DataMissing, FailureCode, Metering
from .cycle import CycleAssemblyError, complete_cycle, solve_baseline, solve_boundary
from .heating import HeatingCombination, HeatingStudy, solve_heating
from .inputs import StudyConditions
from .marching import march_line
from .pipe_inventory import StudyInventory, coil_phases, line_inventory
from .oil_return import assess_oil_return
from .properties import FluidModel, PipingPropertyProvider
from .two_phase import march_two_phase
from .results import (
    Baseline, Boundary, CombinationKey, CombinationResult, InvalidCombination, InvalidPhysicalState, LineResult,
    LineSolution, SolverFailure, ValidCombination, friction_threshold_k,
)


@dataclass(frozen=True)
class StudyResult:
    """一次完整研究的所有結果。"""

    conditions: StudyConditions
    boundary: Boundary
    baseline: Baseline
    liquid_lines: dict[str, LineResult]
    suction_lines: dict[str, LineResult]
    combinations: dict[tuple[str, str], CombinationResult]
    state_queries: int
    transport_queries: int
    liquid_reference_pa: float | None
    """液管摩擦參考壓差（等效 1 K），只提醒不淘汰。"""
    suction_limit_pa: float | None
    """吸氣管摩擦上限（等效 1.5 K），超過即淘汰。"""
    heating: HeatingStudy | None = None
    """暖房結果；冷專（沒有暖房工況）時為 None。"""
    inventory: StudyInventory | None = None
    """兩支連接管的模型存量與熱交換器端點狀態。"""

    def combination(self, liquid_id: str, suction_id: str) -> CombinationResult:
        """取得某一組合。

參數：
    liquid_id: 液管管徑 ID。
    suction_id: 吸氣管管徑 ID。

回傳：
    ValidCombination 或 InvalidCombination。"""
        return self.combinations[(liquid_id, suction_id)]


def solve_line(model: FluidModel, role: str, size_id: str, conditions: StudyConditions, boundary: Boundary,
               should_cancel: Callable[[], None] | None = None) -> LineResult:
    """推進單一管路（含回油評估）；內徑未核對時回傳 DataMissing。

參數：
    model: 物性模型。
    role: ``liquid`` 或 ``suction``。
    size_id: 管徑 ID。
    conditions: 研究條件。
    boundary: 邊界。
    should_cancel: 選用取消檢查。

回傳：
    LineSolution、LineEvent 子類別或 DataMissing。"""
    tube = resolve_size(size_id)
    if isinstance(tube, DataMissing):
        return tube
    if role == LIQUID_ROLE and conditions.metering == Metering.OUTDOOR:
        # 兩相細管的壓降不影響理論 COP，也沒有過冷裕度；不換算摩擦等效溫差。
        return march_two_phase(model, tube, conditions, boundary.mass_flow_study_kg_s,
                               boundary.evaporating_pressure_pa, boundary.h5_j_kg,
                               boundary.condensing_pressure_pa - boundary.evaporating_pressure_pa, should_cancel)
    if role == LIQUID_ROLE:
        result = march_line(model, role, tube, conditions, boundary.mass_flow_study_kg_s,
                            boundary.condensing_pressure_pa, boundary.state4.enthalpy_j_kg, should_cancel)
    else:
        result = march_line(model, role, tube, conditions, boundary.mass_flow_study_kg_s,
                            boundary.evaporating_pressure_pa, boundary.state8.enthalpy_j_kg, should_cancel)
    if isinstance(result, LineSolution):
        liquid = role == LIQUID_ROLE
        reference = conditions.condensing_temperature_k if liquid else conditions.evaporating_temperature_k
        profile = []
        for sample in result.profile:
            if should_cancel:
                should_cancel()
            # Exclude signed static head from the sizing diagnostic.
            loss = sample.dp_straight_cum_pa + sample.dp_elbows_cum_pa
            pressure = result.inlet_pressure_pa - loss
            delta = None
            if loss == 0:
                delta = 0.0
            elif sample.dp_elevation_cum_pa == 0 and pressure == sample.pressure_pa:
                delta = reference - sample.saturation_temperature_k
            elif pressure > 0:
                try:
                    state = model.state([("P", pressure), ("Q", 0.0 if liquid else 1.0)], "摩擦等效飽和溫差")
                    delta = reference - float(state["T"])
                except (StateQueryError, ValueError, RuntimeError):
                    pass  # A missing diagnostic does not invalidate the solved cycle.
            profile.append(replace(sample, friction_delta_t_k=delta if delta is not None and isfinite(delta) else None))
        result = replace(result, profile=tuple(profile))
        if not liquid:
            result = replace(result, oil_return=assess_oil_return(result, conditions))
    return result


def combine(model: FluidModel, conditions: StudyConditions, boundary: Boundary, baseline: Baseline,
            liquid_id: str, suction_id: str, liquid: LineResult, suction: LineResult) -> CombinationResult:
    """把一條液管與一條吸氣管結果組成循環；任一管無效則整組無效。

參數：
    model: 物性模型。
    conditions: 研究條件。
    boundary: 邊界。
    baseline: 無管路基準。
    liquid_id: 液管管徑 ID。
    suction_id: 吸氣管管徑 ID。
    liquid: 液管結果。
    suction: 吸氣管結果。

回傳：
    ValidCombination 或 InvalidCombination。"""
    key = CombinationKey(liquid_id, suction_id)
    if not isinstance(liquid, LineSolution):
        return InvalidCombination(key, LIQUID_ROLE, liquid)
    if not isinstance(suction, LineSolution):
        return InvalidCombination(key, SUCTION_ROLE, suction)
    try:
        thin_pa = liquid.inlet_pressure_pa if liquid.two_phase else liquid.outlet_pressure_pa
        cycle = complete_cycle(model, conditions, boundary, thin_pa, suction.outlet_pressure_pa,
                               boundary.mass_flow_study_kg_s,
                               sources=("細管反推", "吸氣管推進") if liquid.two_phase else ("液管推進", "吸氣管推進"))
    except CycleAssemblyError as error:
        tube = liquid.tube
        failure = (InvalidPhysicalState if error.code == FailureCode.INVALID_EXPANSION_PRESSURE else SolverFailure)(
            LIQUID_ROLE, tube, error.code, liquid.profile[-1].position_m, liquid.outlet_pressure_pa,
            liquid.outlet_enthalpy_j_kg, liquid.outlet_margin_k, str(error), (), liquid.two_phase,
        )
        return InvalidCombination(key, LIQUID_ROLE, failure)
    base_cop = baseline.cycle.performance.cop
    delta = cycle.performance.cop - base_cop
    return ValidCombination(key, liquid, suction, cycle, delta, delta / base_cop * 100.0)


def saturation_drop(model: FluidModel, pressure: float, temperature: float, quality: float, delta_k: float) -> float | None:
    """同一冷媒、同一飽和支線下降 ``delta_k`` 對應的壓差。超出物性範圍仍保留研究結果。"""
    try:
        lower = model.state([("T", temperature - delta_k), ("Q", quality)], "選型飽和溫差")
    except (StateQueryError, ValueError, RuntimeError):
        return None
    drop = pressure - float(lower["P"])
    return drop if drop > 0 else None


def solve_study(provider: PipingPropertyProvider, conditions: StudyConditions,
                should_cancel: Callable[[], None] | None = None) -> StudyResult:
    """完整研究：5 條液管 × 5 條吸氣管 = 25 組，只需 10 次管路推進。

參數：
    provider: 物性服務。
    conditions: 研究條件。
    should_cancel: 選用取消檢查（被取消時應引發 StudyCancelled）。

回傳：
    StudyResult。

引發：
    PipingDesignInputError：輸入或循環邊界不合理時。"""
    model = FluidModel(provider, conditions.fluid, conditions.reference_state)
    boundary = solve_boundary(model, conditions)
    baseline = solve_baseline(model, conditions)
    liquid_lines = {sid: solve_line(model, LIQUID_ROLE, sid, conditions, boundary, should_cancel) for sid in SIZE_IDS}
    suction_lines = {sid: solve_line(model, SUCTION_ROLE, sid, conditions, boundary, should_cancel) for sid in SIZE_IDS}
    combinations = {
        (liquid_id, suction_id): combine(model, conditions, boundary, baseline, liquid_id, suction_id,
                                         liquid_lines[liquid_id], suction_lines[suction_id])
        for liquid_id in SIZE_IDS for suction_id in SIZE_IDS
    }
    liquid_reference = None if conditions.metering == Metering.OUTDOOR else saturation_drop(
        model, boundary.condensing_pressure_pa, conditions.condensing_temperature_k, 0.0, friction_threshold_k(LIQUID_ROLE))
    suction_limit = saturation_drop(model, boundary.evaporating_pressure_pa, conditions.evaporating_temperature_k, 1.0,
                                    friction_threshold_k(SUCTION_ROLE))
    heating = None if conditions.heating is None else solve_heating(model, conditions, should_cancel)
    queries = model.state_queries, model.transport_queries
    inventory = _inventory(model, boundary, liquid_lines, suction_lines, heating)
    return StudyResult(conditions, boundary, baseline, liquid_lines, suction_lines, combinations, *queries,
                       liquid_reference, suction_limit, heating, inventory)


def _inventory(model: FluidModel, boundary: Boundary, liquid_lines: dict[str, LineResult], suction_lines: dict[str, LineResult],
               heating: HeatingStudy | None) -> StudyInventory:
    cooling = {(role, size_id): line_inventory(model, line) for role, lines in
               ((LIQUID_ROLE, liquid_lines), (SUCTION_ROLE, suction_lines))
               for size_id, line in lines.items() if isinstance(line, LineSolution)}
    coils = coil_phases(model, boundary.condensing_pressure_pa, boundary.evaporating_pressure_pa, boundary.h5_j_kg)
    if heating is None:
        return StudyInventory(cooling, {}, coils, None)
    warm = heating.boundary
    lines = {key: (line_inventory(model, combo.liquid), line_inventory(model, combo.gas))
             for key, combo in heating.combinations.items() if isinstance(combo, HeatingCombination)}
    return StudyInventory(cooling, lines, coils, coil_phases(
        model, warm.condensing_pressure_pa, warm.evaporating_pressure_pa,
        heating.baseline.states["5"].enthalpy_j_kg + GRAVITY * warm.net_height_m))
