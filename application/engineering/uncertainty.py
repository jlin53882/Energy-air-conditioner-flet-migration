"""不確定參數敏感度（工程假設範圍掃描）與實驗優先順序。

方法：一次只改一個參數（one-at-a-time），把工程假設紀錄的範圍下限與上限分別代入，重新執行實際讀取該參數的
案例（C01、C03、C04、C05 基準變體，依依賴追蹤決定），比較輸出相對基準值的變化幅度。

限制（報告必須照實說明）：
- 範圍來自工程假設紀錄（類比設備量測分布或探索性研究掃描），**不是統計信賴區間**；結果是「若參數落在此範圍，
  輸出會改變多少」，不是機率意義的不確定度。
- Te、Tc 以絕對變化 [K] 表示（攝氏溫度的相對變化沒有物理意義），不納入相對變化排序。
- 一次只改一個參數，不含交互作用；排序只代表在各自範圍下的影響大小。
- 管路壓降與冷媒存量依 C01 指定設計點（與共同運轉點未耦合），因此壓縮機效率等參數只經由 C01 影響它們。
- 實驗優先順序 = 最大相對變化 × 依據分類權重（探索／未知 1.0、類比 0.6、文獻直接 0.3）；權重為工程判斷，不是統計量。
"""

from __future__ import annotations

from domain.number_text import equals
import copy
import math
import time
from collections.abc import Callable, Mapping
from typing import Any

from domain.engineering.assumptions import AssumptionBook, AssumptionRecord, BasisKind

from .cases import CASE_DEPENDENCIES, LITERATURE_KEY

STUDY_SCHEMA_VERSION = "engineering-uncertainty/1.0"
STUDY_CASES = ("C01", "C03", "C04", "C05")
# 溫度（°C）的相對變化沒有物理意義：另報絕對變化 [K]，不納入相對變化排序。
TEMPERATURE_OUTPUTS = ("Te_C", "Tc_C")
# 輸出分組：不同物理量的相對變化不宜混在一起比較，另依組別排序與排定實驗優先。
OUTPUT_GROUPS = {
    "performance": ("系統性能（冷量、排熱、功率、流量、COP）", ("Q_e_kW", "Q_c_kW", "P_comp_kW", "m_r_kg_s", "COP_unit", "COP_system_partial")),
    "piping": ("管路壓降", ("dp_suction_kPa", "dp_liquid_kPa")),
    "charge": ("冷媒存量", ("charge_kg",)),
}
BASIS_WEIGHTS = {BasisKind.EXPLORATORY: 1.0, BasisKind.UNKNOWN: 1.0, BasisKind.ANALOG: 0.6, BasisKind.DIRECT: 0.3}

RunCases = Callable[..., Mapping[str, Any]]


def _cop(result: Any, boundary: str) -> float | None:
    for item in getattr(result, "cops", []) or []:
        if item.boundary == boundary:
            return item.value
    return None


def _c05(outcomes: Mapping[str, Any], variant: str) -> Any:
    o = outcomes.get("C05")
    raw = getattr(o, "raw", {}) if o is not None else {}
    return raw.get(variant, {}).get("result")


def _seg(outcomes: Mapping[str, Any], key: str) -> float | None:
    o = outcomes.get("C03")
    seg = getattr(o, "results", {}).get(key) if o is not None else None
    value = seg.get("dp_total_pa") if isinstance(seg, Mapping) else getattr(seg, "dp_total_pa", None)
    return None if value is None else value / 1000.0


def _charge(outcomes: Mapping[str, Any]) -> float | None:
    o = outcomes.get("C04")
    inv = getattr(o, "results", {}).get("inventory_complete_demo") if o is not None else None
    if inv is None:
        return None
    return inv.get("known_subtotal_kg") if isinstance(inv, Mapping) else getattr(inv, "known_subtotal_kg", None)


def _value(variant: str, key: str, scale: float = 1.0, offset: float = 0.0) -> Callable[[Mapping[str, Any]], float | None]:
    def get(outcomes: Mapping[str, Any]) -> float | None:
        res = _c05(outcomes, variant)
        if res is None or not res.success or not res.values or res.values.get(key) is None:
            return None
        return res.values[key] * scale + offset
    return get


def output_definitions(variant: str) -> list[tuple[str, str, str, Callable[[Mapping[str, Any]], float | None]]]:
    """輸出指標：(鍵, 名稱, 單位, 取值函式)。

參數：
    variant: C05 基準變體 ID。

回傳：
    清單。"""
    def cop(boundary: str) -> Callable[[Mapping[str, Any]], float | None]:
        def get(outcomes: Mapping[str, Any]) -> float | None:
            res = _c05(outcomes, variant)
            return _cop(res, boundary) if res is not None and res.success else None
        return get

    return [
        ("Q_e_kW", "冷量 Q_e", "kW", _value(variant, "Q_e_cycle_w", 1e-3)),
        ("Q_c_kW", "排熱量 Q_c", "kW", _value(variant, "Q_c_cycle_w", 1e-3)),
        ("P_comp_kW", "壓縮機電功率", "kW", _value(variant, "P_comp_el_w", 1e-3)),
        ("m_r_kg_s", "冷媒質量流率", "kg/s", _value(variant, "m_r_kg_s")),
        ("Te_C", "蒸發溫度 Te", "°C", _value(variant, "Te_k", 1.0, -273.15)),
        ("Tc_C", "冷凝溫度 Tc", "°C", _value(variant, "Tc_k", 1.0, -273.15)),
        ("COP_unit", "主機 COP", "—", cop("主機")),
        ("COP_system_partial", "系統 COP（部分邊界）", "—", cop("系統")),
        ("dp_suction_kPa", "吸氣管總壓降", "kPa", lambda o: _seg(o, "suction_line")),
        ("dp_liquid_kPa", "液管總壓降", "kPa", lambda o: _seg(o, "liquid_line")),
        ("charge_kg", "冷媒存量（完整示範情境）", "kg", _charge),
    ]


def _with_value(params: Mapping[str, Any], cases: Mapping[str, Any], pid: str, value: float) -> tuple[dict[str, Any], dict[str, Any]]:
    """複製輸入並把參數設為掃描值（清除上下限：掃描值依假設範圍，不受示範上下限限制）。"""
    p2, c2 = copy.deepcopy(dict(params)), copy.deepcopy(dict(cases))
    for doc in (p2, *c2.values()):
        for item in doc.get("parameters", []):
            if item["parameter_id"] == pid:
                item.update(si_value=value, source_type="E", lower=None, upper=None, bounds_basis="",
                            source_locator=f"不確定參數敏感度掃描點（原值 {item['si_value']}）")
                return p2, c2
    raise KeyError(pid)


def _targets(pid: str, base: Mapping[str, Any]) -> list[str]:
    """讀取此參數的案例及其下游（只限研究案例子集）。"""
    hit: set[str] = set()
    for cid in CASE_DEPENDENCIES:
        if cid not in STUDY_CASES or cid not in base:
            continue
        if pid in base[cid].accessed_parameters or any(d in hit for d in CASE_DEPENDENCIES[cid]):
            hit.add(cid)
    return [c for c in STUDY_CASES if c in hit]


def _rel(a: float | None, b: float | None, base: float | None) -> float | None:
    if a is None or b is None or base is None or base == 0 or not all(math.isfinite(x) for x in (a, b, base)):
        return None
    return abs(b - a) / abs(base)


def run_uncertainty_study(run_cases: RunCases, params: Mapping[str, Any], cases: Mapping[str, Any], *,
                          progress: Callable[[str], None] | None = None,
                          cancelled: Callable[[], bool] | None = None) -> dict[str, Any]:
    """執行不確定參數敏感度與實驗優先順序。

參數：
    run_cases: ``EngineeringPhase1Service.run_cases``（相同簽章）。
    params: 全域參數文件（含 ``literature`` 工程假設）。
    cases: 案例文件。
    progress: 進度回呼。
    cancelled: 取消查詢。

回傳：
    可 JSON 序列化的結果。

引發：
    ValueError：缺少工程假設、C05 或 C07 基準設定時。"""
    started = time.perf_counter()
    say = progress or (lambda _m: None)
    book = AssumptionBook.from_dict(params.get(LITERATURE_KEY))
    records = book.sensitivity_records()
    if not records:
        raise ValueError("沒有納入敏感度的工程假設（需有範圍且對應單一參數）。")
    if "C05" not in cases:
        raise ValueError("不確定參數敏感度需要 C05 案例。")
    variant = str(cases.get("C07", {}).get("base_operating_point") or cases["C05"]["variants"][0]["variant_id"])
    study_cases = {cid: copy.deepcopy(cases[cid]) for cid in STUDY_CASES if cid in cases}
    study_cases["C05"]["variants"] = [v for v in study_cases["C05"]["variants"] if v["variant_id"] == variant]
    if not study_cases["C05"]["variants"]:
        raise ValueError(f"C05 沒有基準變體 {variant}")
    outputs = output_definitions(variant)
    say("基準執行")
    base = dict(run_cases(params, study_cases, STUDY_CASES, {}))
    baseline = {key: fn(base) for key, _n, _u, fn in outputs}
    base_res = _c05(base, variant)
    if base_res is None or not base_res.success or any(baseline[k] is None for k in ("Q_e_kW", "P_comp_kW", "COP_unit")):
        raise ValueError(f"基準執行（{variant}）未收斂或缺少輸出，無法計算相對變化；請先確認 C05 基準可求解。")
    index = {p["parameter_id"]: p for doc in (params, *study_cases.values()) for p in doc.get("parameters", [])}
    rows: list[dict[str, Any]] = []
    for n, record in enumerate(records, 1):
        if cancelled is not None and cancelled():
            break
        rows.append(_scan(record, run_cases, params, study_cases, base, baseline, outputs, index, say, f"{n}/{len(records)}"))
    # 上下限任一側未收斂的列不納入排序（相對變化不完整），另以 failures 揭露
    ranking = sorted((r for r in rows if r["max_rel_change"] is not None and not r["failures"]), key=lambda r: -r["max_rel_change"])
    for i, r in enumerate(ranking, 1):
        r["rank"] = i
    priority = sorted((r for r in rows if r["priority_score"] is not None and not r["failures"]), key=lambda r: -r["priority_score"])
    by_output = {key: [r["assumption_id"] for r in sorted(rows, key=lambda r: -(r["rel_change"].get(key) or 0.0))
                       if (r["rel_change"].get(key) or 0.0) > 0][:5] for key, *_ in outputs if key not in TEMPERATURE_OUTPUTS}
    by_output.update({key: [r["assumption_id"] for r in sorted(rows, key=lambda r: -(r["abs_change_k"].get(key) or 0.0))
                            if (r["abs_change_k"].get(key) or 0.0) > 0][:5] for key in TEMPERATURE_OUTPUTS})
    groups = {}
    for gid, (glabel, keys) in OUTPUT_GROUPS.items():
        scored = []
        for r in rows:
            vals = [r["rel_change"].get(k) for k in keys if r["rel_change"].get(k) is not None]
            m = max(vals) if vals else None
            r.setdefault("group_max", {})[gid] = m
            if m and not r["failures"]:
                scored.append((m, m * r["weight"], r["assumption_id"]))
        groups[gid] = {"label": glabel, "outputs": list(keys),
                       "ranking": [{"assumption_id": a, "max_rel_change": m} for m, _p, a in sorted(scored, key=lambda x: -x[0])],
                       "priority": [{"assumption_id": a, "priority_score": p} for _m, p, a in sorted(scored, key=lambda x: -x[1])]}
    return {
        "schema_version": STUDY_SCHEMA_VERSION, "groups": groups, "base_variant": variant, "cases": list(STUDY_CASES),
        "outputs": [{"key": k, "label": lbl, "unit": u} for k, lbl, u, _f in outputs], "baseline": baseline,
        "rows": rows, "ranking": [r["assumption_id"] for r in ranking], "priority": [r["assumption_id"] for r in priority],
        "top_by_output": by_output, "weights": {k.value: v for k, v in BASIS_WEIGHTS.items()},
        "cancelled": bool(cancelled is not None and cancelled()),
        "method": ("一次改變一個參數（OAT），代入工程假設紀錄的範圍上下限，重新執行讀取該參數的案例；"
                   "相對變化 = |y(上限) − y(下限)| / |y(基準)|；Te、Tc 另報絕對變化 [K]，不納入相對排序。範圍為類比設備量測分布或探索性研究掃描範圍，非統計信賴區間；"
                   "不含參數交互作用。實驗優先分數 = 最大相對變化 × 依據權重（工程判斷）。"),
        "elapsed_s": time.perf_counter() - started,
    }


def _scan(record: AssumptionRecord, run_cases: RunCases, params: Mapping[str, Any], cases: Mapping[str, Any],
          base: Mapping[str, Any], baseline: Mapping[str, float | None], outputs: list[Any], index: Mapping[str, Any],
          say: Callable[[str], None], label: str) -> dict[str, Any]:
    """掃描一筆假設的上下限。"""
    pid = record.parameter_ids[0]
    current = index.get(pid, {}).get("si_value")
    targets = _targets(pid, base)
    points: dict[str, dict[str, float | None]] = {}
    failures: list[str] = []
    for side, value in (("low", record.range_low), ("high", record.range_high)):
        say(f"{label} {record.assumption_id} {side} {equals(value) if isinstance(value, (int, float)) else f'= {value}'}")
        if not targets:
            points[side] = dict(baseline)
            continue
        p2, c2 = _with_value(params, cases, pid, float(value))  # type: ignore[arg-type]
        previous = {k: v for k, v in base.items() if k not in targets}
        fresh = dict(run_cases(p2, c2, targets, previous))
        merged = {**previous, **fresh}
        for cid in targets:
            o = merged.get(cid)
            if o is None or o.status == "failed":
                failures.append(f"{side}: {cid} {getattr(o, 'error', '未執行')}")
        res = _c05(merged, next(iter(cases["C05"]["variants"]))["variant_id"])
        if "C05" in targets and res is not None and not res.success:
            failures.append(f"{side}: C05 未收斂或未通過驗收（{res.message}）")
        points[side] = {key: fn(merged) for key, _n, _u, fn in outputs}
    rel = {key: _rel(points["low"].get(key), points["high"].get(key), baseline.get(key))
           for key, *_ in outputs if key not in TEMPERATURE_OUTPUTS}
    abs_k = {key: (None if points["low"].get(key) is None or points["high"].get(key) is None
                   else abs(points["high"][key] - points["low"][key])) for key in TEMPERATURE_OUTPUTS}
    valid = [(v, k) for k, v in rel.items() if v is not None]
    max_rel, max_key = max(valid) if valid else (None, None)
    if not max_rel:
        max_key = None
    weight = BASIS_WEIGHTS[record.basis]
    return {
        "assumption_id": record.assumption_id, "parameter_id": pid, "name": record.name, "symbol": record.symbol,
        "unit": record.unit, "basis": record.basis.value, "basis_label": record.basis_label,
        "data_category": record.data_category, "current_value": current, "assumption_value": record.value,
        "low": record.range_low, "high": record.range_high, "range_basis": record.range_basis, "cases_rerun": targets,
        "low_outputs": points["low"], "high_outputs": points["high"], "rel_change": rel, "abs_change_k": abs_k,
        "max_rel_change": max_rel, "max_output": max_key, "weight": weight,
        "priority_score": None if max_rel is None else max_rel * weight,
        "future_verification": record.future_verification, "failures": failures, "rank": None,
    }
