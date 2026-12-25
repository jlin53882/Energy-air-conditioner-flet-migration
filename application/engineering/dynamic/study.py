"""執行研究案例 D01–D12：各變體、與基準的比較、單參數掃描與敏感度排序。

每個變體都實際執行；建不起來或求解失敗的變體保留失敗原因，不補值也不略過。
比較與排序只表示「同一模型、同一假設下」的理論差異，不是實際節能量。
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from domain.engineering.dynamic.simulate import COMPLETED

from .build import ScenarioError
from .cases import CaseDef, SweepDef
from .service import Comparison, DynamicService, ScenarioRun, SweepPoint, compare
from domain.number_text import plain

# D01：動態模型與第一階段共用同一個冷媒側函式，差異只來自求解器起點不同造成的收斂路徑（事前定義的容許值）
D01_RELATIVE_TOLERANCE = 1e-9
D01_KEYS = (("Te_k", "Te_k", "蒸發溫度", "K"), ("Tc_k", "Tc_k", "冷凝溫度", "K"), ("Q_e_cycle_w", "Q_e_cycle_w", "冷媒側冷量", "W"),
            ("Q_c_cycle_w", "Q_c_cycle_w", "冷媒側排熱", "W"), ("P_comp_el_w", "P_comp_el_w", "壓縮機電功率", "W"),
            ("m_r_kg_s", "m_r_kg_s", "冷媒質量流率", "kg/s"), ("Q_fcu_total_w", "Q_fcu_w", "FCU 熱量", "W"),
            ("cold_tank_net_w", "cold_tank_net_w", "冰水桶淨熱流", "W"))
# 掃描端點與基準「因模型限制而停機的時間占比」相差超過這個值時，不列入敏感度排序（與比較公平性同一門檻）
LIMIT_HOLD_TOLERANCE = 0.05
SENSITIVITY_METRICS = (("cop_system_cooling", "系統冷房整段 COP", "1"), ("known_electric_kwh", "已知電能", "kWh"),
                       ("cooling_kwh", "有效冷量", "kWh"), ("starts", "啟動次數", "次"), ("room_final_k", "期末室溫", "K"))


@dataclass
class SweepOutcome:
    """一個單參數掃描的結果。"""

    target: str
    name: str
    unit: str
    basis: str
    base_value: float | None
    points: list[SweepPoint]
    requested: tuple[float, ...] = ()  # 預定要跑的掃描值；被取消時 points 會比它少

    @property
    def complete(self) -> bool:
        """預定的掃描值是否都有對應的結果（順序與數值逐項相同）。"""
        return bool(self.points) and (not self.requested or [p.value for p in self.points] == list(self.requested))

    def metric(self, point: SweepPoint, key: str) -> float | None:
        """掃描點的指標值（未完成或失敗為 None）。"""
        return None if point.run is None or point.run.result.termination != COMPLETED else run_metric(point.run, key)


@dataclass
class CaseOutcome:
    """一個案例的執行結果。"""

    case: CaseDef
    runs: dict[str, ScenarioRun] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    comparisons: list[Comparison] = field(default_factory=list)
    sweeps: list[SweepOutcome] = field(default_factory=list)
    consistency: list[dict[str, Any]] = field(default_factory=list)
    sweeps_skipped: bool = False  # 這次執行指定不跑單參數掃描（不是被取消）

    @property
    def status(self) -> str:
        """completed（全部跑完）｜partial（有變體未跑完或失敗）｜failed（沒有任何變體跑完）｜not_run。"""
        ids = self.case.variant_ids
        if not ids or not (self.runs or self.errors):
            return "not_run"
        done = [i for i in ids if i in self.runs and self.runs[i].result.termination == COMPLETED]
        # 掃描：每個預定的掃描都要在、每個預定的點都要跑完（被取消而缺少的掃描或掃描點不算完成）
        targets = {s.target for s in self.sweeps}
        sweeps_done = (self.sweeps_skipped or all(s.target in targets for s in self.case.sweeps)) and all(
            s.complete and all(p.run is not None and p.run.result.termination == COMPLETED for p in s.points) for s in self.sweeps)
        if len(done) == len(ids) and sweeps_done:
            return "completed"
        return "partial" if done else "failed"


@dataclass
class StudyOutcome:
    """整個研究的執行結果。"""

    cases: list[CaseOutcome]
    runs: dict[str, ScenarioRun]
    limited_duration_s: float | None = None
    cancelled: bool = False  # 研究被取消：沒跑到的情境與掃描點不在結果內

    def case(self, case_id: str) -> CaseOutcome:
        """依 ID 取案例結果。"""
        return next(c for c in self.cases if c.case.case_id == case_id)


def run_metric(run: ScenarioRun, key: str) -> float | None:
    """比較與掃描用的單一指標。"""
    m = run.metrics
    if key == "cop_system_cooling":
        return m.cop["系統冷房"].value
    if key == "cop_cycle":
        return m.cop["循環"].value
    if key == "known_electric_kwh":
        return run.known_electric_j / 3.6e6
    if key == "cooling_kwh":
        return m.kwh("Q_cool_useful_w")
    if key == "heating_kwh":
        return m.kwh("Q_heat_useful_w")
    if key == "starts":
        return float(m.starts)
    if key == "run_fraction":
        return m.run_fraction
    return m.service.get(key)


def _limit(doc: Mapping[str, Any], limit_s: float | None) -> dict[str, Any]:
    out = copy.deepcopy(dict(doc))
    if limit_s is not None and out["duration_s"] > limit_s:
        dt = float(out.get("dt_s", 10.0))
        out["duration_s"] = max(dt, math.floor(limit_s / dt + 1e-9) * dt)  # 向下取整：不超過指定的上限（至少一步）
    return out


def _sweep_values(service: DynamicService, base_doc: Mapping[str, Any], sweep: SweepDef) -> tuple[list[float], str, str, float | None, str]:
    """(值, 名稱, 單位, 現值, 區間依據)。"""
    if not sweep.target.startswith("param:"):
        return [float(v) for v in sweep.values], sweep.target, "", None, sweep.basis
    pid = sweep.target[6:]
    _scn, reg = service.build(base_doc)
    p = reg.parameters[pid]
    if sweep.values == "bounds":
        if p.lower is None or p.upper is None:
            raise ScenarioError(f"{pid} 沒有登錄上下限，不能用 bounds 掃描")
        return [p.lower, p.upper], p.name, p.si_unit, p.si_value, sweep.basis or p.bounds_basis
    if sweep.values == "relative":
        if p.si_value is None:
            raise ScenarioError(f"{pid} 的值未知，不能做相對掃描")
        return [p.si_value * f for f in sweep.factors], p.name, p.si_unit, p.si_value, sweep.basis
    return [float(v) for v in sweep.values], p.name, p.si_unit, p.si_value, sweep.basis


def run_study(service: DynamicService, cases: Sequence[CaseDef], *, select: Sequence[str] | None = None,
              phase1: Mapping[str, Mapping[str, Any]] | None = None, limit_duration_s: float | None = None,
              skip_sweeps: bool = False, progress: Callable[[str, int, int], None] | None = None,
              cancelled: Callable[[], bool] | None = None) -> StudyOutcome:
    """執行研究案例。

參數：
    service: 動態研究服務。
    cases: 案例定義。
    select: 只執行這些案例 ID（None＝全部）。被選案例需要的基準會一併執行。
    phase1: 第一階段運轉點數值（變體 ID 如 ``C05-WQ`` → values），供 D01 一致性比對；None 時不比對。
    limit_duration_s: 把每個情境的模擬時間限制在這個秒數以內（煙霧測試用；結果會標示不是完整情境）。
    skip_sweeps: 不執行單參數掃描。
    progress: 進度回呼 (目前情境 ID, 已完成數, 總數)。
    cancelled: 取消查詢。

回傳：
    StudyOutcome。"""
    chosen = [c for c in cases if select is None or c.case_id in select]
    docs: dict[str, dict[str, Any]] = {d["scenario_id"]: d for c in cases for d in c.variants}
    needed: list[str] = []
    for c in chosen:
        for vid in ((c.baseline,) if c.baseline else ()) + c.variant_ids:
            if vid not in needed:
                needed.append(vid)
    total = len(needed) + (0 if skip_sweeps else sum(2 if s.values in ("bounds",) else len(s.factors or s.values) for c in chosen for s in c.sweeps))
    runs: dict[str, ScenarioRun] = {}
    errors: dict[str, str] = {}
    done = 0

    def stop() -> bool:
        return cancelled is not None and cancelled()

    for vid in needed:
        if stop():
            break
        if progress is not None:
            progress(vid, done, total)
        try:
            runs[vid] = service.run(_limit(docs[vid], limit_duration_s), cancelled=cancelled)
        except ScenarioError as exc:
            errors[vid] = str(exc)
        done += 1
    outcomes: list[CaseOutcome] = []
    for c in chosen:
        out = CaseOutcome(c, {v: runs[v] for v in c.variant_ids if v in runs}, {v: errors[v] for v in c.variant_ids if v in errors},
                          sweeps_skipped=skip_sweeps)
        base = runs.get(c.baseline) if c.baseline else None
        if base is not None:
            out.comparisons = [compare(base, runs[v]) for v in c.variant_ids if v in runs]
        if phase1 is not None:
            for vid, ref_id in c.phase1_reference.items():
                if vid in runs and ref_id in phase1 and runs[vid].result.steps >= 0 and runs[vid].result.columns.get("time_s"):
                    cols = runs[vid].result.columns
                    for key, ref_key, label, unit in D01_KEYS:
                        a, b = phase1[ref_id].get(ref_key), cols[key][0]
                        rel = None if a is None or b is None else abs(a - b) / max(abs(a), 1e-300)
                        out.consistency.append({"variant_id": vid, "reference": ref_id, "label": label, "unit": unit, "phase1": a,
                                                "dynamic": b, "relative_difference": rel, "tolerance": D01_RELATIVE_TOLERANCE,
                                                "passed": rel is not None and rel <= D01_RELATIVE_TOLERANCE})
        if not skip_sweeps and base is not None:
            for s in c.sweeps:
                if stop():
                    break
                try:
                    values, name, unit, current, basis = _sweep_values(service, base.doc, s)
                except (ScenarioError, KeyError) as exc:
                    out.errors[s.target] = str(exc)
                    continue
                if progress is not None:
                    progress(f"{c.case_id} 掃描 {s.target}", done, total)
                points = service.sweep(base.doc, s.target, values, cancelled=cancelled)
                done += len(values)
                out.sweeps.append(SweepOutcome(s.target, name, unit, basis, current, points, tuple(values)))
        outcomes.append(out)
    if progress is not None:
        progress("", done, total)
    return StudyOutcome(outcomes, runs, limit_duration_s, stop())


def sensitivity_ranking(base: ScenarioRun, sweeps: Sequence[SweepOutcome]) -> list[dict[str, Any]]:
    """單參數掃描的敏感度排序：每個參數在其掃描區間內造成的指標變動幅度（一次只改一個參數）。

排序依「系統冷房整段 COP 的相對變動幅度」；任何端點未跑完或失敗時該參數標為不可排序並保留原因。
這是模型對參數的敏感度，不是量測不確定度，也不是機率區間。"""
    rows: list[dict[str, Any]] = []
    for s in sweeps:
        row: dict[str, Any] = {"target": s.target, "name": s.name, "unit": s.unit, "basis": s.basis, "base_value": s.base_value,
                               "values": [p.value for p in s.points], "failures": [], "spans": {}}
        if not s.complete:
            # 掃描被取消或沒有任何點：只有部分端點時算不出區間內的變動幅度，不能排名
            row["failures"].append(f"掃描未完成：預定 {len(s.requested)} 個點，完成 {len(s.points)} 個")
        for p in s.points:
            if p.run is None:
                row["failures"].append(f"{plain(p.value)}：{p.error}")
            elif p.run.result.termination != COMPLETED:
                row["failures"].append(f"{plain(p.value)}：{p.run.result.message}")
            elif abs(p.run.metrics.limit_hold_fraction - base.metrics.limit_hold_fraction) > LIMIT_HOLD_TOLERANCE:
                # 端點落在「被模型限制停機」的狀態：指標差異反映的是有沒有跨過限制，不是參數的連續影響
                row["failures"].append(f"{plain(p.value)}：因模型限制而停機的時間占 {p.run.metrics.limit_hold_fraction:.0%}"
                                       f"（基準 {base.metrics.limit_hold_fraction:.0%}），不列入排序")
        for key, label, unit in SENSITIVITY_METRICS:
            base_value = run_metric(base, key)
            values = [s.metric(p, key) for p in s.points]
            if row["failures"] or any(v is None for v in values) or base_value is None:
                row["spans"][key] = {"label": label, "unit": unit, "base": base_value, "values": values, "span": None, "relative": None}
                continue
            span = max(values) - min(values)
            row["spans"][key] = {"label": label, "unit": unit, "base": base_value, "values": values, "span": span,
                                 "relative": span / abs(base_value) if base_value else None}
        rows.append(row)
    def relative(r: Mapping[str, Any]) -> float | None:
        return r["spans"]["cop_system_cooling"]["relative"]

    rows.sort(key=lambda r: -1.0 if relative(r) is None else -relative(r) - 1.0)  # 可排序的在前（相對變動 0 也算可排序）
    rows.sort(key=lambda r: relative(r) is None)
    for rank, row in enumerate(rows, 1):
        row["rank"] = rank if relative(row) is not None else None
    return rows
