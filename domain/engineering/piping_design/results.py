"""沿程剖面、管路結果、循環與組合結果的不可變資料型別。

失敗不用 Optional 欄位表達：成功與各種失敗是不同的型別，因此不可能出現「已閃蒸卻有 COP」。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .catalog import ResolvedTube
from .common import LIQUID_ROLES, DataMissing, FailureCode


@dataclass(frozen=True)
class ProfileSample:
    """沿程一個取樣點（小段邊界）。累計壓降由管入口起算，皆為非負摩擦／帶號靜壓。"""

    position_m: float
    elevation_m: float
    section: str
    pressure_pa: float
    enthalpy_j_kg: float
    temperature_k: float
    saturation_temperature_k: float
    density_kg_m3: float
    viscosity_pa_s: float
    velocity_m_s: float
    reynolds: float
    darcy_factor: float
    dp_straight_cum_pa: float
    dp_elbows_cum_pa: float
    dp_elevation_cum_pa: float
    margin_k: float
    """液管為局部過冷度 SC，吸氣管為局部過熱度 SH（K）。"""
    friction_delta_t_k: float | None = None
    quality: float | None = None
    """兩相細管的局部乾度；單相管為 None。"""
    dp_acceleration_cum_pa: float = 0.0
    """兩相細管的累計加速壓降；單相管忽略，固定為 0。"""


@dataclass(frozen=True)
class SectionVelocity:
    """某一區段（水平／垂直）的流速統計；區段不存在時為 None。"""

    section: str
    min_m_s: float
    max_m_s: float
    length_m: float


@dataclass(frozen=True)
class ThresholdAssessment:
    """單一回油門檻的評估。"""

    threshold_m_s: float
    met: bool
    minimum_mass_flow_kg_s: float
    demand_ratio: float
    """ṁ_min,ref / ṁ_study（1.0 = 100%）。"""


@dataclass(frozen=True)
class OilReturnAssessment:
    """吸氣管回油評估；只有上升段才適用。"""

    applicable: bool
    reason: str
    riser_length_m: float
    min_riser_velocity_m_s: float | None
    thresholds: tuple[ThresholdAssessment, ...]
    horizontal_velocity: SectionVelocity | None
    descending_velocity: SectionVelocity | None


@dataclass(frozen=True)
class LineSolution:
    """全程有效的管路結果：液管全程過冷、吸氣管全程過熱蒸氣，或室外節流細管全程兩相。"""

    role: str
    tube: ResolvedTube
    mass_flow_kg_s: float
    inlet_pressure_pa: float
    inlet_enthalpy_j_kg: float
    outlet_pressure_pa: float
    outlet_enthalpy_j_kg: float
    outlet_temperature_k: float
    outlet_margin_k: float
    dp_friction_pa: float
    dp_elbows_pa: float
    dp_elevation_pa: float
    min_margin_k: float
    min_margin_position_m: float
    max_velocity_m_s: float
    section_velocities: tuple[SectionVelocity, ...]
    profile: tuple[ProfileSample, ...]
    segments: int
    oil_return: OilReturnAssessment | None = None
    two_phase: bool = False
    """室外節流時的細管：過冷度沒有意義（裕度欄位固定為 0）。"""
    dp_acceleration_pa: float = 0.0
    available_dp_pa: float | None = None
    """兩相細管與膨脹閥共用的壓差 P_c − P_e；其他管路為 None。"""
    max_dp_share: float | None = None
    """兩相細管的壓降占比上限，依冷媒而定；其他管路為 None。"""

    @property
    def dp_total_pa(self) -> float:
        """總壓降（入口 − 出口，可為負）。

回傳：
    摩擦＋彎頭＋靜壓＋加速（只有兩相細管），單位 Pa。"""
        return self.dp_friction_pa + self.dp_elbows_pa + self.dp_elevation_pa + self.dp_acceleration_pa

    @property
    def dp_share(self) -> float | None:
        """細管總壓降占可用壓差的比例；其餘是膨脹閥的壓差。非兩相細管為 None。"""
        return self.dp_total_pa / self.available_dp_pa if self.available_dp_pa else None

    @property
    def dp_friction_with_elbows_pa(self) -> float:
        """含彎頭的摩擦壓降（恆非負）。

回傳：
    直管摩擦＋彎頭，單位 Pa。"""
        return self.dp_friction_pa + self.dp_elbows_pa


@dataclass(frozen=True)
class LineEvent:
    """管路在某處失去有效性（閃蒸、非蒸氣、負壓、物性超出範圍…）；之後不再推進。"""

    role: str
    tube: ResolvedTube
    code: FailureCode
    position_m: float
    pressure_pa: float | None
    enthalpy_j_kg: float | None
    margin_k: float | None
    message: str
    partial_profile: tuple[ProfileSample, ...] = field(default=(), repr=False)
    two_phase: bool = False
    """是否為室外節流的兩相細管。"""


@dataclass(frozen=True)
class LiquidFlash(LineEvent):
    """液管在入口之後某處越過飽和液邊界（閃蒸）；``position_m`` 是第一次到達邊界的位置。"""


@dataclass(frozen=True)
class SaturationLimit(LineEvent):
    """入口即在飽和邊界（例如 SC₄ = 0），不列入已確認全程過冷。"""


@dataclass(frozen=True)
class InvalidPhysicalState(LineEvent):
    """非正壓力或吸氣管失去單相蒸氣等物理上無效的狀態。"""


@dataclass(frozen=True)
class SolverFailure(LineEvent):
    """物性超出範圍或數值求解失敗。"""


LineResult = LineSolution | LiquidFlash | SaturationLimit | InvalidPhysicalState | SolverFailure | DataMissing


@dataclass(frozen=True)
class StatePoint:
    """八狀態點之一。``source`` 說明此點由何者決定（輸入、物性、管路推進…）。"""

    key: str
    label: str
    pressure_pa: float
    temperature_k: float
    enthalpy_j_kg: float
    entropy_j_kg_k: float
    density_kg_m3: float
    quality: float | None
    phase: str
    source: str
    coincides_with: str = ""


@dataclass(frozen=True)
class Performance:
    """循環性能（全部 SI）。"""

    mass_flow_kg_s: float
    capacity_w: float
    compressor_power_w: float
    heat_rejection_w: float
    cop: float
    energy_balance_residual_w: float


@dataclass(frozen=True)
class PipedCycle:
    """八狀態點循環與性能。"""

    states: dict[str, StatePoint]
    evaporating_pressure_pa: float
    condensing_pressure_pa: float
    performance: Performance
    reference_state: str
    condensing_dew_temperature_k: float
    """冷凝壓力下的露點溫度（排氣過熱度基準；純冷媒即 T_c）。"""


@dataclass(frozen=True)
class Boundary:
    """狀態 4、8 與位能修正後的質量流率（與管徑、壓降無關）。"""

    evaporating_pressure_pa: float
    condensing_pressure_pa: float
    state4: StatePoint
    state8: StatePoint
    net_height_m: float
    h5_j_kg: float
    mass_flow_study_kg_s: float
    mass_flow_baseline_kg_s: float


@dataclass(frozen=True)
class Baseline:
    """無管路基準（管長、彎頭等效長度、高差皆 0）。"""

    boundary: Boundary
    cycle: PipedCycle


@dataclass(frozen=True)
class CombinationKey:
    """液管＋吸氣管的組合鍵。"""

    liquid_size_id: str
    suction_size_id: str


@dataclass(frozen=True)
class ValidCombination:
    """兩管全程有效：有完整循環與性能。"""

    key: CombinationKey
    liquid: LineSolution
    suction: LineSolution
    cycle: PipedCycle
    delta_cop: float
    delta_cop_percent: float


@dataclass(frozen=True)
class InvalidCombination:
    """其中一管無效或缺資料：沒有 COP、功與下游狀態，只保留診斷。"""

    key: CombinationKey
    side: str
    """造成無效的管別（``liquid`` 或 ``suction``）。"""
    cause: LineResult


CombinationResult = ValidCombination | InvalidCombination


MIN_SC_K = 0.5
"""液管沿程最低過冷度的淘汰門檻：只排除貼近飽和線的管徑（專案設定）。"""
REFERENCE_SC_K = 2.0
"""液管過冷裕量參考值。低於只提醒，不淘汰管徑。"""
REFERENCE_DT_K = 1.0
"""摩擦等效飽和溫差的設計參考。超過只提醒，不淘汰管徑。"""
MAX_SUCTION_DT_K = 1.5
"""吸氣管自動選型的摩擦等效溫差上限（專案設定，不是標準規定值）。"""


MAX_THIN_DP_SHARE = 0.43
"""室外節流細管總壓降占冷凝與蒸發壓差的上限，其餘留給膨脹閥（專案設定，不是標準規定值）。

以日立 R32 NP 系列的實際細管校準：8.7 kW 用 2 分（0.33），11 kW 改用 3 分（2 分時為 0.45）。
條件為 15 m、上升 5 m、Te 7 °C、Tc 45 °C。
"""
MAX_THIN_DP_SHARE_BY_FLUID = {"R410A": 0.48}
"""另行校準的冷媒。R410A 8 kW 有日立與三菱重工用 2 分（0.475）；各廠並不一致，見 docs/split_ac/reference_digest.md。"""
MIXED_THIN_CAPACITY_W = {"R410A": (7000.0, 9200.0)}
"""查到的原廠機型中，同級能力有 2 分也有 3 分細管的範圍。"""


def max_thin_dp_share(fluid: str) -> float:
    """該冷媒的細管壓降占比上限；沒有另行校準的冷媒沿用 R32 的數值。"""
    return MAX_THIN_DP_SHARE_BY_FLUID.get(fluid.strip().upper(), MAX_THIN_DP_SHARE)


def thin_sizes_vary_by_maker(fluid: str, capacity_w: float) -> bool:
    """此冷媒與能力是否落在各廠細管尺寸不一致的範圍。"""
    low, high = MIXED_THIN_CAPACITY_W.get(fluid.strip().upper(), (math.inf, -math.inf))
    return low <= capacity_w <= high


def friction_threshold_k(role: str) -> float:
    """畫面與圖表對照的等效溫差：吸氣管是淘汰上限，液管是提醒用參考值。"""
    return MAX_SUCTION_DT_K if role == "suction" else REFERENCE_DT_K


def design_issues(line: LineSolution, limit_pa: float | None) -> tuple[str, ...]:
    """會淘汰管徑的條件，使用未四捨五入的數值。

    液管只看過冷裕量：理論 COP 不受液管壓降影響，只要不閃蒸、也不貼近飽和線即可。
    室外節流的兩相細管看總壓降是否超過上限，因為它占用膨脹閥的可用壓差。
    吸氣管看摩擦（含彎頭、不含高差）是否超過上限。"""
    if line.two_phase:
        return ("壓降超限",) if line.dp_share is None or line.dp_share > line.max_dp_share else ()
    if line.role in LIQUID_ROLES:
        return ("過冷裕量不足",) if line.min_margin_k <= MIN_SC_K else ()
    if limit_pa is None:
        return ("無法判定",)
    return ("壓降超限",) if line.dp_friction_with_elbows_pa > limit_pa else ()


LOW_SC_NOTICE = "過冷低於參考值"
FRICTION_NOTICE = "摩擦超過參考值"


def design_notices(line: LineSolution) -> tuple[str, ...]:
    """只提醒、不淘汰的條件。兩相細管沒有過冷度，也不影響理論 COP，因此沒有這類提醒。"""
    if line.two_phase:
        return ()
    notices = []
    if line.role in LIQUID_ROLES and line.min_margin_k < REFERENCE_SC_K:
        notices.append(LOW_SC_NOTICE)
    dt = line.profile[-1].friction_delta_t_k
    if dt is None:
        notices.append("無法換算摩擦溫差")
    elif dt > REFERENCE_DT_K:
        notices.append(FRICTION_NOTICE)
    return tuple(notices)
