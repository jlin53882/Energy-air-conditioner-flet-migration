"""WP4 管路模型：單相 Darcy-Weisbach、反向選管／最大長度、情境掃描與均相流兩相壓降。

- 長度一律為實際物理長度（由配管或量測取得）；不從冷量反算長度。
- 管件以 ΣK 計入；等效長度不用於容積（本模組不接受等效長度，避免重複計入）。
- 摩擦係數：Re < 2300 層流 64/Re；Re > 4000 Colebrook；2300–4000 轉捩區以 Re 線性內插
  f_lam(2300) 與 f_turb(4000)（明示的工程策略，不代表轉捩區物理精確）。
- 單相式只用於單相管段；兩相管段使用 :func:`two_phase_homogeneous_segment`。
"""

from __future__ import annotations

from domain.number_format import display_number

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from . import formulas as F
from .properties import TracedPropertyProvider
from .trace import CalculationTrace

GRAVITY = 9.80665
RE_LAMINAR_MAX = 2300.0
RE_TURBULENT_MIN = 4000.0


@dataclass(frozen=True)
class PipeSegment:
    """管段資料。``length_m`` 為實際物理長度；``fitting_volume_m3`` 為實際管件內容積（已知時）。"""

    segment_id: str
    from_node: str
    to_node: str
    circuit: str  # refrigerant | water
    phase: str  # liquid | vapor | two_phase | water
    length_m: float
    inner_diameter_m: float
    roughness_m: float = 1.5e-6
    elevation_change_m: float = 0.0
    k_total: float = 0.0
    fitting_volume_m3: float = 0.0
    outer_diameter_m: float | None = None
    material: str = ""
    insulation: str = ""
    enabled_modes: tuple[str, ...] = ("cooling",)
    length_source: str = ""

    def __post_init__(self) -> None:
        """檢查幾何。

回傳：
            無。

引發：
            ValueError：長度為負、內徑非正或粗糙度為負時。"""
        if not (math.isfinite(self.length_m) and self.length_m >= 0):
            raise ValueError(f"管段 {self.segment_id}：長度必須為非負有限值。")
        if not (math.isfinite(self.inner_diameter_m) and self.inner_diameter_m > 0):
            raise ValueError(f"管段 {self.segment_id}：內徑必須大於 0。")
        if self.roughness_m < 0 or self.k_total < 0 or self.fitting_volume_m3 < 0:
            raise ValueError(f"管段 {self.segment_id}：粗糙度、K 與管件容積不可為負。")
        if self.circuit not in ("refrigerant", "water"):
            raise ValueError(f"管段 {self.segment_id}：circuit 必須為 refrigerant 或 water。")


@dataclass(frozen=True)
class SinglePhaseResult:
    """單相管段結果。"""

    segment_id: str
    area_m2: float
    volume_m3: float
    velocity_m_s: float
    reynolds: float
    regime: str
    friction_factor: float | None
    dp_friction_pa: float
    dp_minor_pa: float
    dp_elevation_pa: float
    dp_total_pa: float
    mass_kg: float
    saturation_temperature_drop_k: float | None = None
    warnings: tuple[str, ...] = ()


def darcy_friction(reynolds: float, rel_roughness: float, trace: CalculationTrace | None) -> tuple[float, str]:
    """依流態求 Darcy 摩擦係數。

參數：
    reynolds: Re（> 0）。
    rel_roughness: ε/D。
    trace: 演算紀錄。

回傳：
    (f, 流態說明)。"""
    if reynolds < RE_LAMINAR_MAX:
        return F.PIP_FLAM.evaluate(trace, Re=reynolds), "層流"
    if reynolds > RE_TURBULENT_MIN:
        return F.colebrook_friction(reynolds, rel_roughness, trace), "紊流"
    f_lam = 64.0 / RE_LAMINAR_MAX
    f_turb = F.colebrook_friction(RE_TURBULENT_MIN, rel_roughness, trace)
    weight = (reynolds - RE_LAMINAR_MAX) / (RE_TURBULENT_MIN - RE_LAMINAR_MAX)
    f = f_lam + weight * (f_turb - f_lam)
    if trace is not None:
        trace.note("轉捩區摩擦係數策略",
                   f"2300 < Re = {display_number(reynolds, '.6g')} < 4000：f 以 Re 線性內插 f_lam(2300) = {display_number(f_lam, '.6g')} 與 f_turb(4000) = {display_number(f_turb, '.6g')}，"
                   f"得 f = {display_number(f, '.10g')}。此為明示工程策略，轉捩區實際摩擦不確定。",
                   warnings=["管段位於轉捩區，摩擦係數不確定"])
    return f, "轉捩區（內插）"


def single_phase_segment(segment: PipeSegment, *, mass_flow_kg_s: float, density_kg_m3: float, viscosity_pa_s: float,
                         trace: CalculationTrace, sources: dict[str, str] | None = None,
                         saturation_drop: Callable[[float], float] | None = None,
                         friction_override: float | None = None) -> SinglePhaseResult:
    """單相管段：流速、Re、摩擦係數、直管／局部／高差壓降、容積與存量。

參數：
    segment: 管段。
    mass_flow_kg_s: 質量流率（≥ 0；零流量時摩擦與局部壓降為 0）。
    density_kg_m3: 密度（沿程固定）。
    viscosity_pa_s: 黏度。
    trace: 演算紀錄。
    sources: 來源。
    saturation_drop: 選填，由壓降求等效飽和溫度下降的函式（冷媒蒸氣管用）。
    friction_override: 指定 Darcy f（只用於有明確來源的示範案例；會標示）。

回傳：
    SinglePhaseResult。

引發：
    ValueError：管段標為兩相，或流率為負時。"""
    if segment.phase == "two_phase":
        raise ValueError(f"管段 {segment.segment_id} 為兩相，不可使用單相壓降式。")
    if mass_flow_kg_s < 0:
        raise ValueError("質量流率不可為負（流向以管段起訖定義）。")
    sources = dict(sources or {})
    warnings: list[str] = []
    with trace.group(f"管段 {segment.segment_id}（{segment.from_node} → {segment.to_node}，單相）",
                     "Darcy-Weisbach；實際長度；固定物性", circuit=segment.circuit, phase=segment.phase):
        area = F.PIP_AREA.evaluate(trace, sources=sources, D=segment.inner_diameter_m)
        volume = F.PIP_VOL.evaluate(trace, title="直管內容積", sources={"L": segment.length_source or "管段資料"},
                                    A=area, L=segment.length_m)
        total_volume = volume + segment.fitting_volume_m3
        velocity = F.PIP_VEL.evaluate(trace, sources=sources, m_r=mass_flow_kg_s, rho=density_kg_m3, A=area)
        reynolds = F.PIP_RE.evaluate(trace, sources=sources, rho=density_kg_m3, v=velocity, D=segment.inner_diameter_m,
                                     mu=viscosity_pa_s)
        if mass_flow_kg_s == 0:
            f = None
            regime = "零流量"
            dp_f = dp_k = 0.0
            trace.note("零流量", "流速為 0：摩擦與局部壓降為 0，摩擦係數不適用。")
        else:
            if friction_override is not None:
                f, regime = friction_override, "指定 f（示範）"
                trace.note("指定摩擦係數", f"使用指定 Darcy f = {f}（示範案例輸入，非由 Re 計算）")
            else:
                f, regime = darcy_friction(reynolds, segment.roughness_m / segment.inner_diameter_m, trace)
            dp_f = F.PIP_DPF.evaluate(trace, f_D=f, L=segment.length_m, D=segment.inner_diameter_m, rho=density_kg_m3, v=velocity)
            dp_k = F.PIP_DPK.evaluate(trace, sources={"K": "管件 ΣK"}, K=segment.k_total, rho=density_kg_m3, v=velocity)
        dp_z = F.PIP_DPZ.evaluate(trace, rho=density_kg_m3, g=GRAVITY, dz=segment.elevation_change_m)
        dp_total = dp_f + dp_k + dp_z
        trace.note("總壓差", f"ΔP_total = ΔP_f + ΔP_m + ΔP_z = {display_number(dp_f, '.10g')} + {display_number(dp_k, '.10g')} + {display_number(dp_z, '.10g')} = {display_number(dp_total, '.10g')} Pa"
                   "（正值為壓力下降；高差項出口較高為正）")
        mass = F.INV_MASS.evaluate(trace, title="管段存量 M = ρ·V（直管 + 已知管件容積）", rho=density_kg_m3, V=total_volume)
        sat_drop = None
        if saturation_drop is not None and dp_f + dp_k > 0:
            sat_drop = saturation_drop(dp_f + dp_k)
            trace.note("等效飽和溫度下降", f"ΔT_sat = {display_number(sat_drop, '.6g')} K（摩擦 + 局部壓降對應的飽和溫度差）")
        if segment.circuit == "refrigerant" and segment.phase == "vapor" and dp_total > 0.05 * 1e5:
            warnings.append("氣態冷媒管壓降較大：固定密度假設可能不足，應分段更新物性")
    return SinglePhaseResult(segment.segment_id, area, total_volume, velocity, reynolds, regime, f, dp_f, dp_k, dp_z,
                             dp_total, mass, sat_drop, tuple(warnings))


# ------------------------------------------------------------------ 反向計算與掃描
STANDARD_COPPER_ID_M: tuple[tuple[str, float], ...] = (
    # 外徑 × 壁厚（常見冷媒銅管，示範清單；實際選用需依規範與耐壓審查）
    ("1/4\" × 0.8 mm", 0.00475),
    ("3/8\" × 0.8 mm", 0.00793),
    ("1/2\" × 0.8 mm", 0.01110),
    ("5/8\" × 1.0 mm", 0.01388),
    ("3/4\" × 1.0 mm", 0.01705),
    ("7/8\" × 1.0 mm", 0.02023),
    ("1-1/8\" × 1.0 mm", 0.02658),
)


@dataclass(frozen=True)
class SizingRow:
    """選管表一列。"""

    label: str
    inner_diameter_m: float
    velocity_m_s: float
    dp_total_pa: float
    feasible: bool
    reason: str


@dataclass(frozen=True)
class SizingResult:
    """反向選管結果。``selected`` 為 None 表示無可行解。"""

    rows: tuple[SizingRow, ...]
    selected: SinglePhaseResult | None
    selected_label: str | None
    message: str


def size_pipe(template: PipeSegment, *, mass_flow_kg_s: float, density_kg_m3: float, viscosity_pa_s: float,
              max_dp_pa: float, max_velocity_m_s: float, min_velocity_m_s: float = 0.0,
              candidates: Sequence[tuple[str, float]] = STANDARD_COPPER_ID_M,
              trace: CalculationTrace) -> SizingResult:
    """給定流量與容許壓降／流速，於候選管規中選最小可行管徑，並以選定管徑完整重算。

參數：
    template: 管段樣板（長度、K、高差等；內徑由候選覆寫）。
    mass_flow_kg_s: 質量流率。
    density_kg_m3: 密度。
    viscosity_pa_s: 黏度。
    max_dp_pa: 容許總壓降。
    max_velocity_m_s: 容許最大流速。
    min_velocity_m_s: 最低流速（例如回油篩查門檻；無依據時為 0，並標示待確認）。
    candidates: (標籤, 內徑) 候選。
    trace: 演算紀錄。

回傳：
    SizingResult。"""
    rows: list[SizingRow] = []
    chosen: tuple[str, float] | None = None
    with trace.group("反向選管", f"容許 ΔP ≤ {display_number(max_dp_pa, 'g')} Pa、v ≤ {display_number(max_velocity_m_s, 'g')} m/s、v ≥ {display_number(min_velocity_m_s, 'g')} m/s"):
        with trace.suppressed():
            for label, diameter in sorted(candidates, key=lambda item: item[1]):
                seg = _replace_diameter(template, diameter)
                result = single_phase_segment(seg, mass_flow_kg_s=mass_flow_kg_s, density_kg_m3=density_kg_m3,
                                              viscosity_pa_s=viscosity_pa_s, trace=trace)
                reasons = []
                if result.dp_total_pa > max_dp_pa:
                    reasons.append("壓降超過")
                if result.velocity_m_s > max_velocity_m_s:
                    reasons.append("流速過高")
                if result.velocity_m_s < min_velocity_m_s:
                    reasons.append("流速過低")
                feasible = not reasons
                rows.append(SizingRow(label, diameter, result.velocity_m_s, result.dp_total_pa, feasible, "、".join(reasons) or "可行"))
                if feasible and chosen is None:
                    chosen = (label, diameter)
        trace.note("選管掃描表", "；".join(f"{r.label}: v={display_number(r.velocity_m_s, '.4g')} m/s, ΔP={display_number(r.dp_total_pa, '.4g')} Pa, {r.reason}" for r in rows))
        if chosen is None:
            trace.note("選管結果", "候選管規中無可行解", warnings=["反向選管無可行解"])
            return SizingResult(tuple(rows), None, None, "候選管規中無可行解（需放寬條件或改變配置）")
        selected = single_phase_segment(_replace_diameter(template, chosen[1]), mass_flow_kg_s=mass_flow_kg_s,
                                        density_kg_m3=density_kg_m3, viscosity_pa_s=viscosity_pa_s, trace=trace)
    return SizingResult(tuple(rows), selected, chosen[0], f"選用 {chosen[0]}（候選中最小可行內徑），已以該管規重新計算")


def max_allowable_length(template: PipeSegment, *, mass_flow_kg_s: float, density_kg_m3: float, viscosity_pa_s: float,
                         max_dp_pa: float, trace: CalculationTrace) -> float | None:
    """固定管徑與物性下，求總壓降不超過容許值的最大實際長度（壓降對長度為線性）。

參數：
    template: 管段樣板（長度欄位不使用）。
    mass_flow_kg_s: 質量流率。
    density_kg_m3: 密度。
    viscosity_pa_s: 黏度。
    max_dp_pa: 容許總壓降。
    trace: 演算紀錄。

回傳：
    最大長度（m）；局部與高差壓降已超過容許值時為 None（無可行解）。"""
    with trace.group("最大允許長度", f"ΔP_f(L) + ΔP_m + ΔP_z ≤ {display_number(max_dp_pa, 'g')} Pa"):
        unit = single_phase_segment(_replace_length(template, 1.0), mass_flow_kg_s=mass_flow_kg_s,
                                    density_kg_m3=density_kg_m3, viscosity_pa_s=viscosity_pa_s, trace=trace)
        fixed = unit.dp_minor_pa + unit.dp_elevation_pa
        per_m = unit.dp_friction_pa
        if per_m <= 0:
            trace.note("最大長度", "摩擦壓降為 0（零流量）：長度不受壓降限制")
            return math.inf
        length = (max_dp_pa - fixed) / per_m
        if length < 0:
            trace.note("最大長度", f"局部＋高差壓降 {display_number(fixed, '.6g')} Pa 已超過容許值，無可行長度", warnings=["最大長度無可行解"])
            return None
        trace.note("最大長度", f"L_max = (ΔP_allow − ΔP_m − ΔP_z) / (ΔP_f/L) = ({display_number(max_dp_pa, '.10g')} − {display_number(fixed, '.10g')}) / {display_number(per_m, '.10g')} = {display_number(length, '.10g')} m")
    return length


@dataclass(frozen=True)
class ScanPoint:
    """管路情境掃描點。"""

    scenario: str
    length_m: float
    diameter_label: str
    inner_diameter_m: float
    velocity_m_s: float
    dp_total_pa: float
    volume_m3: float
    mass_kg: float


def scan_pipes(template: PipeSegment, *, lengths: Sequence[tuple[str, float]], diameters: Sequence[tuple[str, float]],
               mass_flow_kg_s: float, density_kg_m3: float, viscosity_pa_s: float,
               trace: CalculationTrace) -> list[ScanPoint]:
    """長度情境 × 管徑組合掃描（示範長度不是實際配管）。

參數：
    template: 管段樣板。
    lengths: (情境名稱, 長度)。
    diameters: (標籤, 內徑)。
    mass_flow_kg_s: 質量流率。
    density_kg_m3: 密度。
    viscosity_pa_s: 黏度。
    trace: 演算紀錄。

回傳：
    掃描點清單。"""
    points: list[ScanPoint] = []
    with trace.group("管路情境掃描", "短／中／長示範長度 × 管徑；不是實際配管"):
        with trace.suppressed():
            for scenario, length in lengths:
                for label, diameter in diameters:
                    seg = _replace_length(_replace_diameter(template, diameter), length)
                    r = single_phase_segment(seg, mass_flow_kg_s=mass_flow_kg_s, density_kg_m3=density_kg_m3,
                                             viscosity_pa_s=viscosity_pa_s, trace=trace)
                    points.append(ScanPoint(scenario, length, label, diameter, r.velocity_m_s, r.dp_total_pa, r.volume_m3, r.mass_kg))
    return points


def _replace_diameter(segment: PipeSegment, diameter: float) -> PipeSegment:
    """回傳換內徑的管段。"""
    from dataclasses import replace

    return replace(segment, inner_diameter_m=diameter)


def _replace_length(segment: PipeSegment, length: float) -> PipeSegment:
    """回傳換長度的管段。"""
    from dataclasses import replace

    return replace(segment, length_m=length)


# ------------------------------------------------------------------ 兩相（均相流）
@dataclass(frozen=True)
class TwoPhaseResult:
    """均相流兩相管段結果。``reliable`` 為 False 時壓降不可作為可靠估算。"""

    segment_id: str
    reliable: bool
    message: str
    dp_friction_pa: float | None
    dp_acceleration_pa: float | None
    dp_elevation_pa: float | None
    dp_total_pa: float | None
    inlet_quality: float | None
    outlet_quality: float | None
    outlet_pressure_pa: float | None
    profile: tuple[dict[str, float], ...] = field(default_factory=tuple)


def two_phase_homogeneous_segment(properties: TracedPropertyProvider, segment: PipeSegment, *, fluid: str,
                                  reference_state: str, inlet_pressure_pa: float, enthalpy_j_kg: float,
                                  mass_flow_kg_s: float, trace: CalculationTrace, n_segments: int = 10) -> TwoPhaseResult:
    """均相流（HEM）絕熱兩相管段：分段更新物性，含摩擦、加速與重力項。

適用範圍：均相假設在高質量通量、氣液速度差小時較合理；低質量通量（分層／環狀流）可能有顯著誤差。
本實作未經實驗驗證，屬「條件式支援」。任何分段離開兩相區（乾度 ≤ 0 或 ≥ 1）或壓力不為正時，
回傳 ``reliable=False``「兩相壓降未能可靠估算」，不改用單相式。

參數：
    properties: 物性服務。
    segment: 管段（phase 應為 two_phase）。
    fluid: 冷媒。
    reference_state: 參考基準。
    inlet_pressure_pa: 進口絕對壓力。
    enthalpy_j_kg: 比焓（絕熱，沿程不變）。
    mass_flow_kg_s: 質量流率。
    trace: 演算紀錄。
    n_segments: 分段數。

回傳：
    TwoPhaseResult。"""
    if n_segments < 1:
        raise ValueError("分段數必須 ≥ 1。")
    profile: list[dict[str, float]] = []
    with trace.group(f"管段 {segment.segment_id}（兩相均相流）", "HEM：ρ_h、McAdams 黏度、摩擦＋加速＋重力，分段更新物性"):
        trace.note("兩相壓降適用範圍", "均相流模型（滑移比 1）；條件式支援、未經實驗驗證；離開兩相區即停止並回報不可靠。",
                   warnings=["兩相壓降為均相流條件式估算"])
        area = F.PIP_AREA.evaluate(trace, D=segment.inner_diameter_m)
        G = F.PIP_MFLUX.evaluate(trace, m_r=mass_flow_kg_s, A=area)
        dl = segment.length_m / n_segments
        dz = segment.elevation_change_m / n_segments
        p = inlet_pressure_pa
        totals = {"f": 0.0, "a": 0.0, "z": 0.0}
        x_in = x = None

        def local(pressure: float) -> dict[str, float] | None:
            """查詢局部兩相性質；離開兩相區回傳 None。"""
            state = properties.state(fluid, [("P", pressure), ("H", enthalpy_j_kg)], reference_state, "兩相局部狀態")
            q = float(state["Q"])
            if not 0.0 < q < 1.0:
                return None
            liq = properties.state(fluid, [("P", pressure), ("Q", 0.0)], reference_state, "局部飽和液")
            vap = properties.state(fluid, [("P", pressure), ("Q", 1.0)], reference_state, "局部飽和氣")
            mu_l = properties.transport_si(fluid, [("P", pressure), ("Q", 0.0)], "局部飽和液黏度")["VISCOSITY"]
            mu_g = properties.transport_si(fluid, [("P", pressure), ("Q", 1.0)], "局部飽和氣黏度")["VISCOSITY"]
            rho_h = F.TP_RHO_HEM.compute(x=q, rho_g=float(vap["D"]), rho_l=float(liq["D"]))
            return {"x": q, "rho_l": float(liq["D"]), "rho_g": float(vap["D"]), "mu_l": mu_l, "mu_g": mu_g, "rho_h": rho_h}

        for index in range(n_segments):
            with trace.suppressed() if index not in (0, n_segments - 1) else _nullcontext():
                here = local(p)
                if here is None:
                    return _unreliable(segment, trace, "分段進口離開兩相區", x_in, profile)
                if x_in is None:
                    x_in = here["x"]
                rho_h = F.TP_RHO_HEM.evaluate(trace, x=here["x"], rho_g=here["rho_g"], rho_l=here["rho_l"])
                mu_tp = F.TP_MU.evaluate(trace, x=here["x"], mu_g=here["mu_g"], mu_l=here["mu_l"])
                v = F.PIP_VEL.evaluate(trace, title="均相速度", m_r=mass_flow_kg_s, rho=rho_h, A=area)
                re = F.PIP_RE.evaluate(trace, title="兩相雷諾數（McAdams 黏度）", rho=rho_h, v=v, D=segment.inner_diameter_m, mu=mu_tp)
                f, _ = darcy_friction(re, segment.roughness_m / segment.inner_diameter_m, trace)
                dp_f = F.PIP_DPF.evaluate(trace, f_D=f, L=dl, D=segment.inner_diameter_m, rho=rho_h, v=v)
                dp_z = F.PIP_DPZ.evaluate(trace, rho=rho_h, g=GRAVITY, dz=dz)
                p_out = p - dp_f - dp_z
                if p_out <= 0:
                    return _unreliable(segment, trace, "分段出口壓力不為正", x_in, profile)
                there = local(p_out)
                if there is None:
                    return _unreliable(segment, trace, "分段出口離開兩相區", x_in, profile)
                dp_a = F.TP_DPACC.evaluate(trace, G=G, rho_in=rho_h, rho_out=there["rho_h"])
                p_out -= dp_a
                if p_out <= 0:
                    return _unreliable(segment, trace, "加速壓降後壓力不為正", x_in, profile)
            totals["f"] += dp_f
            totals["a"] += dp_a
            totals["z"] += dp_z
            profile.append({"index": index, "p_in_pa": p, "p_out_pa": p_out, "x": here["x"], "rho_h": rho_h,
                            "dp_f": dp_f, "dp_a": dp_a, "dp_z": dp_z})
            p = p_out
        final = local(p)
        if final is None:
            return _unreliable(segment, trace, "出口離開兩相區", x_in, profile)
        x = final["x"]
        total = totals["f"] + totals["a"] + totals["z"]
        trace.note("兩相壓降合計", f"ΔP = ΔP_f {display_number(totals['f'], '.10g')} + ΔP_a {display_number(totals['a'], '.10g')} + ΔP_z {display_number(totals['z'], '.10g')} = {display_number(total, '.10g')} Pa"
                   f"（{n_segments} 段；中間分段的詳細步驟在 SUMMARY 模式下省略，數值不變）")
    return TwoPhaseResult(segment.segment_id, True, "均相流條件式估算（未經實驗驗證）", totals["f"], totals["a"], totals["z"],
                          total, x_in, x, p, tuple(profile))


class _nullcontext:
    """簡易 null context。"""

    def __enter__(self) -> None:
        """進入。"""
        return None

    def __exit__(self, *exc: object) -> None:
        """離開。"""
        return None


def _unreliable(segment: PipeSegment, trace: CalculationTrace, reason: str, x_in: float | None,
                profile: list[dict[str, float]]) -> TwoPhaseResult:
    """回報兩相壓降不可靠。"""
    message = f"兩相壓降未能可靠估算：{reason}"
    trace.note("兩相壓降失敗", message, warnings=[message])
    return TwoPhaseResult(segment.segment_id, False, message, None, None, None, None, x_in, None, None, tuple(profile))


def saturation_temperature_drop(properties: TracedPropertyProvider, *, fluid: str, reference_state: str,
                                pressure_pa: float, quality: float) -> Callable[[float], float]:
    """建立「壓降 → 飽和溫度下降」函式（露點 Q=1 或泡點 Q=0）。

參數：
    properties: 物性服務。
    fluid: 冷媒。
    reference_state: 參考基準。
    pressure_pa: 管段進口絕對壓力。
    quality: 0（泡點）或 1（露點）。

回傳：
    函式。"""
    def drop(dp: float) -> float:
        """飽和溫度差。"""
        t_in = float(properties.state(fluid, [("P", pressure_pa), ("Q", quality)], reference_state, "管段進口飽和溫度")["T"])
        t_out = float(properties.state(fluid, [("P", pressure_pa - dp), ("Q", quality)], reference_state, "管段出口飽和溫度")["T"])
        return t_in - t_out

    return drop
