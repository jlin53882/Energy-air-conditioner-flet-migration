"""敏感度掃描：固定一份基準案例，一次只改一個變因（管徑、總長、垂直比例、SC₄），逐點求解。

- 每點重用既有求解器（邊界、兩條管路推進、組合）；質量流率與壓縮功由各點自己重算。
- 相對無管路基準：每個點用「相同熱力輸入」的基準（SC₄ 改變不會被誤算成管路效果）。
- 單點物理無效／缺資料只標記該點與原因，不影響其他點；程式異常才中止掃描。
- 結果可雜湊、可重現：請求（凍結）＋模型版本＋管規版本決定指紋。
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from dataclasses import dataclass, replace

from domain.engineering.piping_design import MODEL_VERSION
from domain.engineering.piping_design.catalog import CATALOG_VERSION, SIZE_IDS
from domain.engineering.piping_design.common import LIQUID_ROLE, SUCTION_ROLE, PipingDesignInputError
from domain.engineering.piping_design.cycle import solve_baseline, solve_boundary
from domain.engineering.piping_design.inputs import PipeSelection, StudyConditions, with_route
from domain.engineering.piping_design.properties import FluidModel, PipingPropertyProvider
from domain.engineering.piping_design.results import MAX_SUCTION_DT_K, ValidCombination, design_issues, design_notices
from domain.engineering.piping_design.study import combine, saturation_drop, solve_line

from .plain import plain_number
from .presentation import STATUS_LABELS, Fmt, failure_message, oil_assessment_at, size_label, status_of, thin_name

MODES = {
    "diameter": "管徑", "capacity": "能力", "length": "總長", "vertical": "垂直比例", "subcooling": "出口 SC",
}
MAX_POINTS = 60
MODE_UNITS = {"capacity": "kW", "diameter": "", "length": "m", "vertical": "%", "subcooling": "K"}
"""掃描軸的內部（SI）單位；``vertical`` 為垂直長度占總長的百分比。"""


@dataclass(frozen=True)
class SweepRequest:
    """不可變的掃描請求（全部 SI；起訖與步距對應 ``MODE_UNITS``）。"""

    base: StudyConditions
    selection: PipeSelection
    mode: str
    role: str = SUCTION_ROLE
    """管徑模式要掃哪一條管（另一條固定為 selection 內的尺寸）。"""
    start: float = 0.0
    stop: float = 0.0
    step: float = 1.0
    oil_reference_m_s: float = 7.62

    def axis_values(self) -> list[float]:
        """掃描軸數值（含起點與終點；浮點累積誤差以乘法避免）。

回傳：
    數值清單；管徑模式不使用。

引發：
    PipingDesignInputError：範圍、步距、點數或端點不合理時。"""
        if self.mode == "diameter":
            return []
        if self.mode == "vertical" and self.base.route:
            raise PipingDesignInputError("多段管路沒有單一的垂直比例，不能掃描；請改掃總長、能力或管徑")
        for name, value in (("起點", self.start), ("終點", self.stop), ("步距", self.step)):
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                raise PipingDesignInputError(f"{name}請輸入有限數值")
        if self.step <= 0:
            raise PipingDesignInputError("步距必須大於 0")
        if self.stop < self.start:
            raise PipingDesignInputError("終點不可小於起點")
        count = int(math.floor((self.stop - self.start) / self.step + 1e-9)) + 1
        if count > MAX_POINTS:
            raise PipingDesignInputError(f"點數 {count} 超過上限 {MAX_POINTS}，請放大步距或縮小範圍")
        values = [self.start + i * self.step for i in range(count)]
        if abs(values[-1] - self.stop) > 1e-9 * max(1.0, abs(self.stop)):
            values.append(self.stop)  # 端點規則：終點一定納入
        if self.mode == "capacity" and values[0] <= 0:
            raise PipingDesignInputError("冷凍能力起點必須大於 0")
        if self.mode == "length" and values[0] <= 0:
            raise PipingDesignInputError("總長起點必須大於 0（無管路參考請看基準）")
        if self.mode == "vertical" and (values[0] < 0 or values[-1] > 100):
            raise PipingDesignInputError("垂直比例必須介於 0～100%")
        if self.mode == "subcooling" and values[0] < 0:
            raise PipingDesignInputError("SC₄ 不可為負")
        return values

    def fingerprint(self) -> str:
        """請求指紋（含模型與管規版本）。

回傳：
    16 碼十六進位字串。"""
        payload = {
            "base": self.base.to_dict(), "sel": [self.selection.liquid_size_id, self.selection.suction_size_id],
            "mode": self.mode, "role": self.role, "range": [self.start, self.stop, self.step],
            "oil": self.oil_reference_m_s, "model": MODEL_VERSION, "catalog": CATALOG_VERSION,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class SweepPoint:
    """一個掃描點（SI）。無效點保留 ``status`` 與 ``reason``，所有數值為 None。"""

    index: int
    x: float | None
    label: str
    status: str
    reason: str
    liquid_id: str
    suction_id: str
    total_length_m: float
    vertical_length_m: float
    subcooling_k: float
    cop: float | None = None
    baseline_cop: float | None = None
    delta_cop: float | None = None
    delta_cop_percent: float | None = None
    capacity_w: float | None = None
    power_w: float | None = None
    mass_flow_kg_s: float | None = None
    liquid_dp_friction_pa: float | None = None
    liquid_dp_elevation_pa: float | None = None
    liquid_dp_total_pa: float | None = None
    suction_dp_friction_pa: float | None = None
    suction_dp_elevation_pa: float | None = None
    suction_dp_total_pa: float | None = None
    min_subcooling_k: float | None = None
    min_subcooling_position_m: float | None = None
    suction_max_velocity_m_s: float | None = None
    oil_applicable: bool | None = None
    riser_min_velocity_m_s: float | None = None
    oil_min_flow_kg_s: float | None = None
    oil_ratio: float | None = None
    """需求比例（1.0 = 100%）；無上升段時為 None 且 ``oil_applicable`` 為 False。"""
    oil_met: bool | None = None
    liquid_dt_k: float | None = None
    suction_dt_k: float | None = None
    delta_power_w: float | None = None
    design_status: str = "無法判定"
    design_notice: str = ""
    thin_dp_share: float | None = None
    """室外節流細管占可用壓差的比例；室內節流為 None（改看最低過冷度）。"""
    """只提醒、不影響是否符合條件的項目。"""


@dataclass(frozen=True)
class SweepResult:
    """一次掃描的結果。"""

    request: SweepRequest
    fingerprint: str
    points: tuple[SweepPoint, ...]
    cancelled: bool = False


def _point_conditions(request: SweepRequest, value: float) -> StudyConditions:
    base = request.base
    if request.mode == "capacity":
        return replace(base, capacity_w=value * 1000)
    if request.mode == "length" and base.route:  # 各段長度與高差等比例縮放，彎頭與零件不變
        scale = value / base.total_length_m
        return with_route(base, tuple(replace(s, length_m=s.length_m * scale, dz_m=s.dz_m * scale) for s in base.route))
    if request.mode == "length":
        return replace(base, total_length_m=value, vertical_length_m=value * base.vertical_ratio)
    if request.mode == "vertical":
        return replace(base, vertical_length_m=base.total_length_m * value / 100.0)
    if request.mode == "subcooling":
        return replace(base, subcooling_k=value)
    return base


def _solve_point(provider: PipingPropertyProvider, request: SweepRequest, index: int, x: float | None, label: str,
                 conditions: StudyConditions, liquid_id: str, suction_id: str,
                 should_cancel: Callable[[], None] | None) -> SweepPoint:
    common = dict(index=index, x=x, label=label, liquid_id=liquid_id, suction_id=suction_id,
                  total_length_m=conditions.total_length_m, vertical_length_m=conditions.vertical_length_m,
                  subcooling_k=conditions.subcooling_k)
    try:
        conditions.validate()
        model = FluidModel(provider, conditions.fluid, conditions.reference_state)
        boundary = solve_boundary(model, conditions)
        baseline = solve_baseline(model, conditions)
        liquid = solve_line(model, LIQUID_ROLE, liquid_id, conditions, boundary, should_cancel)
        suction = solve_line(model, SUCTION_ROLE, suction_id, conditions, boundary, should_cancel)
        combo = combine(model, conditions, boundary, baseline, liquid_id, suction_id, liquid, suction)
    except PipingDesignInputError as error:
        return SweepPoint(status="input", reason=str(error), **common)
    if not isinstance(combo, ValidCombination):
        return SweepPoint(status=status_of(combo), reason=failure_message(combo, Fmt()), **common)
    perf = combo.cycle.performance
    oil, item = oil_assessment_at(combo, request.oil_reference_m_s)
    applicable = bool(oil is not None and oil.applicable and item is not None)
    limit = saturation_drop(model, boundary.evaporating_pressure_pa, conditions.evaporating_temperature_k, 1.0, MAX_SUCTION_DT_K)
    named = ((thin_name(conditions), liquid), ("吸氣管", suction))
    issues = [name + issue for name, line in named for issue in design_issues(line, limit)]
    notices = [name + notice for name, line in named for notice in design_notices(line)]
    return SweepPoint(
        liquid_dt_k=liquid.profile[-1].friction_delta_t_k, suction_dt_k=suction.profile[-1].friction_delta_t_k,
        delta_power_w=perf.compressor_power_w - baseline.cycle.performance.compressor_power_w,
        design_status="、".join(issues) or "符合條件", design_notice="、".join(notices),
        status="valid", reason="", cop=perf.cop, baseline_cop=baseline.cycle.performance.cop,
        delta_cop=combo.delta_cop,
        delta_cop_percent=combo.delta_cop_percent, capacity_w=perf.capacity_w, power_w=perf.compressor_power_w,
        mass_flow_kg_s=perf.mass_flow_kg_s, liquid_dp_friction_pa=combo.liquid.dp_friction_with_elbows_pa,
        liquid_dp_elevation_pa=combo.liquid.dp_elevation_pa, liquid_dp_total_pa=combo.liquid.dp_total_pa,
        suction_dp_friction_pa=combo.suction.dp_friction_with_elbows_pa,
        suction_dp_elevation_pa=combo.suction.dp_elevation_pa, suction_dp_total_pa=combo.suction.dp_total_pa,
        min_subcooling_k=None if combo.liquid.two_phase else combo.liquid.min_margin_k,
        min_subcooling_position_m=None if combo.liquid.two_phase else combo.liquid.min_margin_position_m,
        thin_dp_share=combo.liquid.dp_share,
        suction_max_velocity_m_s=combo.suction.max_velocity_m_s, oil_applicable=applicable,
        riser_min_velocity_m_s=oil.min_riser_velocity_m_s if applicable else None,
        oil_min_flow_kg_s=item.minimum_mass_flow_kg_s if applicable else None,
        oil_ratio=item.demand_ratio if applicable else None, oil_met=item.met if applicable else None, **common,
    )


def run_sweep(provider: PipingPropertyProvider, request: SweepRequest,
              should_cancel: Callable[[], None] | None = None,
              on_progress: Callable[[int, int], None] | None = None) -> SweepResult:
    """執行掃描。

參數：
    provider: 物性服務。
    request: 凍結的掃描請求。
    should_cancel: 選用取消檢查（引發 StudyCancelled）。
    on_progress: 選用進度回呼 (完成點數, 總點數)。

回傳：
    SweepResult（每點都保留，包含無效點）。

引發：
    PipingDesignInputError：請求不合理時。
    StudyCancelled：被取消時（由呼叫端處理）。"""
    request.base.validate()
    selection = request.selection
    points: list[SweepPoint] = []
    if request.mode == "diameter":
        jobs = [(None, size_label(sid), request.base,
                 selection.liquid_size_id if request.role == SUCTION_ROLE else sid,
                 sid if request.role == SUCTION_ROLE else selection.suction_size_id) for sid in SIZE_IDS]
    elif request.mode in ("length", "vertical", "subcooling", "capacity"):
        jobs = [(v, plain_number(v, 6), _point_conditions(request, v), selection.liquid_size_id, selection.suction_size_id)
                for v in request.axis_values()]
    else:
        raise PipingDesignInputError(f"未知的掃描模式：{request.mode}")
    for index, (x, label, conditions, liquid_id, suction_id) in enumerate(jobs):
        if should_cancel is not None:
            should_cancel()
        points.append(_solve_point(provider, request, index, x, label, conditions, liquid_id, suction_id, should_cancel))
        if on_progress is not None:
            on_progress(index + 1, len(jobs))
    return SweepResult(request, request.fingerprint(), tuple(points))


def status_label(point: SweepPoint) -> str:
    """點狀態的顯示文字。

參數：
    point: 掃描點。

回傳：
    中文狀態。"""
    return "輸入不合理" if point.status == "input" else STATUS_LABELS.get(point.status, point.status)


# ----- 表單（顯示單位 ↔ SI）與表格 -----
def default_range(mode: str, base: StudyConditions, ip: bool) -> dict[str, str]:
    """掃描範圍的預設文字（目前顯示單位）。

參數：
    mode: 掃描模式。
    base: 基準條件。
    ip: 是否英制顯示。

回傳：
    start／stop／step 的文字。"""
    from domain.units import engineering_units as eu

    if mode == "capacity":
        return {key: plain_number(eu.w_to_btu_h(v * 1000) if ip else v, 10)
                for key, v in (("start", 2), ("stop", 20), ("step", 2))}
    if mode == "length":
        lo, hi, step = 5.0, 40.0, 5.0
        return {k: plain_number(eu.m_to_ft(v) if ip else v) for k, v in (("start", lo), ("stop", hi), ("step", step))}
    if mode == "vertical":
        return {"start": "0", "stop": "100", "step": "10"}
    if mode == "subcooling":
        lo, hi, step = 0.0, 10.0, 1.0
        return {k: plain_number(eu.delta_k_to_delta_f(v) if ip else v) for k, v in (("start", lo), ("stop", hi), ("step", step))}
    return {"start": "", "stop": "", "step": ""}


def convert_range_texts(mode, texts, to_ip):
    """Convert valid draft fields independently and keep unfinished edits visible."""
    from domain.units import engineering_units as eu

    factor = {"capacity": eu.w_to_btu_h(1000), "length": eu.m_to_ft(1),
              "subcooling": eu.delta_k_to_delta_f(1)}.get(mode)
    converted = dict(texts)
    if factor:
        for key, raw in texts.items():
            try:
                value = float(raw)
            except ValueError:
                continue
            if math.isfinite(value):
                converted[key] = plain_number(value * factor if to_ip else value / factor, 14)
    return converted


def parse_range(mode: str, texts: dict[str, str], ip: bool) -> tuple[float, float, float]:
    """把掃描範圍文字轉成 SI 數值；非法文字明確報錯。

參數：
    mode: 掃描模式。
    texts: start／stop／step 文字。
    ip: 是否英制顯示。

回傳：
    (起點, 終點, 步距)（SI 或 %）。

引發：
    PipingDesignInputError：文字不是有限數值時。"""
    from domain.units import engineering_units as eu

    values = []
    for name, key in (("起點", "start"), ("終點", "stop"), ("步距", "step")):
        try:
            value = float(texts.get(key, ""))
        except ValueError as error:
            raise PipingDesignInputError(f"{name}請輸入數值") from error
        if not math.isfinite(value):
            raise PipingDesignInputError(f"{name}請輸入有限數值")
        values.append(value)
    if ip and mode == "capacity":
        return tuple(value / eu.w_to_btu_h(1000) for value in values)
    if not ip or mode in ("vertical", "diameter"):
        return values[0], values[1], values[2]
    convert = eu.ft_to_m if mode == "length" else eu.delta_f_to_delta_k
    return convert(values[0]), convert(values[1]), convert(values[2])


def sweep_rows(result: SweepResult, fmt: Fmt) -> list[list[str]]:
    """逐點結果表（無效點顯示狀態與原因，不顯示 0）。

參數：
    result: 掃描結果。
    fmt: 格式化器。

回傳：
    表格列。"""
    rows = []
    for p in result.points:
        if p.status != "valid":
            rows.append([axis_label(result, p, fmt), status_label(p), p.reason, "—", "—", "—", "—", "—", "—"])
            continue
        oil = "不適用（無上升段）" if not p.oil_applicable else (
            f"{fmt.velocity(p.riser_min_velocity_m_s)}；{p.oil_ratio * 100.0:.1f}%（{'達到' if p.oil_met else '未達'}參考）")
        rows.append([
            axis_label(result, p, fmt), "可計算", "", fmt.number(p.cop, 4), fmt.percent(p.delta_cop_percent),
            fmt.pressure_difference(p.liquid_dp_total_pa, 2), fmt.pressure_difference(p.suction_dp_total_pa, 2),
            f"{fmt.delta_t(p.min_subcooling_k)} @ {fmt.length(p.min_subcooling_position_m)}" if p.thin_dp_share is None
            else f"{p.thin_dp_share * 100:.1f}%", oil,
        ])
    return rows


def axis_label(result, point, fmt):
    mode = result.request.mode
    if mode == "length":
        return fmt.length(point.x)
    if mode == "subcooling":
        return fmt.delta_t(point.x)
    if mode == "capacity":
        return fmt.power(point.x * 1000)
    return point.label + ("%" if mode == "vertical" else "")


def scan_summary(result, fmt):
    """Only describe sampled points, without assuming a monotonic constraint."""
    points = result.points
    good = [p for p in points if p.design_status == "符合條件"]
    bad = next((p for p in points if p.design_status != "符合條件"), None)
    parts = [f"符合選型條件 {len(good)} / {len(points)} 點"]
    if result.request.mode in ("length", "capacity") and good:
        parts.append(f"掃描內最大達標值 {axis_label(result, good[-1], fmt)}（未插值）")
    if bad:
        why = bad.design_status if bad.status == "valid" else bad.reason
        parts.append(f"首個未通過點 {axis_label(result, bad, fmt)} · {why}")
    return "｜".join(parts)
