"""蒸發器與冷凝器 UA 的歷史資料反推與流量修正評估（研究輔助；不改變第一階段固定 UA 基準模型）。

1. 歷史反推：只使用同一個選型工況的熱量、水流量、進水溫度與冷凝溫度，以 Q = UA·ΔT_lm（一側等溫相變，F = 1）
   反推 UA，並以端點溫差重算 ΔT_lm 檢查與轉錄的 LMTD 是否一致；
2. 與模型採用值比較：模型的冷凝器 UA 用在另一個水流量（熱水泵 60 Hz），兩者不是同一工況，不能直接互相驗證；
3. 流量修正：只有在水側熱傳係數與流量關係（指數 n）及設計點水側熱阻比例都有可靠來源時才可採用；
   目前兩者都只有 PR #17（前一版顧問估算）的未核對數值，因此只列出「若採用」的公式與所需資料，不產生修正 UA。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

StateFn = Callable[[str, Any], Mapping[str, Any]]


def water_side_corrected_ua(ua_ref_w_k: float, flow_ref_kg_s: float, flow_kg_s: float, water_fraction_ref: float, exponent: float) -> float:
    """水側熱阻修正（只修正水側；冷媒側與板片熱阻視為不變）。

1/UA = (1 − φ)/UA_ref + φ/UA_ref·(ṁ_ref/ṁ)^n，φ 為參考工況水側熱阻佔總熱阻比例，n 為水側 h ∝ ṁ^n 的指數。

參數：
    ua_ref_w_k: 參考工況 UA。
    flow_ref_kg_s: 參考水流量。
    flow_kg_s: 目標水流量。
    water_fraction_ref: φ（0–1）。
    exponent: n（> 0）。

回傳：
    修正後 UA（W/K）。

引發：
    ValueError：輸入不合物理範圍時。"""
    if not (ua_ref_w_k > 0 and flow_ref_kg_s > 0 and flow_kg_s > 0 and 0.0 <= water_fraction_ref <= 1.0 and exponent > 0):
        raise ValueError("UA、流量須為正值，0 ≤ φ ≤ 1，n > 0")
    r_ref = 1.0 / ua_ref_w_k
    return 1.0 / ((1.0 - water_fraction_ref) * r_ref + water_fraction_ref * r_ref * (flow_ref_kg_s / flow_kg_s) ** exponent)


def condenser_backcalculation(design: Mapping[str, Any], cp_j_kgk: float) -> dict[str, Any]:
    """冷凝器選型工況反推 UA。

參數：
    design: 歷史設計點文件（values：heat_w、water_flow_kg_s、water_inlet_c、condensing_c、lmtd_reported_k）。
    cp_j_kgk: 水比熱（於進出水平均溫度，由組合根以物性服務查得）。

回傳：
    dict。"""
    v = design["values"]
    q, m, t_in, tc = float(v["heat_w"]), float(v["water_flow_kg_s"]), float(v["water_inlet_c"]), float(v["condensing_c"])
    t_out = t_in + q / (m * cp_j_kgk)
    dt1, dt2 = tc - t_in, tc - t_out
    checks = []
    valid = dt1 > 0 and dt2 > 0 and t_out < tc
    checks.append(("出水溫度低於冷凝溫度（等溫相變時溫度不交叉）", valid, f"T_out = {t_out:.3f} °C，Tc = {tc:.2f} °C"))
    lmtd = (dt1 - dt2) / math.log(dt1 / dt2) if valid and abs(dt1 - dt2) > 1e-12 else (dt1 if valid else float("nan"))
    rep = float(v["lmtd_reported_k"])
    rel = abs(lmtd - rep) / rep if valid else float("nan")
    checks.append(("由端點溫差重算 ΔT_lm 與轉錄值一致（相對差 ≤ 1 %）", valid and rel <= 0.01, f"重算 {lmtd:.4f} K，轉錄 {rep:.3f} K，相對差 {100 * rel:.2f} %"))
    ua = q / lmtd if valid else float("nan")
    ntu = ua / (m * cp_j_kgk) if valid else float("nan")
    q_back = (1.0 - math.exp(-ntu)) * m * cp_j_kgk * dt1 if valid else float("nan")
    checks.append(("程式自我檢查：反推 UA 代回 ε-NTU 重現熱量（C_r = 0 時為代數恆等式，不是獨立證據；不計入一致性判定）",
                   valid and abs(q_back - q) / q <= 1e-3, f"Q = {q_back:.1f} W（設計 {q:.0f} W）"))
    return {"heat_w": q, "water_flow_kg_s": m, "water_inlet_c": t_in, "water_outlet_c": t_out, "condensing_c": tc, "cp_j_kgk": cp_j_kgk,
            "delta_t1_k": dt1, "delta_t2_k": dt2, "lmtd_k": lmtd, "lmtd_reported_k": rep, "lmtd_rel_diff": rel,
            "ua_w_k": ua, "ua_reported_basis_w_k": q / rep, "ntu": ntu, "checks": [{"check": c, "passed": bool(ok), "detail": d} for c, ok, d in checks],
            "consistent": all(ok for _c, ok, _d in checks[:2])}


def run_ua_study(design: Mapping[str, Any], cp_j_kgk: float, model: Mapping[str, float], exponent_source: str | None = None,
                 water_fraction_source: str | None = None) -> dict[str, Any]:
    """UA 研究。

參數：
    design: 冷凝器歷史設計點。
    cp_j_kgk: 水比熱。
    model: 第一階段採用值（condenser_ua_w_k、condenser_flow_kg_s、evaporator_ua_w_k、evaporator_flow_kg_s）。
    exponent_source: n 的已核對來源（None 表示沒有）。
    water_fraction_source: φ 的已核對來源（None 表示沒有）。

回傳：
    dict。"""
    back = condenser_backcalculation(design, cp_j_kgk)
    flow_ratio = model["condenser_flow_kg_s"] / back["water_flow_kg_s"]
    correction_adopted = bool(exponent_source and water_fraction_source)
    # 「若採用」量級示意：PR #17 未核對的 φ≈0.22、n≈0.663（不採用，只供判斷流量效應的大小）
    illustrative = (water_side_corrected_ua(back["ua_w_k"], back["water_flow_kg_s"], model["condenser_flow_kg_s"], 0.22, 0.663)
                    if back["consistent"] and math.isfinite(back["ua_w_k"]) else float("nan"))
    return {
        "schema_version": "ua-study/1.0",
        "condenser": {
            "design_source": design.get("source", ""), "data_category": design.get("data_category", "C"),
            "flow_arrangement": design.get("flow_arrangement", ""), "backcalculation": back,
            "model_ua_w_k": model["condenser_ua_w_k"], "model_flow_kg_s": model["condenser_flow_kg_s"], "flow_ratio_model_to_design": flow_ratio,
            "comparison": (f"反推 UA {back['ua_w_k']:.0f} W/K 屬於選型工況（水流量 {back['water_flow_kg_s']:.3f} kg/s）；模型採用 "
                           f"{model['condenser_ua_w_k']:.0f} W/K 用於 {model['condenser_flow_kg_s']:.4f} kg/s（流量比 {flow_ratio:.2f}）。"
                           "兩者不是同一工況：水流量降低通常使水側熱阻增加、UA 下降；模型值與設計值幾乎相同，"
                           "是 PR #17 以「選型面積裕度」抵銷流量效應的工程判斷，不是由本次反推證實。"),
        },
        "evaporator": {
            "model_ua_w_k": model["evaporator_ua_w_k"], "model_flow_kg_s": model["evaporator_flow_kg_s"],
            "backcalculation": None,
            "reason": "歷史資料沒有同一工況的蒸發器熱量、冰水進出水溫與蒸發溫度組合，不能以 Q/ΔT_lm 反推；UA 維持探索性研究情境。",
        },
        "flow_correction": {
            "adopted": correction_adopted,
            "formula": "1/UA = (1 − φ)/UA_ref + (φ/UA_ref)·(ṁ_ref/ṁ)^n（只修正水側熱阻）",
            "illustrative_ua_w_k": illustrative,
            "illustrative_note": (f"量級示意（未採用）：若以 PR #17（前一版顧問估算）未核對的 φ = 0.22、n = 0.663，反推 UA 在模型水流量下約為 {illustrative:.0f} W/K"
                                  f"（約 {100 * (illustrative / back['ua_w_k'] - 1):+.0f} %）；係數未核對，所以不改變模型。"
                                  if math.isfinite(illustrative) else "無法計算量級示意。"),
            "exponent_source": exponent_source, "water_fraction_source": water_fraction_source,
            "reason": "" if correction_adopted else (
                "未採用：水側 Nu–Re 指數 n 只有 PR #17 引用的未核對經驗式（Re^0.663），Muley & Manglik（1999）等原始論文未取得全文；"
                "設計點水側熱阻比例 φ（約 22 %）來自 PR #17 的板片幾何估算，板片間隙、流道寬與冷媒側熱阻皆為假設。"
                "依規格不以未核對係數產生修正 UA；整體 UA 也不可直接套用水側指數。"),
            "data_needed": ["板式換熱器原廠選型軟體在 2–3 個水流量下的 UA 或熱量輸出", "或實測：不同泵頻率下的水流量、進出水溫與冷凝／蒸發壓力",
                            "板片幾何（流道間隙、寬度、波紋角）與可取得全文的水側熱傳關係式"],
        },
        "limitations": [
            "單點反推屬於校正，不是驗證；用同一工況反推再重現該工況不構成獨立驗證。",
            "歷史值為二手轉錄（資料類別 C），原始報告與選型輸出未取得。",
            "冷媒側視為等溫相變；過熱區（去過熱）與過冷區未分區，R410A 溫度滑移約 0.1 K 忽略。",
            "第一階段共同運轉點仍使用固定 UA；本研究不改變任何案例結果。",
        ],
    }
