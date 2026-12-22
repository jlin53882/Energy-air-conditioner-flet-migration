"""第二階段動態研究的 application service：執行情境、單步重現、比較、掃描與時間序列匯出。

CLI、Flet 頁面與報告都經過這裡，所以三者的數值必然相同。這裡不做物理計算，只協調 domain 模型。
"""

from __future__ import annotations

import copy
import csv
import io
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from domain.engineering.dynamic.control import ENVELOPE_NOTES
from domain.engineering.dynamic.energy import PeriodMetrics, as_dict, comparable, period_metrics
from domain.engineering.dynamic.simulate import (
    COMPLETED,
    POWER_TERMS,
    TERMINATION_LABELS,
    Scenario,
    Schedule,
    SimulationResult,
    replay_step,
    simulate,
)
from domain.engineering.parameters import ParameterRegistry
from domain.engineering.properties import TracedPropertyProvider
from domain.engineering.trace import CalculationTrace

from .build import DYNAMIC_MODEL_VERSION, ScenarioError, build_scenario, extrapolations, scenario_fingerprint, used_parameters
from .columns import MISSING_SEMANTICS, TIME_BASIS, derive, schema
from domain.number_text import plain

TIMESERIES_SCHEMA_VERSION = "dynamic-timeseries/1.0"
# 比較公平性：這些情境輸入不同時不可直接比較（外界、負載、初始狀態、時間、模型選項）
BOUNDARY_KEYS = (("fluid", "冷媒"), ("fcu_model", "FCU 模型"), ("duration_s", "模擬時間"), ("initial", "初始狀態"),
                 ("outdoor_k", "室外溫度"), ("outdoor_rh", "室外濕度"), ("ambient_k", "機房環境溫度"),
                 ("internal_sensible_w", "室內顯熱負載"), ("moisture_gain_kg_s", "室內產濕量"), ("hot_load_on", "熱水負載時間表"),
                 ("fcu_on", "FCU 時間表"), ("room", "房間模型"), ("air_in_k", "FCU 進風溫度"), ("air_in_rh", "FCU 進風濕度"),
                 ("sensor_invalid", "感測器失效時段"), ("tank_mass_factor", "水桶水量"))
# 屬於外界、負載或初始條件的參數：經 overrides 改動後兩個情境不可直接比較
BOUNDARY_PARAMETER_PREFIXES = ("P2.ROOM.", "P2.OUT.", "P.AMB.", "P.HOT.LOAD", "P2.COLD.T0", "P2.HOT.T0", "P.FCU.AIR_IN", "P.FCU.AIR_RH")
# 服務目標：不同時「未滿足度」是各自對自己的目標計算，不可直接比較
SERVICE_TARGET_FIELDS = (("room_thermostat", "室溫恆溫器"), ("room_setpoint_k", "室溫設定"), ("room_band_k", "室溫帶寬"),
                         ("hot_on_k", "熱水啟動溫度"), ("hot_off_k", "熱水停機溫度"))
# 水桶期末儲能差超過基準有效能量的這個比例時，整段耗電與 COP 不可直接比較（事前定義）
STORAGE_FAIRNESS_FRACTION = 0.05
J_PER_KWH = 3.6e6
COP_STATUS_LABELS = {"complete": "邊界完整", "partial": "部分邊界", "undefined": "未定義"}


@dataclass
class ScenarioRun:
    """一次情境執行（不可變快照：文件、指紋、結果與指標一起保存）。"""

    doc: dict[str, Any]
    scenario: Scenario
    registry: ParameterRegistry
    result: SimulationResult
    metrics: PeriodMetrics
    fingerprint: str
    model_version: str = DYNAMIC_MODEL_VERSION
    created_utc: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))

    @property
    def run_id(self) -> str:
        """情境 ID（含變體）。"""
        return str(self.doc["scenario_id"])

    @property
    def known_electric_j(self) -> float:
        """已知電能合計（未知項不含在內）。"""
        return sum(v for k in POWER_TERMS if (v := self.metrics.energies_j.get(k)) is not None)

    @property
    def extrapolations(self) -> tuple[str, ...]:
        """超出登錄範圍的參數覆寫（研究外推）。"""
        return extrapolations(self.registry)

    def summary(self) -> dict[str, Any]:
        """摘要（JSON；完整精度）。"""
        m, r = self.metrics, self.result
        return {
            "scenario_id": self.run_id, "title": self.doc.get("title", ""), "purpose": self.doc.get("purpose", ""),
            "model_version": self.model_version, "input_fingerprint": self.fingerprint, "created_utc": self.created_utc,
            "termination": r.termination, "termination_label": TERMINATION_LABELS[r.termination], "message": r.message,
            "method": r.method, "dt_s": r.dt_s, "steps": r.steps, "requested_duration_s": r.requested_duration_s,
            "valid_duration_s": r.valid_duration_s, "solver_evaluations": r.solver_evaluations, "wall_time_s": r.wall_time_s,
            "known_electric_j": self.known_electric_j, "metrics": as_dict(m),
            "events": [{"time_s": e.time_s, "code": e.code, "message": e.message} for e in r.events],
            "end_events": [{"time_s": e.time_s, "code": e.code, "message": e.message} for e in r.end_events],
            "applicability_s": dict(r.notes), "extrapolations": list(self.extrapolations),
            "final_state": {k: r.columns[k][-1] for k in ("cold_tank_k", "hot_tank_k", "room_k", "room_w") if r.columns.get(k)},
            "parameters": [{"parameter_id": p.parameter_id, "name": p.name, "si_value": p.si_value, "si_unit": p.si_unit,
                            "source_type": p.source_type.value, "status": p.status.value, "source_locator": p.source_locator}
                           for p in used_parameters(self.registry)],
        }


@dataclass(frozen=True)
class Comparison:
    """基準與方案的比較（只在邊界、時間與服務品質相同時才可直接比較）。"""

    base_id: str
    other_id: str
    comparable: bool
    reasons: tuple[str, ...]
    rows: tuple[dict[str, Any], ...]
    disclosures: tuple[str, ...]


@dataclass(frozen=True)
class SweepPoint:
    """單參數掃描的一個點。"""

    value: float
    run: ScenarioRun | None
    error: str | None = None


def _setpoint(scn: Scenario) -> float | None:
    """服務品質的室溫目標：一律是控制器用的設定（建立情境時已拒絕不同的 setpoint_k）。"""
    return None if scn.plant.room is None else scn.control.room_setpoint_k


class DynamicService:
    """第二階段動態研究服務。"""

    def __init__(self, state_service: Any, parameters: Mapping[str, Any]) -> None:
        """
參數：
    state_service: 第一階段的熱力狀態服務（同一個 CoolProp 物性來源）。
    parameters: 合併後的參數文件（第一階段快照＋第二階段新增）。"""
        self.parameters = copy.deepcopy(dict(parameters))
        self.properties = TracedPropertyProvider(state_service)

    def build(self, doc: Mapping[str, Any]) -> tuple[Scenario, ParameterRegistry]:
        """由情境文件建立情境（不執行）。"""
        return build_scenario(self.parameters, doc)

    def run(self, doc: Mapping[str, Any], *, progress: Callable[[float, float], None] | None = None,
            cancelled: Callable[[], bool] | None = None) -> ScenarioRun:
        """執行一個情境。

參數：
    doc: 情境文件（``dynamic-scenario/1.0``）。
    progress: 進度回呼 (已完成模擬秒數, 總模擬秒數)。
    cancelled: 取消查詢。

回傳：
    ScenarioRun（未跑完時 ``result.termination`` 說明原因，指標只代表有效時間範圍）。

引發：
    ScenarioError：情境文件不合法或參數缺少時。"""
        doc = copy.deepcopy(dict(doc))
        try:
            scn, reg = self.build(doc)
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, ScenarioError):
                raise
            raise ScenarioError(f"情境 {doc.get('scenario_id', '?')} 無法建立：{exc}") from exc
        try:
            result = simulate(scn, self.properties, progress=progress, cancelled=cancelled)
        except (ValueError, ArithmeticError, LookupError) as exc:
            # 公式定義域、除以零等：屬於這個情境的輸入不合理，回報為情境錯誤（掃描與案例研究會保留原因、繼續其他點）
            raise ScenarioError(f"情境 {doc.get('scenario_id', '?')} 無法計算：{exc}") from exc
        metrics = period_metrics(result, scn.plant, setpoint_k=_setpoint(scn), band_k=scn.control.room_band_k)
        return ScenarioRun(doc, scn, reg, result, metrics, scenario_fingerprint(self.parameters, doc))

    def replay(self, run: ScenarioRun, index: int) -> tuple[CalculationTrace, dict[str, Any]]:
        """以完整演算模式重算一個時間步（實際執行的 trace）。"""
        trace = CalculationTrace(f"{run.run_id}-STEP{index}")
        return trace, replay_step(run.scenario, run.result, index, self.properties, trace)

    def metrics_trace(self, run: ScenarioRun) -> tuple[CalculationTrace, PeriodMetrics]:
        """整段指標的演算紀錄（整段 COP、儲能變化）。"""
        trace = CalculationTrace(f"{run.run_id}-PERIOD")
        return trace, period_metrics(run.result, run.scenario.plant, trace, setpoint_k=_setpoint(run.scenario),
                                     band_k=run.scenario.control.room_band_k)

    def sweep(self, base_doc: Mapping[str, Any], target: str, values: Sequence[float], *,
              progress: Callable[[int, int], None] | None = None, cancelled: Callable[[], bool] | None = None) -> list[SweepPoint]:
        """單參數掃描：一次只改一個量，其餘與基準相同。

參數：
    base_doc: 基準情境文件。
    target: ``param:<參數 ID>``（參數覆寫）、``control:<欄位>``（控制設定）或情境文件的頂層欄位名稱。
    values: 掃描值（SI）。

回傳：
    每個值一個 SweepPoint；無法建立或求解失敗的點保留失敗原因（不略過）。"""
        points: list[SweepPoint] = []
        for i, value in enumerate(values):
            if cancelled is not None and cancelled():
                break
            doc = copy.deepcopy(dict(base_doc))
            doc["scenario_id"] = f"{base_doc['scenario_id']}@{target}={plain(value)}"
            if target.startswith("param:"):
                doc.setdefault("overrides", {})[target[6:]] = value
            elif target.startswith("control:"):
                doc.setdefault("control", {})[target[8:]] = value
            else:
                doc[target] = value
            try:
                points.append(SweepPoint(value, self.run(doc, cancelled=cancelled)))
            except ScenarioError as exc:
                points.append(SweepPoint(value, None, str(exc)))
            if progress is not None:
                progress(i + 1, len(values))
        return points


def _kwh(value: float | None) -> float | None:
    return None if value is None else value / J_PER_KWH


def limit_text(m: PeriodMetrics) -> str:
    """限制停機時段的說明：次數分開寫，能量用區間兩端的累計量相減。沒有限制事件時為空字串。"""
    if not m.limit_windows:
        return ""

    def kwh(*keys: str) -> str:
        values = [m.limit_energy_j(k) for k in keys]
        return "未知" if any(v is None for v in values) else f"{plain(sum(values) / J_PER_KWH, 4)} kWh"  # type: ignore[arg-type]

    spans = "、".join(f"{plain(w['start_s'])}–{plain(w['end_s'])} s" for w in m.limit_windows[:4])
    more = f"等 {len(m.limit_windows)} 段" if len(m.limit_windows) > 4 else ""
    return (f"因模型限制停機 {m.limit_stops} 次、啟動不成立 {m.limit_blocked} 次，合計停著 {plain(m.limit_hold_s / 60, 4)} 分鐘（{spans}{more}）。"
            f"這段時間壓縮機耗電 {kwh('P_comp_el_w')}，水泵仍耗電 {kwh('P_cold_pump_w', 'P_hot_pump_w')}，"
            f"FCU 仍以桶內冰水供冷 {kwh('Q_cool_useful_w')}（冰水桶淨得熱 {kwh('cold_tank_net_w')}），FCU 風機耗電 {kwh('P_fcu_fan_w')}。"
            "壓縮機停著而少用的電不是效率改善")


def compare(base: ScenarioRun, other: ScenarioRun) -> Comparison:
    """比較兩次執行。

差值只是「同一模型、同一假設下」的理論差異，不是實際節能量。不可直接比較時仍列出數值，但 ``comparable`` 為 False
並附原因；水桶與房間的期末儲能差一律揭露。"""
    ok, reasons = comparable(base.metrics, other.metrics)
    if base.model_version != other.model_version:
        ok, reasons = False, [*reasons, "模型版本不同"]
    for key, label in BOUNDARY_KEYS:
        # 時間表比對建好的內容（常數與只有一個點的時間表是同一個邊界；也涵蓋經參數覆寫改動的預設值）
        differs = (getattr(base.scenario, key) != getattr(other.scenario, key) if isinstance(getattr(base.scenario, key, None), Schedule)
                   else base.doc.get(key) != other.doc.get(key))
        if differs:
            ok, reasons = False, [*reasons, f"{label}不同"]
    if base.scenario.control.service != other.scenario.control.service:
        ok, reasons = False, [*reasons, "控制服務目標不同（冷房／供熱／冷熱同時）"]
    for name, label in SERVICE_TARGET_FIELDS:
        if getattr(base.scenario.control, name) != getattr(other.scenario.control, name):
            ok, reasons = False, [*reasons, f"{label}不同（服務目標不同）"]
    for pid in sorted({*base.doc.get("overrides", {}), *other.doc.get("overrides", {})}):
        if pid.startswith(BOUNDARY_PARAMETER_PREFIXES) and base.registry.optional(pid) != other.registry.optional(pid):
            ok, reasons = False, [*reasons, f"外界／負載參數 {pid} 不同"]
    mb, mo = base.metrics, other.metrics
    if base.scenario.control.service != "cooling" and other.scenario.control.service != "cooling":
        # 熱水沒有合格標準（42 °C 是啟動點，不是交付溫度）：至少有效熱量要相近，才談得上耗電與 COP 的比較
        ha, hb = mb.energies_j.get("Q_heat_useful_w") or 0.0, mo.energies_j.get("Q_heat_useful_w") or 0.0
        if abs(ha - hb) > STORAGE_FAIRNESS_FRACTION * max(ha, hb):
            ok, reasons = False, [*reasons, f"有效熱量交付不同（{ha / J_PER_KWH:.2f} 對 {hb / J_PER_KWH:.2f} kWh，相差超過 {STORAGE_FAIRNESS_FRACTION:.0%}）"]
    rows: list[dict[str, Any]] = []

    def row(label: str, unit: str, a: float | None, b: float | None, note: str = "", missing: tuple[str, str] = ("", "")) -> None:
        # missing：值為 None 時要顯示的文字（基準, 方案），例如「未定義」「未達」；空字串表示未知
        delta = None if a is None or b is None else b - a
        rows.append({"label": label, "unit": unit, "base": a, "other": b, "delta": delta,
                     "relative": None if delta is None or not a else delta / a, "note": note,
                     "base_text": missing[0] if a is None else "", "other_text": missing[1] if b is None else ""})

    row("已知電能合計", "kWh", _kwh(base.known_electric_j), _kwh(other.known_electric_j),
        "不含未知功率項：" + ("、".join(POWER_TERMS[k] for k in mb.unknown_power_s) or "無"))
    row("壓縮機電能", "kWh", mb.kwh("P_comp_el_w"), mo.kwh("P_comp_el_w"))
    row("有效冷量", "kWh", mb.kwh("Q_cool_useful_w"), mo.kwh("Q_cool_useful_w"))
    row("有效熱量", "kWh", mb.kwh("Q_heat_useful_w"), mo.kwh("Q_heat_useful_w"))
    row("室外排熱（非有效熱）", "kWh", mb.kwh("Q_outdoor_reject_w"), mo.kwh("Q_outdoor_reject_w"))
    for boundary in ("循環", "主機", "系統冷房", "系統供熱", "雙效"):
        a, b = mb.cop[boundary], mo.cop[boundary]
        row(f"{boundary}整段 COP", "1", a.value, b.value,
            "" if a.status == b.status == "complete" else f"基準 {COP_STATUS_LABELS[a.status]}／方案 {COP_STATUS_LABELS[b.status]}",
            tuple("未定義" if x.status == "undefined" else "" for x in (a, b)))
    row("啟動次數", "次", float(mb.starts), float(mo.starts))
    row("運轉占比", "1", mb.run_fraction, mo.run_fraction)
    row("已知電功率峰值", "W", mb.peak_known_power_w, mo.peak_known_power_w, "依時間步解析度，不是啟動浪湧")
    for key, label in (("time_to_setpoint_s", "首次進入設定帶的時間"), ("time_to_center_s", "首次到設定值的時間"),
                       ("unmet_k_h", "進入設定帶後的未滿足度時"), ("room_final_k", "期末室溫"),
                       ("room_rh_mean", "平均相對濕度"), ("over_band_k_h", "整段高於設定帶的度時")):
        if key in mb.service or key in mo.service:
            unreached = "未達" if key in ("time_to_setpoint_s", "time_to_center_s", "unmet_k_h") else ""
            row(label, {"time_to_setpoint_s": "s", "time_to_center_s": "s", "unmet_k_h": "K·h", "room_final_k": "K", "room_rh_mean": "1", "over_band_k_h": "K·h"}[key],
                mb.service.get(key), mo.service.get(key), missing=(unreached, unreached))
    disclosures = []
    for key, label in (("cold_tank", "冰水桶"), ("hot_tank", "熱水桶"), ("room", "房間")):
        a, b = mb.storage_change_j.get(key), mo.storage_change_j.get(key)
        if a is not None and b is not None:
            row(f"{label}儲能變化（期末 − 期初）", "kWh", _kwh(a), _kwh(b), "儲能差不是末端交付量")
            if abs(a - b) > 1e-6 * max(abs(a), abs(b), 1.0):
                disclosures.append(f"{label}期末儲能不同（相差 {_kwh(b - a):+.4f} kWh）：只比耗電會失真")
            cool = mb.energies_j.get("Q_cool_useful_w") or mb.energies_j.get("Q_heat_useful_w")
            if cool and abs(a - b) > STORAGE_FAIRNESS_FRACTION * abs(cool):
                ok = False
                reasons.append(f"{label}期末儲能差超過基準有效能量的 {STORAGE_FAIRNESS_FRACTION:.0%}：耗電與 COP 差異含儲能效應")
    if "setpoint_k" in mb.service and "setpoint_k" in mo.service and mb.service.get("unmet_k_h") is None             and mo.service.get("unmet_k_h") is None:
        disclosures.append("兩方都未達室溫設定：這是兩個都沒滿足服務目標的情境之間的比較，耗電較低不代表在滿足目標的前提下較省")
    fa, fb = mb.service.get("fan_heat_zero_s"), mo.service.get("fan_heat_zero_s")
    if fa or fb:
        which = "兩方" if fa and fb else ("基準" if fa else "方案")
        disclosures.append(f"{which}的 FCU 風機功率未知：室溫、達設定時間與未滿足度時是在風機熱為 0 的假設下算出，"
                           "其他假設不變時，納入風機熱可能提高室溫並改變運轉時間；影響幅度要用情境（D06-FAN125）或量測評估")
        if bool(fa) != bool(fb):
            ok = False
            reasons.append("FCU 風機熱的處理不同（一方未知按 0 計算，一方有給值）")
    wa, wb = mb.service.get("room_w_final"), mo.service.get("room_w_final")
    if wa is not None and wb is not None:
        row("期末室內含濕量", "kg/kg", wa, wb, "潛熱服務：含濕量不同時除濕量不同")
    if base.result.termination != COMPLETED or other.result.termination != COMPLETED:
        disclosures.append("至少一方未跑完：指標只代表各自的有效時間範圍")
    if mb.limit_events or mo.limit_events:
        row("模型限制：運轉中停機", "次", float(mb.limit_stops), float(mo.limit_stops))
        row("模型限制：啟動不成立", "次", float(mb.limit_blocked), float(mo.limit_blocked), "嘗試啟動就超限，沒有運轉；不是停機次數")
        row("因模型限制而停機的時間占比", "1", mb.limit_hold_fraction, mo.limit_hold_fraction)
        disclosures += [f"{tag}{text}" for tag, m in (("基準", mb), ("方案", mo)) if (text := limit_text(m))]
    if "room_rh_mean" in mb.service:
        disclosures.append("室內濕度沒有設定合格標準：只列出平均相對濕度與期末含濕量，是否等服務要另外判斷")
    if base.scenario.control.service != "cooling":
        disclosures.append("熱水沒有設定合格的交付溫度：42 °C 是熱水桶的啟動溫度，不是交付合格線；有效熱量包含所有水溫下取走的熱")
    for run, tag in ((base, "基準"), (other, "方案")):
        disclosures += [f"{tag}有{text}" for text in run.extrapolations]
        seconds = sum(v for k, v in run.result.notes.items() if "不在已確認範圍" in k)
        if seconds > 0:
            disclosures.append(f"{tag}有 {plain(seconds)} s 運轉在已確認的壓縮機頻率範圍之外（探索情境）："
                               "結果建立在效率不隨頻率改變的假設上，不是設備允許的運轉策略")
    for run, tag in ((base, "基準"), (other, "方案")):
        outside = {k: v for k, v in run.result.notes.items() if k in ENVELOPE_NOTES.values()}
        if outside:
            detail = "；".join(f"{k} {plain(v)} s" for k, v in outside.items())
            disclosures.append(f"{tag}有運轉點在類比壓縮機運轉範圍圖之外：{detail}"
                               "（每一步步初取樣的累計，各項可能重疊，不可相加；這些邊界只標示、不停機）")
    return Comparison(base.run_id, other.run_id, ok, tuple(dict.fromkeys(reasons)), tuple(rows), tuple(disclosures))


def _with_end_sample(cols: dict[str, list[Any]]) -> dict[str, list[Any]]:
    """匯出用：加上 end_sample 欄（最後一列為 1）。單獨拿 CSV 的人靠它分辨期末取樣，不必另外讀說明。"""
    n = len(cols.get("time_s", []))
    out = type(cols)(cols)
    out["end_sample"] = [0] * (n - 1) + [1] if n else []
    return out


def timeseries_document(run: ScenarioRun) -> dict[str, Any]:
    """時間序列 JSON 文件（完整精度；含欄位單位、時間基準、缺值語意、指紋與完整性）。"""
    cols = _with_end_sample(derive(run.result.columns))
    r = run.result
    return {
        "schema_version": TIMESERIES_SCHEMA_VERSION, "scenario_id": run.run_id, "model_version": run.model_version,
        "input_fingerprint": run.fingerprint, "created_utc": run.created_utc, "time_basis": TIME_BASIS,
        "missing_semantics": MISSING_SEMANTICS, "termination": run.result.termination, "message": run.result.message,
        "valid_duration_s": run.result.valid_duration_s, "requested_duration_s": run.result.requested_duration_s,
        "dt_s": run.result.dt_s, "method": run.result.method,
        "end_events": [{"time_s": e.time_s, "code": e.code, "message": e.message} for e in r.end_events],
        "columns": schema(list(cols)), "data": cols,
    }


def timeseries_csv(run: ScenarioRun) -> str:
    """時間序列 CSV：第一列欄位鍵、第二列單位、其後為完整精度資料；未知為空欄。"""
    cols = _with_end_sample(derive(run.result.columns))
    keys = list(cols)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(keys)
    writer.writerow([item["unit"] for item in schema(keys)])
    for i in range(len(cols["time_s"])):
        writer.writerow(["" if cols[k][i] is None else (repr(cols[k][i]) if isinstance(cols[k][i], float) else cols[k][i]) for k in keys])
    return out.getvalue()
