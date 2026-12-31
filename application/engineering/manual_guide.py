"""核心人工驗算指南（第一階段追加規格 §5）：12 個主題，每個主題 A–I 九段。

數值一律取自本次實際結果（案例結果、驗證列 V01–V22 的已知量與參考值、Calculation Trace 步驟），不寫死。
「參考值」是程式以獨立實作重算的值（驗證矩陣的 expected），不是人工結果；人工結果只由使用者填寫，系統不代填。
本模組只組裝資料，不做新的工程計算（誤差只做減法與除法）。
"""

from __future__ import annotations

from domain.number_format import display_number

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .glossary import TERMS


@dataclass(frozen=True)
class Topic:
    """一個人工驗算主題的固定說明（數值另由結果組裝）。"""

    topic_id: str
    title: str
    cases: tuple[str, ...]  # 依賴案例（結果失效時本主題標示需重新計算）
    rows: tuple[tuple[str, str, str], ...]  # (V 編號, 案例 ID 前綴, check 需包含的文字)；"" 表示不限
    purpose: str
    target: str
    formula_ids: tuple[str, ...]
    conditions: str
    steps: tuple[str, ...]  # E：計算步驟（不含數值；數值由驗證列代入）
    manual: tuple[str, ...]  # F：人工步驟
    meaning: str
    terms: tuple[str, ...]


TOPICS: tuple[Topic, ...] = (
    Topic("G01", "冷媒狀態點（h、s、x 與參考基準）", ("C01",),
          (("V01", "全域", "IIR 基準：0 °C 飽和液 h"), ("V01", "全域", "5 °C 露點壓力"), ("V01", "全域", "5 °C 飽和氣焓"),
           ("V10", "C01-D", "等焓節流")),
          "確認模型使用的冷媒物性與參考基準正確；所有焓差計算都建立在狀態點正確的基礎上。",
          "確認 1（吸氣）、2（排氣）、3（冷凝器出口）、4（膨脹閥出口）四個狀態點的壓力、溫度、焓、熵。",
          ("CYC.H4_THROTTLE", "EXP.QUALITY_PURE"),
          "物性由 CoolProp（Lemmon 2003 R410A 狀態方程式）計算；焓、熵基準為 IIR（0 °C 飽和液 h = 200 kJ/kg、s = 1 kJ/(kg·K)）。",
          ("由 Te 求蒸發壓力（露點），由 Tc 求冷凝壓力（泡點）。", "狀態 1：蒸發壓力、T = Te + SH 的過熱氣。",
           "狀態 3：冷凝壓力、T = Tc − SC 的過冷液。", "狀態 4：等焓節流 h4 = h3，於蒸發壓力下求乾度 x4。"),
          ("準備同為 IIR 基準的 R410A 物性表（飽和表與過熱表）。",
           "以下方「已知量」的溫度查飽和壓力，與模型壓力比較（差異是否可接受見 G 表的容許誤差與依據）。",
           "查 0 °C 飽和液焓，確認是 200 kJ/kg（否則物性表基準不同，只能比較焓差）。",
           "以 h4 = h3 與蒸發壓力下的 h_l、h_g，用槓桿法則 x4 = (h4 − h_l)/(h_g − h_l) 求乾度。"),
          "狀態點是所有冷量、功率、COP 的起點；基準不同時焓的絕對值不同，但焓差相同。",
          ("H", "S", "X", "SH", "SC", "P_STATE", "T_STATE")),
    Topic("G02", "壓縮機等熵效率 η_is", ("C01",), (("V03", "C01-D", ""),),
          "確認實際排氣焓 h2 由等熵排氣焓 h2s 與 η_is 正確換算。",
          "h2 與 η_is 的關係。",
          ("CYC.H2_ISENTROPIC",),
          "固定 η_is（類比推估值，非本機實測）；等熵壓縮 s2s = s1。",
          ("由吸氣狀態求 s1。", "在排氣壓力下以 s = s1 求 h2s。", "h2 = h1 + (h2s − h1)/η_is。"),
          ("以吸氣壓力與溫度查 h1、s1。", "在冷凝壓力的過熱表中找 s = s1，內插 h2s。",
           "代入 h2 = h1 + (h2s − h1)/η_is，與模型 h2 比較。",
           "反向：若有實測排氣溫度，查實際 h2，η_is = (h2s − h1)/(h2 − h1)，並記錄量測點。"),
          "η_is 越接近 1，比壓縮功越接近理想值；但目前 η_is 是類比值，不能代表本機。",
          ("ETA_IS", "S", "H", "W_R")),
    Topic("G03", "冷媒質量流率 ṁ_r", ("C02",), (("V04", "C02", ""),),
          "確認容積式壓縮機的質量流率計算與單位換算。",
          "ṁ_r（kg/s）。",
          ("CMP.MASS_FLOW", "CMP.SPEED"),
          "ṁ_r = ρ_suc·V_d·N·η_v；V_d 以 m³/rev、N 以 rev/s 代入。",
          ("由頻率與每赫茲轉速求 N（rev/s）。", "V_d 由 cm³/rev 換成 m³/rev（×1e−6）。", "四者相乘。"),
          ("確認 V_d 單位（cm³/rev → m³/rev）。", "確認 N 單位（rpm ÷ 60 = rev/s）。",
           "以吸氣壓力與溫度查 ρ_suc。", "代入 ṁ_r = ρ_suc × V_d × N × η_v，與模型比較。"),
          "質量流率決定冷量與功率的大小；單位換算錯誤是最常見的錯誤來源。",
          ("MDOT_R", "VD", "ETA_V", "RHO_SUC", "N")),
    Topic("G04", "蒸發器冷量 Q_e", ("C01",), (("V02", "C01-D", "冷凍效果"), ("V06", "C01-D", "")),
          "確認冷凍效果 q_e 與冷量 Q_e = ṁ_r·q_e。",
          "q_e（kJ/kg）與 Q_e（kW）。",
          ("CYC.QE_SPECIFIC", "GEN.RATE_FROM_SPECIFIC"),
          "穩態、蒸發器出口為狀態 1、入口為狀態 4。",
          ("q_e = h1 − h4。", "Q_e = ṁ_r × q_e。"),
          ("取 h1、h4（J/kg）。", "相減得 q_e，除以 1000 得 kJ/kg。", "乘以 ṁ_r 得 W，除以 1000 得 kW。"),
          "Q_e 是冷媒側冷量；FCU 實際送到房間的冷量還要扣掉水側與空氣側的損失。",
          ("QE", "QE_SPEC", "H", "MDOT_R")),
    Topic("G05", "冷凝器排熱 Q_c 與能量守恆", ("C01", "C05"),
          (("V08", "C01-D", ""), ("V19", "C01-D", ""), ("V19", "C05-WQ", "冷媒循環")),
          "確認排熱量與循環能量守恆 Q_c = Q_e + W_r。",
          "Q_c 與能量殘差。",
          ("CYC.QC_SPECIFIC", "CYC.ENERGY_RESIDUAL"),
          "壓縮機視為絕熱（殼體散熱另計）；穩態。",
          ("q_c = h2 − h3。", "Q_c = ṁ_r × q_c。", "殘差 = Q_c − Q_e − W_r，應接近 0。"),
          ("取 h2、h3 與 ṁ_r 算 Q_c。", "取 Q_e、W_r，計算 Q_c − Q_e − W_r。", "殘差應在 G 表列出的容許誤差內。"),
          "能量守恆是檢查焓值與流率是否一致的最簡單方法。",
          ("QC", "W_R", "RESID_CYCLE")),
    Topic("G06", "水側能量平衡", ("C02", "C05"),
          (("V07", "C02", ""), ("V08", "C02", ""), ("V19", "C05-WQ", "蒸發器水側")),
          "確認水側熱量 ṁ_w c_p ΔT 與冷媒側熱量一致。",
          "水側熱量（W）與兩側差異。",
          ("HX.SENSIBLE_WATER", "HX.CAPACITY_RATE"),
          "水視為不可壓縮、c_p 定值；穩態；忽略管路散熱。",
          ("C = ṁ_w × c_p。", "Q_w = C × |T_in − T_out|。", "與冷媒側 Q 比較。"),
          ("量（或取參數）水流量 ṁ_w（kg/s）與 c_p（約 4.18 kJ/(kg·K)）。", "取進出水溫度，算溫差。",
           "Q_w = ṁ_w × c_p × ΔT，與模型比較。", "實測時確認溫度計校正，ΔT 小時誤差放大。"),
          "水側熱量是現場最容易量測的熱量；與冷媒側一致代表換熱器模型自洽。",
          ("MDOT_W", "CP_W", "DT_W", "C_RATE")),
    Topic("G07", "LMTD、ε-NTU 與 UA", ("C02",),
          (("V09", "C02", "LMTD"), ("V09", "C02", "UA = Q"), ("V09", "C02", "evaporator ε")),
          "確認換熱器以 UA 描述時的 LMTD 與 ε-NTU 計算，以及由實測反推 UA 的方法。",
          "LMTD、UA、ε、Q。",
          ("HX.LMTD", "HX.UA_FROM_LMTD", "HX.NTU", "HX.EPS_PHASE_CHANGE", "HX.Q_FROM_EPS"),
          "冷媒側等溫相變（C_r = 0）；固定 UA；兩端溫差同號且不為零。",
          ("ΔT_lm = (ΔT1 − ΔT2)/ln(ΔT1/ΔT2)。", "UA = Q ÷ ΔT_lm。", "NTU = UA/C；ε = 1 − exp(−NTU)；Q = ε C ΔT_max。"),
          ("取兩端溫差 ΔT1、ΔT2，計算 LMTD。", "以熱量除以 LMTD 得 UA。", "以 UA、C 算 NTU 與 ε，再算 Q，與模型比較。",
           "實測反推 UA 時至少在兩個流量下重複。"),
          "UA 是換熱能力；單點反推的 UA 只代表該工況。",
          ("LMTD", "UA", "NTU", "EPS")),
    Topic("G08", "管內流速與壓降", ("C03",),
          (("V13", "C03", "RS-01 流速"), ("V13", "C03", "RL-01 流速"), ("V14", "C03", "RL-01 Δp"), ("V14", "C03", "RL-01 Colebrook")),
          "確認管內流速、Re、摩擦係數與壓降計算。",
          "V（m/s）、Re、f、Δp（kPa）。",
          ("PIP.AREA", "PIP.VELOCITY", "PIP.REYNOLDS", "PIP.DP_FRICTION", "PIP.DP_MINOR", "PIP.DP_ELEVATION"),
          "C01 指定設計點；單相段；管路壓降不回饋冷凍循環。",
          ("A = πD²/4；V = ṁ/(ρA)。", "Re = ρVD/μ。", "紊流以 Colebrook 求 f。", "Δp = f(L/D)ρV²/2 + ΣK ρV²/2 + ρgΔz。"),
          ("以內徑（m）算截面積。", "V = ṁ ÷ (ρ × A)。", "以 Re 與 ε/D 查 Moody 圖或用 Swamee–Jain 近似求 f。",
           "分別算摩擦、局部、高差三項，相加後除以 1000 得 kPa。"),
          "壓降換成飽和溫度損失可估計對冷量的影響量級；本模型不回饋循環，改管路不會改變 C05 COP。",
          ("VEL", "RE", "F_DARCY", "ROUGH", "K_MINOR", "DP_F", "DP_TOTAL")),
    Topic("G09", "單相與兩相冷媒存量", ("C03", "C04"),
          (("V15", "C03", "RL-01"), ("V16", "C04", ""), ("V17", "C04", "HEM α"), ("V17", "C04", "ρ_mix"),
           ("V18", "C04", "inventory_partial_unknown")),
          "確認存量 m = ρV 的單相、兩相（HEM）計算與已知小計加總。",
          "各段存量與已知小計（kg）。",
          ("PIP.VOLUME", "INV.MASS", "TP.VOID_FRACTION_HEM", "TP.MIXTURE_DENSITY"),
          "均相流（S = 1）；未計入元件不以 0 代入；已知小計不是系統總充填量。",
          ("V = πD²L/4。", "單相 m = ρV。", "兩相：α_HEM → ρ_mix = αρ_g + (1 − α)ρ_l → m = ρ_mix V。", "已知小計 = Σ 已計入元件。"),
          ("算各管段內容積。", "查各段狀態密度，算單相存量。", "兩相段以 x、ρ_g、ρ_l 算 α 與 ρ_mix。",
           "列出已計入與未計入元件，加總已計入者；未計入者另列。"),
          "已知小計是下限參考；換熱器內容積等未知時不能宣稱系統總充填量。",
          ("V_COMP", "M_INV", "ALPHA", "RHO_TP", "HEM", "KNOWN_SUB", "UNCOUNTED")),
    Topic("G10", "循環、主機、系統與雙效 COP", ("C01", "C05"),
          (("V02", "C01-D", "COP_cooling"), ("V20", "C05-WQ", "循環 COP"), ("V20", "C05-WQ", "主機 COP"),
           ("V20", "C05-WQ", "系統 COP")),
          "確認各 COP 的分子、分母邊界，以及未知功率不以 0 代入。",
          "各邊界 COP 與部分／完整邊界判斷。",
          ("COP.SPECIFIC", "COP.DEFINITION"),
          "COP = 有效熱量 ÷ 邊界內電功率；未知功率列為未計入，該邊界為部分邊界。",
          ("循環 COP = Q_e ÷ W_r。", "主機 COP = Q_e ÷ 主機邊界內電功率。", "系統 COP = Q_FCU ÷ 系統邊界內電功率。",
           "列出已計入、以 0 計入（設定值）與未知未計入的功率項。"),
          ("從下方已知量取分子與分母。", "分別相除。", "核對分母包含哪些功率項、哪些為未知。",
           "主機 COP 只有在分母只有壓縮機電功率且分子相同時才等於循環 COP × η_em。"),
          "不同邊界的 COP 不能互相比較；部分邊界 COP 只有在條件相同時才會高於完整邊界 COP。",
          ("COP_CYCLE", "COP_UNIT", "COP_SYSTEM", "COP_DUAL", "PF")),
    Topic("G11", "水桶溫度變化", ("C06",), (("V22", "C06", "單步"), ("V22", "C06", "最終溫度")),
          "確認完全混合水桶的溫度變化計算。",
          "dT/dt 與一段時間後的溫度。",
          ("TANK.EULER_STEP", "TANK.ANALYTIC_CONSTANT_FLUX"),
          "完全混合；熱流固定；c_p 定值。",
          ("dT/dt = (Q_in − Q_out) ÷ (M c_p)。", "T1 = T0 + dT/dt × Δt。", "固定熱流時與線性解析解比較。"),
          ("取 Q_in、Q_out、M、c_p。", "算 dT/dt（K/s，×3600 得 K/h）。", "乘以時間得溫度變化，與模型比較。"),
          "溫度變化率的正負表示升溫或降溫；大小可估計達到目標溫度的時間尺度。",
          ("TANK_C", "TANK_NET", "CP_W")),
    Topic("G12", "共同運轉點與殘差", ("C05",),
          (("V21", "C05-WQ", "蒸發器"), ("V21", "C05-WQ", "冷凝器"), ("V21", "C05-WQ", "多初值")),
          "確認求得的 Te、Tc 代回蒸發器與冷凝器方程式時，兩側熱量相等。",
          "R_evap、R_cond 與多初值一致性。",
          ("HX.EPS_PHASE_CHANGE", "HX.Q_FROM_EPS", "GEN.RATE_FROM_SPECIFIC"),
          "準穩態：水桶溫度為邊界；設備參數固定。",
          ("以 Te、UA_e、C_w、T_in 算水側 Q_e（ε-NTU）。", "以 ṁ_r、焓差算冷媒側 Q_e。", "相減得 R_evap；冷凝器同理。"),
          ("取 Te、Tc 與已知量。", "依 G07 的方法算水側熱量。", "依 G04、G05 算冷媒側熱量。", "相減，殘差應在 G 表列出的容許誤差內。"),
          "殘差小只代表方程式被滿足，不代表參數正確或已通過實機驗證。",
          ("OP_POINT", "RESIDUAL", "R_EVAP", "R_COND", "CONVERGE", "MULTISTART", "ACCEPT")),
)

TOPIC_BY_ID = {t.topic_id: t for t in TOPICS}


def _ok(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def match_rows(topic: Topic, rows: Sequence[Any]) -> list[Any]:
    """主題對應的驗證列（依 V 編號、案例前綴、check 文字；每個條件取第一列）。

參數：
    topic: 主題。
    rows: VerificationRow 清單。

回傳：
    清單。"""
    out = []
    for vid, case, text in topic.rows:
        for r in rows:
            if r.verification_id == vid and r.case_id.startswith(case) and (not text or text in r.check) and r not in out:
                out.append(r)
                break
    return out


def _known_lines(rows: Sequence[Any]) -> list[dict[str, str]]:
    seen: set[str] = set()
    out = []
    for r in rows:
        for k, v in r.known_inputs.items():
            if k in seen:
                continue
            seen.add(k)
            out.append({"name": k, "value": display_number(v, '.6g') if _ok(v) else ("（無）" if isinstance(v, (list, tuple)) and not v else ("、".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v))), "source": f"{r.case_id} 模型結果／參數（{r.verification_id}）",
                        "assumption": r.assumptions or "—"})
    return out


def _err(a: Any, b: Any) -> tuple[float | None, float | None]:
    if not _ok(a) or not _ok(b):
        return None, None
    d = abs(a - b)
    return d, (d / abs(b) if b != 0 else None)


def comparison_rows(rows: Sequence[Any], manual_status: Callable[[Any], Mapping[str, Any]]) -> list[dict[str, Any]]:
    """G：模型值、參考值（程式獨立重算）、使用者人工值的比較。人工值只讀使用者紀錄，不代填。

參數：
    rows: 主題的驗證列。
    manual_status: 驗證列 → 人工核對狀態（session.manual_status）。

回傳：
    列清單。"""
    out = []
    for r in rows:
        st = dict(manual_status(r))
        manual = st.get("manual_result") if not st.get("stale") else None
        ea, er = _err(r.model, r.expected)
        ma, mr = _err(manual, r.model)
        tol = "；".join(x for x in ((f"絕對 {display_number(r.tolerance_abs, 'g')}" if r.tolerance_abs is not None else ""),
                                    (f"相對 {display_number(r.tolerance_rel, 'g')}" if r.tolerance_rel is not None else "")) if x) or "—"
        if r.status == "pending":
            auto = "待驗證（缺少量測或參考資料）"
        else:
            auto = "程式比對：在容許誤差內" if r.status == "pass" else "程式比對：超出容許誤差"
        manual_text = st.get("status", "未核對")
        out.append({"verification_id": r.verification_id, "case_id": r.case_id, "item": r.check, "unit": r.unit,
                    "model": r.model, "reference": r.expected, "manual": manual, "model_ref_abs": ea, "model_ref_rel": er,
                    "manual_model_abs": ma, "manual_model_rel": mr, "tolerance": tol, "tolerance_basis": r.tolerance_basis,
                    "auto_conclusion": auto, "manual_status": manual_text, "stale": bool(st.get("stale")),
                    "reviewer": st.get("reviewer", ""), "row": r})
    return out


@dataclass
class GuideTopic:
    """組裝後的一個主題（UI 與報告共用）。"""

    topic: Topic
    available: bool
    reason: str = ""
    knowns: list[dict[str, str]] = field(default_factory=list)
    rows: list[Any] = field(default_factory=list)
    trace_refs: list[tuple[str, str, str]] = field(default_factory=list)
    comparisons: list[dict[str, Any]] = field(default_factory=list)

    @property
    def progress(self) -> str:
        """人工進度：已核對／有疑義／未核對。

回傳：
            unchecked／questioned／checked。"""
        states = [c["manual_status"] for c in self.comparisons]
        if any(s == "有疑義" for s in states):
            return "questioned"
        if states and all(s in ("已核對無誤", "不適用") for s in states):
            return "checked"
        return "unchecked"

    def step_lines(self) -> list[str]:
        """E：步驟（文字步驟＋本次實際代入）。

回傳：
            行清單。"""
        lines = list(self.topic.steps)
        for r in self.rows:
            inputs = "、".join(f"{k} = {display_number(v, '.6g')}" if _ok(v) else f"{k} = {v}" for k, v in r.known_inputs.items())
            val = display_number(r.expected, '.6g') if _ok(r.expected) else "（無參考值）"
            lines.append(f"本次代入（{r.verification_id} {r.case_id}）：{r.check}；{inputs} → {val} {r.unit}")
        return lines

    def further_reading(self) -> list[str]:
        """I：延伸閱讀（術語、文獻、Trace 步驟）。

回傳：
            行清單。"""
        out = []
        for tid in self.topic.terms:
            e = TERMS.get(tid)
            if e is not None:
                out.append(f"術語：{e.title}" + (f"（{e.references}）" if e.references else ""))
        out += [f"演算紀錄：{case} {sid} {title}" for case, sid, title in self.trace_refs]
        return out


def build_topic(topic: Topic, outcomes: Mapping[str, Any], rows: Sequence[Any], valid: Mapping[str, bool]) -> GuideTopic:
    """由實際結果組裝一個主題（不含人工狀態；人工狀態在讀取時合併）。

參數：
    topic: 主題定義。
    outcomes: 案例結果（CaseOutcome）。
    rows: 驗證列。
    valid: 案例 ID → 是否有效。

回傳：
    GuideTopic。"""
    missing = [c for c in topic.cases if not valid.get(c)]
    if missing:
        return GuideTopic(topic, False, f"{'、'.join(missing)} 尚未計算或參數已變更，需重新計算後才有本次數值。")
    matched = match_rows(topic, rows)
    if not matched:
        return GuideTopic(topic, False, "本次結果中沒有對應的驗證列。")
    refs = []
    for c in topic.cases:
        o = outcomes.get(c)
        steps = getattr(getattr(o, "trace", None), "steps", []) or []
        for s in steps:
            if s.formula_id in topic.formula_ids:
                refs.append((c, s.step_id, s.title))
                if len([x for x in refs if x[0] == c]) >= 4:
                    break
    return GuideTopic(topic, True, "", _known_lines(matched), matched, refs)


def overview(topics: Sequence[GuideTopic]) -> dict[str, int]:
    """總覽計數。

參數：
    topics: 已組裝主題（含人工狀態）。

回傳：
    dict：total、available、checked、questioned、unchecked。"""
    out = {"total": len(topics), "available": sum(1 for t in topics if t.available), "checked": 0, "questioned": 0, "unchecked": 0}
    for t in topics:
        out[t.progress if t.available else "unchecked"] += 1
    return out


def guide_markdown(topics: Sequence[GuideTopic], *, heading_level: int = 2) -> list[str]:
    """人工驗算指南 Markdown（報告 03 與單獨匯出共用）。

參數：
    topics: 已組裝主題（含人工狀態）。
    heading_level: 標題層級。

回傳：
    行清單。"""
    h = "#" * heading_level
    ov = overview(topics)
    L = [f"{h} 核心人工驗算指南", "",
         f"共 {ov['total']} 個主題；本次有數值 {ov['available']} 個；人工已核對 {ov['checked']}、有疑義 {ov['questioned']}、"
         f"未核對 {ov['unchecked']}。", "",
         "「參考值」是程式以獨立實作重算的值，不是人工結果；「人工值」只由使用者填寫，系統不代填。閱讀本指南不等於已完成人工驗證。", ""]
    for t in topics:
        tp = t.topic
        L += [f"{h}# {tp.topic_id} {tp.title}", ""]
        if not t.available:
            L += [f"本次無數值：{t.reason}", ""]
            continue
        L += [f"**對應**：案例 {'、'.join(tp.cases)}；驗證列 {'、'.join(sorted({r.verification_id for r in t.rows}))}", "",
              f"**A. 目的**：{tp.purpose}", "", "**B. 已知量**", "",
              "| 名稱 | 數值（SI） | 來源 | 假設 |", "|---|---|---|---|",
              *[f"| {k['name']} | {k['value']} | {k['source']} | {_cell(k['assumption'])} |" for k in t.knowns], "",
              f"**C. 求解目標**：{tp.target}", "",
              f"**D. 公式與條件**：{'、'.join(tp.formula_ids)}（Formula Registry）。{tp.conditions}", "",
              "**E. 計算步驟**", "", *[f"{i}. {s}" for i, s in enumerate(t.step_lines(), 1)], "",
              "**F. 人工步驟**", "", *[f"{i}. {s}" for i, s in enumerate(tp.manual, 1)], "",
              "**G. 模型、參考值與人工值比較**", "",
              "| 項目 | 單位 | 模型值 | 參考值（程式重算） | 人工值 | 模型 vs 參考（相對誤差） | 容許誤差 | 程式比對 | 人工核對 |",
              "|---|---|---|---|---|---|---|---|---|"]
        for c in t.comparisons:
            L.append("| " + " | ".join(_cell(x) for x in (
                f"{c['verification_id']} {c['case_id']} {c['item']}", c["unit"], _num(c["model"]), _num(c["reference"]),
                _num(c["manual"]) if c["manual"] is not None else "尚未填寫", _num(c["model_ref_rel"], 3), c["tolerance"],
                c["auto_conclusion"], c["manual_status"])) + " |")
        L += ["", f"**H. 結果代表什麼**：{tp.meaning}", "", "**I. 延伸閱讀**", "", *[f"- {x}" for x in t.further_reading()], ""]
    return L


def _num(x: Any, digits: int = 6) -> str:
    return display_number(x, f".{digits}g") if _ok(x) else "—"


def _cell(x: Any) -> str:
    return str(x).replace("|", "／").replace("\n", " ")
