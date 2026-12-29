"""第二階段五份研究文件（繁體中文 Markdown）。

所有數值都來自同一次執行的案例結果、驗證矩陣與演算紀錄；本模組不計算任何工程公式，只做格式化
（顯示用換算：K → °C、W → kW、J → kWh）。第一階段的五份報告不變，兩階段的數據不混在同一份文件。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from application.engineering.dynamic import catalog as cat
from application.engineering.dynamic.cases import CaseDef
from application.engineering.dynamic.columns import MISSING_SEMANTICS, TIME_BASIS
from application.engineering.dynamic.service import STORAGE_FAIRNESS_FRACTION, ScenarioRun, limit_text
from application.engineering.dynamic.study import D01_RELATIVE_TOLERANCE, StudyOutcome, run_metric, sensitivity_ranking
from application.engineering.dynamic.verification import ITEMS
from domain.engineering.dynamic import formulas as DF
from domain.engineering.dynamic.energy import OVER_BAND_TOLERANCE
from domain.engineering.dynamic.simulate import COMPLETED, TERMINATION_LABELS
from domain.engineering.parameters import SOURCE_LABELS
from domain.engineering.trace import CalculationTrace

from .markdown import c, num, render_trace, table
from domain.number_text import plain, ratio

DISCLAIMER = ("本階段為理論與情境研究，不是性能認證，也不是實機節能量。所有比較都是「同一模型、同一假設」下的差異；"
              "設備參數的來源與可信度見第五份文件，實機驗證屬第三階段。")
STATUS = {"completed": "全部跑完", "partial": "部分完成", "failed": "未跑完", "not_run": "未執行"}
COP_STATUS = {"complete": "完整邊界", "partial": "部分邊界（含未知項）", "undefined": "未定義"}
VER_STATUS = {"pass": "通過", "fail": "未通過", "pending": "待驗證"}


@dataclass
class DynamicReportContext:
    """報告輸入（全部來自同一次執行）。"""

    metadata: Mapping[str, Any]
    study: StudyOutcome
    cases: Sequence[CaseDef]
    rows: Sequence[Any]
    summary: Mapping[str, Any]
    parameters: Mapping[str, Any]
    step_trace: CalculationTrace | None = None
    step_info: Mapping[str, Any] = field(default_factory=dict)
    period_trace: CalculationTrace | None = None
    figures: Mapping[str, str] = field(default_factory=dict)
    performance: Mapping[str, Any] = field(default_factory=dict)
    manual_status: Callable[[Any], Mapping[str, Any]] | None = None
    phase1_summary: Mapping[str, Any] | None = None


def _kwh(joule: float | None, digits: int = 4) -> str:
    return "未知" if joule is None else f"{joule / 3.6e6:.{digits}f}"


def _header(ctx: DynamicReportContext, title: str) -> list[str]:
    m = ctx.metadata
    limited = ctx.study.limited_duration_s
    out = [f"# {title}", "", f"> {DISCLAIMER}", ""]
    if ctx.study.cancelled:
        out += ["> **這次研究被取消**：沒跑到的情境與掃描點不在這份文件內，各案例的完成狀態見內文。", ""]
    if limited is not None:
        out += [f"> **這份文件來自縮短的執行**：每個情境的模擬時間被限制在 {plain(limited)} 秒以內，數值不代表完整情境。", ""]
    out += [table(["項目", "值"], [
        ["執行 ID", m.get("run_id", "")], ["產生時間（UTC）", m.get("created_utc", "")], ["程式版本（git commit）", m.get("git_commit", "")],
        ["動態模型版本", m.get("model_version", "")], ["第一階段模型版本", m.get("phase1_model_version", "")],
        ["物性引擎", m.get("property_engine", "")], ["輸入指紋", m.get("input_fingerprint", "")], ["重現命令", f"`{m.get('command', '')}`"]]), ""]
    return out


def _figure(ctx: DynamicReportContext, key: str, caption: str) -> str:
    if key not in ctx.figures:
        return f"> 圖「{caption}」未產生。"
    return f"![{caption}]({ctx.figures[key]})"


def _cop_text(cop: Any, digits: int = 5) -> str:
    """整段 COP：未定義（分子或分母不成立）與未知（缺資料）分開標示。"""
    return "未定義" if cop.status == "undefined" else num(cop.value, digits)


def _run_row(run: ScenarioRun, label: str) -> list[Any]:
    m, r = run.metrics, run.result
    return [run.run_id, label, TERMINATION_LABELS[r.termination], f"{r.valid_duration_s / 60:.0f} / {r.requested_duration_s / 60:.0f}",
            _kwh(run.known_electric_j), _kwh(m.energies_j.get("Q_cool_useful_w")), _kwh(m.energies_j.get("Q_heat_useful_w")),
            _cop_text(m.cop["循環"]), _cop_text(m.cop["系統冷房"]), _cop_text(m.cop["雙效"]), m.starts,
            f"{m.run_fraction:.3f}", f"停機 {m.limit_stops}、啟動不成立 {m.limit_blocked}（{m.limit_hold_fraction:.0%}）",
            "—" if "time_to_setpoint_s" not in m.service else ("未達" if m.service["time_to_setpoint_s"] is None else f"{m.service['time_to_setpoint_s'] / 60:.1f}"),
            "—" if "room_final_k" not in m.service else c(m.service["room_final_k"], 2)]


RUN_HEADERS = ["情境", "說明", "終止原因", "有效／要求（分）", "已知電能 kWh", "有效冷量 kWh", "有效熱量 kWh", "循環 COP", "系統冷房 COP",
               "雙效 COP", "啟動次數", "運轉占比", "模型限制事件（因限制停機的時間占比）", "首次進入設定帶（分）", "期末室溫 °C"]


# ====================================================================== 1 模型與拓樸
def model_specification(ctx: DynamicReportContext) -> str:
    """動態模型與系統拓樸說明書。"""
    out = _header(ctx, "動態模型與系統拓樸說明書（第二階段）")
    out += ["## 1. 研究定位", "", cat.POSITIONING, "",
            "## 2. 系統拓樸與元件清冊", "",
            "模型採用與第一階段模型 B 相同的示範拓樸：", "",
            "- 冰水側：冰水桶 → 冰水泵 → FCU → 板式蒸發器 → 冰水桶",
            "- 熱水側：熱水桶 → 熱水泵 → 板式冷凝器 → 熱水桶；熱水桶另接示範熱水負載",
            "- 冷媒側：依流路在板式換熱器與室外換熱器之間切換（見第 3 節）", "",
            "下表區分「已知存在」「示範假設」與「未知」。未知的部分沒有畫成已確認的實機。", "",
            table(["元件", "狀態", "說明"], [[n, cat.COMPONENT_STATUS[s], t] for n, s, t in cat.COMPONENTS]), "",
            "## 3. 冷媒流路、啟用元件與有效輸出", "",
            table(["流路", "名稱", "冷媒路徑", "啟用元件", "有效輸出定義", "能量邊界"], [list(m) for m in cat.MODES]), "",
            "流路由控制器依「目前有哪一項需求」和水桶溫度選擇，只選得到能滿足需求的流路：只有供熱需求時不走室外排熱，只有冷房需求時不走室外取熱。"
            "沒有供熱需求時，熱水桶到餘熱回收上限就不再進板式冷凝器（改排到室外）；有供熱需求時，板式冷凝器可用到供熱停機溫度。"
            "冰水桶到下限就不再進板式蒸發器（改由室外取熱）。沒有能滿足需求的流路時停機或等待，並記錄原因與未滿足的時間。", "",
            "## 4. 狀態變數與方程", "",
            "狀態變數共四個：冰水桶溫度、熱水桶溫度、室溫、室內含濕量。冷媒側沒有狀態變數：每個時間點解一次準穩態運轉點"
            "（未知數為蒸發溫度與冷凝溫度；兩條殘差是蒸發器與冷凝器「冷媒側熱量 = 二次側換熱量」，與第一階段相同）。", "",
            table(["狀態", "方程", "熱流／質量流項"], [
                ["冰水桶溫度", "C·dT/dt = ΣQ", "＋FCU 自空氣取得的全熱、＋泵熱（水力功率）、＋自環境得熱、−板式蒸發器取熱"],
                ["熱水桶溫度", "C·dT/dt = ΣQ", "＋板式冷凝器放熱、＋泵熱、−熱水負載取熱、−散熱到環境"],
                ["室溫", "C_room·dT/dt = ΣQ", "＋外牆傳熱、＋換氣顯熱、＋室內顯熱負載、＋風機功率（已知時）、−FCU 顯熱"],
                ["室內含濕量", "M_da·dW/dt = Σṁ_w", "＋換氣帶入的水蒸氣、＋室內產濕、−凝結水"]]), "",
            "停機時仍計算桶散熱、房間負載與仍在運轉的泵與 FCU。相對濕度由室溫與含濕量推得，不是獨立狀態。", "",
            "### 4.1 第二階段新增的公式", "",
            table(["公式 ID", "名稱", "式子", "來源"], [[f.formula_id, f.title, f"{f.result.name} = " + f.substitution.replace("{", "").replace("}", ""), f.reference]
                                              for f in DF.CATALOG]), "",
            "壓縮機、冷媒循環、換熱器、COP 定義沿用第一階段公式目錄（見第一階段模型規格），這裡不重複。", "",
            "## 5. 設備模型", "",
            table(["設備", "模型", "資料等級與限制"], [
                ["壓縮機", "容積效率、等熵效率、機電效率為定值；質量流率 = 吸氣密度 × 排氣量 × 轉速 × 容積效率",
                 "效率為文獻類比值（非本機曲線）；已確認頻率 50–60 Hz，範圍外標為探索情境。電功率隨工況變化，不是固定的 5 HP。"],
                ["板式蒸發器、冷凝器、室外換熱器", "固定 UA 的相變側 ε-NTU（ε = 1 − exp(−UA/C)）", "UA 為推算值；不分去過熱、相變、過冷區。"
                 "可選「蒸發器 UA ∝ 水量^n」只作探索假設（預設關閉）。"],
                ["FCU（FCU.WET_PARTIAL）", "部分乾／部分濕逆流盤管：乾區顯熱 ε-NTU、濕區焓基 ε-NTU，乾濕交界表面溫度 = 進風露點",
                 "盤管 UA 由歷史量測擬合（校正值，不是獨立驗證）；水側 UA ∝ 水量^0.8 的指數是假設。進水低於露點不代表整個盤管都濕。"],
                ["FCU（FCU.DRY_UA）", "第一階段乾盤管顯熱 ε-NTU", "進水低於露點時只算顯熱，標為代理口徑，不與濕盤管結果直接比較。"],
                ["水泵", "流量與視在功率在量測點之間線性內插；實功率 = 視在功率 × 功率因數；泵熱 = 水力功率 g·ṁ·H",
                 "量測點以外不外插（該時間步失敗並終止）。功率因數未知時實功率為未知；情境值 0.85 是假設。沒有泵曲線，不求系統交點。"],
                ["水桶", "完全混合集總熱容＋對環境的 UA", "沒有分層資料。"],
                ["房間", "單區集總熱容＋含濕量（含吸放濕緩衝倍數）", "全部參數為探索假設。"],
                ["膨脹裝置", "指定過熱度、過冷度的等焓節流", "不預測閥流量與動態。"],
                ["冷媒管路", "吸氣、排氣壓降以等效飽和溫度差代入壓縮機端口（預設 0）", "數值為假設；零壓降回到基準。"],
                ["冷媒存量", "不耦合", "資料不足，見第五份文件。"]]), "",
            "## 6. 數值方法", "",
            "- 固定步長的顯式單步法：預設 Heun 兩段法（二階），可選 Euler。選擇固定步長是因為啟停、流路切換與控制取樣只發生在步與步之間，"
            "步內右端為平滑函數；自適應步長的試探步會重複觸發有副作用的控制狀態，所以不採用。",
            "- 控制器在每個「已接受的時間步」開頭取樣一次，輸出在該步內保持不變；Heun 的預測點不呼叫控制器。",
            "- 累積能量與狀態用同一組權重積分，因此水桶與房間的儲能變化等於淨熱流的積分（浮點誤差內）。",
            "- 每步的運轉點以上一步的解為第一個起點，失敗時依序改用第一階段的多組起點；全部失敗即終止，回報原因與有效時間，不以上一步結果填補。",
            "- 狀態超出模型範圍（冰水桶 0.5–40 °C、熱水桶 5–80 °C、室溫 5–45 °C、含濕量 0–飽和）時，那一步不被接受，結果停在前一個時間點。",
            "- 快速模式不記錄逐步演算；任一時間步可用保存的狀態、控制輸出與求解起點以完整演算模式重算，數值與快速模式相同。", "",
            "## 7. 控制策略", "",
            table(["功能", "作法", "數值來源"], [
                ["定頻啟停", "冰水桶溫度遲滯（供熱時為熱水桶）；最短停機、最短運轉時間", "8／7 °C、180 s 為 PR17 歷史設定，不是原廠保護規格"],
                ["流路選擇", "先看需求，再看熱水桶上限／回復（只用在沒有供熱需求時）、冰水桶下限／回復，切換後有最短停留時間", "40／38 °C 是 PR17 冷房運轉的餘熱回收規則，42／45 °C 是供熱啟停規則；5／7 °C、300 s 為歷史設定"],
                ["模型限制停機", "冷凝溫度、排氣溫度、蒸發器出水溫度達限制即停機，優先於一般控制與最短運轉時間", "60、110、4 °C 為歷史設定；只是模型適用範圍條件"],
                ["變頻 PI", "以冰水桶溫度為回授；上下限、死區、變化率限制、條件積分抗飽和、啟動由最低頻率起步", "Kp、Ti 為 PR17 歷史值；變化率為假設"],
                ["室溫恆溫器", "室溫高於設定 + 帶寬開 FCU、低於設定 − 帶寬關", "26 °C、±0.5 K 為研究設定"],
                ["感測器無效", "水桶溫度無效時停機，恢復後依一般規則重新啟動", "—"]]), "",
            "## 8. 與 PR17、PR18 的重用與差異", "",
            table(["項目", "來源", "第二階段的處理"], [list(r) for r in cat.REUSE]), "",
            "## 9. 已知限制", "", *[f"- {x}" for x in cat.LIMITATIONS], ""]
    return "\n".join(out)


# ====================================================================== 2 演算與人工驗算
def calculation_guide(ctx: DynamicReportContext) -> str:
    """動態工程演算與人工驗算指南。"""
    out = _header(ctx, "動態工程演算與人工驗算指南（第二階段）")
    info = ctx.step_info
    out += ["## 1. 這份文件怎麼用", "",
            "第 2 節是閱讀指南；第 3 節是一個代表時間步的完整演算（由程式實際執行時產生，不是另外寫的範例）；第 4 節是整段指標的演算；"
            "第 5 節是驗證矩陣摘要。", "",
            "「獨立參考驗算」是 AI 依輸出數值用四則運算重算的結果，**不是**真人手算。真人核對請在介面的「驗證與報告」頁填寫，"
            "程式不會代填，也不會自動標為已核對。", "",
            "## 2. 精簡閱讀指南", "",
            table(["主題", "對應驗證", "怎麼讀、怎麼自己算"], [list(g) for g in cat.MANUAL_GUIDE]), "",
            "## 3. 代表時間步的完整演算", ""]
    if ctx.step_trace is None:
        out += ["> 本次執行沒有產生代表時間步的演算。", ""]
    else:
        out += [table(["項目", "值"], [["情境", info.get("scenario_id", "")], ["時間步索引", info.get("index", "")],
                                    ["模擬時間", f"{plain(info.get('time_s', 0))} s"], ["時間步長", f"{plain(info.get('dt_s', 0))} s"],
                                    ["積分法", info.get("method", "")], ["輸入指紋", info.get("fingerprint", "")],
                                    ["演算步驟數", len(ctx.step_trace.steps)]]), "",
                "已知：本步開始的狀態、控制輸出與外界條件。未知：蒸發溫度、冷凝溫度（由兩條殘差求解），以及下一個時間點的狀態。"
                "求解器的試探點不列入，只列代回最終解的那一次計算。", ""]
        out += render_trace(ctx.step_trace, base_level=3, collapse=lambda g: g.title.startswith("冷媒循環"))
        out += ["", "> 冷媒循環的各狀態點（h₁–h₄）在此摺疊；完整內容在匯出的 `step_trace.json`。", ""]
    out += ["## 4. 整段指標的演算", ""]
    if ctx.period_trace is not None:
        out += render_trace(ctx.period_trace, base_level=3)
    out += ["", "## 5. 驗證矩陣摘要", "", _matrix_summary(ctx), "",
            "完整驗證列（期望值、模型值、容許值、獨立性）見第三份文件與 `verification_results.json`。", ""]
    return "\n".join(out)


def _matrix_summary(ctx: DynamicReportContext) -> str:
    by = ctx.summary.get("by_id", {})
    return table(["ID", "核心驗證", "通過", "未通過", "待驗證"], [[vid, ITEMS[vid], by.get(vid, {}).get("pass", 0), by.get(vid, {}).get("fail", 0),
                                                         by.get(vid, {}).get("pending", 0)] for vid in ITEMS])


# ====================================================================== 3 模擬與控制驗證
def verification_report(ctx: DynamicReportContext) -> str:
    """動態模擬與控制策略驗證報告。"""
    out = _header(ctx, "動態模擬與控制策略驗證報告（第二階段）")
    rows = list(ctx.rows)
    passed = sum(1 for r in rows if r.status == "pass")
    failed = sum(1 for r in rows if r.status == "fail")
    pending = sum(1 for r in rows if r.status == "pending")
    out += ["## 1. 結論", "",
            f"驗證矩陣 DV01–DV18 共 {len(rows)} 列：通過 {passed}、未通過 {failed}、待驗證 {pending}。", "",
            "這些是**軟體與數學**層面的檢查（守恆、積分、控制邏輯、能源帳、可重現性）。它們不能證明設備參數正確，"
            "也不是實機驗證；所有「獨立參考驗算」都由 AI 產生、待人工核對。", "",
            "## 2. 容許值（事前定義）", "",
            table(["類別", "容許值", "用在"], [
                ["浮點", "相對十億分之一（溫度等絕對量用兆分之一）", "同一輸入的四則運算"],
                ["共用核心一致性", f"相對{ratio(D01_RELATIVE_TOLERANCE)}", "DV01：動態模型對第一階段運轉點"],
                ["同一數值路徑", "逐位元相同", "DV02 快速／完整演算、DV10 零壓降"],
                ["積分截斷", "絕對 0.000001 K（解析例）；步長減半差距比 ≤ 0.5；電能相對 0.0001", "DV03、DV04、DV12"],
                ["物理殘差", "max(1 W, 0.001·Q)", "換熱器能量殘差（與第一階段相同）"],
                ["條件式檢查", "0（成立＝1）", "事件順序、上下限、是否標示"],
                ["量測不確定度", "不適用", "本階段沒有實機量測"]]), "",
            "## 3. 驗證矩陣摘要", "", _matrix_summary(ctx), "",
            "## 4. 驗證列", ""]
    manual = ctx.manual_status or (lambda _r: {"status": "未核對"})
    for vid in ITEMS:
        group = [r for r in rows if r.verification_id == vid]
        if not group:
            continue
        out += [f"### {vid} {ITEMS[vid]}", "",
                table(["檢查", "期望值", "模型值", "單位", "誤差（絕對／相對）", "容許值依據", "獨立性", "結果", "人工核對"],
                      [[r.check, num(r.expected, 10), num(r.model, 10), r.unit,
                        f"{num(r.abs_error, 3)}／{num(r.rel_error, 3)}" if r.status != "pending" else "—", r.tolerance_basis, r.independence,
                        VER_STATUS[r.status] + (f"：{r.reason}" if r.reason else ""), manual(r).get("status", "未核對")] for r in group]), ""]
    out += ["## 5. 時間步長與能量平衡", "",
            _convergence_text(rows), "",
            "## 6. 各情境的終止原因與控制事件", "",
            table(["情境", "終止原因", "有效時間 s", "啟動", "一般停機", "限制停機", "啟動不成立（限制）", "流路切換", "沒有可用流路（停機／等待）", "FCU 開關", "適用性說明（累計秒數）"],
                  [_event_row(run) for run in ctx.study.runs.values()]), "",
            "模型限制以每一步步初的運轉點判斷，超限的運轉點不被接受：運轉中超限記為「限制停機」，啟動當下就超限記為「啟動不成立」"
            "（不計入啟動次數），之後每隔最短停機時間重試；所以事件筆數不是停機次數。這兩種事件多的情境，表示在該組假設下系統大部分時間無法在限制內運轉"
            "（多半是冷房排熱模式的冷凝溫度達 60 °C）：耗電低是因為壓縮機停著，不是效率好。"
            "這是模型在該組假設下的結果，不代表實機會如此運轉，也不代表限制值能保護設備。", "",
            "停著的時間裡只有壓縮機不耗電：水泵照常運轉，FCU 仍以桶內冰水供冷。各情境的時段與能量（區間兩端累計量相減）：", "",
            table(["情境", "說明"], [[run.run_id, text] for run in ctx.study.runs.values() if (text := limit_text(run.metrics))] or [["—", "沒有限制事件"]]), "",
            "## 7. 需求與流路", "",
            "需求是水桶溫度遲滯的呼叫（冰水桶 ≥ 8 °C、熱水桶 ≤ 42 °C 起算），不代表末端當下在用冷或用熱，也不是合格判定。未滿足＝有呼叫，但壓縮機停著或流路不供應那一項。", "",
            table(["情境", "雙效（分）", "冷房排熱（分）", "室外取熱（分）", "停機（分）", "冷房需求／未滿足（分）", "供熱需求／未滿足（分）", "冰水桶最低 °C", "熱水桶最高 °C"],
                  [_path_row(run) for run in ctx.study.runs.values() if run.metrics.demand_s]), "",
            "## 8. 資料格式", "",
            f"- 時間基準：{TIME_BASIS}。", f"- 缺值語意：{MISSING_SEMANTICS}。",
            "- 每個情境的完整精度時間序列在 `timeseries/<情境>.csv`（第二列為單位）與 `.json`（含欄位說明、指紋、終止原因）。", ""]
    return "\n".join(out)


def _path_row(run: ScenarioRun) -> list[Any]:
    cols, n, d, dt = run.result.columns, run.result.steps, run.metrics.demand_s, run.result.dt_s
    on = [cols["mode"][i] if cols["compressor_on"][i] else "off" for i in range(n)]
    return [run.run_id, *(num(on.count(k) * dt / 60, 5) for k in ("dual", "cool_air", "heat_air", "off")),
            f"{d['cool_call_s'] / 60:.1f}／{d['cool_unmet_s'] / 60:.1f}", f"{d['heat_call_s'] / 60:.1f}／{d['heat_unmet_s'] / 60:.1f}",
            c(min(cols["cold_tank_k"]), 2), c(max(cols["hot_tank_k"]), 2)]


def _event_row(run: ScenarioRun) -> list[Any]:
    codes = [e.code for e in run.result.events]
    notes = "；".join(f"{k}（{plain(v)} s）" for k, v in sorted(run.result.notes.items(), key=lambda kv: -kv[1])[:4]) or "—"
    return [run.run_id, TERMINATION_LABELS[run.result.termination], f"{plain(run.result.valid_duration_s)}", codes.count("start"),
            codes.count("stop"), codes.count("limit_stop"), codes.count("limit_blocked"), codes.count("mode"), codes.count("no_valid_mode") + codes.count("no_path"),
            codes.count("fcu_on") + codes.count("fcu_off"), notes]


# ====================================================================== 4 性能改善與情境比較
def performance_study(ctx: DynamicReportContext) -> str:
    """性能改善及情境比較研究報告。"""
    out = _header(ctx, "性能改善及情境比較研究報告（第二階段）")
    out += ["## 1. 怎麼讀這份報告", "",
            "- 所有差異都是模型在同一組假設下的理論差異，不是實機節能量。",
            "- 系統冷房 COP 的分母不含 FCU 風機、室外風機與其他用電（控制器、待機、變頻器損失；功率未知），一律是**部分邊界**；泵實功率是假設值（量測的視在功率 × 情境功率因數 0.85，熱水泵沒有量測、沿用冰水泵資料）。",
            f"- 「可直接比較」的條件：模型版本、冷媒、FCU 模型、外界與負載時間表、初始狀態、模擬時間、控制服務目標、缺項都相同，雙方都跑完，"
            f"室溫服務品質相近（都進入設定帶或都沒有；進入後的未滿足度時相差不超過 0.25 K·h；整段高於設定帶的度時相差不超過 {OVER_BAND_TOLERANCE:.0%}），而且水桶期末儲能差不超過基準有效能量的 {STORAGE_FAIRNESS_FRACTION:.0%}。不符合的仍列出數值，但標明原因、不排名。",
            "- 水桶與房間的期末儲能差一律揭露：只比耗電會把「少存了冷量」誤當成省電。", "",
            "## 2. 案例對照表", "",
            table(["案例", "研究目的", "執行狀態", "變體數", "不適用或未耦合項目"],
                  [[o.case.case_id, o.case.title, STATUS[o.status], len(o.case.variants) + sum(len(s.points) for s in o.sweeps),
                    "；".join(n["item"] for n in o.case.not_applicable) or "—"] for o in ctx.study.cases]), ""]
    if ctx.phase1_summary:
        out += ["第一階段 C01–C08 在同一份程式上的回歸結果：", "",
                table(["案例", "狀態"], [[k, v] for k, v in ctx.phase1_summary.get("cases", {}).items()]), "",
                f"第一階段驗證矩陣：{ctx.phase1_summary.get('verification', '')}", ""]
    out += ["## 3. 各案例結果", ""]
    for o in ctx.study.cases:
        case = o.case
        out += [f"### {case.case_id} {case.title}", "", case.purpose, ""]
        if o.consistency:
            worst = max((r["relative_difference"] or 0.0) for r in o.consistency)
            out += [table(["變體", "第一階段變體", "量", "第一階段", "動態模型", "相對差", "結果"],
                          [[r["variant_id"], r["reference"], f"{r['label']}（{r['unit']}）", num(r["phase1"], 12), num(r["dynamic"], 12),
                            num(r["relative_difference"], 3), "一致" if r["passed"] else "不一致"] for r in o.consistency]), "",
                    f"最大相對差 {plain(worst, 3)}（容許值 {plain(D01_RELATIVE_TOLERANCE)}）。兩者共用同一個冷媒側函式，這是一致性檢查，不是獨立驗證。", ""]
        runs = [(vid, o.runs[vid]) for vid in case.variant_ids if vid in o.runs]
        base = ctx.study.runs.get(case.baseline) if case.baseline else None
        listing = ([(case.baseline, base)] if base is not None else []) + runs
        if listing:
            out += [table(RUN_HEADERS, [_run_row(run, ("基準：" if vid == case.baseline else "") + run.doc.get("title", "")
                                               + ("（探索情境）" if vid in case.exploratory else "")) for vid, run in listing]), ""]
        for vid, run in listing:
            out += [f"- **{vid}** {text}" for text in run.extrapolations]
        for vid, err in o.errors.items():
            out += [f"- **{vid} 未能執行**：{err}", ""]
        for vid, run in runs:
            if run.result.termination != COMPLETED:
                out += [f"- **{vid} 未跑完**：{run.result.message}。上表數值只代表前 {plain(run.result.valid_duration_s)} 秒。", ""]
        if case.case_id in ("D02", "D03", "D04", "D08"):
            for vid, _run in runs[:2]:
                out += [_figure(ctx, f"ts_{vid}", f"{vid} 時間序列"), ""]
        if o.comparisons:
            out += ["與基準的比較：", ""]
            for cmp in o.comparisons:
                verdict = "可直接比較" if cmp.comparable else "**不可直接比較**：" + "；".join(cmp.reasons)
                out += [f"**{cmp.other_id} 對 {cmp.base_id}** — {verdict}", "",
                        table(["指標", "單位", "基準", "方案", "差值", "相對差", "備註"],
                              [[r["label"], r["unit"], r.get("base_text") or num(r["base"], 6), r.get("other_text") or num(r["other"], 6),
                                num(r["delta"], 4) if r["delta"] is not None else "—",
                                "—（不可比）" if not cmp.comparable else "—" if r["relative"] is None else f"{r['relative']:+.2%}",
                                r["note"]] for r in cmp.rows]), ""]
                for text in cmp.disclosures:
                    out += [f"- 揭露：{text}"]
                out += [""]
            out += [_figure(ctx, f"cmp_{case.case_id}", f"{case.case_id} 比較"), ""]
        if o.sweeps and base is not None:
            ranking = sensitivity_ranking(base, o.sweeps)
            out += ["單參數掃描（一次只改一個參數，其餘與基準相同）：", "",
                    table(["排序", "參數", "掃描值", "區間依據", "系統冷房 COP（兩端）", "COP 變動幅度", "已知電能變動", "有效冷量變動", "啟動次數（兩端）",
                           "模型限制事件（兩端；括號為停機時間占比）", "未完成或不列入排序的原因"],
                          [_sweep_row(r, o) for r in ranking]), "",
                    "排序依系統冷房整段 COP 在掃描區間內的相對變動幅度。這是模型對參數的敏感度，掃描區間是研究區間，不是信賴區間，"
                    "也沒有假設任何機率分布。某一端若使系統因模型限制而停機的時間占比與基準相差超過 5 個百分點，"
                    "該參數的指標差異反映的是「有沒有跨過限制」，不是參數的連續影響：這種參數不列入排序，原因寫在「未完成」欄。", "", _figure(ctx, "sensitivity", "單參數掃描敏感度"), ""]
        for n in case.not_applicable:
            out += [f"- **不適用／未耦合：{n['item']}** — {n['reason']} 需要的資料：{n['needs']}。"]
        out += [""]
    out += ["## 4. 改善候選（研究假說，不是節能承諾）", "",
            table(["案例", "候選", "物理原因", "模型假設與限制", "模型結果（對 D02-BASE）", "第三階段需要量測"], [_candidate_row(ctx, x) for x in cat.CANDIDATES]), "",
            "「模型結果」欄只在該變體與基準可直接比較時列出差值；不可直接比較的寫明原因。多項同時改變的綜合方案（D12-COMBO）"
            "其差異不能歸因於單一項目。", "",
            "## 5. 不能由本研究得出的結論", "",
            "- 實機的節電量或 COP：設備參數多為推算或假設，且沒有實機量測。",
            "- 啟停次數減少的實際效益：沒有啟動能耗與磨耗資料。",
            "- 低於 50 Hz 運轉是否可行：沒有原廠資料。",
            "- 充填量、管路改造的效益：存量未耦合，管路壓降為假設值。", ""]
    return "\n".join(out)


def _sweep_row(r: Mapping[str, Any], outcome: Any) -> list[Any]:
    spans = r["spans"]
    sweep = next(s for s in outcome.sweeps if s.target == r["target"])
    limits = [("—" if p.run is None else f"停機 {p.run.metrics.limit_stops}、不成立 {p.run.metrics.limit_blocked}（{p.run.metrics.limit_hold_fraction:.0%}）") for p in sweep.points]

    def rel(key: str) -> str:
        v = spans[key]["relative"]
        return "—" if v is None else f"{v:.2%}"

    def ends(key: str, digits: int = 4) -> str:
        return " → ".join(num(v, digits) for v in spans[key]["values"])

    return [r["rank"] or "—", f"{r['name']}（{r['target'][6:] if r['target'].startswith('param:') else r['target']}）",
            " → ".join(f"{plain(v)}" for v in r["values"]) + f" {r['unit']}（現值 {num(r['base_value'], 5)}）", r["basis"], ends("cop_system_cooling"),
            rel("cop_system_cooling"), rel("known_electric_kwh"), rel("cooling_kwh"), ends("starts", 3), " → ".join(str(x) for x in limits),
            "；".join(r["failures"]) or "—"]


def _candidate_row(ctx: DynamicReportContext, item: tuple[str, str, str, str, str]) -> list[Any]:
    case_id, name, reason, limits, needs = item
    try:
        outcome = ctx.study.case(case_id)
    except StopIteration:
        return [case_id, name, reason, limits, "本次未執行", needs]
    texts = []
    exploratory = "（探索）" in name  # 候選分成「已確認範圍內」與「探索」：各自只列對應的變體
    for cmp in outcome.comparisons:
        if (cmp.other_id in outcome.case.exploratory) != exploratory:
            continue
        run = ctx.study.runs.get(cmp.other_id)
        base = ctx.study.runs.get(cmp.base_id)
        if run is None or base is None:
            continue
        if not cmp.comparable:
            texts.append(f"{cmp.other_id}：不可直接比較（{'；'.join(cmp.reasons)}）")
            continue
        e0, e1 = run_metric(base, "known_electric_kwh"), run_metric(run, "known_electric_kwh")
        c0, c1 = run_metric(base, "cop_system_cooling"), run_metric(run, "cop_system_cooling")
        texts.append(f"{cmp.other_id}{'（探索情境，不是設備允許的策略）' if exploratory else ''}：已知電能 {e1 - e0:+.3f} kWh、"
                     f"系統冷房 COP {num(c0, 4)} → {num(c1, 4)}、啟動 {base.metrics.starts} → {run.metrics.starts}")
    return [case_id, name, reason, limits, "；".join(texts) or "—", needs]


def _convergence_text(rows: Any) -> str:
    """時間步長與能量平衡一節的結論：依 DV12 各列的實際結果寫，不是固定文字。"""
    group = [r for r in rows if r.verification_id == "DV12"]
    detail = "；".join(f"{r.check}：模型 {num(r.model, 8)}、期望 {num(r.expected, 8)}{'' if r.unit == '1' else ' ' + r.unit}，"
                       f"相對誤差 {num(r.rel_error, 3)}（{VER_STATUS[r.status]}）" for r in group)
    if group and all(r.status == "pass" for r in group):
        head = "預設步長 30 s。DV12 以不同步長各跑同一段連續運轉，並檢查含啟停事件的長時間執行的能量平衡，各列都在事前定義的容許值內。"
    else:
        head = "預設步長 30 s。**DV12 有未通過或待驗證的列（或這次沒有 DV12 結果）：時間步收斂與能量平衡在這次執行中沒有成立，不可引用。**"
    return (f"{head}{' ' + detail + '。' if detail else ''}啟停與模型限制事件的時間解析度就是時間步長（事件只發生在步與步之間）；"
            "模型限制以步初運轉點判斷，超限的運轉點不被接受。")


# ====================================================================== 5 文獻、假設與第三階段
def literature_and_plan(ctx: DynamicReportContext) -> str:
    """文獻、工程假設、不確定性與第三階段實驗計畫。"""
    out = _header(ctx, "文獻、工程假設、不確定性與第三階段實驗計畫（第二階段）")
    params = [p for p in ctx.parameters["parameters"] if p["parameter_id"].startswith("P2.")]
    counts: dict[str, int] = {}
    for p in params:
        counts[p["source_type"]] = counts.get(p["source_type"], 0) + 1
    out += ["## 1. 原則", "",
            "- 公式有來源不代表參數值有來源：下表每個參數各自標示來源等級。",
            "- 第一階段標為未知或假設的資料，不因為第二階段使用而升格。",
            "- 經 PR17 程式轉錄的量測值標為「二手摘要」：原始報告的頁碼、表號與數值待核對。",
            "- 沒有取得全文的文獻只列書目與用途，不引用頁碼或數據。", "",
            "## 2. 第二階段新增參數", "",
            "來源等級統計：" + "、".join(f"{SOURCE_LABELS.get(k, k)} {v} 個" for k, v in sorted(counts.items())) + "。", "",
            table(["ID", "物理量", "值", "單位", "來源等級", "狀態", "來源與可核對位置"],
                  [[p["parameter_id"], p["name"], num(p["si_value"], 8), p["si_unit"], SOURCE_LABELS.get(p["source_type"], p["source_type"]),
                    p["status"], p["source_locator"]] for p in params]), "",
            "第一階段參數（壓縮機、換熱器 UA、水桶、物性等）沿用第一階段參數表，來源見第一階段第五份報告；本階段只讀取、不修改。"
            "情境檔對參數的覆寫一律標為「研究假設」並保留原值。", "",
            "## 3. 模型層級的工程假設", "", *[f"- {x}" for x in cat.LIMITATIONS], "",
            "## 4. 文獻與來源", "",
            table(["代號", "書目", "取得程度", "用途"], [list(x) for x in cat.LITERATURE]), "",
            "## 5. 不確定性", ""]
    try:
        d12 = ctx.study.case("D12")
        base = ctx.study.runs.get(d12.case.baseline)
    except StopIteration:
        d12, base = None, None
    ranking = sensitivity_ranking(base, d12.sweeps) if (d12 is not None and base is not None and d12.sweeps) else []
    if ranking:
        out += ["下表是 D12 的單參數掃描結果（完整數值見第四份文件）。掃描區間是研究區間：有第一階段登錄的上下限者用該上下限，"
                "沒有的用 ±20 % 並標為探索；都不是信賴區間。", "",
                table(["排序", "參數", "區間依據", "系統冷房 COP 變動幅度", "對應的量測"],
                      [[r["rank"] or "—", r["name"], r["basis"],
                        "—" if r["spans"]["cop_system_cooling"]["relative"] is None else f"{r['spans']['cop_system_cooling']['relative']:.2%}",
                        "；".join(m[0] for m in cat.MEASUREMENTS if r["target"][6:] in m[4]) or "—"] for r in ranking]), ""]
    else:
        out += ["> 本次執行沒有單參數掃描結果。", ""]
    out += ["未列入掃描、但直接影響結論的未知量：FCU 與室外風機功率（COP 邊界不完整）、泵功率因數（情境值）、"
            "低頻運轉的效率與許可、啟動能耗、冷媒管路與存量。", "",
            "## 6. 第三階段量測計畫（只規劃，不執行）", "",
            table(["量測項目", "建議取樣", "感測器與紀錄需求", "用途", "對應的不確定參數"],
                  [[m[0], m[1], m[2], m[3], "、".join(m[4]) or "—"] for m in cat.MEASUREMENTS]), "",
            *[f"- {x}" for x in cat.MEASUREMENT_NOTES], ""]
    if ranking:
        ordered: list[str] = []
        unranked: list[str] = []
        for r in ranking:
            for m in cat.MEASUREMENTS:
                if r["target"][6:] in m[4] and m[0] not in ordered and m[0] not in unranked:
                    (ordered if r["rank"] is not None else unranked).append(m[0])
        out += ["### 6.1 量測優先順序（依模型敏感度）", "",
                "依 D12 的排序，先量對結果影響最大的量；這個順序隨基準情境而變，只是安排實驗的參考：", "",
                *[f"{i}. {name}" for i, name in enumerate(ordered, 1)], ""]
        if unranked:
            out += ["下列量測對應的參數，掃描到區間端點時系統會跨過模型限制（或無法算完），敏感度無法用一個數字表示。"
                    "它們決定系統能不能運轉，**優先度不低於上面已排序的項目**：", "", *[f"- {name}" for name in unranked], ""]
        out += [
                "不論排序，壓縮機實功率、風機實功率與泵功率因數都要先量：沒有它們，系統 COP 的邊界就不完整。", ""]
    out += ["### 6.2 量測資料交換格式", "",
            "第三階段的量測資料請用下列欄位名稱與 SI 單位（與動態時間序列相同），未量測的欄位留空，不要填 0：", "",
            table(["欄位", "單位", "說明"], [list(x) for x in cat.MEASUREMENT_FORMAT]), ""]
    return "\n".join(out)


DOCUMENTS: dict[str, tuple[str, Callable[[DynamicReportContext], str]]] = {
    "01_dynamic_model_and_topology": ("動態模型與系統拓樸說明書", model_specification),
    "02_dynamic_calculation_and_manual_guide": ("動態工程演算與人工驗算指南", calculation_guide),
    "03_simulation_and_control_verification": ("動態模擬與控制策略驗證報告", verification_report),
    "04_performance_improvement_study": ("性能改善及情境比較研究報告", performance_study),
    "05_literature_assumptions_and_phase3_plan": ("文獻、工程假設、不確定性與第三階段實驗計畫", literature_and_plan),
}
