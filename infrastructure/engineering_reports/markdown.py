"""第一階段四份老師交付文件（繁體中文 Markdown）。

所有數值都由本次 model run 的案例結果、Calculation Trace 與驗證矩陣產生；本模組不計算任何工程公式，
只做格式化（單位換算僅限顯示用的 K→°C、W→kW、Pa→kPa）。公式區塊以 ```math 圍住 LaTeX，
PDF 產生器會以 mathtext 轉圖，失敗時改用同一步驟的文字公式。
"""

from __future__ import annotations

from domain.number_format import display_number, display_scientific

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from application.engineering import interpretation as interp
from application.engineering.glossary import (
    CASE_GUIDE,
    CATEGORIES,
    CORE_FIELDS,
    CORE_TERM_IDS,
    TERMS,
    VARIANT_GUIDE,
    completeness_markdown,
    completeness_report,
    field_status,
    glossary_rows,
    result_field_keys,
)
from application.engineering.runner import to_jsonable
from domain.engineering.formulas import CATALOG
from domain.engineering.parameters import SOURCE_LABELS, ParameterRegistry
from domain.engineering.trace import CalculationStep, CalculationTrace, StepKind

DISCLAIMER = ("本階段為理論工程建模與計算驗證，非實機性能認證；資料不足部分採明示情境或保留未知，"
              "實機驗證將於後續進行。")
COP_STATUS = {"complete": "完整邊界", "partial": "部分邊界（含未知項）", "undefined": "無法定義"}
CASE_STATUS = {"success": "成功", "partial": "部分結果", "failed": "失敗"}
HISTORY_NOTE = ("原始歷史報告與設備型錄未取得：文中所有「歷史」數值皆為既有文件的二手摘要，頁碼、表號與原始數值待核對；"
                "未經獨立核對，不可視為已驗證的實測資料。")


@dataclass
class ReportContext:
    """報告輸入（全部來自同一次執行）。"""

    outcomes: Mapping[str, Any]
    verification: Sequence[Any]
    verification_summary: Mapping[str, Any]
    registry: ParameterRegistry
    metadata: Mapping[str, Any]
    figures: Mapping[str, str] = field(default_factory=dict)
    literature: Mapping[str, Any] | None = None  # 文獻與工程假設（AssumptionBook 文件）
    uncertainty: Mapping[str, Any] | None = None  # 不確定參數敏感度結果（未執行時 None）
    case_inputs: Mapping[str, Any] | None = None  # 案例文件（案例專屬參數；第五份報告比對用）
    studies: Mapping[str, Any] | None = None  # 研究輔助（壓縮機類比效率擬合、UA 反推；未執行時 None）
    manual_status: Callable[[Any], Mapping[str, Any]] | None = None  # 驗證列 → 人工核對狀態（None = 全部未核對）


# ------------------------------------------------------------------ 格式化
def num(value: Any, digits: int = 6) -> str:
    """有效位數格式化；None／非有限 → 「未知」。

參數：
    value: 值。
    digits: 有效位數。

回傳：
    字串。"""
    if value is None or isinstance(value, bool):
        return "未知" if value is None else str(value)
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            return "未知"
        return display_number(float(value), f".{digits}g")
    return display_scientific(str(value))


def c(kelvin: float | None, digits: int = 4) -> str:
    """K → °C 顯示。

參數：
    kelvin: 溫度 K。
    digits: 小數位。

回傳：
    字串。"""
    return "未知" if kelvin is None or not math.isfinite(kelvin) else f"{kelvin - 273.15:.{digits}f}"


def kw(watt: float | None, digits: int = 4) -> str:
    """W → kW 顯示。

參數：
    watt: 功率 W。
    digits: 小數位。

回傳：
    字串。"""
    return "未知" if watt is None or not math.isfinite(watt) else f"{watt / 1000:.{digits}f}"


def table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    """Markdown 表格（儲存格內的 | 與換行會被轉義）。

參數：
    headers: 表頭。
    rows: 列。

回傳：
    字串。"""
    def cell(x: Any) -> str:
        return display_scientific(str(x)).replace("|", "／").replace("\n", " ")
    out = ["| " + " | ".join(cell(h) for h in headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(cell(x) for x in r) + " |" for r in rows]
    return "\n".join(out)


def figure(ctx: ReportContext, key: str, caption: str) -> str:
    """圖片連結（圖未產生時明示）。

參數：
    ctx: 報告輸入。
    key: 圖名。
    caption: 說明。

回傳：
    字串。"""
    if key not in ctx.figures:
        return f"> 圖「{caption}」未產生（見執行警示）。"
    return f"![{caption}]({ctx.figures[key]})"


def header(ctx: ReportContext, title: str) -> list[str]:
    """文件開頭（標題、聲明、執行識別）。"""
    m = ctx.metadata
    return [f"# {title}", "", f"> {DISCLAIMER}", "", f"> {HISTORY_NOTE}", "",
            table(["項目", "值"], [["執行 ID", m.get("run_id", "")], ["產生時間（UTC）", m.get("created_utc", "")],
                                  ["程式版本（git commit）", m.get("git_commit", "")], ["模型版本", m.get("model_version", "")],
                                  ["物性引擎", m.get("property_engine", "")], ["重現命令", f"`{m.get('command', '')}`"]]), ""]


# ------------------------------------------------------------------ Trace 呈現
def render_step(step: CalculationStep, level: int) -> list[str]:
    """一個演算步驟 → Markdown。"""
    h = "#" * min(level, 6)
    out = [f"{h} {step.step_id}　{step.title}", ""]
    if step.purpose:
        out += [step.purpose, ""]
    if step.kind is StepKind.FORMULA:
        out += [f"公式 {step.formula_id}（版本 {step.formula_version}）：", ""]
        if step.equation_latex:
            out += ["```math", step.equation_latex, "```", ""]
        out += [f"- 文字式：{step.equation_text}"]
        if step.rearranged_text:
            out += [f"- 變形：{step.rearranged_text}"]
        if step.substitution_text:
            out += [f"- 代入：{step.substitution_text}"]
        if step.unit_check:
            out += [f"- 量綱：{step.unit_check}"]
        out += [""]
    if step.inputs:
        out += [table(["已知量", "數值", "單位", "來源／說明"],
                      [[v.symbol, num(v.value, 10), v.unit, v.source or v.description] for v in step.inputs]), ""]
    if step.outputs:
        out += [table(["結果", "數值", "單位", "說明"], [[v.symbol, num(v.value, 10), v.unit, v.description] for v in step.outputs]), ""]
    if step.kind is StepKind.PROPERTY:
        d = step.data
        out += [f"- 物性查詢：{d.get('fluid', '')}，輸入組 {d.get('input_pair', '—')}，基準 {d.get('reference_state', '')}，"
                f"相態 {d.get('phase', '')}，引擎 {d.get('engine', '')}{'（快取）' if d.get('cached') else ''}", ""]
    if step.kind is StepKind.CHECK:
        out += [f"- 檢查結果：{'通過' if step.data.get('passed') else '**未通過**'}", ""]
    if step.kind is StepKind.SOLVER:
        d = step.data
        out += [f"- 未知數：{', '.join(d.get('unknowns', []))}；殘差尺度 {d.get('scale_w')} W", ""]
        rows = [[i + 1, s["method"], s["success"], s["nfev"], ", ".join(num(x, 8) for x in s["x"]), s["message"]]
                for i, s in enumerate(d.get("starts", []))]
        out += [table(["初值", "方法", "收斂", "函數評估數", "解（無因次未知數）", "訊息"], rows), "",
                f"- {d.get('note', '')}；逐次評估紀錄見 calculation_trace.json。", ""]
    for a in step.assumptions:
        out += [f"- 假設：{a}"]
    for r in step.references:
        out += [f"- 參考：{r}"]
    for w in step.warnings:
        out += [f"- ⚠ {w}"]
    if step.assumptions or step.references or step.warnings:
        out += [""]
    return out


def render_trace(trace: CalculationTrace, base_level: int = 3, collapse: Callable[[CalculationStep], bool] | None = None) -> list[str]:
    """以群組層級呈現整份 trace；collapse(group) 為 True 時只列摘要。

參數：
    trace: 演算紀錄。
    base_level: 頂層標題層級。
    collapse: 群組摺疊條件。

回傳：
    Markdown 行。"""
    out: list[str] = []
    depth: dict[str | None, int] = {None: base_level}
    collapsed: set[str] = set()
    for step in trace.steps:
        parent = step.parent_id
        if parent in collapsed:
            collapsed.add(step.step_id)
            continue
        level = depth.get(parent, base_level) if parent is None else depth.get(parent, base_level) + 1
        depth[step.step_id] = level
        if step.kind is StepKind.GROUP and collapse is not None and collapse(step):
            n = _count_descendants(trace, step.step_id)
            out += [f"{'#' * min(level, 6)} {step.step_id}　{step.title}", "", step.purpose, "",
                    f"> 本組含 {n} 個演算步驟，數值已實際計算；為控制篇幅只在電子紀錄 calculation_trace.json 中完整列出。", ""]
            collapsed.add(step.step_id)
            continue
        if step.kind is StepKind.GROUP:
            out += [f"{'#' * min(level, 6)} {step.step_id}　{step.title}", ""]
            if step.purpose:
                out += [step.purpose, ""]
            continue
        out += render_step(step, level)
    if trace.suppressed_steps:
        out += [f"> 摘要模式抑制 {trace.suppressed_steps} 個非關鍵步驟。", ""]
    return out


def _count_descendants(trace: CalculationTrace, parent_id: str) -> int:
    """群組內步驟數。"""
    ids = {parent_id}
    count = 0
    for s in trace.steps:
        if s.parent_id in ids:
            ids.add(s.step_id)
            count += 1
    return count


# ------------------------------------------------------------------ 文件 1：工程模型說明書
def model_specification(ctx: ReportContext) -> str:
    """工程模型說明書。

參數：
    ctx: 報告輸入。

回傳：
    Markdown。"""
    L = header(ctx, "雙效熱泵第一階段：工程模型說明書")
    L += ["## 1. 研究背景與目的", "",
          "研究對象為 R410A 雙效熱泵：蒸發器冷卻冰水供 FCU 冷房，冷凝側可回收熱量至熱水桶（水冷，板式冷凝器）或排至室外（氣冷）。"
          "第一階段目標是建立可追溯、可核對的穩態工程模型，作為第二階段動態模擬與改善研究的基礎。", "",
          "## 2. 三階段規劃", "",
          table(["階段", "內容", "本階段狀態"], [
              ["第一階段", "設備穩態模型、管路、冷媒存量、共同運轉點、簡化水桶、敏感度、演算書與驗證", "本文件（理論模型，未經實機驗證）"],
              ["第二階段", "動態水桶、控制、冷媒分布、模式切換與改善策略", "僅提供介面，未執行"],
              ["第三階段", "實機量測與模型確認", "未執行；需量測資料"]]), "",
          "## 3. 系統圖與控制體邊界", "",
          "```", "冰水路（冷房）：冰水桶 → 冰水泵（泵熱入水）→ FCU（空氣→水）→ 蒸發器（水→冷媒）→ 冰水桶",
          "冷媒循環：1 吸氣 → 壓縮機 → 2 排氣 → 冷凝器 → 3 液 → 膨脹裝置 → 4 兩相 → 蒸發器 → 1",
          "冷凝側（擇一，皆為示範拓樸）：", "  水冷：熱水桶 → 熱水泵 → 板式冷凝器 → 熱水桶（可接熱負載 UA 至匯溫）",
          "  氣冷：室外空氣 → 室外換熱器 → 大氣", "```", "",
          "- 循環邊界：冷媒側 Q_e、Q_c、W_r（絕熱壓縮機、無管路熱損失）。",
          "- 主機邊界：壓縮機電功率 P_comp = W_r/η_em（氣冷時應含室外風機；未知則標為部分邊界）。",
          "- 系統邊界：加入冰水泵、熱水泵、FCU 風機；分子為交付至空氣側的 FCU 熱量。未知電力項不以 0 填補。", "",
          "## 4. 設備規格與參數來源", "",
          "來源類型：" + "；".join(f"{k.value} = {v}" for k, v in SOURCE_LABELS.items()) + "。", ""]
    rows = []
    for p in ctx.registry.parameters.values():
        rows.append([p.parameter_id, p.name, num(p.si_value), p.si_unit, p.source_type.value, p.status.value,
                     p.source_locator, p.applicable_condition])
    L += [table(["ID", "名稱", "SI 值", "單位", "來源", "驗證狀態", "出處", "適用條件"], rows), "",
          "L 文獻推估與 E 研究假設的完整依據（文獻、頁碼／表號、適用條件、與本機差異、可能誤差、未來驗證方法）"
          "見「05 文獻依據與工程假設」。類比推估只代表相似設備，不是本機實際性能。", ""]
    unknown = ctx.registry.unknown_ids()
    L += ["### 4.1 已知資料缺口（值為未知，模型不補值）", ""]
    L += [f"- {pid}：{ctx.registry.get(pid).name}（{ctx.registry.get(pid).notes or ctx.registry.get(pid).source_locator}）" for pid in unknown]
    L += ["", "## 5. 物理假設", "",
          "- 冷媒 R410A，物性由 CoolProp（HEOS）計算；Te 取露點（Q = 1）、Tc 取泡點（Q = 0），壓力皆為絕對壓力。",
          "- 參考基準由每個案例明確指定（本次 ASHRAE）；焓差與基準無關，絕對焓與熵隨基準改變。",
          "- 壓縮機：容積效率 η_v、等熵效率 η_is、機電效率 η_em 三參數模型；外殼散熱 = P_el − W_r（假設排至環境）。",
          "- 換熱器：一側等溫相變的 ε-NTU（C_r = 0），未分段過熱／過冷區；UA 為定值（未隨流量修正）。",
          "- 節流：等焓；R410A 為近共沸混合物，溫度滑移小但不為零（CoolProp 視為擬純流體）。",
          "- FCU：系統模型採乾盤管 ε-NTU（逆流）。進水低於進風露點時會結露，乾盤管模型不含潛熱 → 結果為條件式估計。",
          "- 管路：單相 Darcy-Weisbach + Colebrook／層流 64/Re；兩相 HEM 均質模型（McAdams 黏度）；未與系統求解耦合。",
          "- 水桶：完全混合、集總熱容；桶體得熱 = UA(T_amb − T)。",
          "- 泵：水力功率 ρgV̇H 視為進入水的熱；泵電力只有視在功率 √3VI，PF 未量測。", "",
          "## 6. 各元件方程（公式目錄）", "",
          f"共 {len(CATALOG)} 條公式，每條皆經 SymPy 量綱檢查；模型計算與演算書使用同一公式物件（公式 ID 與版本可對應）。", ""]
    for f in CATALOG:
        L += [f"### {f.formula_id}　{f.title}（v{f.version}）", "", "```math", f.latex, "```", "",
              f"- 文字式：{f.text}", f"- 參考：{f.reference}"]
        if f.original_text:
            L += [f"- 原始式：{f.original_text}"]
        for a in f.assumptions:
            L += [f"- 假設：{a}"]
        L += [f"- 量綱檢查：{f.dimension_check()}", ""]
    L += ["## 7. 閉合條件（共同運轉點，模型 B）", "",
          "- 準穩態：冰水桶溫度（與水冷時熱水桶溫度）為固定邊界；未知數 Te、Tc；方程 R_evap = Q_e,cycle − Q_e,HX = 0、"
          "R_cond = Q_c,cycle − Q_c,HX = 0。冷媒流率由壓縮機模型決定。這不是整體穩態，桶淨熱量另行列出。",
          "- 整體穩態：加入桶溫為未知數與桶能量平衡殘差（冰水桶：Q_FCU + Q_pump + Q_amb − Q_e = 0；熱水桶：Q_c + Q_pump − Q_load − Q_loss = 0）。",
          "- 未知數以 Te = T_e,in − exp(z)、Tc = T_c,in + exp(z) 轉換，保證溫差為正；SciPy root(hybr)，失敗改 least_squares；三組初值。",
          "- 驗收：每個殘差 ≤ max(1 W, 10⁻³ × Q)，且多初值解相同（≤ 10⁻³ K）、Te < Tc、桶溫在 0.5–40 °C。", "",
          "## 8. 適用範圍", "",
          "- 壓縮機參數只在單點示範／條件式校正下有意義；頻率 50–60 Hz 為舊摘要範圍，其外為研究外推。",
          "- 換熱器 UA 固定：大幅改變流量時誤差增加。乾盤管 FCU 在結露條件下低估總熱量。",
          "- 兩相管路 HEM 只適用於兩相段；出口離開兩相區時結果標為不可靠。",
          "- 水桶模型為固定熱流，不含控制與設備熱流隨溫度變化（第二階段處理）。", ""]
    L += ["## 9. 案例名稱與用途", "",
          table(["案例", "中文名稱", "用途"], [[k, n, u] for k, (n, u) in {**CASE_GUIDE, **VARIANT_GUIDE}.items()]), "",
          "## 10. 符號、縮寫與名詞對照", "",
          "名詞說明與 UI 的「工程術語表」及說明按鈕使用同一份術語登錄表（application/engineering/glossary.py），不另寫一份。"
          "溫度以 °C、壓力以 kPa（絕對壓力）、功率以 kW、比焓以 kJ/kg 顯示；JSON 與程式欄位維持 SI。", ""]
    for cat in CATEGORIES:
        rows = glossary_rows((cat,))
        if rows:
            L += [f"### {cat}", "", table(["中文名稱", "符號", "英文", "單位", "定義"], [r[1:] for r in rows]), ""]
    L += core_glossary_section(ctx)
    return "\n".join(L) + "\n"


def core_glossary_section(ctx: ReportContext) -> list[str]:
    """核心術語 16 欄位說明與術語完整性檢查（與 UI 術語說明視窗同一份登錄表）。

參數：
    ctx: 報告輸入。

回傳：
    Markdown 行。"""
    from application.engineering.runner import to_jsonable

    results = [to_jsonable(o.results) for o in ctx.outcomes.values() if getattr(o, "results", None) is not None]
    report = completeness_report(result_field_keys(results))
    L = ["## 11. 核心術語完整說明", "",
         "以下 16 欄位取自術語登錄表（中文、英文名稱在標題，其餘 14 欄逐項列出）；「不適用」欄位附理由。增加／減少的影響都是「其他條件固定時」的條件式描述，不代表越大越好。", ""]
    for tid in CORE_TERM_IDS:
        e = TERMS[tid]
        L += [f"### {e.title}（{e.en}）", ""]
        for name, lab in CORE_FIELDS:
            if name in ("zh", "en"):
                continue
            state, value = field_status(e, name)
            shown = f"不適用：{value}" if state == "not_applicable" else (value or "（缺）")
            L.append(f"- **{lab}**：{shown}")
        L.append("")
    L += ["## 12. 術語完整性檢查", "",
          "以本次實際結果的欄位與術語登錄表盤點（不是預先寫死的數量）。識別碼與說明文字欄位不列入物理量欄位。", "",
          *completeness_markdown(report), ""]
    return L


# ------------------------------------------------------------------ 文件 2：完整工程演算書
def calculation_book(ctx: ReportContext) -> str:
    """完整工程演算書。

參數：
    ctx: 報告輸入。

回傳：
    Markdown。"""
    L = header(ctx, "雙效熱泵第一階段：完整工程演算書")
    L += ["## 閱讀說明", "",
          "每個演算步驟有唯一 ID（例如 C01.S0005），依序列出：目的、公式 ID 與版本、LaTeX 公式、文字式、變形、實際代入、"
          "已知量與來源、結果、量綱檢查、假設與警示。物性查詢列出流體、輸入組、參考基準、相態與引擎版本；"
          "物性引擎內部迭代不可見。數值為本次實際執行的結果（12 位有效數字顯示）。", "",
          "代表性案例逐步展示；大量重複的掃描與求解器試探點只在電子紀錄 calculation_trace.json 中完整列出。", ""]

    def collapse(group: CalculationStep) -> bool:
        t = group.title
        return any(k in t for k in ("掃描", "選管", "敏感度")) or (group.step_id.startswith("C05") and "C05-WQ" not in t and group.parent_id is None)

    for case_id, outcome in ctx.outcomes.items():
        L += [f"## {case_id}　{outcome.name}", "", f"- 案例類型：{outcome.case_kind}；執行狀態：{CASE_STATUS.get(outcome.status, outcome.status)}；輸入指紋 `{outcome.input_fingerprint[:16]}…`", ""]
        if outcome.error:
            L += [f"> 案例失敗：{outcome.error}", ""]
        L += render_trace(outcome.trace, 3, collapse)
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ 文件 3：模型驗證報告
def verification_report(ctx: ReportContext) -> str:
    """模型驗證報告。

參數：
    ctx: 報告輸入。

回傳：
    Markdown。"""
    s = ctx.verification_summary
    L = header(ctx, "雙效熱泵第一階段：模型驗證報告")
    L += ["## 1. 驗證原則", "",
          "- 同一函數輸出的數值與 Trace 只能證明 Trace 一致，不構成獨立驗證。",
          "- 「獨立參考驗算」以直接四則運算重算，不呼叫被測公式函數；這是 AI 產生、**待人工核對**的參考驗算，不是學生親自完成的手算。",
          "- 以固定物性（模型輸出的焓、密度）手算只驗證工程算式，**不驗證 CoolProp 物性本身**；V01 另以冷媒製造商飽和物性表（Arkema，NIST REFPROP 9.0 產生）"
          "比較壓力、密度與焓。該表與 CoolProp 採同一 Lemmon（2003）狀態方程式，比較的是實作、版本、單位與參考基準，不是狀態方程式準確度。",
          "- 全部自動檢查通過 ≠ 物理模型已獲實機認證；「實機性能驗證」與「歷史實驗資料比較」在本階段仍為待驗證或無資料。",
          "- 歷史數據重現屬「校正」或「內部一致性」，不等於模型已被實測驗證。",
          "- 人工核對欄位一律預設「未核對」，只能由使用者填寫；輸入改變（指紋不同）後原紀錄自動視為過期。", "",
          "## 2. 驗證矩陣摘要", "",
          f"共 {s['total']} 列：通過 {s['pass']}、未通過 {s['fail']}、待驗證 {s['pending']}。V01–V22 缺漏：{', '.join(s['missing']) or '無'}。", "",
          table(["ID", "項目", "通過", "未通過", "待驗證"], [[k, r.item, v["pass"], v["fail"], v["pending"]]
                                                       for k, v in s["by_id"].items()
                                                       for r in [next(x for x in ctx.verification if x.verification_id == k)]]), "",
          "### 2.1 依驗證類別", "", "人工核對另見各列「人工核對」欄與 §7；本表不把任何列算成人工核對完成。", "",
          table(["驗證類別", "通過", "未通過", "待驗證"], [[k, v["pass"], v["fail"], v["pending"]] for k, v in s.get("by_class", {}).items()]), "",
          "## 3. 驗證明細", ""]
    for vid in sorted({r.verification_id for r in ctx.verification}):
        rows = [r for r in ctx.verification if r.verification_id == vid]
        L += [f"### {vid}　{rows[0].item}", ""]
        L += [table(["案例", "核對項目", "期望（獨立）", "模型", "單位", "絕對誤差", "相對誤差", "容許值依據", "類型", "獨立性", "狀態", "人工核對"],
                    [[r.case_id, r.check, num(r.expected, 10), num(r.model, 10), r.unit, num(r.abs_error, 3), num(r.rel_error, 3),
                      r.tolerance_basis, r.verification_type, r.independence, {"pass": "通過", "fail": "**未通過**", "pending": "待驗證"}[r.status],
                      _manual_text(ctx, r)] for r in rows]), ""]
        for r in rows:
            extra = [x for x in (r.assumptions, r.reason) if x]
            if extra:
                L += [f"- {r.check}：{'；'.join(extra)}"]
        L += [""]
    L += ["## 4. 質量／能量殘差與數值收斂", ""]
    c05 = ctx.outcomes.get("C05")
    if c05 is not None:
        rows = []
        for vid, entry in c05.raw.items():
            res = entry["result"]
            starts = res.solver.get("starts", []) if res.solver else []
            rows.append([vid, res.mode, res.condenser_side, "通過" if res.success else "未通過",
                         "範圍內" if res.applicability == "within" else "超出（探索情境）",
                         "；".join(f"{k} = {display_number(v, '.2e')} W" for k, v in res.residuals_w.items()), num(res.acceptance_w, 4),
                         f"{sum(1 for x in starts if x.get('accepted'))}/{len(starts)}", sum(x["nfev"] for x in starts)])
        L += [table(["變體", "模式", "冷凝側", "數值與能量驗收", "工程適用性", "殘差", "驗收容差 W", "通過驗收初值", "函數評估總數"], rows), "",
              "數值與能量驗收只代表求解收斂且殘差在容許值內；工程適用性另外判斷（乾盤管結露、防凍、頻率範圍）；兩者都不是實機驗證。", ""]
    L += ["## 5. 校正與獨立驗證的區分（C08）", ""]
    c08 = ctx.outcomes.get("C08")
    if c08 is not None:
        L += [table(["項目", "歷史（二手）", "模型", "單位", "相對差", "比較類型", "說明"],
                    [[r["item"], num(r["historical"]), num(r["model"]), r["unit"], num(r["relative_difference"], 3),
                      r["comparison_type"], r["note"]] for r in c08.results["comparisons"]]), ""]
        L += ["- 壓縮機額定點：兩個額定數據只決定 η_v 與 η_is·η_em 乘積；以同一點重現額定值不構成驗證。",
              "- 報告 COP 4.15 依 PR #17（前一版顧問）的判讀為理想等熵循環值（原始報告頁未核對），不是實機 COP；模型理想值與其差異可能來自物性來源與版本，原始資料待核對。", ""]
        L += ["### 不可比較或尚無資料", ""] + [f"- {x}" for x in c08.results["not_comparable"]] + [""]
    L += ["## 6. 尚未驗證項目（需外部資料或人工）", "",
          "- R410A 物性：V01 已與 Arkema 飽和表（REFPROP 9.0，同一 Lemmon 2003 狀態方程式）比較；與獨立實驗物性資料的比較尚未進行。",
          "- 所有「獨立參考驗算」列的人工核對（由學生／老師逐列核對並在核對紀錄檔簽註）。",
          "- 設備參數（η_v、η_is、η_em、UA、FCU UA、管長、設備內容積、泵 PF）均待原廠資料或實測。",
          "- 共同運轉點、時間響應與敏感度結論均未經實機驗證。", "",
          "## 7. 人工核對方式（建議）", "",
          "1. 取驗證明細的「已知量」，以計算機或試算表獨立重算期望值，與「模型」欄比對。",
          "2. 在 UI 的人工驗證頁或 manual_checks.json 填寫核對者、日期、方法、結論；不要直接修改本報告。",
          "3. 物性值以 ASHRAE Handbook—Fundamentals 冷媒表或 NIST REFPROP 輸出比對 V01 待驗證列，注意參考基準一致。", "",
          "## 8. 建議閱讀順序", "", *interp.READING_ORDER, "",
          "## 9. CoolProp 物性查詢說明", "", *[f"- {x}" for x in interp.COOLPROP_EXPLANATION], "",
          "## 10. 驗證項目的目的與物理概念", "",
          table(["ID", "驗證目的", "工程物理概念"], [[k, a, b] for k, (a, b) in interp.VERIFICATION_PURPOSE.items()]), ""]
    L += manual_guide_section(ctx, heading_level=2, number="11. ")
    return "\n".join(L) + "\n"


def _manual_text(ctx: ReportContext, row: Any) -> str:
    if ctx.manual_status is None:
        return "未核對"
    st = ctx.manual_status(row)
    return str(st.get("status", "未核對")) + (f"（{st['reviewer']}）" if st.get("reviewer") and not st.get("stale") else "")


def manual_guide_topics(ctx: ReportContext) -> list[Any]:
    """以本次結果組裝 12 個人工驗算主題（含使用者人工紀錄；不代填）。

參數：
    ctx: 報告輸入。

回傳：
    GuideTopic 清單。"""
    from dataclasses import replace as _replace

    from application.engineering.manual_guide import TOPICS, build_topic, comparison_rows

    status = ctx.manual_status or (lambda _r: {"status": "未核對"})
    valid = {c: c in ctx.outcomes for c in ("C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08")}
    out = []
    for t in TOPICS:
        g = build_topic(t, ctx.outcomes, ctx.verification, valid)
        out.append(_replace(g, comparisons=comparison_rows(g.rows, status)) if g.available else g)
    return out


def manual_guide_section(ctx: ReportContext, *, heading_level: int = 2, number: str = "") -> list[str]:
    """報告 03 的「核心人工驗算指南」章節。

參數：
    ctx: 報告輸入。
    heading_level: 標題層級。
    number: 章節編號前綴。

回傳：
    Markdown 行。"""
    from application.engineering.manual_guide import guide_markdown

    lines = guide_markdown(manual_guide_topics(ctx), heading_level=heading_level)
    if number and lines:
        lines[0] = lines[0].replace("核心人工驗算指南", f"{number}核心人工驗算指南", 1)
    return lines


# ------------------------------------------------------------------ 文件 4：結果與初步改善分析
def results_analysis(ctx: ReportContext) -> str:
    """模型結果與初步改善分析。

參數：
    ctx: 報告輸入。

回傳：
    Markdown。"""
    o = ctx.outcomes
    L = header(ctx, "雙效熱泵第一階段：模型結果與初步改善分析")
    L += ["> 本文件所有數值皆為理論示範案例的模型輸出：示範參數不是實機參數，結果不代表實機性能。", ""]
    c01 = o.get("C01")
    if c01 is not None:
        L += ["## 1. 指定設計點（C01）", ""]
        for vid, r in c01.results.items():
            s = r["summary"]
            L += [f"### {vid}：{r['label']}", "", r["kind_note"], "",
                  table(["狀態點", "說明", "P [kPa]", "T [°C]", "h [kJ/kg]", "s [kJ/(kg·K)]", "ρ [kg/m³]", "乾度"],
                        [[x["key"], x["label"], num(x["pressure_pa"] / 1000), c(x["temperature_k"], 3), num(x["enthalpy_j_kg"] / 1000),
                          num(x["entropy_j_kgk"] / 1000), num(x["density_kg_m3"]), num(x["quality"], 4) if x["quality"] is not None else "單相"]
                         for x in r["states"]]), "",
                  table(["指標", "值"], [["冷凍效果 q_e [kJ/kg]", num(s["refrigerating_effect_j_kg"] / 1000)],
                                         ["壓縮功 w [kJ/kg]", num(s["compressor_work_j_kg"] / 1000)],
                                         ["質量流率 ṁ_r [kg/s]", num(s["mass_flow_kg_s"])], ["冷量 Q_e [kW]", kw(s["refrigeration_capacity_w"])],
                                         ["冷媒側功率 W_r [kW]", kw(s["compressor_power_w"])], ["排熱 Q_c [kW]", kw(s["heat_rejection_w"])],
                                         ["COP（冷，循環）", num(s["cop_cycle_cooling"], 5)], ["COP（熱，循環）", num(s["cop_cycle_heating"], 5)],
                                         ["壓縮比", num(s["pressure_ratio"], 5)], ["排氣溫度 [°C]", c(s["discharge_temperature_k"], 2)],
                                         ["能量殘差 [W]", num(s["energy_residual_w"], 3)]]), ""]
        L += [figure(ctx, "C01_ph", "C01-D P-h 圖"), "", figure(ctx, "C01_ts", "C01-D T-s 圖"), ""]
    c02 = o.get("C02")
    if c02 is not None and "compressor" in c02.raw:
        r = c02.raw
        cp_ = r["compressor"]
        used = {p["binding"]: p for p in c02.parameters_used}

        def par(binding: str, fmt_: str = "g") -> str:
            """參數值與來源（由實際執行參數產生）。"""
            p = used.get(binding)
            if p is None:
                return "—"
            value = "未知" if p["si_value"] is None else display_number(p["si_value"], fmt_)
            return f"{value}（{SOURCE_LABELS.get(p['source_type'], p['source_type'])}）"
        L += ["## 2. 獨立設備定點（C02）", "",
              table(["設備", "主要結果", "限制"], [
                  [f"壓縮機（{display_number(used['f']['si_value'], 'g')} Hz、Te {display_number(used['Te']['si_value'] - 273.15, 'g')}／Tc {display_number(used['Tc']['si_value'] - 273.15, 'g')} °C）"
                   if {"f", "Te", "Tc"} <= used.keys() else "壓縮機", f"ṁ_r {num(cp_.mass_flow_kg_s, 5)} kg/s；W_r {kw(cp_.refrigerant_power_w, 3)} kW；"
                   f"P_el {kw(cp_.electric_power_w, 3)} kW；排氣 {c(cp_.discharge_temperature_k, 1)} °C", f"η_is {par('eta_is')}、η_v {par('eta_v')}、η_em {par('eta_em')}、k_rev {par('k_rev')}"],
                  [f"蒸發器（UA {par('UA_e', '.0f')} W/K）", f"Q {kw(r['evaporator'].heat_w, 3)} kW；ε {num(r['evaporator'].effectiveness, 4)}；出水 {c(r['evaporator'].secondary_outlet_k, 2)} °C",
                   "UA 為前一版顧問文件（PR #17）的幾何估算，可能低估"],
                  [f"板式冷凝器（UA {par('UA_c', '.0f')} W/K）", f"Q {kw(r['condenser'].heat_w, 3)} kW；出水 {c(r['condenser'].secondary_outlet_k, 2)} °C", "UA 為設計點反推（校正）"],
                  ["節流", f"x_4 {num(r['expansion'].outlet_quality, 5)}；T_4 {c(r['expansion'].outlet_temperature_k, 3)} °C", "等焓"],
                  ["冰水泵", f"水力 {num(r['pump'].hydraulic_power_w, 4)} W；視在 {num(r['pump'].apparent_power_va, 4)} VA；實功率 {num(r['pump'].real_power_w)}",
                   "PF 未量測"],
                  ["FCU（表 8.1.1）", f"空氣側全熱 {kw(r['fcu_table_8_1_1'].total_heat_w, 3)} kW；水側 {kw(r['fcu_table_8_1_1'].water_side_heat_w, 3)} kW；"
                   f"比 {num(r['fcu_table_8_1_1'].water_to_air_ratio, 3)}", "兩側不一致，資料待核對"]]), ""]
    c03 = o.get("C03")
    if c03 is not None and "suction_line" in c03.raw:
        L += ["## 3. 管路（C03）", ""]
        cp = c03.results.get("coupling") or {}
        if cp:
            L += ["**管路與冷凍循環的耦合狀態：**", "", f"- 計算依據：{cp['source_case']}。", *[f"- {cp[k]}" for k in
                  ("cycle_pressure_drop", "not_c05", "cop_effect", "water_flow", "phase2")], ""]
        rows = []
        for key, label in (("liquid_line", "液管 RL-01"), ("suction_line", "吸氣管 RS-01"), ("discharge_line", "排氣管 RD-01"),
                           ("chilled_water_line", "冰水管 WC-01")):
            p = c03.raw[key]
            rows.append([label, num(p.velocity_m_s, 4), num(p.reynolds, 5), p.regime, num(p.friction_factor, 4), num(p.dp_total_pa / 1000, 4),
                         num(p.saturation_temperature_drop_k, 3) if p.saturation_temperature_drop_k is not None else "—",
                         num(p.volume_m3 * 1e6, 4)])
        tp = c03.raw["two_phase_line"]
        L += [table(["管段", "V [m/s]", "Re", "流態", "f", "Δp [kPa]", "ΔT_sat [K]", "內容積 [cm³]"], rows), "",
              f"- 膨脹後兩相管（HEM）：Δp {num(tp.dp_total_pa)} Pa；可靠性：{'可靠' if tp.reliable else '不可靠'}（{tp.message}）。",
              f"- 吸氣管選管：{c03.raw['suction_sizing'].message}",
              f"- 吸氣管容許最大長度（Δp ≤ 20 kPa）：{num(c03.raw['suction_max_length_m'], 4)} m。",
              "- 管長、管徑、ΣK 皆為示範值（實際配管尺寸未取得）。", "", figure(ctx, "C03_scan", "吸氣管壓降掃描"), ""]
    c04 = o.get("C04")
    if c04 is not None and "inventory_complete_demo" in c04.raw:
        L += ["## 4. 冷媒存量（C04）", ""]
        for key, label in (("inventory_complete_demo", "完整示範"), ("inventory_partial_unknown", "殼體與儲液器未知"),
                           ("inventory_partial_bounded", "只有儲液器未知（有上下限）")):
            inv = c04.raw[key]
            L += [f"- {label}：{inv.statement}"]
        L += ["", table(["元件", "部件", "類型", "容積 [L]", "平均密度 [kg/m³]", "質量 [kg]", "計入"],
                        [[x.item_id, x.component, x.kind, num(x.volume_m3 * 1000 if x.volume_m3 is not None else None, 4),
                          num(x.mean_density_kg_m3, 5), num(x.mass_kg, 4), "是" if x.counted else f"否：{x.reason}"]
                         for x in c04.raw["inventory_complete_demo"].lines]), "",
              f"- {c04.results['mass_flow_vs_inventory_note']}", "- 壓縮機排氣容積（m³/rev）不是存量容積；殼體內容積另列為未知參數。", "",
              figure(ctx, "C04_inventory", "存量分布"), ""]
        si = c04.raw.get("system_inventory")
        if si is not None:
            L += ["### 整台系統冷媒清冊（與簡化迴路分開）", "", f"- {si.statement}",
                  f"- 系統總存量可確認：{'是（條件式）' if si.total_confirmable else '否'}",
                  "- 有依據的條件式上下限："
                  + (f"{num(si.bounded_range_kg[0], 4)}–{num(si.bounded_range_kg[1], 4)} kg" if si.bounded_range_kg else "無（部分元件沒有上下限）"),
                  "", table(["元件", "存在狀態", "依據", "運轉流路", "容積", "質量 [kg]", "計入", "說明"],
                            [[x["name"], x["presence"], x["evidence"], x["in_operating_flow"], x["volume_basis"], num(x["mass_kg"], 4),
                              "是" if x["counted"] else ("否（上下限 " + f"{num(x['bounds_kg'][0], 3)}–{num(x['bounds_kg'][1], 3)} kg）"
                                                        if x["bounds_kg"] else "否"), x["note"] or "—"] for x in si.rows]), "",
                  "資料缺口：", "", *[f"- {g}" for g in si.data_gaps], "",
                  "本階段只估算冷媒存量，不求最佳充填量，也不與膨脹閥開度或 COP 耦合（第二階段）。", ""]
    c05 = o.get("C05")
    if c05 is not None:
        L += ["## 5. 設備共同運轉點（C05）", ""]
        rows = []
        for vid, entry in c05.raw.items():
            res = entry["result"]
            v = res.values
            if not v:
                rows.append([vid, res.message] + ["—"] * 10)
                continue
            rows.append([vid, "準穩態" if res.mode == "quasi_steady" else "整體穩態", "水冷" if res.condenser_side == "water" else "氣冷",
                         c(v["Te_k"], 2), c(v["Tc_k"], 2), c(v["T_cold_tank_k"], 2), num(v["m_r_kg_s"], 4), kw(v["Q_e_cycle_w"], 3),
                         kw(v["Q_c_cycle_w"], 3), kw(v["P_comp_el_w"], 3), kw(v["Q_fcu_w"], 3), kw(v["cold_tank_net_w"], 3)])
        L += [table(["變體", "模式", "冷凝", "Te °C", "Tc °C", "冰水桶 °C", "ṁ_r kg/s", "Q_e kW", "Q_c kW", "P_comp kW", "Q_FCU kW", "冰水桶淨熱 kW"], rows), ""]
        crow = []
        for vid, entry in c05.raw.items():
            for cop in entry["result"].cops:
                crow.append([vid, cop.boundary, num(cop.value, 4), COP_STATUS.get(cop.status, cop.status), cop.numerator_label, "、".join(cop.included) or "—",
                             "、".join(cop.missing) or "—"])
        L += ["### COP 邊界", "", table(["變體", "邊界", "COP", "狀態", "分子", "分母已含", "未含（未知）"], crow), "",
              figure(ctx, "C05_cop", "COP 邊界比較"), "",
              "- 準穩態案例的冰水桶淨熱量不為零：表示在該固定桶溫下系統無法維持穩態，桶溫會隨時間改變（見 C06）。",
              "- 系統 COP 的分子只含 FCU 乾盤管顯熱（不含潛熱），不是總冷房能力。", ""]
        notes = [f"- {vid}：{n}" for vid, entry in c05.raw.items() for n in entry["result"].applicability_notes]
        L += ["### 工程適用性（與數值收斂分開）", "",
              *(notes or ["- 所有變體都在模型適用範圍內。"]),
              "", "超出適用範圍的變體保留數學解作為探索情境，未通過完整物理驗收；所有結果都未經實機驗證。", ""]
    c06 = o.get("C06")
    if c06 is not None:
        d = c06.raw["demo"]
        L += ["## 6. 簡化水桶時間響應（C06）", "",
              f"- §10.1 示範：M = {num(d.mass_kg)} kg，第一步 T1 = {c(d.series[1].temperature_k, 6)} °C；{d.stop_reason}；Euler 與解析解最大差 {num(d.max_abs_error_k, 3)} K。"]
        op = c06.raw.get("from_operating_point")
        if op is not None:
            inp = c06.results["from_operating_point_inputs"]
            L += [f"- {inp['source']} 熱流延伸（Q_in {kw(inp['q_in_w'], 3)} kW、Q_out {kw(inp['q_out_w'], 3)} kW，固定熱流）：{op.stop_reason}；"
                  f"最終 {c(op.series[-1].temperature_k, 3)} °C（t = {num(op.series[-1].time_s)} s）。實際熱流會隨桶溫改變，此為趨勢說明。"]
        L += ["", figure(ctx, "C06_tank", "水桶時間響應"), ""]
    c07 = o.get("C07")
    if c07 is not None and c07.raw.get("operating_point") is not None:
        res = c07.raw["operating_point"]
        L += ["## 7. 敏感度分析（C07）", "", f"基準：{c07.raw['operating_point'].mode}（C05-WQ），排序指標：主機 COP。", "",
              table(["參數", "掃描值", "依據", "COP_unit 範圍", "最大相對變化", "有效／失敗點"],
                    [[r["label"], ", ".join(num(x, 4) for x in next(v["values"] for v in res.variables if v["key"] == r["key"])),
                      next(v["basis"] for v in res.variables if v["key"] == r["key"]),
                      f"{num(r['min'], 4)}–{num(r['max'], 4)}", f"{r['max_relative_change'] * 100:.2f} %" if r["max_relative_change"] is not None else "—",
                      f"{r['valid_points']}／{r['failed_points']}"] for r in res.ranking]), "",
              "組合情境：", ""]
        for comb in res.combinations:
            m = comb["metrics"]
            L += [f"- {comb['name']}：{'成功' if comb['success'] else '失敗：' + comb['reason']}；COP_unit {num(m.get('COP_unit'), 4)}、"
                  f"Q_e {num(m.get('Q_e_kW'), 4)} kW、Te {num(m.get('Te_C'), 4)} °C"]
        fails = [p for p in res.points if not p.success]
        if fails:
            L += ["", "失敗點（保留，不刪除）：", ""] + [f"- {p.variable} = {p.value}：{p.reason}" for p in fails]
        L += ["", figure(ctx, "C07_tornado", "敏感度龍捲風圖"), "", figure(ctx, "C07_design", "設計點敏感度"), "",
              "- 掃描範圍為研究掃描區間，不是統計信賴區間；頻率 40／30 Hz 為研究外推，不代表設備可安全運轉。",
              "- PF 只影響系統 COP 分母，因此對主機 COP 的敏感度為零（屬定義結果，非物理結論）。", ""]
    L += ["## 8. 條件式性能瓶頸（初步）", ""] + bottlenecks(ctx) + [""]
    L += ["## 9. 第二階段研究方向與量測優先順序", "",
          "1. 壓縮機：取得型錄性能曲線（不同 Te／Tc／頻率的冷量與電力），以多點校正 η_v、η_is、η_em，取代單點條件式校正。",
          "2. 蒸發器與冷凝器：量測冷媒側壓力／溫度與水側進出水溫、流量，反推 UA 隨流量的關係。",
          "3. FCU：同時量測空氣側溫濕度、風量與水側溫差，解決水／空氣側熱量比約 2 的不一致；建立濕盤管模型。",
          "4. 泵與風機：以功率計量測實功率（PF），補足系統 COP 分母。",
          "5. 配管：實際管長、管徑、彎頭數與高差；壓縮機殼體、儲液器內容積（冷媒存量所需）。",
          "6. 動態：水桶溫度時間序列、啟停紀錄，作為第二階段動態模型的驗證資料。",
          "第二階段可直接呼叫 application 層 `EngineeringPhase1Service.operating_point(SystemSpec)` 作為每個時間步的穩態子模型。", ""]
    L += interpretation_section(ctx)
    return "\n".join(L) + "\n"


def _interp_md(item: Any, level: int = 4) -> list[str]:
    """一則工程解讀 → Markdown。"""
    out = [f"{'#' * level} {item.title}（{item.status_label}）", "", item.summary, ""]
    for label, lines in (("代表什麼", item.meaning), ("數值關係", item.relations), ("適用性", item.applicability), ("已知條件", item.known),
                         ("假設條件", item.assumed), ("可能問題", item.issues), ("尚未確認", item.unconfirmed),
                         ("人工核對方式", item.manual_checks), ("建議下一步", item.next_steps)):
        if lines:
            out += [f"**{label}：**", "", *[f"- {x}" for x in lines], ""]
    return out


def interpretation_section(ctx: ReportContext) -> list[str]:
    """§10 工程解讀（與 UI 相同的確定性規則；不使用 AI 服務）。

參數：
    ctx: 報告輸入。

回傳：
    Markdown 列。"""
    o = ctx.outcomes
    L = ["## 10. 工程解讀（確定性規則產生）", "",
         "以下文字由固定規則依本次結果產生，與 UI「工程解讀」相同；資料不足時寫「目前資料不足，無法判定」。不推論設備故障、不把類比資料當原廠性能、"
         "不把部分 COP 當完整 COP、不把敏感度當節能量。", ""]
    c05 = o.get("C05")
    if c05 is not None:
        L += ["### 10.1 共同運轉點（C05）", ""]
        for vid, items in interp.c05_interpretations(to_jsonable(c05.results)).items():
            name = VARIANT_GUIDE.get(vid, (vid, ""))[0]
            L += [f"#### {vid} {name}", ""]
            for it in items:
                L += _interp_md(it, 5)
            rows = interp.energy_flow(to_jsonable(c05.results).get(vid))
            if rows:
                L += ["能量流向（標示所屬邊界；未知不以 0 表示）：", "",
                      table(["項目", "數值 [kW]", "所屬邊界", "說明"], [[r["item"], kw(r["value_w"], 4) if r["value_w"] is not None else "未知",
                                                                    r["boundary"], r["note"]] for r in rows]), ""]
    c04 = o.get("C04")
    if c04 is not None:
        L += ["### 10.2 冷媒存量完整性（C04）", "", *_interp_md(interp.interpret_charge(to_jsonable(c04.results)))]
    c03 = o.get("C03")
    if c03 is not None:
        L += ["### 10.3 管路（C03）", "", *_interp_md(interp.interpret_piping(to_jsonable(c03.results)))]
    L += ["### 10.4 不確定參數敏感度", ""]
    for it in interp.interpret_sensitivity(ctx.uncertainty):
        L += _interp_md(it)
    L += ["### 10.5 人工核對方法", "",
          "1. 從「02 完整工程演算書」選一個步驟，記下公式、代入值與單位。",
          "2. 用計算機或試算表重算，並與演算書中間結果比較（相對差在容許值內即一致）。",
          "3. 能量平衡：檢查 Q_c ≈ Q_e + W_r；COP：確認分母只含已知電力項，未知項沒有被當成 0。",
          "4. 在 UI「計算驗證 → 驗證矩陣與人工核對」點選該列，填寫核對者、日期、方法與結論後按「記錄核對」。", ""]
    return L


def bottlenecks(ctx: ReportContext) -> list[str]:
    """依本次結果產生條件式瓶頸敘述（只陳述模型輸出，不推論實機）。"""
    out: list[str] = []
    c05 = ctx.outcomes.get("C05")
    if c05 is not None and "C05-WQ" in c05.raw and c05.raw["C05-WQ"]["result"].values:
        v = c05.raw["C05-WQ"]["result"].values
        out.append(f"- 在 C05-WQ 示範參數下，蒸發溫度 {c(v['Te_k'], 2)} °C 比蒸發器進水 {c(v['T_evap_water_in_k'], 2)} °C 低 "
                   f"{v['T_evap_water_in_k'] - v['Te_k']:.2f} K；蒸發器 UA 若被低估（掃描 ×0.63–×1.5），Te 與 COP 會明顯改變。")
        out.append(f"- 冷凝溫度 {c(v['Tc_k'], 2)} °C、壓縮比 {num(v['pressure_ratio'], 4)}：熱水桶溫度直接決定 Tc，是雙效運轉的主要取捨。")
        out.append(f"- 冰水桶淨熱 {kw(v['cold_tank_net_w'], 3)} kW（負值代表桶溫會下降），表示在示範參數下 FCU 負載小於蒸發器冷量；"
                   "實際是否如此取決於 FCU 風量與濕盤管條件。")
    c07 = ctx.outcomes.get("C07")
    if c07 is not None and c07.raw.get("operating_point") is not None:
        top = [r for r in c07.raw["operating_point"].ranking if r["max_relative_change"]][:3]
        out.append("- 敏感度最高的三項（主機 COP）：" + "、".join(f"{r['label']}（{r['max_relative_change'] * 100:.1f} %）" for r in top)
                   + "。這些是最需要實測確認的參數，而不是已證實的改善手段。")
    out.append("- 以上敘述皆在示範參數下成立；實機參數不同時結論可能改變。")
    return out


DOCUMENTS: dict[str, tuple[str, Callable[[ReportContext], str]]] = {
    "01_工程模型說明書": ("工程模型說明書", model_specification),
    "02_完整工程演算書": ("完整工程演算書", calculation_book),
    "03_模型驗證報告": ("模型驗證報告", verification_report),
    "04_模型結果與初步改善分析": ("模型結果與初步改善分析", results_analysis),
}
