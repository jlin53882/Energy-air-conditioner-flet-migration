"""室外節流時的細管：膨脹閥出口（狀態 6）到蒸發器入口（狀態 7）的絕熱兩相流。

已知的是出口（P₇ = P_e、h₇ = h₄ − gZ），因此由室內端往室外端反向推進，求出閥後壓力 P₆。
- 乾度用槓桿定律：x = (h − h泡)／(h露 − h泡)；每個壓力只查泡點液與露點氣，不做兩相閃蒸。
- 均相流（HEM）：1/ρ = x/ρ氣 + (1 − x)/ρ液，黏度用 McAdams 式。
- 每小段：P入 − P出 = f(ΔL/D + 彎頭 Le/D)·G²/(2ρm) + ρm·g·Δz + G²(1/ρ出 − 1/ρ入)，以中點物性迭代到收斂。
均相流未經家用小管徑實驗驗證，結果屬估算。
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, replace

from domain.engineering import formulas as F
from domain.engineering.piping import darcy_friction
from domain.refrigeration.states import StateQueryError

from .catalog import ResolvedTube
from .common import GRAVITY, LIQUID_ROLE, FailureCode
from .geometry import SubSegment, build_subsegments
from .inputs import StudyConditions
from .properties import FluidModel
from .results import (
    InvalidPhysicalState, LineEvent, LineSolution, ProfileSample, SectionVelocity, SolverFailure, max_thin_dp_share,
)

CANCEL_CHECK_EVERY = 10
MAX_ITERATIONS = 120
FIXED_POINT_ITERATIONS = 30
"""固定點迭代的次數上限；仍未收斂時改用區間對分。"""
INITIAL_DROP = 0.002
"""出口壓力也不在兩相區時，往低壓側搜尋的第一步（占出口壓力），之後每步加倍。"""
PRESSURE_TOLERANCE = 1e-8
"""每小段入口壓力的相對收斂容差。"""


@dataclass(frozen=True)
class TwoPhasePoint:
    """某壓力與比焓下的均相兩相狀態。"""

    pressure_pa: float
    enthalpy_j_kg: float
    temperature_k: float
    quality: float
    density_kg_m3: float
    viscosity_pa_s: float


class _Failure(Exception):
    """推進中斷；``code`` 決定事件型別。"""

    def __init__(self, code: FailureCode, message: str) -> None:
        super().__init__(message)
        self.code = code


def two_phase_point(model: FluidModel, pressure_pa: float, enthalpy_j_kg: float) -> TwoPhasePoint:
    """以飽和端點與槓桿定律求兩相狀態；不在兩相區內時引發 ``_Failure``。"""
    if not (math.isfinite(pressure_pa) and pressure_pa > 0):
        raise _Failure(FailureCode.NONPOSITIVE_PRESSURE, "細管沿程壓力不是正值。")
    try:
        sat = model.saturation(pressure_pa)
        mu_l, mu_g = model.saturation_viscosity(pressure_pa)
    except (StateQueryError, RuntimeError, ValueError) as error:
        raise _Failure(FailureCode.PROPERTY_OUT_OF_RANGE, f"無法查詢 {pressure_pa:.0f} Pa 的飽和性質：{error}") from error
    quality = (enthalpy_j_kg - sat.h_liquid_j_kg) / (sat.h_vapor_j_kg - sat.h_liquid_j_kg)
    if quality <= 0:
        raise _Failure(FailureCode.INVALID_EXPANSION_PRESSURE,
                       "細管壓降過大：要維持此流量，閥後壓力須高於飽和液壓力，膨脹閥出口已不是兩相。")
    if quality >= 1:
        raise _Failure(FailureCode.NUMERICAL_FAILURE, "細管狀態已全部汽化，不適用兩相計算。")
    return TwoPhasePoint(
        pressure_pa, enthalpy_j_kg,
        sat.bubble_temperature_k + quality * (sat.dew_temperature_k - sat.bubble_temperature_k), quality,
        F.TP_RHO_HEM.compute(x=quality, rho_g=sat.rho_vapor_kg_m3, rho_l=sat.rho_liquid_kg_m3),
        F.TP_MU.compute(x=quality, mu_g=mu_g, mu_l=mu_l),
    )


@dataclass(frozen=True)
class _Step:
    """一個小段的入口狀態與四種壓降。"""

    inlet: TwoPhasePoint
    straight: float
    elbows: float
    elevation: float
    acceleration: float


def _step_back(model: FluidModel, conditions: StudyConditions, diameter: float, flux: float, segment: SubSegment,
               outlet: TwoPhasePoint, gradient: float) -> _Step:
    """由小段出口反推入口（固定點迭代，以前一小段的壓力梯度起算）。不收斂代表加速壓降主導，流動接近壅塞。

    前一小段可能是另一管段或帶局部損失，外推值不一定落在兩相區。推進時記住解的上下界，下一個猜測超出
    界線或收斂太慢就取中點。只有上界時先退回出口壓力，再逐步往下找（向下配管的入口壓力可低於出口）；
    區間縮到容差仍越界才算無解，避免把猜測失敗當成物理無解。"""
    h_in = outlet.enthalpy_j_kg + GRAVITY * segment.dz_m
    h_mid = outlet.enthalpy_j_kg + GRAVITY * segment.dz_m / 2.0
    p_in = outlet.pressure_pa + gradient * segment.length_m
    low = high = failure = None
    drop = INITIAL_DROP * outlet.pressure_pa
    for count in range(MAX_ITERATIONS):
        try:
            mid = two_phase_point(model, (p_in + outlet.pressure_pa) / 2.0, h_mid)
            inlet = two_phase_point(model, p_in, h_in)
        except _Failure as error:
            failure = error
            if error.code == FailureCode.NONPOSITIVE_PRESSURE or (  # 壓力太低：非正值或已全部汽化
                    error.code == FailureCode.NUMERICAL_FAILURE and p_in < outlet.pressure_pa):
                low = max(p_in, 0.0)
            else:  # 壓力太高：入口已是過冷液，或超出飽和範圍
                high = p_in
            if low is not None and high is not None:
                if high - low <= PRESSURE_TOLERANCE * outlet.pressure_pa:
                    raise
                p_in = (low + high) / 2.0
            elif high is None:
                p_in = outlet.pressure_pa
            elif high > outlet.pressure_pa:
                p_in = outlet.pressure_pa
            else:
                p_in, drop = high - drop, drop * 2.0
            continue
        failure = None
        friction, _ = darcy_friction(flux * diameter / mid.viscosity_pa_s, conditions.roughness_m / diameter, None)
        head = friction * flux**2 / (2.0 * mid.density_kg_m3)
        straight = head * segment.length_m / diameter
        elbows = head * conditions.elbow_le_over_d * segment.elbows + segment.loss_k * flux**2 / (2.0 * mid.density_kg_m3)
        elevation = mid.density_kg_m3 * GRAVITY * segment.dz_m
        acceleration = flux**2 * (1.0 / outlet.density_kg_m3 - 1.0 / inlet.density_kg_m3)
        following = outlet.pressure_pa + straight + elbows + elevation + acceleration
        if abs(following - p_in) <= PRESSURE_TOLERANCE * outlet.pressure_pa:
            return _Step(replace(inlet, pressure_pa=following), straight, elbows, elevation, acceleration)
        if following > p_in:
            low = p_in
        else:
            high = p_in
        inside = (low is None or following > low) and (high is None or following < high)
        bounded = low is not None and high is not None
        p_in = (low + high) / 2.0 if bounded and (not inside or count >= FIXED_POINT_ITERATIONS) else following
    if failure is not None:
        raise failure
    raise _Failure(FailureCode.CHOKED_FLOW, "細管流速過高，流動接近壅塞，算不出穩定的壓力分布。")


def march_two_phase(model: FluidModel, tube: ResolvedTube, conditions: StudyConditions, mass_flow_kg_s: float,
                    outlet_pressure_pa: float, outlet_enthalpy_j_kg: float,
                    available_dp_pa: float,
                    should_cancel: Callable[[], None] | None = None) -> LineSolution | LineEvent:
    """由蒸發器入口往膨脹閥反向推進整條細管。

參數：
    model: 物性模型。
    tube: 管徑。
    conditions: 研究條件。
    mass_flow_kg_s: 質量流率。
    outlet_pressure_pa: 細管出口（狀態 7）壓力。
    outlet_enthalpy_j_kg: 細管出口比焓。
    available_dp_pa: 細管與膨脹閥共用的壓差 P_c − P_e。
    should_cancel: 選用取消檢查。

回傳：
    ``two_phase=True`` 的 LineSolution（剖面依流向排列），或 LineEvent。"""
    diameter = tube.inner_diameter_m
    flux = mass_flow_kg_s / (math.pi * diameter**2 / 4.0)
    segments = build_subsegments(LIQUID_ROLE, conditions)
    total = segments[-1].end_m
    points: list[tuple[float, float, str, TwoPhasePoint]] = []
    steps: list[_Step] = []
    point: TwoPhasePoint | None = None
    position = total
    gradient = 0.0
    failure: _Failure | None = None
    try:
        point = two_phase_point(model, outlet_pressure_pa, outlet_enthalpy_j_kg)
        points.append((total, segments[-1].elevation_out_m, segments[-1].section, point))
        for count, segment in enumerate(reversed(segments)):
            if should_cancel is not None and count % CANCEL_CHECK_EVERY == 0:
                should_cancel()
            step = _step_back(model, conditions, diameter, flux, segment, point, gradient)
            steps.append(step)
            gradient = (step.inlet.pressure_pa - point.pressure_pa) / segment.length_m
            point = step.inlet
            position = segment.start_m
            points.append((segment.start_m, segment.elevation_in_m, segment.section, point))
    except _Failure as error:
        failure = error
    steps.reverse()
    points.reverse()

    profile = []
    sums = [0.0, 0.0, 0.0, 0.0]
    for index, (at, elevation, section, here) in enumerate(points):
        if index:
            step = steps[index - 1]
            for slot, value in enumerate((step.straight, step.elbows, step.elevation, step.acceleration)):
                sums[slot] += value
        velocity = flux / here.density_kg_m3
        reynolds = flux * diameter / here.viscosity_pa_s
        friction, _ = darcy_friction(reynolds, conditions.roughness_m / diameter, None)
        profile.append(ProfileSample(
            at, elevation, section, here.pressure_pa, here.enthalpy_j_kg, here.temperature_k, here.temperature_k,
            here.density_kg_m3, here.viscosity_pa_s, velocity, reynolds, friction, sums[0], sums[1], sums[2], 0.0,
            quality=here.quality, dp_acceleration_cum_pa=sums[3],
        ))
    if failure is not None:
        cls = (InvalidPhysicalState if failure.code in (
            FailureCode.INVALID_EXPANSION_PRESSURE, FailureCode.CHOKED_FLOW, FailureCode.NONPOSITIVE_PRESSURE)
            else SolverFailure)
        return cls(LIQUID_ROLE, tube, failure.code, position, point.pressure_pa if point else None,
                   point.enthalpy_j_kg if point else None, None, str(failure), tuple(profile), True)

    velocities = tuple(
        SectionVelocity(section, min(values), max(values), sum(s.length_m for s in segments if s.section == section))
        for section in dict.fromkeys(s.section for s in segments)
        for values in [[p.velocity_m_s for p in profile if p.section == section]]
    )
    first, last = profile[0], profile[-1]
    return LineSolution(
        role=LIQUID_ROLE, tube=tube, mass_flow_kg_s=mass_flow_kg_s, inlet_pressure_pa=first.pressure_pa,
        inlet_enthalpy_j_kg=first.enthalpy_j_kg, outlet_pressure_pa=last.pressure_pa,
        outlet_enthalpy_j_kg=last.enthalpy_j_kg, outlet_temperature_k=last.temperature_k, outlet_margin_k=0.0,
        dp_friction_pa=sums[0], dp_elbows_pa=sums[1], dp_elevation_pa=sums[2], min_margin_k=0.0,
        min_margin_position_m=0.0, max_velocity_m_s=max(p.velocity_m_s for p in profile),
        section_velocities=velocities, profile=tuple(profile), segments=conditions.segments,
        two_phase=True, dp_acceleration_pa=sums[3], available_dp_pa=available_dp_pa,
        max_dp_share=max_thin_dp_share(conditions.fluid),
    )
