"""參數修改前後的工程結果比較（Engineering Result Comparison）。

只比較已完成的模型結果（序列化的案例結果），不重新執行任何工程計算或物性查詢：

- :class:`Baseline` 是不可變的結果快照：參數快照、輸入與案例依賴指紋、模型版本、冷媒、運轉模式、COP 邊界、
  適用性、冷媒清冊範圍與結果摘要（不複製完整 Calculation Trace）。
- :func:`compare` 依基準與目前狀態產生參數差異表、結果差異表（含比較是否成立）與確定性規則的工程解讀。

比較規則：
    ΔX = X_new − X_base；ΔX% = ΔX ÷ |X_base| × 100 %（基準為 0 時「不適用」，不輸出 Infinity）。
    絕對溫度只給溫差（K），不以攝氏溫度計算百分比。
    冷媒、模型版本、運轉模式或 COP 邊界不同時拒絕直接比較；適用性或清冊範圍不同時標示比較限制；
    兩者都是探索情境時只給條件式比較。數值增加不自動視為改善。
"""

from __future__ import annotations

from domain.number_format import display_number

import copy
import math
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .interpretation import FIELD_PENDING, Interpretation

SCHEMA_VERSION = "engineering-comparison/1.0"

# 比較結果欄位：(鍵, 中文名稱, 顯示單位, 倍率, 種類, 分組, 術語 ID)；種類 temperature = 絕對溫度（只給溫差）
C05_METRICS: tuple[tuple[str, str, str, float, str, str, str], ...] = (
    ("Te_k", "蒸發溫度 Te", "°C", 1.0, "temperature", "冷凍循環與設備", "TE"),
    ("Tc_k", "冷凝溫度 Tc", "°C", 1.0, "temperature", "冷凍循環與設備", "TC"),
    ("P_evap_pa", "蒸發壓力 Pe", "kPa", 1e-3, "value", "冷凍循環與設備", "PE"),
    ("P_cond_pa", "冷凝壓力 Pc", "kPa", 1e-3, "value", "冷凍循環與設備", "PC"),
    ("m_r_kg_s", "冷媒質量流率 ṁ_r", "kg/s", 1.0, "value", "冷凍循環與設備", "MDOT_R"),
    ("pressure_ratio", "壓縮比 PR", "—", 1.0, "value", "冷凍循環與設備", "PR"),
    ("T_discharge_k", "排氣溫度 T2", "°C", 1.0, "temperature", "冷凍循環與設備", "T_DIS"),
    ("Q_e_cycle_w", "蒸發器冷凍能力 Q_e", "kW", 1e-3, "value", "冷凍循環與設備", "QE"),
    ("Q_c_cycle_w", "冷凝器排熱量 Q_c", "kW", 1e-3, "value", "冷凍循環與設備", "QC"),
    ("W_r_w", "冷媒側壓縮功率 W_r", "kW", 1e-3, "value", "冷凍循環與設備", "W_R"),
    ("P_comp_el_w", "壓縮機輸入電功率 P_el", "kW", 1e-3, "value", "冷凍循環與設備", "P_EL"),
    ("Q_fcu_w", "FCU 有效冷房能力（乾盤管顯熱）", "kW", 1e-3, "value", "系統性能", "Q_SENS"),
    ("cold_tank_net_w", "冰水桶淨熱量", "kW", 1e-3, "value", "系統性能", "TANK_NET"),
    ("hot_tank_net_w", "熱水桶淨熱量", "kW", 1e-3, "value", "系統性能", "TANK_NET"),
    ("T_evap_water_in_k", "蒸發器進水溫度", "°C", 1.0, "temperature", "系統性能", "DT_W"),
    ("T_evap_water_out_k", "蒸發器出水溫度", "°C", 1.0, "temperature", "系統性能", "DT_W"),
    ("T_cond_in_k", "冷凝器進水／進風溫度", "°C", 1.0, "temperature", "系統性能", "DT_W"),
    ("T_cond_out_k", "冷凝器出水／出風溫度", "°C", 1.0, "temperature", "系統性能", "DT_W"),
    ("evap_effectiveness", "蒸發器有效度 ε_e", "—", 1.0, "value", "系統性能", "EPS"),
    ("cond_effectiveness", "冷凝器有效度 ε_c", "—", 1.0, "value", "系統性能", "EPS"),
)
COP_BOUNDARIES = (("循環", "冷凍循環 COP", "COP_CYCLE"), ("主機", "主機 COP", "COP_UNIT"), ("系統", "系統 COP", "COP_SYSTEM"),
                  ("雙效", "雙效 COP", "COP_DUAL"))
PUMP_TERMS = ("P_pump,c 冰水泵", "P_pump,h 熱水泵")
PIPE_SEGMENTS = (("liquid_line", "液管"), ("suction_line", "吸氣管"), ("discharge_line", "排氣管"), ("two_phase_line", "膨脹後兩相管"),
                 ("chilled_water_line", "冰水管"))
PIPE_METRICS = (("velocity_m_s", "流速", "m/s", 1.0, "VEL"), ("dp_total_pa", "總壓降", "kPa", 1e-3, "DP_TOTAL"),
                ("saturation_temperature_drop_k", "飽和溫度下降", "K", 1.0, "DT_SAT"))
# 主摘要（06 穩態求解）優先顯示的項目
SUMMARY_KEYS = ("Q_e_cycle_w", "Q_c_cycle_w", "P_comp_el_w", "m_r_kg_s", "cop:主機", "cop:系統", "cop:雙效", "applicability")

# 參數 → 工程理論上的預期影響（只描述方向與條件；實際變化以重新求解結果為準）
THEORY: tuple[tuple[str, str], ...] = (
    ("P.CMP.ETA_IS", "在相同吸氣狀態及排氣壓力下，等熵效率提高通常降低單位質量實際壓縮功（W_r 與 P_el 傾向下降、排氣溫度傾向下降）；"
                     "但共同運轉點中 Te、Tc 與流率也可能改變，應以實際重新求解結果判斷。"),
    ("P.CMP.ETA_V", "容積效率提高使相同轉速下冷媒質量流率增加，冷量與耗電通常同時上升；Te 可能下降、Tc 可能上升，COP 變化方向需看重新求解結果。"),
    ("P.CMP.ETA_EM", "機電效率只影響電功率換算：在冷媒側狀態不變時 P_el = W_r ÷ η_em 下降，主機 COP 上升；本模型 η_em 不影響冷媒側運轉點。"),
    ("P.CMP.REV_PER_HZ", "每 Hz 轉速提高相當於提高壓縮機轉速，流率、冷量與耗電通常同時上升。"),
    ("P.CMP.FREQ", "頻率提高使壓縮機轉速與流率增加，冷量與耗電通常同時上升；Te 下降、Tc 上升使壓縮比增加。"),
    ("P.CMP.VD", "排氣容積增加使流率增加，冷量與耗電通常同時上升。"),
    ("P.EVAP.UA", "蒸發器 UA 增加使相同冷量所需溫差變小，Te 傾向上升；壓縮比下降通常使 COP 提高，但冷量與流率也會隨 Te 改變。"
                  "本模型 UA 為定值，不反映流量對熱傳係數的影響。"),
    ("P.COND.UA", "冷凝器 UA 增加使排熱所需溫差變小，Tc 傾向下降；壓縮比下降通常使壓縮功下降。本模型 UA 為定值。"),
    ("P.OUT.UA", "室外換熱器 UA 增加使氣冷運轉的 Tc 傾向下降；只影響氣冷變體。"),
    ("P.FCU.UA", "FCU UA 增加使相同水溫下 FCU 換熱量增加（乾盤管模型）；準穩態下會改變冰水回水溫度與蒸發器進水溫度。"),
    ("FLOW", "水流量提高可能降低水側溫差並影響換熱能力，但也可能增加管路壓降與泵耗電；本模型 UA 為定值，無法完整反映流量對熱傳係數的影響。"),
    ("P.CYC.SH", "過熱度增加使吸氣比容變大，相同排氣量下流率傾向下降；排氣溫度傾向上升。"),
    ("P.CYC.SC", "過冷度增加使冷凝器出口焓下降，單位冷凍效果增加；需要冷凝器有足夠過冷區。"),
    ("PUMP", "水泵功率因數或效率只影響水泵電功率換算與系統 COP 分母；不影響冷媒側運轉點。"),
    ("C03.", "管路尺寸改變管內流速、壓降與飽和溫度下降。注意：目前管路壓降尚未耦合至共同運轉點，C05 的冷量、耗電與 COP 不會因此改變；"
             "這是模型範圍限制，不代表實際系統不受影響。"),
    ("C04.", "元件內容積或區段比例只影響冷媒存量估算；第一階段存量模型未與膨脹閥及冷凍循環耦合，存量變化不代表 COP 或充填是否合理。"),
    ("P.CMP.SHELL", "壓縮機殼體容積只影響冷媒存量估算，不影響運轉點。"),
)


def _ok(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _metric(key: str, label: str, unit: str, value: Any, kind: str, group: str, case: str, term: str,
            scale: float = 1.0, context: Mapping[str, Any] | None = None) -> dict[str, Any]:
    if _ok(value):
        shown = (value - 273.15) if kind == "temperature" else value * scale
    else:
        shown = None
    return {"key": key, "label": label, "unit": unit, "value": shown, "si": value if _ok(value) else None, "kind": kind,
            "group": group, "case": case, "term": term, "scale": scale, "context": dict(context or {})}


def extract_metrics(results: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """從已序列化的有效案例結果取出比較用摘要（不重算）。

參數：
    results: 案例 ID → JSON 相容結果（只放有效案例）。

回傳：
    比較鍵 → 指標 dict（value 為顯示單位；絕對溫度為 °C）。"""
    out: dict[str, dict[str, Any]] = {}
    for vid, item in (results.get("C05") or {}).items():
        if not (isinstance(item, Mapping) and "result" in item):
            continue
        res, spec = item.get("result") or {}, item.get("spec") or {}
        values = res.get("values") or {}
        ctx = {"fluid": spec.get("fluid"), "mode": spec.get("mode"), "condenser_side": spec.get("condenser_side"),
               "success": bool(res.get("success")), "applicability": res.get("applicability") or "within"}
        for key, label, unit, scale, kind, group, term in C05_METRICS:
            out[f"{vid}:{key}"] = _metric(key, f"{vid} {label}", unit, values.get(key) if res.get("success") else None, kind, group,
                                          "C05", term, scale, ctx)
        for c in res.get("cops") or []:
            name = dict((b, n) for b, n, _t in COP_BOUNDARIES).get(c.get("boundary"))
            if name is None:
                continue
            terms = c.get("terms") or []
            cop_ctx = {**ctx, "status": c.get("status"), "numerator": c.get("numerator_label"),
                       "included": sorted(t.get("name", "") for t in terms if t.get("value_w") is not None),
                       "missing": sorted(t.get("name", "") for t in terms if t.get("value_w") is None)}
            term = dict((b, t) for b, _n, t in COP_BOUNDARIES)[c["boundary"]]
            out[f"{vid}:cop:{c['boundary']}"] = _metric(f"cop:{c['boundary']}", f"{vid} {name}", "—",
                                                       c.get("value") if res.get("success") else None, "cop", "系統性能", "C05", term,
                                                       1.0, cop_ctx)
            if c.get("boundary") == "系統":
                for t in terms:
                    if t.get("name") in PUMP_TERMS:
                        out[f"{vid}:pump:{t['name']}"] = _metric(f"pump:{t['name']}", f"{vid} 水泵耗電（{t['name']}）", "kW",
                                                                 t.get("value_w"), "value", "系統性能", "C05", "P_REAL", 1e-3, ctx)
        out[f"{vid}:applicability"] = {"key": "applicability", "label": f"{vid} 模型適用性", "unit": "", "value": None, "si": None,
                                       "kind": "state", "group": "系統性能", "case": "C05", "term": "APPLICABILITY", "scale": 1.0,
                                       "context": ctx, "text": ("數值求解失敗" if not res.get("success") else
                                                                ("超出模型適用範圍（探索情境）" if ctx["applicability"] == "outside"
                                                                 else "在模型適用範圍內"))}
    c03 = results.get("C03") or {}
    for seg, name in PIPE_SEGMENTS:
        data = c03.get(seg) or {}
        for key, label, unit, scale, term in PIPE_METRICS:
            if key in data:
                out[f"C03:{seg}:{key}"] = _metric(key, f"{name}{label}", unit, data.get(key), "value", "管路及冷媒存量", "C03", term, scale,
                                                  {"basis": "C01 指定設計點（未耦合至 C05）"})
    si = (results.get("C04") or {}).get("system_inventory") or {}
    if si:
        scope = {"simplified_loop_status": si.get("simplified_loop_status"), "uncounted": sorted(si.get("uncounted") or []),
                 "total_confirmable": bool(si.get("total_confirmable"))}
        out["C04:known_subtotal_kg"] = _metric("known_subtotal_kg", "已知冷媒存量小計", "kg", si.get("known_subtotal_kg"), "value",
                                               "管路及冷媒存量", "C04", "KNOWN_SUB", 1.0, scope)
        out["C04:simplified_loop_kg"] = _metric("simplified_loop_kg", "簡化迴路條件式存量", "kg", si.get("simplified_loop_kg"), "value",
                                                "管路及冷媒存量", "C04", "M_INV", 1.0, scope)
        for row in si.get("rows") or []:
            if row.get("counted"):
                out[f"C04:row:{row.get('component_id')}"] = _metric(f"row:{row.get('component_id')}", f"{row.get('name')}冷媒存量", "kg",
                                                                    row.get("mass_kg"), "value", "管路及冷媒存量", "C04", "M_INV", 1.0, scope)
        out["C04:uncounted"] = {"key": "uncounted", "label": "未計入元件", "unit": "", "value": None, "si": None, "kind": "state",
                                "group": "管路及冷媒存量", "case": "C04", "term": "M_TOTAL", "scale": 1.0, "context": scope,
                                "text": "、".join(scope["uncounted"]) or "無"}
    return out


@dataclass(frozen=True)
class Baseline:
    """不可變的比較基準（結果摘要快照；不含完整 Calculation Trace）。"""

    baseline_id: str
    kind: str  # auto（修改前自動保留）／manual（使用者設定）
    created_utc: str
    case_key: str
    workspace_id: str
    model_version: str
    input_fingerprint: str
    case_fingerprints: Mapping[str, str]
    case_status: Mapping[str, str]
    parameters: Mapping[str, Mapping[str, Any]]
    metrics: Mapping[str, Mapping[str, Any]]
    result_version: int = 0
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        """序列化（深複製）。

回傳：
            dict。"""
        return {"schema_version": SCHEMA_VERSION, "baseline_id": self.baseline_id, "kind": self.kind, "created_utc": self.created_utc,
                "case_key": self.case_key, "model_version": self.model_version, "input_fingerprint": self.input_fingerprint,
                "case_fingerprints": dict(self.case_fingerprints), "case_status": dict(self.case_status),
                "parameters": copy.deepcopy(dict(self.parameters)), "metrics": copy.deepcopy(dict(self.metrics)), "note": self.note}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any], workspace_id: str) -> Baseline:
        """還原（存檔載入用）。

參數：
            d: 序列化 dict。
            workspace_id: 目前工作案例 ID。

回傳：
            Baseline。

引發：
            ValueError：schema 不符或缺欄位時。"""
        if d.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("比較基準 schema 不相容")
        try:
            return cls(str(d["baseline_id"]), str(d["kind"]), str(d["created_utc"]), str(d["case_key"]), workspace_id,
                       str(d["model_version"]), str(d["input_fingerprint"]), dict(d["case_fingerprints"]), dict(d["case_status"]),
                       copy.deepcopy(dict(d["parameters"])), copy.deepcopy(dict(d["metrics"])), 0, str(d.get("note", "")))
        except (KeyError, TypeError) as exc:
            raise ValueError(f"比較基準內容不完整：{exc}") from exc

    def info(self) -> dict[str, str]:
        """基準資訊（UI／報告顯示）。

回傳：
            dict。"""
        return {"基準 ID": self.baseline_id[:8], "類型": "修改前自動保留" if self.kind == "auto" else "使用者設定的研究基準",
                "建立時間（UTC）": self.created_utc, "工程案例": self.case_key, "模型版本": self.model_version,
                "輸入指紋": self.input_fingerprint[:12],
                "基準內的有效案例": "、".join(sorted(self.case_fingerprints)) or "無"}


def make_baseline(kind: str, *, case_key: str, workspace_id: str, model_version: str, input_fingerprint: str,
                  case_fingerprints: Mapping[str, str], case_status: Mapping[str, str], parameters: Sequence[Mapping[str, Any]],
                  results: Mapping[str, Any], result_version: int = 0) -> Baseline:
    """以目前有效結果建立基準（深複製，之後修改參數不會改變基準）。

參數：
    kind: auto／manual。
    case_key: 工程案例代號。
    workspace_id: 工作案例 ID。
    model_version: 模型版本。
    input_fingerprint: 全部輸入指紋。
    case_fingerprints: 有效案例 → 依賴指紋。
    case_status: 有效案例 → success／partial／failed。
    parameters: 參數清單（all_parameters）。
    results: 有效案例 → JSON 相容結果。
    result_version: 建立時的結果版本。

回傳：
    Baseline。"""
    params = {p["parameter_id"]: {k: copy.deepcopy(p.get(k)) for k in ("name", "symbol", "si_value", "si_unit", "source_type",
                                                                        "source_locator", "scope", "cases")}
              for p in parameters}
    return Baseline(uuid.uuid4().hex, kind, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), case_key, workspace_id,
                    model_version, input_fingerprint, dict(case_fingerprints), dict(case_status), params,
                    copy.deepcopy(extract_metrics(results)), result_version)


def _is_abs_temperature(p: Mapping[str, Any]) -> bool:
    sym = str(p.get("symbol") or "")
    return p.get("si_unit") == "K" and sym.startswith("T") and not sym.startswith("ΔT")


def delta(before: Any, after: Any, *, temperature: bool = False) -> tuple[float | None, float | None, str]:
    """絕對與相對變化。

參數：
    before: 基準值。
    after: 最新值。
    temperature: 是否為絕對溫度（只給溫差，不給百分比）。

回傳：
    (ΔX, ΔX%, 說明)；無法計算時為 None 與原因。"""
    if not _ok(before) or not _ok(after):
        return None, None, "未知（至少一側沒有數值）"
    d = after - before
    if abs(d) <= 1e-12 * max(abs(before), abs(after), 1.0):
        d = 0.0  # 浮點捨入雜訊視為未改變
    if temperature:
        return d, None, "絕對溫度只比較溫差（K）"
    if before == 0:
        return d, None, "基準值為 0，相對變化不適用"
    return d, d / abs(before) * 100.0, ""


def _show(x: Any, temperature: bool) -> float | None:
    if not _ok(x):
        return None
    return x - 273.15 if temperature else x


def _source(p: Mapping[str, Any] | None) -> str:
    if not p:
        return "—"
    return f"{p.get('source_type', '')}：{p.get('source_locator', '')}"


def parameter_rows(base: Baseline, current: Mapping[str, Mapping[str, Any]], validity: Mapping[str, str]) -> list[dict[str, Any]]:
    """參數差異表（只列數值或來源不同的參數）。

參數：
    base: 比較基準。
    current: 目前參數（parameter_id → 欄位）。
    validity: 案例 ID → not_run／valid／stale。

回傳：
    列清單。"""
    rows = []
    for pid in sorted(set(base.parameters) | set(current)):
        b, a = base.parameters.get(pid), current.get(pid)
        bv, av = (b or {}).get("si_value"), (a or {}).get("si_value")
        if b is not None and a is not None and bv == av and _source(b) == _source(a):
            continue
        ref = a or b or {}
        temp = _is_abs_temperature(ref)
        d, rel, note = delta(bv, av, temperature=temp)
        cases = sorted(set((a or {}).get("cases") or []) | set((b or {}).get("cases") or []))
        state = {"valid": "已完成", "stale": "未計算（結果已失效）", "not_run": "尚未執行"}
        recompute = "、".join(f"{c} {state.get(validity.get(c, 'not_run'), '—')}" for c in cases) or "沒有案例讀取此參數"
        rows.append({"parameter_id": pid, "name": ref.get("name", pid), "symbol": ref.get("symbol", ""),
                     "before": _show(bv, temp), "after": _show(av, temp), "abs": d, "rel_pct": rel, "note": note,
                     "unit": ("°C（差值 K）" if temp else str(ref.get("si_unit") or "")), "source_before": _source(b), "source_after": _source(a),
                     "cases": cases, "recompute": recompute, "pending": any(validity.get(c) != "valid" for c in cases)})
    return rows


def _comparability(b: Mapping[str, Any], a: Mapping[str, Any]) -> tuple[str, str]:
    """(等級, 說明)：direct／conditional／limited／blocked。"""
    bc, ac = b.get("context") or {}, a.get("context") or {}
    if b.get("case") == "C05":
        if bc.get("fluid") != ac.get("fluid"):
            return "blocked", "冷媒不同，不可直接比較"
        if (bc.get("mode"), bc.get("condenser_side")) != (ac.get("mode"), ac.get("condenser_side")):
            return "blocked", "運轉模式不同，不可直接比較"
        if not bc.get("success") or not ac.get("success"):
            return "blocked", "至少一側數值求解失敗，不可比較"
        if b.get("kind") == "cop":
            if bc.get("status") != ac.get("status"):
                return "blocked", f"COP 邊界狀態不同（{bc.get('status')} → {ac.get('status')}），部分與完整邊界不可混合比較"
            if (bc.get("included"), bc.get("missing"), bc.get("numerator")) != (ac.get("included"), ac.get("missing"), ac.get("numerator")):
                return "blocked", "COP 分子或分母邊界不同，不可直接比較"
        if bc.get("applicability") != ac.get("applicability"):
            return "limited", "一側在模型適用範圍內、另一側超出（乾盤管），比較受限"
        if ac.get("applicability") == "outside":
            note = "兩側都是探索情境（超出乾盤管適用範圍）：只在相同模型條件下做條件式比較"
            if b.get("kind") == "cop" and ac.get("status") == "partial":
                note += "；兩側為相同未計入項的部分邊界 COP"
            return "conditional", note
        if b.get("kind") == "cop" and ac.get("status") == "partial":
            return "conditional", "兩側為相同未計入項的部分邊界 COP，只能條件式比較"
    if b.get("case") == "C04" and bc != ac:
        return "limited", "冷媒存量清冊範圍不同（未計入元件或簡化迴路狀態改變），比較受限"
    return "direct", "可直接比較（同一模型條件）"


LEVEL_LABELS = {"direct": "可直接比較", "conditional": "條件式比較", "limited": "比較受限", "blocked": "不可直接比較",
                "pending": "最新結果尚未計算", "missing": "無對應結果", "unknown": "未知"}


def result_rows(base: Baseline, current: Mapping[str, Mapping[str, Any]], latest_valid: Mapping[str, bool]) -> list[dict[str, Any]]:
    """結果差異表。

參數：
    base: 比較基準。
    current: 目前有效結果的指標（extract_metrics）。
    latest_valid: 案例 ID → 目前結果是否有效。

回傳：
    列清單（含比較等級與說明）。"""
    rows = []
    keys = list(base.metrics) + [k for k in current if k not in base.metrics]
    for key in keys:
        b, a = base.metrics.get(key), current.get(key)
        ref = a or b or {}
        case = ref.get("case")
        row = {"key": key, "label": ref.get("label", key), "unit": ref.get("unit", ""), "group": ref.get("group", ""), "case": case,
               "term": ref.get("term"), "before": (b or {}).get("value"), "after": (a or {}).get("value"), "abs": None, "rel_pct": None,
               "before_text": (b or {}).get("text"), "after_text": (a or {}).get("text")}
        if not latest_valid.get(case or "", False):
            row.update(level="pending", reason="最新結果尚未計算或已失效，重新計算後才能比較")
        elif b is None:
            row.update(level="missing", reason="基準中沒有此結果（基準建立時該案例未計算）")
        elif a is None:
            row.update(level="missing", reason="目前結果中沒有此項")
        else:
            level, reason = _comparability(b, a)
            if ref.get("kind") == "state":
                changed = (b.get("text") != a.get("text"))
                row.update(level=level if level != "direct" else "direct", reason=(f"由「{b.get('text')}」變為「{a.get('text')}」" if changed
                                                                                 else "未改變") + ("" if level == "direct" else f"；{reason}"))
            else:
                d, rel, note = delta(b.get("value"), a.get("value"), temperature=ref.get("kind") == "temperature")
                if level == "blocked":
                    pass  # 不可比較的原因（例如求解失敗、邊界不同）優先於「數值未知」
                elif d is None:
                    level = "unknown"
                    if ref.get("kind") == "cop":
                        reason = (f"COP 無法定義或未知（基準 {(b.get('context') or {}).get('status')}、"
                                  f"目前 {(a.get('context') or {}).get('status')}），不比較")
                    else:
                        reason = note
                elif level != "blocked":
                    row.update(abs=d, rel_pct=rel)
                    if note:
                        reason = f"{reason}；{note}"
                row.update(level=level, reason=reason)
        row["level_label"] = LEVEL_LABELS[row["level"]]
        rows.append(row)
    return rows


def _theory_for(pid: str) -> str | None:
    for prefix, text in THEORY:
        if (prefix in ("FLOW", "PUMP") and prefix in pid.upper()) or pid.startswith(prefix):
            return text
    return None


def interpret_comparison(params: Sequence[Mapping[str, Any]], results: Sequence[Mapping[str, Any]]) -> list[Interpretation]:
    """修改前後比較的確定性工程解讀：分開說明理論預期、本次模型實際變化與無法確認的因果關係。

參數：
    params: parameter_rows。
    results: result_rows。

回傳：
    Interpretation 清單。"""
    if not params:
        return [Interpretation("cmp", "修改前後比較", "undetermined", "與比較基準相比，目前沒有參數變更。")]
    theory = Interpretation("cmp:theory", "工程理論上的預期影響", "conditional",
                            "以下是一般工程關係（在其他條件適當固定時），不是本次模型結果：")
    for p in params:
        text = _theory_for(p["parameter_id"])
        theory.meaning.append(f"{p['name']}（{p['parameter_id']}）：" + (text or "此參數沒有登錄的一般工程關係；請以重新計算的實際結果判斷。"))
    actual = Interpretation("cmp:actual", "本次模型實際數值變化", "conditional", "")
    pending = [r for r in results if r["level"] == "pending"]
    usable = [r for r in results if r["level"] in ("direct", "conditional", "limited") and _ok(r.get("abs"))]
    if pending and not usable:
        actual.status, actual.summary = "stale", "受影響的案例尚未重新計算；重新計算完成後才會顯示實際變化。"
    else:
        changed = [r for r in usable if abs(r["abs"]) > 1e-9 * max(1.0, abs(r.get("before") or 0.0))]
        main = [r for r in changed if r["key"].split(":", 1)[-1] in SUMMARY_KEYS and r["key"].startswith("C05-WQ")]
        pick = main or changed[:6]
        if not changed:
            actual.summary = "可比較的結果在數值上沒有變化。"
        else:
            actual.summary = "；".join(
                f"{r['label']} {display_number(r['before'], '.4g')} → {display_number(r['after'], '.4g')} {r['unit']}"
                + (f"（{r['rel_pct']:+.2f} %）" if _ok(r.get("rel_pct"))
                   else f"（{display_number(r['abs'], '+.3g')} {'K' if r['unit'] == '°C' else r['unit']}）") for r in pick[:6]) + "。"
        if pending:
            actual.unconfirmed.append(f"另有 {len(pending)} 個項目所屬案例尚未重新計算，未列入上述變化。")
        if any(r["level"] == "limited" for r in usable):
            actual.applicability.append("部分項目比較受限（適用性或清冊範圍改變），見差異表的「比較是否成立」欄。")
        if any(r["level"] == "conditional" for r in usable):
            actual.applicability.append("兩側都是探索情境的項目只在相同模型條件下做條件式比較，不代表實機改善。")
        blocked = [r for r in results if r["level"] == "blocked"]
        if blocked:
            actual.issues += [f"{r['label']}：{r['reason']}" for r in blocked[:6]]
        flips = [r for r in results if r["key"].endswith(":applicability") and r.get("before_text") != r.get("after_text")
                 and r["level"] != "pending"]
        actual.issues += [f"{r['label']}：{r['reason']}" for r in flips]
    actual.meaning.append("數值增加不自動代表改善：冷量增加可能伴隨耗電增加；冷媒存量增加不代表充填更合理；"
                          "COP 增加可能只是修改假設參數造成的模型結果。")
    if any(p["parameter_id"].startswith(("C03.", "C04.")) for p in params) and all(p["parameter_id"].startswith(("C03.", "C04."))
                                                                                   for p in params):
        actual.meaning.append("本次只修改管路或冷媒存量參數：管路壓降尚未耦合至共同運轉點，C05 冷量、耗電與 COP 不會因此改變。")
    causal = Interpretation("cmp:causal", "目前無法確認的因果關係", "conditional", "")
    if len(params) > 1:
        causal.summary = (f"同時修改了 {len(params)} 個參數，結果變化不能單獨歸因於其中任何一個；"
                          "需要確認單一參數影響時，請在「08 研究分析」使用單參數敏感度分析，或一次只改一個參數再比較。")
    else:
        causal.summary = ("只修改了一個參數：差異來自此參數在目前模型中的影響；"
                          "模型以示範與類比參數建立，數值變化不代表實機設備會有相同變化。")
    causal.unconfirmed.append(FIELD_PENDING)
    return [theory, actual, causal]


@dataclass
class Comparison:
    """比較結果（UI、報告共用）。"""

    status: str  # no_baseline／blocked／pending／ready
    message: str
    baseline: dict[str, str] = field(default_factory=dict)
    parameters: list[dict[str, Any]] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)
    interpretations: list[Interpretation] = field(default_factory=list)
    manual_recheck: list[str] = field(default_factory=list)

    def summary_rows(self, variant: str = "C05-WQ") -> list[dict[str, Any]]:
        """06 穩態求解的摘要列（冷量、排熱、耗電、流率、COP、適用性）。

參數：
            variant: 變體 ID。

回傳：
            列清單。"""
        by_key = {r["key"]: r for r in self.results}
        return [by_key[f"{variant}:{k}"] for k in SUMMARY_KEYS if f"{variant}:{k}" in by_key]


def compare(base: Baseline | None, *, current_params: Mapping[str, Mapping[str, Any]], current_metrics: Mapping[str, Mapping[str, Any]],
            validity: Mapping[str, str], model_version: str, case_key: str, manual_recheck: Sequence[str] = ()) -> Comparison:
    """比較基準與目前狀態。

參數：
    base: 比較基準（None = 尚未建立）。
    current_params: 目前參數（parameter_id → 欄位）。
    current_metrics: 目前有效結果的指標。
    validity: 案例 ID → not_run／valid／stale。
    model_version: 目前模型版本。
    case_key: 目前工程案例代號。
    manual_recheck: 因修改而需要重新人工核對的項目。

回傳：
    Comparison。"""
    if base is None:
        return Comparison("no_baseline", "尚未建立比較基準：修改參數時會自動保留修改前最後一次有效結果，也可手動設為比較基準。")
    if base.case_key != case_key:
        return Comparison("blocked", f"比較基準屬於工程案例 {base.case_key}，與目前案例 {case_key} 不同，不混用。", base.info())
    if base.model_version != model_version:
        return Comparison("blocked", f"模型版本不相容（基準 {base.model_version}，目前 {model_version}），請重新建立比較基準。", base.info())
    params = parameter_rows(base, current_params, validity)
    latest = {c: validity.get(c) == "valid" for c in validity}
    results = result_rows(base, current_metrics, latest)
    status = "pending" if any(r["level"] == "pending" for r in results) else "ready"
    message = ("受影響案例尚未重新計算；重新計算後會自動與基準比較。" if status == "pending"
               else ("與基準相比沒有參數變更。" if not params else f"與基準相比有 {len(params)} 個參數不同。"))
    return Comparison(status, message, base.info(), params, results, interpret_comparison(params, results), list(manual_recheck))
