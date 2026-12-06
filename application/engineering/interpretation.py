"""工程結果解讀（確定性規則與繁體中文模板；不呼叫任何 AI 服務）。

所有解讀只引用實際模型結果（已序列化的案例結果 dict）、案例設定、COP 邊界與適用範圍旗標；
資料不足時回傳「目前資料不足，無法判定」，不臆測設備故障、不把類比資料當原廠性能、不把部分 COP 當完整 COP、
不宣稱已完成實機驗證。UI 只負責排版，衍生數值（比例、差值）在這裡計算。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

INSUFFICIENT = "目前資料不足，無法判定。"
FIELD_PENDING = "尚待實機驗證：模型尚未與本機量測比對。"

# 結果狀態（規格 §11）：鍵 → (中文, 嚴重度 info／notice／warning／error)
STATUS = {
    "within": ("計算結果符合目前模型條件", "info"),
    "outside": ("超出模型適用範圍（探索情境）", "warning"),
    "conditional": ("條件式研究結果", "notice"),
    "partial": ("部分資料未知", "notice"),
    "undetermined": ("無法判定", "notice"),
    "pending_manual": ("尚待人工核對", "notice"),
    "pending_field": ("尚待實機驗證", "notice"),
    "failed": ("數值求解失敗", "error"),
    "stale": ("結果已失效（參數已變更）", "warning"),
}


@dataclass
class Interpretation:
    """一則工程解讀。基礎模式顯示 summary、meaning、applicability、next_steps；完整模式另顯示其餘欄位。"""

    key: str
    title: str
    status: str
    summary: str
    meaning: list[str] = field(default_factory=list)
    relations: list[str] = field(default_factory=list)
    applicability: list[str] = field(default_factory=list)
    known: list[str] = field(default_factory=list)
    assumed: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    unconfirmed: list[str] = field(default_factory=list)
    manual_checks: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)

    @property
    def status_label(self) -> str:
        """狀態中文。

回傳：
            字串。"""
        return STATUS.get(self.status, (self.status, "info"))[0]

    @property
    def severity(self) -> str:
        """嚴重度（info／notice／warning／error）。

回傳：
            字串。"""
        return STATUS.get(self.status, ("", "info"))[1]

    def to_dict(self) -> dict[str, Any]:
        """序列化。

回傳：
            dict。"""
        return {"key": self.key, "title": self.title, "status": self.status, "status_label": self.status_label, "summary": self.summary,
                **{k: list(getattr(self, k)) for k in ("meaning", "relations", "applicability", "known", "assumed", "issues", "unconfirmed",
                                                       "manual_checks", "next_steps")}}


def _ok(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _kw(w: Any, digits: int = 3) -> str:
    return f"{w / 1000.0:.{digits}g} kW" if _ok(w) else "未知"


def _c(k: Any) -> str:
    return f"{k - 273.15:.2f} °C" if _ok(k) else "未知"


def _result(item: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return (item or {}).get("result") or {}


# ------------------------------------------------------------------ C05：COP
def interpret_cop(variant_id: str, item: Mapping[str, Any] | None) -> Interpretation:
    """主機／系統／雙效 COP 的解讀（引用目前結果的冷量、功率與邊界）。

參數：
    variant_id: 變體 ID。
    item: C05 結果中該變體的 dict（label、result、spec）。

回傳：
    Interpretation。"""
    res = _result(item)
    if not res or not res.get("success"):
        return Interpretation(f"cop:{variant_id}", f"{variant_id} COP 解讀", "failed",
                              "數值求解未成功，不產生 COP 結論。" if res else INSUFFICIENT)
    v = res.get("values", {})
    cops = {c["boundary"]: c for c in res.get("cops", [])}
    unit = cops.get("主機")
    outside = res.get("applicability") == "outside"
    out = Interpretation(f"cop:{variant_id}", f"{variant_id} COP 解讀", "outside" if outside else "conditional", "")
    if unit and _ok(unit.get("value")) and _ok(v.get("Q_e_cycle_w")) and _ok(v.get("P_comp_el_w")):
        out.summary = (f"在目前指定工況與工程假設下，每消耗 1 kWh 的壓縮機電能，約可提供 {unit['value']:.2f} kWh 的蒸發器冷量"
                       f"（Q_e {_kw(v['Q_e_cycle_w'])} ÷ P_el {_kw(v['P_comp_el_w'])}）。此主機 COP 只含壓縮機電功率，"
                       "不應直接解讀為完整總系統 COP。")
    else:
        out.summary = INSUFFICIENT
    for name in ("系統", "雙效"):
        c = cops.get(name)
        if not c:
            continue
        if c.get("status") == "undefined" or not _ok(c.get("value")):
            out.meaning.append(f"{name} COP 不適用／無法定義：{c.get('statement', '')}")
            continue
        missing = c.get("missing") or []
        line = f"{name} COP = {c['value']:.3f}（分子：{c.get('numerator_label', '')}）"
        if missing:
            line += f"；部分邊界：未計入 {('、'.join(missing))}（未知，未以 0 代入），因此數值偏高、不是完整系統 COP"
            out.status = "partial" if out.status != "outside" else out.status
        out.meaning.append(line)
        if c.get("proxy_numerator"):
            out.applicability.append(f"{name} COP 的分子只含乾盤管顯熱；目前乾盤管不適用，分子不是總冷房能力。")
    zero_terms = [t["name"] for c in cops.values() for t in c.get("terms", []) if t.get("value_w") == 0]
    if zero_terms:
        out.assumed.append("以 0 W 計入的功率項（設定值，非量測）：" + "、".join(sorted(set(zero_terms))))
    if unit:
        out.known.append("主機邊界分母：" + "、".join(t["name"] for t in unit.get("terms", [])))
    spec = (item or {}).get("spec", {})
    cmp_ = spec.get("compressor", {})
    if cmp_:
        out.assumed.append(f"壓縮機效率 η_is {cmp_.get('eta_is')}、η_v {cmp_.get('eta_v')}、η_em {cmp_.get('eta_em')}：類比推估（相似型號文獻），非本機實測")
    out.relations += ["COP 隨 Te 上升、Tc 下降而傾向提高；Te、Tc 由換熱器 UA、水溫與壓縮機流量共同決定。",
                      "主機 COP = 循環 COP × η_em：效率假設直接影響 COP。"]
    if outside:
        out.applicability += [f"超出模型適用範圍：{x}" for x in res.get("applicability_notes", [])]
    out.unconfirmed += ["壓縮機效率與 UA 未經本機量測確認。", FIELD_PENDING]
    out.manual_checks += ["以 Q_e ÷ P_el 手算主機 COP（07 計算驗證 V20）。", "核對分母包含哪些功率項、哪些為未知。"]
    out.next_steps += ["查看 08 研究分析：COP 對 η_is、UA 的敏感度。", "實測壓縮機輸入實功率與冰水進出水溫、流量。"]
    return out


# ------------------------------------------------------------------ C05：水桶淨熱
def interpret_tank(variant_id: str, item: Mapping[str, Any] | None, tolerance_w: float = 50.0) -> Interpretation:
    """水桶淨熱量的符號解讀（依目前模型符號定義：正值 = 水桶吸收淨熱）。

參數：
    variant_id: 變體 ID。
    item: 變體結果。
    tolerance_w: 視為接近熱平衡的容許值。

回傳：
    Interpretation。"""
    res = _result(item)
    v = res.get("values", {}) if res.get("success") else {}
    out = Interpretation(f"tank:{variant_id}", f"{variant_id} 水桶淨熱量", "conditional", "")
    if not v:
        out.status, out.summary = ("failed", "數值求解未成功，不解讀水桶淨熱。") if res else ("undetermined", INSUFFICIENT)
        return out
    mode = res.get("mode", "")
    lines = []
    for key, rate_key, name in (("cold_tank_net_w", "cold_tank_dTdt_K_per_h", "冰水桶"), ("hot_tank_net_w", "hot_tank_dTdt_K_per_h", "熱水桶")):
        q, rate = v.get(key), v.get(rate_key)
        if not _ok(q):
            continue
        if abs(q) <= tolerance_w:
            trend = f"接近零（|Q| ≤ {tolerance_w:.0f} W），在容許誤差內可能接近熱平衡"
        elif q > 0:
            trend = "正值：水桶吸收的淨熱為正，溫度有上升趨勢"
        else:
            trend = "負值：水桶失去的淨熱為正，溫度有下降趨勢"
        lines.append(f"{name}淨熱 {_kw(q)}，{trend}" + (f"（約 {rate:+.2f} K/h）" if _ok(rate) else ""))
    out.summary = "；".join(lines) if lines else INSUFFICIENT
    if mode == "quasi_steady":
        out.meaning.append("本變體為準穩態：水桶溫度是固定邊界，淨熱不為零是正常的，表示「在此瞬間」水桶溫度的變化方向與速率；"
                           "準穩態設備運轉點不等於整體水桶穩態。")
        out.applicability.append("時間尺度：只代表當前桶溫下的瞬時速率；桶溫改變後運轉點也會改變（見 C06 簡化時間響應）。")
    else:
        out.meaning.append("本變體為整體穩態：水桶溫度為未知數，淨熱應接近零；結果依賴示範負載模型假設。")
    out.known.append("符號定義：正值 = 流入水桶的淨熱。")
    out.next_steps.append("查看 C06 水桶時間響應；實測桶溫隨時間變化可反算淨熱。")
    return out


# ------------------------------------------------------------------ C05：求解器
def interpret_solver(variant_id: str, item: Mapping[str, Any] | None) -> Interpretation:
    """求解器在找什麼、用哪些方程、殘差代表什麼、收斂與工程有效的區別。

參數：
    variant_id: 變體 ID。
    item: 變體結果。

回傳：
    Interpretation。"""
    res = _result(item)
    out = Interpretation(f"solver:{variant_id}", f"{variant_id} 數值求解說明", "undetermined", "")
    if not res:
        out.summary = INSUFFICIENT
        return out
    unknowns = list((res.get("unknowns") or {}).keys())
    names = {"Te_k": "蒸發溫度 Te", "Tc_k": "冷凝溫度 Tc", "T_cold_tank_k": "冰水桶溫度", "T_hot_tank_k": "熱水桶溫度"}
    resid = res.get("residuals_w") or {}
    starts = (res.get("solver") or {}).get("starts", [])
    accepted = [s for s in starts if s.get("accepted")]
    out.summary = (f"求解器尋找 {len(unknowns)} 個未知數（{('、'.join(names.get(u, u) for u in unknowns)) or '—'}），"
                   f"使 {len(resid)} 條獨立能量平衡方程式（{('、'.join(resid)) or '—'}）的殘差為零。")
    out.meaning += ["蒸發器方程：冷媒側冷量（壓縮機流量 × 焓差）＝ 水側 ε-NTU 熱量；冷凝器方程同理。",
                    "非線性方程（物性、指數函數）需要初始猜測值；本模型從多組初值求解並逐一做物理驗收。",
                    "殘差是把目前猜測值代入方程後的能量不平衡量（W）；殘差接近零表示方程被滿足。"]
    if res.get("success"):
        out.status = "outside" if res.get("applicability") == "outside" else "within"
        tol = res.get("acceptance_w")
        out.known.append(f"殘差：{'、'.join(f'{k} {val:.2e} W' for k, val in resid.items() if _ok(val))}；容許值 {tol:.3g} W" if _ok(tol) else "殘差已記錄")
        out.known.append(f"候選初值 {len(starts)} 組，通過物理驗收 {len(accepted)} 組。")
        if len(accepted) < 2:
            out.unconfirmed.append("只有一組通過驗收的解：無法以多初值確認解的唯一性。")
    else:
        out.status = "failed"
        out.issues.append(res.get("message", "求解失敗"))
    out.applicability.append("數值收斂不代表工程模型有效：還需通過物理驗收（Te < Tc、冷量為正等）與適用範圍檢查（乾盤管、頻率範圍）。")
    for name, ok, detail in res.get("checks", []):
        (out.known if ok else out.issues).append(f"{'通過' if ok else '未通過'}：{name}（{detail}）")
    out.applicability += [f"超出適用範圍：{x}" for x in res.get("applicability_notes", [])]
    out.manual_checks.append("把求得的 Te、Tc 代回蒸發器與冷凝器方程，手算殘差（07 計算驗證 V21）。")
    out.next_steps.append("在完整工程模式展開「完整求解紀錄」查看各初值的函數評估紀錄（評估點不是求解器接受的迭代步）。")
    return out


# ------------------------------------------------------------------ C05：能量流向
def energy_flow(item: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """系統能量流向列（項目、數值 W、邊界、說明）；未知功率保留 None。

參數：
    item: 變體結果。

回傳：
    清單。"""
    res = _result(item)
    if not res or not res.get("success"):
        return []
    v, spec = res.get("values", {}), (item or {}).get("spec", {})
    loss = v["P_comp_el_w"] - v["W_r_w"] if _ok(v.get("P_comp_el_w")) and _ok(v.get("W_r_w")) else None
    cond = "熱水側" if res.get("condenser_side") == "water" else "室外空氣"
    rows = [
        ("蒸發器吸熱 Q_e", v.get("Q_e_cycle_w"), "冷媒側（熱量）", "冰水側被冷媒帶走的熱量"),
        ("壓縮機冷媒側功率 W_r", v.get("W_r_w"), "冷媒側（功）", "冷媒實際獲得的壓縮功；不是電功率"),
        ("壓縮機電功率 P_el", v.get("P_comp_el_w"), "電力", "COP 分母；P_el = W_r/η_em"),
        ("壓縮機損失 P_el − W_r", loss, "電力 → 熱", "馬達與機械損失；去向為模型假設"),
        ("冷凝器排熱 Q_c", v.get("Q_c_cycle_w"), f"冷媒側 → {cond}", "Q_c ≈ Q_e + W_r"),
        ("FCU 交付冷量（乾盤管顯熱）", v.get("Q_fcu_w"), "使用端（熱量）", "只含顯熱；乾盤管不適用時不是總冷房能力"),
        ("冰水泵電功率", spec.get("cold_pump_power_w"), "電力", "依視在功率 × 情境 PF；非量測實功率"),
        ("熱水泵電功率", spec.get("hot_pump_power_w"), "電力", "同上"),
        ("室外風機電功率", spec.get("outdoor_fan_power_w"), "電力", "未知時保留未知"),
        ("FCU 風機電功率", (spec.get("fcu") or {}).get("fan_power_w"), "電力", "未知時保留未知"),
        ("其他輔助設備電功率", spec.get("other_power_w"), "電力", "設定值；0 表示明確設為零，None 表示未知"),
        ("冰水桶淨熱量", v.get("cold_tank_net_w"), "水桶", "正值 = 水桶吸熱"),
        ("熱水桶淨熱量", v.get("hot_tank_net_w"), "水桶", "正值 = 水桶吸熱"),
    ]
    return [{"item": a, "value_w": b if _ok(b) else None, "boundary": c, "note": d} for a, b, c, d in rows]


# ------------------------------------------------------------------ C04
def interpret_charge(c04: Mapping[str, Any] | None) -> Interpretation:
    """冷媒存量完整性解讀。

參數：
    c04: C04 結果 dict。

回傳：
    Interpretation。"""
    si = (c04 or {}).get("system_inventory")
    out = Interpretation("charge", "冷媒存量解讀", "partial", "")
    if not si:
        out.status, out.summary = "undetermined", INSUFFICIENT
        return out
    known = si.get("known_subtotal_kg")
    out.summary = ("目前數值只包含已取得內容積及冷媒狀態的元件"
                   + (f"（已知小計 {known:.3f} kg）" if _ok(known) else "")
                   + "。由於部分元件內容積或冷媒分布未知，尚不能確認整套雙效熱泵的實際總冷媒充填量。")
    if si.get("total_confirmable"):
        out.status = "conditional"
        out.summary = f"在所列假設成立時，系統總存量可條件式確認：{si.get('statement', '')}"
    out.meaning += ["冷媒存量（kg）是系統內冷媒的總重量，與冷媒質量流率（kg/s）是不同物理量。",
                    "液態冷媒密度遠大於氣態，因此冷凝器過冷區、液管等液相區域主導存量。",
                    "兩相區以均相流（HEM）空隙率估算平均密度；HEM 通常低估兩相存量。"]
    out.unconfirmed += [f"未計入：{x}" for x in si.get("uncounted", [])]
    out.issues += list(si.get("data_gaps", []))[:6]
    out.applicability.append("存量估算不能直接用於實際設備充填操作。")
    out.next_steps += ["取得各元件內容積（板式換熱器型錄、壓縮機殼體資料）與實際配管長度。", "確認儲液器、氣液分離器是否存在。"]
    return out


# ------------------------------------------------------------------ C03
def interpret_piping(c03: Mapping[str, Any] | None) -> Interpretation:
    """管路結果與耦合狀態解讀。

參數：
    c03: C03 結果 dict。

回傳：
    Interpretation。"""
    out = Interpretation("piping", "管路結果解讀", "conditional", "")
    if not c03:
        out.status, out.summary = "undetermined", INSUFFICIENT
        return out
    cp = c03.get("coupling") or {}
    seg = c03.get("suction_line") or {}
    dp, dt = seg.get("dp_total_pa"), seg.get("saturation_temperature_drop_k")
    out.summary = (f"吸氣管總壓降 {dp / 1000:.2f} kPa，相當於吸氣飽和溫度下降約 {dt:.2f} K；" if _ok(dp) and _ok(dt) else "") + \
        "管路結果以 C01 指定設計點計算，尚未耦合到冷凍循環。"
    out.meaning += ["管徑決定流速：流速過高 → 壓降與噪音大；吸氣立管流速過低 → 回油困難。",
                    "雷諾數判斷層流或紊流，決定摩擦係數式；壓降 = 直管摩擦 + 局部損失 + 高差。",
                    "液管壓降或上升高差過大可能使液體閃發；過冷度提供餘裕。"]
    out.applicability += [cp[k] for k in ("cycle_pressure_drop", "not_c05", "cop_effect", "water_flow") if cp.get(k)]
    out.assumed.append("管長、管徑、局部損失係數為示範情境（實際配管尺寸未取得）。")
    out.next_steps.append("量測實際管長、高差與管件數量後更新參數。")
    return out


# ------------------------------------------------------------------ 敏感度
def interpret_sensitivity(study: Mapping[str, Any] | None) -> list[Interpretation]:
    """不確定參數敏感度：各輸出組的排序意義（不混合不同物理量）。

參數：
    study: 不確定參數敏感度結果。

回傳：
    清單。"""
    if not study or not study.get("groups"):
        return [Interpretation("sensitivity", "敏感度解讀", "undetermined", INSUFFICIENT)]
    names = {r["assumption_id"]: r["name"] for r in study.get("rows", [])}
    basis = {r["assumption_id"]: r.get("basis_label", "") for r in study.get("rows", [])}
    failures = [r for r in study.get("rows", []) if r.get("failures")]
    out = []
    for gkey, g in study["groups"].items():
        ranking = g.get("ranking", [])
        it = Interpretation(f"sensitivity:{gkey}", f"敏感度解讀：{g.get('label', gkey)}", "conditional", "")
        if not ranking:
            it.status, it.summary = "undetermined", INSUFFICIENT
        else:
            top = ranking[0]
            it.summary = (f"在所列假設範圍內，「{names.get(top['assumption_id'], top['assumption_id'])}」造成本組輸出最大相對變化約 "
                          f"{100 * top['max_rel_change']:.1f} %。這代表模型結果對該假設較依賴，值得優先取得本機資料；"
                          "不代表該設備故障，也不代表更換設備可得到相同百分比的節能。")
            it.known += [f"{i + 1}. {names.get(r['assumption_id'], r['assumption_id'])}（{basis.get(r['assumption_id'], '')}）："
                         f"{100 * r['max_rel_change']:.1f} %" for i, r in enumerate(ranking[:5])]
        it.meaning.append("排序只在同一輸出組內比較；不同物理量的百分比不混合成單一重要性排名。")
        it.applicability += ["範圍是類比設備量測分布或研究掃描範圍，不是統計信賴區間；一次改一個參數，不含交互作用。"]
        if failures:
            it.issues += [f"{r['name']}：{'；'.join(map(str, r['failures']))}" for r in failures[:5]]
        out.append(it)
    return out


# ------------------------------------------------------------------ 驗證與整體狀態
def interpret_verification(summary: Mapping[str, Any] | None, manual_done: int) -> Interpretation:
    """驗證矩陣狀態解讀（人工核對只計使用者紀錄）。

參數：
    summary: matrix_summary 結果。
    manual_done: 使用者已填寫的有效人工核對數。

回傳：
    Interpretation。"""
    if not summary:
        return Interpretation("verification", "驗證狀態", "undetermined", INSUFFICIENT)
    it = Interpretation("verification", "驗證狀態", "pending_manual" if manual_done == 0 else "conditional",
                        f"自動檢查 {summary['total']} 列：通過 {summary['pass']}、未通過 {summary['fail']}、待驗證 {summary['pending']}；"
                        f"使用者人工核對紀錄 {manual_done} 筆。")
    it.meaning.append("自動檢查（數學、量綱、獨立參考驗算、內部一致性、物性表比較）全部通過，不等於物理模型已獲實機認證。")
    it.unconfirmed += ["人工核對須由使用者逐項填寫；系統不會自動標為完成。", FIELD_PENDING]
    return it


def model_status(case_states: Mapping[str, Mapping[str, Any]], manual_done: int) -> list[tuple[str, str]]:
    """總覽狀態：分開列出結果有效性、數值求解、物理適用性、人工驗證、實機驗證。

參數：
    case_states: 案例 ID → {validity, status, applicability_outside(bool)}。
    manual_done: 人工核對紀錄數。

回傳：
    [(面向, 說明)]。"""
    total = len(case_states)
    valid = sum(1 for s in case_states.values() if s.get("validity") == "valid")
    failed = [c for c, s in case_states.items() if s.get("status") == "failed"]
    partial = [c for c, s in case_states.items() if s.get("status") == "partial"]
    outside = [c for c, s in case_states.items() if s.get("applicability_outside")]
    return [
        ("結果有效性", f"有效結果 {valid}/{total}（指與目前輸入一致，不代表通過工程物理驗證）"),
        ("數值求解", "全部成功或部分結果" if not failed else f"失敗：{'、'.join(failed)}"),
        ("物理適用性", f"超出模型適用範圍：{'、'.join(outside)}" if outside else ("目前結果在模型條件內" if valid else INSUFFICIENT)),
        ("部分結果", f"含未知或未計入項目：{'、'.join(partial)}" if partial else "無"),
        ("人工驗證", f"使用者人工核對紀錄 {manual_done} 筆（系統不代填）"),
        ("實機驗證", "尚未進行"),
    ]


def c05_interpretations(c05: Mapping[str, Any] | None, variant_ids: Sequence[str] | None = None) -> dict[str, list[Interpretation]]:
    """C05 每個變體的解讀組（COP、水桶、求解器）。

參數：
    c05: C05 結果 dict。
    variant_ids: 指定變體（None = 全部）。

回傳：
    {變體: [Interpretation]}。"""
    out: dict[str, list[Interpretation]] = {}
    for vid, item in (c05 or {}).items():
        if not (isinstance(item, Mapping) and "result" in item) or (variant_ids and vid not in variant_ids):
            continue
        out[vid] = [interpret_cop(vid, item), interpret_tank(vid, item), interpret_solver(vid, item)]
    return out
