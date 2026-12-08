"""暫時試算與單參數掃描：在輸入的副本上計算，不改正式參數、結果、基準、人工紀錄、存檔或正式報告。

流程分三步，讓畫面執行緒與背景執行緒不共用可變狀態：
``prepare_*``（畫面執行緒：佔用計算槽並複製輸入）→ ``execute_*``（背景執行緒：只讀快照）→
``session.release_aux``（畫面執行緒：回傳 False 表示案例已切換或已取消，結果應丟棄）。
"""

from __future__ import annotations

import copy
import csv
import io
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from domain.engineering.parameters import Parameter, ParameterRegistry, CaseKind

from .cases import CASE_DEPENDENCIES
from .comparison import Baseline, Comparison, compare, extract_metrics, make_baseline
from .param_tools import check_new_value
from .session_state import AuxJob

COMPARABLE_CASES = ("C01", "C02", "C03", "C04", "C05")  # 比較摘要讀取的案例；C06–C08 不在暫時試算中重算
MAX_SCAN_POINTS = 25
SCAN_METRICS = (("cop:主機", "主機 COP", "—"), ("cop:系統", "系統 COP", "—"), ("cop:雙效", "雙效 COP", "—"),
                ("Q_e_cycle_w", "冷凍能力 Q_e", "kW"), ("Q_c_cycle_w", "冷凝排熱 Q_c", "kW"),
                ("P_comp_el_w", "壓縮機電功率 P_el", "kW"), ("T_discharge_k", "排氣溫度", "°C"))
SCAN_LIMITS = ("探索性模擬：理論模型與示範／類比參數，非實機驗證，數值變化不代表實機節能改善。",
               "每一點都以相同的正式輸入為起點獨立計算，只改掃描的參數。",
               "管路壓降尚未耦合至共同運轉點；乾盤管超出適用範圍的點另行標示。")


@dataclass(frozen=True)
class Snapshot:
    """準備時刻的正式輸入與有效結果。"""

    workspace_id: str
    case_key: str
    model_version: str
    input_fingerprint: str
    params: dict[str, Any]
    cases: dict[str, Any]
    outcomes: Mapping[str, Any]
    parameters: list[dict[str, Any]]
    baseline: Baseline | None


@dataclass
class Plan:
    """一次探索計算的範圍。"""

    parameter_id: str
    snapshot: Snapshot
    targets: tuple[str, ...]
    affected: tuple[str, ...]  # 此參數影響的案例（含不在探索中重算者）
    job: AuxJob
    values: tuple[float | None, ...] = ()

    @property
    def skipped(self) -> tuple[str, ...]:
        """受影響但探索中不重算的案例。

回傳：
            tuple。"""
        return tuple(c for c in self.affected if c not in self.targets)


@dataclass
class TrialResult:
    """暫時試算結果（未保存）。"""

    parameter_id: str
    value: float | None
    workspace_id: str
    input_fingerprint: str
    comparison: Comparison
    metrics: Mapping[str, Mapping[str, Any]]
    computed: tuple[str, ...]
    skipped: tuple[str, ...]
    failed: tuple[str, ...]
    warnings: list[str] = field(default_factory=list)


def _snapshot(session: Any) -> Snapshot:
    valid = {c: session.outcomes[c] for c in session.cases if session.case_validity(c) == "valid"}
    base = None
    if valid:
        fps = session.current_fingerprints()
        base = make_baseline("trial", case_key=session.case_key, workspace_id=session.workspace_id,
                             model_version=session.model_version, input_fingerprint=session.fingerprint,
                             case_fingerprints={c: str(fps[c]) for c in valid}, case_status={c: valid[c].status for c in valid},
                             parameters=session.all_parameters(), results={c: session.case_results(c) for c in valid})
    return Snapshot(session.workspace_id, session.case_key, session.model_version, session.fingerprint,
                    copy.deepcopy(session.params), copy.deepcopy(session.cases), valid, copy.deepcopy(session.all_parameters()), base)


def _targets(session: Any, affected: list[str]) -> tuple[str, ...]:
    """比較需要的案例：受影響的可比較案例與 C05，加上其受影響或尚無有效結果的上游。"""
    need: set[str] = set()

    def visit(cid: str) -> None:
        if cid in need or cid not in session.cases:
            return
        for dep in CASE_DEPENDENCIES[cid]:
            visit(dep)
        if cid in affected or session.case_validity(cid) != "valid" or any(d in need for d in CASE_DEPENDENCIES[cid]):
            need.add(cid)

    for cid in (*[c for c in affected if c in COMPARABLE_CASES], "C05"):
        visit(cid)
    return tuple(c for c in CASE_DEPENDENCIES if c in need)


def prepare(session: Any, parameter_id: str, values: tuple[float | None, ...], kind: str) -> Plan:
    """佔用計算槽並複製輸入（畫面執行緒呼叫）。

參數：
    session: 工程案例。
    parameter_id: 參數 ID。
    values: 要試的 SI 值。
    kind: "trial" 或 "scan"。

回傳：
    Plan。

引發：
    ValueError：值不合法或參數不存在。
    RuntimeError：已有計算在執行中。"""
    if parameter_id not in session.parameter_index():
        raise ValueError(f"參數 {parameter_id} 不存在")
    for value in values:
        check_new_value(session, parameter_id, value)
    current = session.parameter_index()[parameter_id].get("si_value")
    presence = any((v is None) != (current is None) for v in values)
    # affected_by 只列目前有效的案例；失效或未算的案例由 _targets 依有效性補上
    affected = session.affected_by(parameter_id, presence_change=presence)
    job = session.acquire_aux(kind)
    try:
        return Plan(parameter_id, _snapshot(session), _targets(session, affected), tuple(affected), job, values)
    except Exception:
        session.release_aux(job)
        raise


def _with_value(plan: Plan, value: float | None) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """輸入副本套上新值：(全域參數, 案例, 修改後的參數內容)。"""
    params, cases = copy.deepcopy(plan.snapshot.params), copy.deepcopy(plan.snapshot.cases)
    for doc in (params, *cases.values()):
        for i, item in enumerate(doc.get("parameters", [])):
            if item["parameter_id"] == plan.parameter_id:
                registry = ParameterRegistry(CaseKind.USER_DEFINED, {plan.parameter_id: Parameter.from_dict(item)})
                payload = registry.with_value(plan.parameter_id, value, reason="暫時試算（未保存）").get(plan.parameter_id).to_dict()
                doc["parameters"][i] = payload
                return params, cases, payload
    raise ValueError(f"參數 {plan.parameter_id} 不存在")


def _evaluate(run_fn: Callable[..., Any], plan: Plan, value: float | None, progress: Callable[[str], None]) -> tuple[Any, ...]:
    """以副本計算一個值：(本次結果, 修改後參數, 指標, 有效性)。"""
    from .runner import to_jsonable

    params, cases, payload = _with_value(plan, value)
    previous = {c: o for c, o in plan.snapshot.outcomes.items() if c not in plan.targets and c not in plan.affected}
    fresh = run_fn(params, cases, plan.targets, previous, progress, lambda: plan.job.cancelled) if plan.targets else {}
    merged = {**previous, **fresh}
    metrics = extract_metrics({c: to_jsonable(o.results) for c, o in merged.items() if o.status != "failed"})
    validity = {c: ("valid" if c in merged else ("stale" if c in plan.snapshot.outcomes else "not_run")) for c in cases}
    return fresh, payload, metrics, validity


def execute_trial(session: Any, plan: Plan, progress: Callable[[str], None] | None = None) -> TrialResult:
    """背景執行緒：計算暫時試算。

參數：
    session: 工程案例（只取用 ``run_fn``）。
    plan: ``prepare`` 的結果。
    progress: 進度回呼。

回傳：
    TrialResult。"""
    value = plan.values[0]
    fresh, payload, metrics, validity = _evaluate(session.run_fn, plan, value, progress or (lambda _c: None))
    snap = plan.snapshot
    current = {p["parameter_id"]: p for p in snap.parameters}
    current[plan.parameter_id] = {**current[plan.parameter_id], **payload}
    comparison = compare(snap.baseline, current_params=current, current_metrics=metrics, validity=validity,
                         model_version=snap.model_version, case_key=snap.case_key)
    failed = tuple(c for c, o in fresh.items() if o.status == "failed")
    warnings = sorted({w for o in fresh.values() for w in o.warnings})
    return TrialResult(plan.parameter_id, value, snap.workspace_id, snap.input_fingerprint, comparison, metrics,
                       tuple(fresh), plan.skipped, failed, warnings)


def trial_is_current(session: Any, result: TrialResult) -> bool:
    """試算結果是否仍對應目前的正式輸入（切換案例或修改任何參數後即不是）。

參數：
    session: 工程案例。
    result: 試算結果。

回傳：
    布林。"""
    return result.workspace_id == session.workspace_id and result.input_fingerprint == session.fingerprint


# ------------------------------------------------------------ 單參數掃描
def scan_values(start: float, stop: float, points: int) -> tuple[float, ...]:
    """等距掃描點。

參數：
    start: 起點（SI）。
    stop: 終點（SI）。
    points: 點數（2–``MAX_SCAN_POINTS``）。

回傳：
    tuple。

引發：
    ValueError：範圍或點數不合法。"""
    if not (math.isfinite(start) and math.isfinite(stop)) or start >= stop:
        raise ValueError("掃描範圍不合法：起點與終點需為有限數值，且起點小於終點。")
    if not 2 <= points <= MAX_SCAN_POINTS:
        raise ValueError(f"點數需介於 2 與 {MAX_SCAN_POINTS}。")
    step = (stop - start) / (points - 1)
    return tuple(start + step * i for i in range(points - 1)) + (stop,)


def execute_scan(session: Any, plan: Plan, progress: Callable[[int, int], None] | None = None) -> dict[str, Any]:
    """背景執行緒：逐點獨立計算；單點失敗只留缺口。取消時回傳已完成的點。

參數：
    session: 工程案例（只取用 ``run_fn``）。
    plan: ``prepare`` 的結果（kind="scan"）。
    progress: (已完成點數, 總點數)。

回傳：
    dict（可直接序列化）。"""
    points: list[dict[str, Any]] = []
    for index, value in enumerate(plan.values):
        if plan.job.cancelled:
            break
        point: dict[str, Any] = {"value": value, "variants": {}, "error": ""}
        try:
            fresh, _payload, metrics, _validity = _evaluate(session.run_fn, plan, value, lambda _c: None)
            if plan.job.cancelled:
                break
            failed = [f"{c}：{o.error or '計算失敗'}" for c, o in fresh.items() if o.status == "failed"]
            point["error"] = "；".join(failed)
            for key, metric in metrics.items():
                variant, _sep, name = key.partition(":")
                if not variant.startswith("C05-"):
                    continue
                entry = point["variants"].setdefault(variant, {"values": {}, "applicability": "", "success": False})
                context = metric.get("context") or {}
                if name == "applicability":
                    entry["applicability"] = context.get("applicability", "")
                    entry["success"] = bool(context.get("success"))
                elif name in {k for k, _l, _u in SCAN_METRICS}:
                    entry["values"][name] = metric.get("value")
                    if name.startswith("cop:"):  # 部分邊界 COP 必須帶著分母範圍走到圖、表與 CSV
                        entry.setdefault("cops", {})[name] = {"status": context.get("status") or "",
                                                              "included": list(context.get("included") or []),
                                                              "missing": list(context.get("missing") or [])}
        except Exception as exc:  # noqa: BLE001 - 單點失敗不中斷掃描，原因記在該點
            point["error"] = f"{type(exc).__name__}: {exc}"
        points.append(point)
        if progress:
            progress(index + 1, len(plan.values))
    current = session_parameter(plan)
    return {"parameter_id": plan.parameter_id, "name": current.get("name", plan.parameter_id), "si_unit": current.get("si_unit", ""),
            "base_value": current.get("si_value"), "case_key": plan.snapshot.case_key, "model_version": plan.snapshot.model_version,
            "input_fingerprint": plan.snapshot.input_fingerprint, "workspace_id": plan.snapshot.workspace_id,
            "requested_points": len(plan.values), "completed_points": len(points), "cancelled": len(points) < len(plan.values),
            "computed_cases": list(plan.targets), "skipped_cases": list(plan.skipped), "limits": list(SCAN_LIMITS),
            "points": points}


def session_parameter(plan: Plan) -> Mapping[str, Any]:
    """快照中的掃描參數。

參數：
    plan: 掃描計畫。

回傳：
    dict。"""
    return next(p for p in plan.snapshot.parameters if p["parameter_id"] == plan.parameter_id)


def scan_series(scan: Mapping[str, Any], variant: str, metric: str) -> tuple[list[float], list[float | None], list[bool]]:
    """(參數值, 指標值（失敗或未知為 None）, 是否超出適用範圍)。

參數：
    scan: ``execute_scan`` 結果。
    variant: C05 變體。
    metric: ``SCAN_METRICS`` 的鍵。

回傳：
    tuple。"""
    xs, ys, outside = [], [], []
    for point in scan["points"]:
        entry = point["variants"].get(variant) or {}
        xs.append(point["value"])
        ys.append(entry.get("values", {}).get(metric) if entry.get("success") else None)
        outside.append(entry.get("applicability") == "outside")
    return xs, ys, outside


def scan_scopes(scan: Mapping[str, Any], variant: str, metric: str) -> list[tuple[str, tuple[str, ...], tuple[str, ...]] | None]:
    """各點的 COP 邊界範圍 (狀態, 已計入項, 未含項)；非 COP 指標或沒有數值的點為 None。

參數：
    scan: ``execute_scan`` 結果。
    variant: C05 變體。
    metric: ``SCAN_METRICS`` 的鍵。

回傳：
    清單。"""
    ys = scan_series(scan, variant, metric)[1]
    scopes: list[tuple[str, tuple[str, ...], tuple[str, ...]] | None] = []
    for point, y in zip(scan["points"], ys):
        cop = ((point["variants"].get(variant) or {}).get("cops") or {}).get(metric)
        scopes.append(None if y is None or cop is None else (cop["status"], tuple(cop["included"]), tuple(cop["missing"])))
    return scopes


def scope_label(scope: tuple[str, tuple[str, ...], tuple[str, ...]] | None) -> str:
    """邊界範圍文字。

參數：
    scope: ``scan_scopes`` 的一項。

回傳：
    字串（沒有 COP 數值時為空）。"""
    if scope is None:
        return ""
    status, _included, missing = scope
    if status == "complete":
        return "完整"
    return f"部分（未含：{'、'.join(missing) or '未列明'}）"


def scan_csv(scan: Mapping[str, Any]) -> str:
    """探索資料 CSV（含指紋與限制；缺值留空）。

參數：
    scan: ``execute_scan`` 結果。

回傳：
    字串。"""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["# 單參數掃描（探索資料，不屬於正式報告）"])
    writer.writerow(["# 參數", scan["parameter_id"], scan["name"], f"SI 單位 {scan['si_unit']}"])
    writer.writerow(["# 案例", scan["case_key"], "模型版本", scan["model_version"], "輸入指紋", scan["input_fingerprint"]])
    for line in scan["limits"]:
        writer.writerow(["# 限制", line])
    cop_metrics = [(k, label) for k, label, _u in SCAN_METRICS if k.startswith("cop:")]
    writer.writerow(["參數值(SI)", "變體", "求解成功", "適用性", *[f"{label}({unit})" for _k, label, unit in SCAN_METRICS],
                     *[f"{label} 邊界" for _k, label in cop_metrics], "錯誤"])
    scopes = {(variant, k): scan_scopes(scan, variant, k)
              for variant in {v for point in scan["points"] for v in point["variants"]} for k, _label in cop_metrics}
    for index, point in enumerate(scan["points"]):
        for variant, entry in (point["variants"] or {"—": {}}).items():
            values = entry.get("values", {})
            writer.writerow([point["value"], variant, entry.get("success", False), entry.get("applicability", ""),
                             *["" if values.get(k) is None or not entry.get("success") else values[k] for k, _l, _u in SCAN_METRICS],
                             *[scope_label(scopes[(variant, k)][index]) if (variant, k) in scopes else "" for k, _l in cop_metrics],
                             point["error"]])
    return out.getvalue()
