"""工程結果解讀（確定性規則與繁體中文模板；不呼叫任何 AI 服務）。

所有解讀只引用實際模型結果（已序列化的案例結果 dict）、案例設定、COP 邊界與適用範圍旗標；
資料不足時回傳「目前資料不足，無法判定」，不臆測設備故障、不把類比資料當原廠性能、不把部分 COP 當完整 COP、
不宣稱已完成實機驗證。UI 只負責排版，衍生數值（比例、差值）在這裡計算。
"""

from __future__ import annotations

from domain.number_format import display_number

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
    return f"{display_number(w / 1000.0, f".{digits}g")} kW" if _ok(w) else "未知"



def _result(item: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return (item or {}).get("result") or {}


# ------------------------------------------------------------------ C05：COP
def _term_text(t: Mapping[str, Any]) -> str:
    v = t.get("value_w")
    if v is None:
        return f"{t.get('name', '')}（未知，未計入）"
    if v == 0:
        return f"{t.get('name', '')}（以 0 W 計入：已確認為零或明確設定的研究情境，非量測）"
    return f"{t.get('name', '')} {_kw(v)}"


def cop_boundary_lines(c: Mapping[str, Any]) -> list[str]:
    """依實際 CopResult（序列化）產生邊界說明：分子、已計入功率、以 0 計入、未知功率與完整／部分狀態。

參數：
    c: COP 結果 dict（boundary、numerator_label、value、status、terms、missing、proxy_numerator）。

回傳：
    說明句清單（不使用固定分母描述）。"""
    terms = list(c.get("terms") or [])
    known = [t for t in terms if t.get("value_w") is not None]
    zero = [t for t in known if t.get("value_w") == 0]
    unknown = [t for t in terms if t.get("value_w") is None]
    name = c.get("boundary", "")
    lines = [f"{name} COP 分子：{c.get('numerator_label', '')}。"]
    if known:
        lines.append(f"{name} COP 分母已計入：" + "、".join(_term_text(t) for t in known if t.get("value_w") != 0) +
                     ("" if len(zero) < len(known) else "（無正值項）") + "。")
    if zero:
        lines.append("以 0 W 計入（設定值，不是量測）：" + "、".join(t.get("name", "") for t in zero) + "。")
    if unknown:
        lines.append("資料未知、未計入分母（不以 0 代入）：" + "、".join(t.get("name", "") for t in unknown) + "。")
    status = c.get("status")
    if status == "complete":
        lines.append(f"{name} COP 為完整邊界：所列功率項都有數值（不代表各功率已實測）。")
    elif status == "partial":
        lines.append(f"{name} COP 為部分邊界：在分子與運轉條件相同、且未計入的功率為正值時，部分邊界 COP 會高於完整邊界 COP；"
                     "分子、運轉點或模型適用性不同時不能直接比較。")
    else:
        lines.append(f"{name} COP 無法定義：{c.get('statement', '')}")
    if c.get("proxy_numerator"):
        lines.append(f"{name} COP 的分子以乾盤管顯熱作為冷量，且目前超出乾盤管適用範圍：冷量部分不是實際總冷房能力，"
                     "無法推斷此數值相對實際設備總 COP 偏高或偏低。")
    return lines


def interpret_cop(variant_id: str, item: Mapping[str, Any] | None) -> Interpretation:
    """主機／系統／雙效 COP 的解讀：依實際 COP 結果的分子、分母功率項與邊界狀態產生（不使用固定分母描述）。

參數：
    variant_id: 變體 ID。
    item: C05 結果中該變體的 dict（label、result、spec）。

回傳：
    Interpretation。"""
    res = _result(item)
    if not res:
        return Interpretation(f"cop:{variant_id}", f"{variant_id} COP 解讀", "undetermined", INSUFFICIENT)
    if not res.get("success"):
        return Interpretation(f"cop:{variant_id}", f"{variant_id} COP 解讀", "failed", "數值求解未成功，不產生 COP 結論。")
    spec = (item or {}).get("spec", {})
    cops = {c["boundary"]: c for c in res.get("cops", [])}
    unit, cycle = cops.get("主機"), cops.get("循環")
    outside = res.get("applicability") == "outside"
    out = Interpretation(f"cop:{variant_id}", f"{variant_id} COP 解讀", "outside" if outside else "conditional", "")
    side = {"water": "水冷", "air": "氣冷"}.get(spec.get("condenser_side"), "")
    if unit and _ok(unit.get("value")):
        terms = list(unit.get("terms") or [])
        known = [t for t in terms if _ok(t.get("value_w")) and t["value_w"] > 0]
        unknown = [t["name"] for t in terms if t.get("value_w") is None]
        denom = " ＋ ".join(f"{t['name']} {_kw(t['value_w'])}" for t in known)
        out.summary = (f"{side}運轉：主機 COP {unit['value']:.2f} = {unit.get('numerator_label', '')} {_kw(unit.get('numerator_w'))} ÷"
                       f"（{denom}）。")
        if unknown:
            out.summary += (f"主機邊界還包含 {'、'.join(unknown)}，但資料未知、未計入，所以這是部分邊界；"
                            "若這些功率為正值，完整主機 COP 會較低。")
            out.status = "outside" if outside else "partial"
        else:
            out.summary += "主機邊界內的功率項都有數值；主機 COP 不是含水泵、風機的系統 COP。"
    else:
        out.summary = INSUFFICIENT
    for c in (unit, cops.get("系統"), cops.get("雙效")):
        if c:
            out.meaning += cop_boundary_lines(c)
            if c.get("status") == "partial" and out.status == "conditional":
                out.status = "partial"
    # 主機 COP 與循環 COP 的關係只在條件成立時給出
    if unit and cycle and _ok(unit.get("value")) and _ok(cycle.get("value")):
        unit_terms = list(unit.get("terms") or [])
        only_comp = len(unit_terms) == 1 and _ok(unit_terms[0].get("value_w"))
        same_q = _ok(unit.get("numerator_w")) and unit.get("numerator_w") == cycle.get("numerator_w")
        eta_em = (spec.get("compressor") or {}).get("eta_em")
        if only_comp and same_q and _ok(eta_em):
            out.relations.append(f"本變體主機分母只有壓縮機電功率 P_el = W_r ÷ η_em，且分子與循環 COP 相同，所以主機 COP = 循環 COP × η_em"
                                 f"（{cycle['value']:.3f} × {eta_em:.3f} = {cycle['value'] * eta_em:.3f}）。")
        else:
            extra = [t.get("name", "") for t in unit_terms[1:]]
            out.relations.append("本變體主機邊界" + (f"另含 {'、'.join(extra)}" if extra else "與循環邊界的分子不同") +
                                 "，不能直接用「循環 COP × η_em」換算主機 COP。")
    out.relations.append("在其他條件適當固定時，Te 上升或 Tc 下降通常使循環 COP 提高；Te、Tc 由換熱器 UA、水溫與壓縮機流量共同決定。")
    if unit:
        out.known.append("主機邊界分母項目：" + "、".join(t.get("name", "") for t in unit.get("terms", [])))
    cmp_ = spec.get("compressor", {})
    if cmp_:
        out.assumed.append(f"壓縮機效率 η_is {cmp_.get('eta_is')}、η_v {cmp_.get('eta_v')}、η_em {cmp_.get('eta_em')}：類比推估（相似型號文獻），非本機實測")
    if outside:
        out.applicability += [f"超出模型適用範圍：{x}" for x in res.get("applicability_notes", [])]
    out.unconfirmed += ["壓縮機效率與 UA 未經本機量測確認。", FIELD_PENDING]
    out.manual_checks += ["以分子 ÷ 分母各功率項總和手算各邊界 COP（07 計算驗證 V20）。", "逐項核對分母包含哪些功率、哪些為未知或以 0 計入。"]
    out.next_steps += ["查看 08 研究分析：COP 對 η_is、UA 的敏感度。", "實測壓縮機輸入實功率、風機與水泵實功率，以及冰水進出水溫與流量。"]
    return out


# ------------------------------------------------------------------ C05：水桶
def interpret_tank(variant_id: str, item: Mapping[str, Any] | None, tolerance_w: float | None = None) -> Interpretation:
    """水桶淨熱量的符號解讀（依目前模型符號定義：正值 = 水桶吸收淨熱）。

參數：
    variant_id: 變體 ID。
    item: 變體結果。
    tolerance_w: 視為接近熱平衡的容許值；未指定時採用該結果的求解驗收容差（acceptance_w），兩者皆無則不判定「接近零」。

回傳：
    Interpretation。"""
    res = _result(item)
    v = res.get("values", {}) if res.get("success") else {}
    out = Interpretation(f"tank:{variant_id}", f"{variant_id} 水桶淨熱量", "conditional", "")
    if not v:
        out.status, out.summary = ("failed", "數值求解未成功，不解讀水桶淨熱。") if res else ("undetermined", INSUFFICIENT)
        return out
    mode = res.get("mode", "")
    tol = tolerance_w if tolerance_w is not None else res.get("acceptance_w")
    lines = []
    for key, rate_key, name in (("cold_tank_net_w", "cold_tank_dTdt_K_per_h", "冰水桶"), ("hot_tank_net_w", "hot_tank_dTdt_K_per_h", "熱水桶")):
        q, rate = v.get(key), v.get(rate_key)
        if not _ok(q):
            continue
        if _ok(tol) and abs(q) <= tol:
            trend = f"接近零（|Q| ≤ 求解驗收容差 {display_number(tol, '.3g')} W），在容許誤差內可能接近熱平衡"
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
    names = {"Te_k": "蒸發溫度 Te", "Tc_k": "冷凝溫度 Tc", "T_cold_tank_k": "冰水桶溫度", "T_hot_tank_k": "熱水桶溫度",
             "R_evap": "蒸發器能量平衡殘差 R_evap", "R_cond": "冷凝器能量平衡殘差 R_cond",
             "R_cold_tank": "冰水桶能量平衡殘差", "R_hot_tank": "熱水桶能量平衡殘差"}
    resid = res.get("residuals_w") or {}
    starts = (res.get("solver") or {}).get("starts", [])
    accepted = [s for s in starts if s.get("accepted")]
    out.summary = (f"求解器尋找 {len(unknowns)} 個未知數（{('、'.join(names.get(u, u) for u in unknowns)) or '—'}），"
                   f"使 {len(resid)} 條獨立能量平衡方程式（{('、'.join(names.get(k, k) for k in resid)) or '—'}）的殘差為零。")
    out.meaning += ["蒸發器方程：冷媒側冷量（壓縮機流量 × 焓差）＝ 水側 ε-NTU 熱量；冷凝器方程同理。",
                    "非線性方程（物性、指數函數）需要初始猜測值；本模型從多組初值求解並逐一做物理驗收。",
                    "殘差是把目前猜測值代入方程後的能量不平衡量（W）；殘差接近零表示方程被滿足。"]
    if res.get("success"):
        out.status = "outside" if res.get("applicability") == "outside" else "within"
        tol = res.get("acceptance_w")
        out.known.append(f"殘差：{'、'.join(f'{names.get(k, k)} {display_number(val, '.2e')} W' for k, val in resid.items() if _ok(val))}；容許值 {display_number(tol, '.3g')} W" if _ok(tol) else "殘差已記錄")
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
                    "兩相區以均相流（HEM）空隙率估算平均密度：HEM 假設氣液同速，空隙率偏大，因此相較考慮滑移的模型通常低估兩相存量；本模型未做滑移模型比較，偏差大小未知。"]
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
    if summary["fail"] == 0 and summary["pending"] == 0:
        it.meaning.append("自動檢查（數學、量綱、獨立參考驗算〔AI 產生的另一套實作，待人工核對〕、內部一致性、物性表比較）全部通過，不等於物理模型已獲實機認證。")
    else:
        it.meaning.append(f"自動檢查尚有未通過 {summary['fail']} 列、待驗證 {summary['pending']} 列；即使全部通過，也不等於物理模型已獲實機認證。")
    it.unconfirmed += ["人工核對須由使用者逐項填寫；系統不會自動標為完成。", FIELD_PENDING]
    return it


RUN_STATE_LABELS = {"not_run": "尚未執行", "running": "計算中", "cancelled": "計算已取消", "done": "計算完成", "failed": "計算失敗"}


def model_status(case_states: Mapping[str, Mapping[str, Any]], manual_done: int, *, run_state: str = "not_run",
                 progress_case: str = "") -> list[tuple[str, str]]:
    """總覽狀態：計算狀態、結果有效性、數值求解、工程適用性、資料完整性、人工驗證、實機驗證分開列出。

尚未執行的案例不計為成功；「有效結果 n/N」只代表結果與目前輸入一致，不代表通過工程物理驗收。

參數：
    case_states: 案例 ID → {validity（not_run／valid／stale）, status（success／partial／failed／None）,
        applicability_outside(bool), solver_failed(bool)}。
    manual_done: 人工核對紀錄數（使用者填寫且未過期）。
    run_state: 最近一次計算狀態（RUN_STATE_LABELS）。
    progress_case: 計算中的案例。

回傳：
    [(面向, 說明)]。"""
    total = len(case_states)
    valid = [c for c, s in case_states.items() if s.get("validity") == "valid"]
    stale = [c for c, s in case_states.items() if s.get("validity") == "stale"]
    not_run = [c for c, s in case_states.items() if s.get("validity") not in ("valid", "stale")]
    solver_failed = [c for c in valid if case_states[c].get("status") == "failed" or case_states[c].get("solver_failed")]
    partial = [c for c in valid if case_states[c].get("status") == "partial"]
    outside = [c for c in valid if case_states[c].get("applicability_outside")]
    label = RUN_STATE_LABELS.get(run_state, run_state)
    if run_state == "running":
        run_text = f"計算中（目前 {progress_case}）" if progress_case else "計算中"
    elif run_state == "cancelled":
        run_text = f"計算已取消：{len(valid)}/{total} 個案例有有效結果"
    elif run_state == "failed":
        run_text = "上一次計算失敗；目前顯示的是先前仍有效的結果" if valid else "計算失敗，沒有有效結果"
    elif not valid and not stale:
        run_text = "尚未執行"
    elif len(valid) == total:
        run_text = "計算完成：全部案例都有與目前輸入一致的結果"
    else:
        run_text = f"部分案例完成：{len(valid)}/{total}" + (f"；尚未執行 {'、'.join(not_run)}" if not_run else "")
    validity = f"有效結果 {len(valid)}/{total}（只代表結果與目前輸入一致，不代表已通過完整工程物理驗收）"
    if stale:
        validity += f"；結果已失效（參數已變更，需重新計算）：{'、'.join(stale)}"
    if not_run:
        validity += f"；尚未執行：{'、'.join(not_run)}"
    if not valid:
        solver = "尚無有效結果，無法判定（尚未執行的案例不視為成功）"
    elif solver_failed:
        solver = f"數值求解失敗：{'、'.join(solver_failed)}"
    else:
        solver = f"有效結果的 {len(valid)} 個案例數值求解成功" + (f"；其餘 {total - len(valid)} 個案例尚無有效結果，不列入" if len(valid) < total else "")
    if not valid:
        scope = INSUFFICIENT
    elif outside:
        scope = f"超出模型適用範圍（探索情境）：{'、'.join(outside)}"
    else:
        scope = "有效結果未發現超出模型適用範圍（仍未經實機驗證）"
    data = (f"部分資料未知或未計入：{'、'.join(partial)}" if partial else ("有效結果沒有標示部分資料未知" if valid else INSUFFICIENT))
    return [
        ("計算狀態", run_text if run_state != "not_run" or valid or stale else label),
        ("結果有效性", validity),
        ("數值求解", solver),
        ("工程適用性", scope),
        ("資料完整性", data),
        ("人工驗證", f"尚待人工核對：使用者人工核對紀錄 {manual_done} 筆（系統不代填；開啟說明不算核對）"),
        ("實機驗證", "尚待實機驗證（尚未進行）"),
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


# ------------------------------------------------------------------ 驗證項目學習說明（規格 §8.7：16 個面向）
VERIFICATION_PURPOSE: dict[str, tuple[str, str]] = {
    "V01": ("確認物性來源與參考基準正確", "冷媒的焓、熵只有差值有物理意義；比較數值前必須使用相同參考基準（ASHRAE 或 IIR）。"),
    "V02": ("確認冷凍效果的計算", "冷凍效果是每公斤冷媒在蒸發器吸收的熱量，等於蒸發器出口與入口比焓差。"),
    "V03": ("確認實際壓縮排氣焓", "實際壓縮比等熵壓縮多耗功；等熵效率把理想焓升放大成實際焓升。"),
    "V04": ("確認壓縮機質量流率與單位", "容積式壓縮機每轉吸入固定容積；質量流率 = 吸氣密度 × 排氣量 × 轉速 × 容積效率。"),
    "V05": ("確認冷媒側壓縮功率", "冷媒側功率 = 質量流率 × 實際焓升；不是電功率。"),
    "V06": ("確認蒸發器冷媒側熱量", "穩態下冷媒側吸熱 = 質量流率 × 焓差。"),
    "V07": ("確認蒸發器水側熱量", "水側放熱 = 水流量 × 比熱 × 溫差；穩態應與冷媒側相等。"),
    "V08": ("確認冷凝器排熱", "冷凝器排熱 = 質量流率 ×（排氣焓 − 冷凝器出口焓）。"),
    "V09": ("確認換熱器 ε-NTU 關係", "等溫相變一側時 ε = 1 − exp(−NTU)；熱量 = ε × C × 最大溫差。"),
    "V10": ("確認膨脹過程等焓", "節流不對外作功、近似絕熱：出口焓 = 入口焓。"),
    "V11": ("確認水泵水力功率與電功率邊界", "水力功率 = ρ g V̇ H；電功率還需效率或實功率量測，視在功率 VA 不等於實功率 W。"),
    "V12": ("確認 FCU 熱量", "空氣側全熱 = 乾空氣流量 × 焓差；顯熱與潛熱分開。"),
    "V13": ("確認管內流速與雷諾數", "流速 = 質量流率 ÷（密度 × 截面積）；Re 決定層流或紊流。"),
    "V14": ("確認管路壓降", "Darcy-Weisbach 摩擦壓降 ＋ 局部損失 ＋ 高差壓降。"),
    "V15": ("確認管路內容積", "圓管內容積 = π D² L / 4。"),
    "V16": ("確認單相存量", "單相區存量 = 密度 × 容積。"),
    "V17": ("確認兩相空隙率", "均相流空隙率由乾度與兩相密度比決定。"),
    "V18": ("確認存量加總", "已知小計 = 所有已計入元件存量之和；未知元件不計入。"),
    "V19": ("確認能量守恆", "穩態循環：冷凝器排熱 = 蒸發器吸熱 + 冷媒側壓縮功。"),
    "V20": ("確認 COP 邊界", "COP = 有效熱量 ÷ 邊界內功率（循環邊界為冷媒側功 W_r；主機與系統為電功率）；未知電力項不能當成 0。"),
    "V21": ("確認穩態解滿足方程", "把求得的 Te、Tc 代回蒸發器與冷凝器方程，兩側熱量應相等。"),
    "V22": ("確認水桶時間步進", "完全混合水桶：溫度變化率 = 淨熱量 ÷（質量 × 比熱）。"),
}

COOLPROP_EXPLANATION: tuple[str, ...] = (
    "查詢方式：以兩個獨立的狀態量（例如壓力與溫度、壓力與比焓、溫度與乾度）決定一個平衡狀態，再取得比焓 h、比熵 s、密度 ρ 與相態。",
    "為什麼要兩個量：單一成分（或近共沸混合物）在單相區有兩個自由度；飽和區壓力與溫度不獨立，因此用溫度＋乾度或壓力＋比焓。",
    "回傳值意義：h 用於能量平衡（熱量、功率），s 用於等熵壓縮，ρ 用於質量流率與存量；相態判斷是否為過熱、過冷或兩相。",
    "R410A 是近共沸混合物：蒸發溫度 Te 取露點、冷凝溫度 Tc 取泡點；同壓力下兩者約差 0.1 K。",
    "獨立驗證方式：查冷媒物性表（例如 Arkema R-410A SI 飽和表）在同一溫度的壓力、密度與焓，與模型值比較；比焓需先換算到相同參考基準。",
    "限制：CoolProp 內部以 Helmholtz 狀態方程式與迭代求解，不在本頁展開；物性表與 CoolProp 使用同一狀態方程式（Lemmon 2003），"
    "比較屬於實作一致性檢查，不是獨立實驗資料。",
)

READING_ORDER: tuple[str, ...] = (
    "1. 驗證摘要：先看通過、未通過、待驗證數量與各驗證類別。",
    "2. 未通過或待驗證項目：讀「原因」欄，確認是資料缺少還是計算問題。",
    "3. 物性表比較（V01）：確認物性來源可信，再看其他項目。",
    "4. 依循環順序讀 V02–V10（冷凍效果 → 壓縮 → 蒸發器 → 冷凝器 → 膨脹）。",
    "5. 讀 V19–V21：能量守恆、COP 邊界與穩態解代回。",
    "6. 到「逐步演算」選同一案例，對照公式、代入數值與中間結果，用計算機手算一次。",
    "7. 手算完成後在驗證矩陣點選該列，填寫核對結論並按「記錄核對」。",
)


def verification_learning(row: Any, manual: Mapping[str, Any] | None = None) -> list[tuple[str, str]]:
    """驗證列的 16 個學習面向（目的、概念、已知、未知、公式…人工核對紀錄）。資料沒有的面向明確指出查看位置，不臆造。

參數：
    row: VerificationRow。
    manual: 人工核對狀態（session.manual_status）。

回傳：
    [(面向, 說明)]，共 16 列。"""
    purpose, concept = VERIFICATION_PURPOSE.get(row.verification_id, (row.item, "（此項目沒有登錄的概念說明）"))
    known = "、".join(f"{k} = {display_number(v, '.6g')}" if _ok(v) else f"{k} = {v}" for k, v in (row.known_inputs or {}).items()) or "—"

    def num(x: Any) -> str:
        return display_number(x, '.8g') if _ok(x) else "—"
    tol = []
    if row.tolerance_abs is not None:
        tol.append(f"絕對 {display_number(row.tolerance_abs, '.3g')}")
    if row.tolerance_rel is not None:
        tol.append(f"相對 {display_number(row.tolerance_rel, '.3g')}")
    err = (f"絕對誤差 {num(row.abs_error)}、相對誤差 {num(row.rel_error)}；容許值 {('、'.join(tol)) or '—'}（{row.tolerance_basis or '—'}）")
    m = dict(manual or {})
    manual_text = (f"{m.get('status', '未核對')}" + (f"（{m.get('reviewer', '')}，{m.get('date', '')}，{m.get('method', '')}）" if m.get("reviewer") else "")
                   + ("；結果已變更，紀錄過期" if m.get("stale") else ""))
    trace_hint = f"見「逐步演算」{row.case_id} 的對應公式步驟"
    return [
        ("1. 驗證目的", purpose),
        ("2. 工程物理概念", concept),
        ("3. 已知條件", known),
        ("4. 未知數", f"待驗證的量：{row.item}（單位 {row.unit or '—'}）"),
        ("5. 使用公式", row.check),
        ("6. 公式來源", row.formula_source or "—"),
        ("7. 公式變形", f"{trace_hint}（SymPy 變形可在「公式」區按「產生公式變形（SymPy）」）"),
        ("8. 單位轉換", f"結果單位 {row.unit or '—'}；量綱檢查{trace_hint}"),
        ("9. 數值代入", f"{trace_hint}"),
        ("10. 中間演算", f"{trace_hint}"),
        ("11. 最終結果", f"{num(row.model)} {row.unit}".strip()),
        ("12. 程式計算值", f"{num(row.model)} {row.unit}".strip()),
        ("13. 獨立參考驗算值", (f"{num(row.expected)} {row.unit}（方法：{row.method}；獨立性：{row.independence}；參考實作由 AI 產生，待人工核對）" if row.expected is not None
                               else f"尚無獨立參考值（{row.reason or row.independence}）")),
        ("14. 誤差與容許值", err),
        ("15. 人工核對建議", f"用已知條件與第 5 項公式以計算機手算，與第 12 項比較；假設：{row.assumptions or '—'}"),
        ("16. 實際人工核對紀錄", manual_text),
    ]
