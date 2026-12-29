"""沿程分段推進（顯式中點 RK2）。

每個小段：由入口狀態預測中點壓力 → 以 (P_m, h_m) 重新取物性 → 用中點壓降推進到出口。
- 能量（絕熱、穩態、忽略動能與軸功）：h_out = h_in − g·Δz；摩擦不再另從焓扣除。
- 壓力：P_out = P_in − (f·ΔL/D + K)·ρv²/2 − ρ·g·Δz，其中彎頭 K = f·(Le/D)·n_i（n_i 依實際長度比例分配）。
- 步長無效（越過飽和邊界、負壓…）時先對半細分重試；細分到底仍無效才二分定位事件位置。
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from domain.engineering.piping import darcy_friction

from .catalog import ResolvedTube
from .common import (
    GRAVITY, HEATING_LIQUID_ROLE, HOT_GAS_ROLE, LIQUID_ROLES, FailureCode,
)
from .geometry import SubSegment, build_subsegments
from .inputs import StudyConditions
from .properties import FluidModel, PipePoint, PointFailure
from .results import (
    InvalidPhysicalState, LineEvent, LineSolution, LiquidFlash, ProfileSample, SaturationLimit, SectionVelocity,
    SolverFailure,
)

MAX_SPLIT_DEPTH = 6
LOCATE_ITERATIONS = 48
CANCEL_CHECK_EVERY = 10
NOMINAL_FRICTION = 0.02
"""只用來估各小段阻力大小的摩擦係數，不進入壓降計算。"""
MAX_PIECES = 64


def split_lumped_losses(segments: tuple[SubSegment, ...], diameter_m: float, elbow_le_over_d: float) -> tuple[SubSegment, ...]:
    """把阻力遠大於平均的小段（短段大 ΣK、集中的彎頭）再細分。

暖房分段少，集中的局部損失若落在同一小段會有誤差。只看幾何，不看當下壓力，所以同一條管路的分段固定，
排氣壓力的試算保持連續。"""
    weights = [NOMINAL_FRICTION * (s.length_m / diameter_m + elbow_le_over_d * s.elbows) + s.loss_k for s in segments]
    limit = 1.5 * sum(weights) / len(weights)
    refined: list[SubSegment] = []
    for segment, weight in zip(segments, weights, strict=True):
        pieces, count = [segment], 1
        while weight / count > limit and count < MAX_PIECES:
            pieces, count = [half for piece in pieces for half in piece.split()], count * 2
        refined.extend(pieces)
    return tuple(refined)


@dataclass(frozen=True)
class _Hydraulics:
    """某點的水力量。"""

    velocity_m_s: float
    reynolds: float
    friction: float
    dynamic_pressure_pa: float


@dataclass(frozen=True)
class _Step:
    """一個成功的 RK2 步。"""

    pressure_pa: float
    enthalpy_j_kg: float
    point: PipePoint
    mid_point: PipePoint
    dp_straight_pa: float
    dp_elbows_pa: float
    dp_elevation_pa: float


@dataclass
class _Accumulator:
    """沿程累計量與最低裕度。"""

    dp_straight: float = 0.0
    dp_elbows: float = 0.0
    dp_elevation: float = 0.0
    min_margin_k: float = math.inf
    min_margin_position_m: float = 0.0

    def note_margin(self, position_m: float, margin_k: float) -> None:
        """更新最低裕度與位置。

參數：
    position_m: 沿程位置。
    margin_k: 該處的過冷度或過熱度。

回傳：
    無。"""
        if margin_k < self.min_margin_k:
            self.min_margin_k = margin_k
            self.min_margin_position_m = position_m


class _LineMarcher:
    """單一管路的推進狀態機。"""

    def __init__(self, model: FluidModel, role: str, tube: ResolvedTube, conditions: StudyConditions,
                 mass_flow_kg_s: float, should_cancel: Callable[[], None] | None) -> None:
        self.model = model
        self.role = role
        self.tube = tube
        self.conditions = conditions
        self.mass_flow = mass_flow_kg_s
        self.diameter = tube.inner_diameter_m
        self.area = math.pi * self.diameter**2 / 4.0
        self.rel_roughness = conditions.roughness_m / self.diameter
        self.should_cancel = should_cancel
        self.acc = _Accumulator()

    def hydraulics(self, point: PipePoint) -> _Hydraulics:
        """由質量流率與局部物性求流速、Re、Darcy f 與動壓。

參數：
    point: 管內狀態。

回傳：
    水力量。"""
        velocity = self.mass_flow / (point.density_kg_m3 * self.area)
        reynolds = point.density_kg_m3 * velocity * self.diameter / point.viscosity_pa_s
        friction, _ = darcy_friction(reynolds, self.rel_roughness, None)
        return _Hydraulics(velocity, reynolds, friction, point.density_kg_m3 * velocity**2 / 2.0)

    def _drops(self, point: PipePoint, segment: SubSegment) -> tuple[float, float, float]:
        """以某點的局部物性估計小段的三種壓降（直管、彎頭、靜壓）。

參數：
    point: 取物性的點。
    segment: 小段。

回傳：
    (直管摩擦, 彎頭與零件, 靜壓)，單位 Pa。"""
        hyd = self.hydraulics(point)
        straight = hyd.friction * segment.length_m / self.diameter * hyd.dynamic_pressure_pa
        elbows = hyd.friction * self.conditions.elbow_le_over_d * segment.elbows * hyd.dynamic_pressure_pa
        elbows += segment.loss_k * hyd.dynamic_pressure_pa
        elevation = point.density_kg_m3 * GRAVITY * segment.dz_m
        return straight, elbows, elevation

    def rk2(self, segment: SubSegment, pressure_pa: float, enthalpy_j_kg: float,
            point: PipePoint) -> _Step | PointFailure:
        """對一個小段做一次中點法推進。

參數：
    segment: 小段（可為縮短或對半後的片段）。
    pressure_pa: 入口壓力。
    enthalpy_j_kg: 入口比焓。
    point: 入口狀態。

回傳：
    _Step，或 PointFailure（中點或出口無效）。"""
        straight, elbows, elevation = self._drops(point, segment)
        h_mid = enthalpy_j_kg - GRAVITY * segment.dz_m / 2.0
        p_mid = pressure_pa - (straight + elbows + elevation) / 2.0
        mid = self.model.point(self.role, p_mid, h_mid)
        if isinstance(mid, PointFailure):
            return mid
        if self.role in LIQUID_ROLES and mid.on_boundary:
            return PointFailure(FailureCode.LIQUID_FLASH, "液管中段落在飽和液邊界（過冷度為 0）。", mid.margin_enthalpy_j_kg)
        straight, elbows, elevation = self._drops(mid, segment)
        h_out = enthalpy_j_kg - GRAVITY * segment.dz_m
        p_out = pressure_pa - (straight + elbows + elevation)
        out = self.model.point(self.role, p_out, h_out)
        if isinstance(out, PointFailure):
            return out
        if self.role in LIQUID_ROLES and out.on_boundary:
            return PointFailure(FailureCode.LIQUID_FLASH, "液管在此處到達飽和液邊界（過冷度為 0）。", out.margin_enthalpy_j_kg)
        return _Step(p_out, h_out, out, mid, straight, elbows, elevation)

    def _commit(self, step: _Step, segment: SubSegment) -> None:
        """把成功步的壓降與最低裕度記入累計。

參數：
    step: 成功的步。
    segment: 該步的小段。

回傳：
    無。"""
        self.acc.dp_straight += step.dp_straight_pa
        self.acc.dp_elbows += step.dp_elbows_pa
        self.acc.dp_elevation += step.dp_elevation_pa
        self.acc.note_margin(segment.start_m + segment.length_m / 2.0, step.mid_point.margin_k)
        self.acc.note_margin(segment.end_m, step.point.margin_k)

    def advance(self, segment: SubSegment, state: tuple[float, float, PipePoint], depth: int):
        """推進一個小段；失敗時先對半細分，細分到底才回報失敗片段。

參數：
    segment: 小段。
    state: (P, h, 入口狀態)。
    depth: 目前細分深度。

回傳：
    成功時為 (P, h, 出口狀態)；失敗時為 (失敗片段, 片段入口狀態, PointFailure)。"""
        p_in, h_in, point = state
        step = self.rk2(segment, p_in, h_in, point)
        if isinstance(step, _Step):
            self._commit(step, segment)
            return step.pressure_pa, step.enthalpy_j_kg, step.point
        if depth >= MAX_SPLIT_DEPTH or segment.length_m <= 0:
            return segment, state, step
        first, second = segment.split()
        result = self.advance(first, state, depth + 1)
        if len(result) == 3 and isinstance(result[2], PointFailure):
            return result
        result = self.advance(second, result, depth + 1)
        if len(result) == 3 and isinstance(result[2], PointFailure):
            return result
        return result

    def locate(self, segment: SubSegment, state: tuple[float, float, PipePoint]):
        """在失敗片段內以二分法定位「最後一個有效位置」（容差為片段長度的 2⁻⁴⁸）。

試算不修改累計量；回傳最後有效前綴的比例與該步結果，由呼叫端只 commit 一次。

參數：
    segment: 失敗片段。
    state: 片段入口狀態。

回傳：
    (有效前綴比例, 該前綴的步結果或 None, 最後有效狀態)。"""
        low, high = 0.0, 1.0
        best_step: _Step | None = None
        best = state
        for _ in range(LOCATE_ITERATIONS):
            if self.should_cancel is not None:
                self.should_cancel()
            middle = (low + high) / 2.0
            trial = self.rk2(segment.scaled(middle), state[0], state[1], state[2])
            if isinstance(trial, _Step):
                low = middle
                best_step = trial
                best = (trial.pressure_pa, trial.enthalpy_j_kg, trial.point)
            else:
                high = middle
        return low, best_step, best

    def sample(self, position_m: float, elevation_m: float, section: str, state: tuple[float, float, PipePoint]) -> ProfileSample:
        """以目前累計量建立一個取樣點。

參數：
    position_m: 沿程位置。
    elevation_m: 高程。
    section: 區段名稱。
    state: (P, h, 狀態)。

回傳：
    ProfileSample。"""
        pressure, enthalpy, point = state
        hyd = self.hydraulics(point)
        return ProfileSample(
            position_m, elevation_m, section, pressure, enthalpy, point.temperature_k, point.saturation_temperature_k,
            point.density_kg_m3, point.viscosity_pa_s, hyd.velocity_m_s, hyd.reynolds, hyd.friction,
            self.acc.dp_straight, self.acc.dp_elbows, self.acc.dp_elevation, point.margin_k,
        )

    def _event(self, code: FailureCode, position_m: float, state: tuple[float, float, PipePoint] | None,
               message: str, profile: list[ProfileSample]) -> LineEvent:
        """依失敗代碼建立對應型別的事件。

參數：
    code: 失敗代碼。
    position_m: 事件位置。
    state: 最後有效狀態。
    message: 說明。
    profile: 已推進的取樣點。

回傳：
    LineEvent 子類別實例。"""
        if code == FailureCode.NONPOSITIVE_PRESSURE:
            message = "沿程壓力降到 0 以下，模型在此位置之後不再成立。"
        pressure = state[0] if state else None
        enthalpy = state[1] if state else None
        margin = state[2].margin_k if state else None
        cls: type[LineEvent]
        if code == FailureCode.LIQUID_FLASH:
            cls = SaturationLimit if position_m <= 0 else LiquidFlash
            code = FailureCode.SATURATION_LIMIT if position_m <= 0 else FailureCode.LIQUID_FLASH
        elif code in (FailureCode.NONPOSITIVE_PRESSURE, FailureCode.SUCTION_NOT_VAPOR):
            cls = InvalidPhysicalState
        else:
            cls = SolverFailure
        return cls(self.role, self.tube, code, position_m, pressure, enthalpy, margin, message, tuple(profile))

    def run(self, p_in: float, h_in: float) -> LineSolution | LineEvent:
        """從入口狀態推進整條管路。

參數：
    p_in: 入口壓力。
    h_in: 入口比焓。

回傳：
    LineSolution（全程有效）或 LineEvent（在某處失去有效性）。"""
        segments = build_subsegments(self.role, self.conditions)
        if self.role in (HOT_GAS_ROLE, HEATING_LIQUID_ROLE):
            segments = split_lumped_losses(segments, self.diameter, self.conditions.elbow_le_over_d)
        start = self.model.point(self.role, p_in, h_in)
        if isinstance(start, PointFailure):
            return self._event(start.code, 0.0, None, f"入口狀態無效：{start.message}", [])
        if self.role in LIQUID_ROLES and start.on_boundary:
            return self._event(FailureCode.LIQUID_FLASH, 0.0, (p_in, h_in, start),
                               "液管入口已在飽和液邊界（過冷度為 0），不列入全程過冷。", [])
        state: tuple[float, float, PipePoint] = (p_in, h_in, start)
        self.acc.note_margin(0.0, start.margin_k)
        profile = [self.sample(0.0, segments[0].elevation_in_m, segments[0].section, state)]
        for count, segment in enumerate(segments):
            if self.should_cancel is not None and count % CANCEL_CHECK_EVERY == 0:
                self.should_cancel()
            result = self.advance(segment, state, 0)
            if len(result) == 3 and isinstance(result[2], PointFailure):
                piece, piece_state, failure = result
                fraction, step, last = self.locate(piece, piece_state)
                prefix = piece.scaled(fraction)
                if step is not None:
                    self._commit(step, prefix)
                position = piece.start_m + prefix.length_m
                profile.append(self.sample(position, prefix.elevation_out_m, piece.section, last))
                return self._event(failure.code, position, last, failure.message, profile)
            state = result
            profile.append(self.sample(segment.end_m, segment.elevation_out_m, segment.section, state))
        if self.role in LIQUID_ROLES and state[2].on_boundary:
            return self._event(FailureCode.LIQUID_FLASH, segments[-1].end_m, state,
                               "液管出口落在飽和液邊界，不列入全程過冷。", profile)
        return self._solution(profile, state, p_in, h_in)

    def _solution(self, profile: list[ProfileSample], state: tuple[float, float, PipePoint], p_in: float,
                  h_in: float) -> LineSolution:
        """彙整全程有效的管路結果。

參數：
    profile: 取樣點。
    state: 出口狀態。
    p_in: 入口壓力。
    h_in: 入口比焓。

回傳：
    LineSolution（尚未附回油評估）。"""
        pressure, enthalpy, point = state
        velocities: list[SectionVelocity] = []
        for section in dict.fromkeys(sample.section for sample in profile):
            values = [s.velocity_m_s for s in profile if s.section == section]
            length = sum(
                seg.length_m for seg in build_subsegments(self.role, self.conditions) if seg.section == section
            )
            velocities.append(SectionVelocity(section, min(values), max(values), length))
        return LineSolution(
            role=self.role, tube=self.tube, mass_flow_kg_s=self.mass_flow, inlet_pressure_pa=p_in,
            inlet_enthalpy_j_kg=h_in, outlet_pressure_pa=pressure, outlet_enthalpy_j_kg=enthalpy,
            outlet_temperature_k=point.temperature_k, outlet_margin_k=point.margin_k,
            dp_friction_pa=self.acc.dp_straight, dp_elbows_pa=self.acc.dp_elbows,
            dp_elevation_pa=self.acc.dp_elevation, min_margin_k=self.acc.min_margin_k,
            min_margin_position_m=self.acc.min_margin_position_m,
            max_velocity_m_s=max(s.velocity_m_s for s in profile), section_velocities=tuple(velocities),
            profile=tuple(profile), segments=self.conditions.segments,
        )


def march_line(model: FluidModel, role: str, tube: ResolvedTube, conditions: StudyConditions, mass_flow_kg_s: float,
               inlet_pressure_pa: float, inlet_enthalpy_j_kg: float,
               should_cancel: Callable[[], None] | None = None) -> LineSolution | LineEvent:
    """沿程推進一條單相管路（液管、吸氣管或暖房熱氣管）。

參數：
    model: 物性模型。
    role: 管別（見 ``common`` 的四種）。
    tube: 已核對內徑的管徑。
    conditions: 研究條件。
    mass_flow_kg_s: 研究質量流率。
    inlet_pressure_pa: 入口絕對壓力。
    inlet_enthalpy_j_kg: 入口比焓。
    should_cancel: 選用；被取消時引發 StudyCancelled。

回傳：
    LineSolution，或 LineEvent 子類別（閃蒸、飽和邊界、負壓、非蒸氣、物性超出範圍）。"""
    return _LineMarcher(model, role, tube, conditions, mass_flow_kg_s, should_cancel).run(
        inlet_pressure_pa, inlet_enthalpy_j_kg
    )
