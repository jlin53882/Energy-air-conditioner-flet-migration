"""第五份報告：文獻依據與工程假設（參考文獻、參數來源、假設清單、文獻比對、適用範圍、不確定參數敏感度、實驗優先順序）。

全部內容來自同一次執行的參數 registry、工程假設文件與不確定參數敏感度結果；本模組只排版，不做工程計算。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from domain.engineering.assumptions import DATA_CATEGORY_LABELS, AssumptionBook

from .markdown import ReportContext, figure, header, num, table

VALIDATION_LIMIT = ("**重要限制：本模型的公式經過量綱與數值驗證，部分參數有文獻支持，但這不代表已完成實機性能驗證。**"
                    "類比推估取自相似設備的量測，只說明「同類設備的合理量級」，不是本機實際性能；探索性研究情境沒有可靠來源。"
                    "所有結果在取得本機實測資料並完成比對前，只能作為理論估算與研究規劃之用。")


def _pct(value: Any) -> str:
    return "—" if value is None else f"{100.0 * float(value):.2f} %"


def literature_report(ctx: ReportContext) -> str:
    """產生報告 Markdown。

參數：
    ctx: 報告輸入。

回傳：
    Markdown。"""
    book = AssumptionBook.from_dict(ctx.literature)
    params: dict[str, Any] = {p.parameter_id: p.si_value for p in ctx.registry.parameters.values()}
    for case in (ctx.case_inputs or {}).values():
        params.update({p["parameter_id"]: p.get("si_value") for p in case.get("parameters", [])})
    L = header(ctx, "雙效熱泵第一階段：文獻依據與工程假設")
    L += [f"> {VALIDATION_LIMIT}", ""]
    if not book.records:
        return "\n".join(L + ["本次輸入沒有工程假設資料。", ""])
    L += ["## 0. 資料類別", "", "每個工程假設與參數都標示以下其中一種資料類別（來源分類不是可信度排名，也不是統計信心水準）：", "",
          table(["代碼", "類別", "說明"], [
              ["A", DATA_CATEGORY_LABELS["A"], "本機或本系統量測（目前只有二手摘要）"],
              ["B", DATA_CATEGORY_LABELS["B"], "本機設備原廠型錄或銘牌"],
              ["C", DATA_CATEGORY_LABELS["C"], "歷史設計報告之設計值"],
              ["L", DATA_CATEGORY_LABELS["L"], "已取得並核對引用內容的文獻（全文、摘要、引用頁或規範清單頁，依各文獻紀錄）；含類比推估（相似設備）"],
              ["D", DATA_CATEGORY_LABELS["D"], "由公式或物性計算推得"],
              ["E", DATA_CATEGORY_LABELS["E"], "研究假設或探索情境，沒有可靠來源"],
              ["F", DATA_CATEGORY_LABELS["F"], "未知，模型不補值"]]), ""]
    L += _references(book)
    L += _parameter_sources(ctx, book)
    L += _assumption_list(book)
    L += _comparison(book, params)
    L += _applicability(book)
    L += _sensitivity(ctx, book)
    L += _priority(ctx, book)
    return "\n".join(L)


def _references(book: AssumptionBook) -> list[str]:
    L = ["## 1. 參考文獻清單", "",
         "只列出實際取得並讀取的文獻；「已核對」欄位為本研究讀到原文確認的內容，「未核對」欄位不作為依據。", ""]
    for i, r in enumerate(book.references.values(), 1):
        L += [f"### [{i}] {r.reference_id}", "", table(["項目", "內容"], [
            ["標題", r.title], ["作者／機構", "、".join(r.authors) or r.organization], ["機構", r.organization or "—"],
            ["年份", r.year or "未載"], ["出版", r.publication or "—"], ["類型", r.kind], ["DOI", r.doi or "未核得"],
            ["網址", r.url], ["取得日期與方式", f"{r.accessed}；{r.access_method}"],
            ["已核對", "；".join(r.verified_fields) or "—"], ["未核對", "；".join(r.unverified_fields) or "—"],
            ["備註", r.notes or "—"]]), ""]
    L += ["### 嘗試但無法取得的來源", "",
          "- AHRI Standard 540（壓縮機額定工況與係數式）：AHRI 網站拒絕自動存取（HTTP 403），本研究只引用 ORNL 報告對它的轉述。",
          "- ASHRAE Handbook（冷媒配管、回油流速）：需付費，未取得；相關準則保留為探索情境或未知。",
          "- Colebrook (1939)、Moody (1944) 原文：出版社頁面拒絕存取；粗糙度改引廠商技術文件並標示原始出處未核對。",
          "- 板式換熱器原廠容積資料（SWEP、Alfa Laval）：網站暫時無法存取或頁面無數值；容積保留探索情境。",
          "- 膨脹閥過熱度設定指引（Danfoss、Sporlan）：網站拒絕存取；過熱度保留探索情境。",
          "- Rice (1987) 等空泡率與冷媒存量文獻：無法取得；均相流假設保留探索情境。", ""]
    return L


def _parameter_sources(ctx: ReportContext, book: AssumptionBook) -> list[str]:
    counts: dict[str, int] = {}
    rows = []
    for p in ctx.registry.parameters.values():
        code = p.source_type.value
        counts[code] = counts.get(code, 0) + 1
        aids = "、".join(r.assumption_id for r in book.for_parameter(p.parameter_id)) or "—"
        rows.append([p.parameter_id, p.name, num(p.si_value), p.si_unit, f"{code} {DATA_CATEGORY_LABELS.get(code, code)}", aids,
                     p.source_locator])
    L = ["## 2. 參數來源表", "", "全域參數（案例專屬參數見各案例文件與演算書）。", "",
         table(["資料類別", "參數數"], [[f"{k} {DATA_CATEGORY_LABELS.get(k, k)}", v] for k, v in sorted(counts.items())]), "",
         table(["ID", "名稱", "SI 值", "單位", "資料類別", "工程假設", "出處"], rows), ""]
    case_rows = [[pid, r.assumption_id, r.category_label] for r in book.records.values() for pid in r.parameter_ids
                 if pid not in ctx.registry.parameters]
    if case_rows:
        L += ["案例專屬參數的工程假設：", "", table(["參數", "工程假設", "資料類別"], case_rows), ""]
    return L


def _assumption_list(book: AssumptionBook) -> list[str]:
    L = ["## 3. 完整工程假設清單", "", f"共 {len(book.records)} 筆。範圍為研究掃描範圍或類比設備量測分布，**不是統計信賴區間**。", "",
         table(["ID", "名稱", "依據分類", "資料類別", "數值", "範圍", "查證狀態"],
               [[r.assumption_id, r.name, r.basis_label, r.category_label, _value(r), _range(r), r.status_label]
                for r in book.records.values()]), ""]
    for r in book.records.values():
        refs = "；".join(book.references[x].citation for x in r.reference_ids) or "無（未找到可靠來源）"
        L += [f"### {r.assumption_id}　{r.name}", "", table(["欄位", "內容"], [
            ["符號／單位", f"{r.symbol}　[{r.unit}]"], ["數值", _value(r)], ["合理範圍", _range(r)],
            ["範圍依據", r.range_basis or "—"], ["對應參數", "、".join(r.parameter_ids) or "—（模型假設）"],
            ["依據分類", r.basis_label], ["資料類別", r.category_label], ["文獻", refs],
            ["章節／頁碼／表號", r.locator or "—"], ["適用條件", r.applicable_conditions or "—"], ["工程理由", r.rationale or "—"],
            ["與本機條件的差異", r.condition_difference or "—"], ["可能的模型誤差", r.possible_error or "—"],
            ["驗證狀態", r.status_label], ["未來驗證方法", r.future_verification], ["備註", r.notes or "—"]]), ""]
    return L


def _comparison(book: AssumptionBook, params: Mapping[str, Any]) -> list[str]:
    rows = []
    for r in book.records.values():
        if r.value is None or r.basis.value not in ("direct", "analog"):
            continue
        for pid in r.parameter_ids:
            current = params.get(pid)
            inside = "—" if current is None or r.range_low is None else ("是" if r.range_low <= current <= r.range_high else "否")
            same = "—" if current is None else ("一致" if abs(current - r.value) <= 1e-12 * max(1.0, abs(r.value)) else "不同")
            rows.append([pid, r.assumption_id, num(current), num(r.value), _range(r), same, inside, r.basis_label, r.locator])
    return ["## 4. 模型數值與文獻比對", "",
            "只列文獻直接適用與類比推估的假設（探索情境沒有文獻值）。「模型值」為本次執行使用的參數值；"
            "「文獻值」為工程假設紀錄的數值（類比推估者取自相似設備）。", "",
            table(["參數", "假設", "模型值", "文獻值", "文獻範圍", "模型值＝文獻值", "模型值在範圍內", "依據", "定位"], rows), ""]


def _applicability(book: AssumptionBook) -> list[str]:
    rows = [[r.assumption_id, r.name, r.applicable_conditions or "—", r.condition_difference or "—", r.possible_error or "—"]
            for r in book.records.values() if r.basis.value in ("direct", "analog") or r.applicable_conditions]
    return ["## 5. 適用範圍與限制", "",
            "- 類比推估（ORNL AREP #11）來自另一台較小的 R-410A 渦卷壓縮機（量熱計試驗），不是本機實際性能；本機效率可能因尺寸、型號、運轉頻率與外殼散熱而不同。",
            "- 文獻支持的是「數值量級與定義一致」，不是本系統的量測驗證；模型整體仍未經實機驗證。",
            "- 範圍沒有統計基礎，不可解讀為信賴區間或機率分布。",
            "- 未找到可靠來源的參數保留為探索情境或未知，未以文獻名義補值。", "",
            table(["假設", "名稱", "適用條件", "與本機差異", "可能誤差"], rows), ""]


def _sensitivity(ctx: ReportContext, book: AssumptionBook) -> list[str]:
    study = ctx.uncertainty
    L = ["## 6. 不確定參數敏感度", ""]
    if not study:
        return L + ["本次匯出未包含不確定參數敏感度結果（未執行或輸入已變更）。請在「研究分析」分頁執行後再匯出。", ""]
    outs = study["outputs"]
    base = study["baseline"]
    L += [f"方法：{study['method']}", "", f"基準：C05 變體 {study['base_variant']}；計算時間 {study['elapsed_s']:.1f} s。", "",
          table(["輸出", "基準值", "單位"], [[o["label"], num(base.get(o["key"])), o["unit"]] for o in outs]), "",
          figure(ctx, "uncertainty", "不確定參數敏感度（依輸出組別）"), ""]
    rel_outs = [o for o in outs if o["key"] not in ("Te_C", "Tc_C")]
    rows = []
    for r in sorted(study["rows"], key=lambda x: (x["rank"] is None, x["rank"] or 0)):
        rows.append([r["rank"] or "—", r["assumption_id"], r["name"], f"{num(r['low'])}–{num(r['high'])} {r['unit']}", r["basis_label"],
                     *[_pct(r["rel_change"].get(o["key"])) for o in rel_outs],
                     num(r["abs_change_k"].get("Te_C"), 3), num(r["abs_change_k"].get("Tc_C"), 3),
                     "；".join(r["failures"]) or "—"])
    L += ["### 6.1 每個參數在其範圍上下限造成的變化", "",
          "相對變化 = |y(上限) − y(下限)| / |y(基準)|；ΔTe、ΔTc 為絕對變化 [K]。", "",
          table(["排序", "假設", "名稱", "範圍", "依據", *[o["label"] for o in rel_outs], "ΔTe [K]", "ΔTc [K]", "未收斂／失敗"], rows), ""]
    L += ["### 6.2 各輸出影響最大的參數", "",
          table(["輸出", "前五名（大到小）"], [[o["label"], "、".join(study["top_by_output"].get(o["key"], [])) or "—"] for o in outs]), ""]
    for n, g in enumerate(study["groups"].values(), 3):
        L += [f"### 6.{n} {g['label']}：排序", "",
              table(["排序", "假設", "組內最大相對變化"],
                    [[i, x["assumption_id"], _pct(x["max_rel_change"])] for i, x in enumerate(g["ranking"], 1)]), ""]
    return L


def _priority(ctx: ReportContext, book: AssumptionBook) -> list[str]:
    study = ctx.uncertainty
    L = ["## 7. 實驗優先順序", ""]
    if not study:
        return L + ["需要先執行不確定參數敏感度。", ""]
    w = study["weights"]
    L += [f"優先分數 = 組內最大相對變化 × 依據權重（探索／未知 {w['exploratory']}、類比 {w['analog']}、文獻直接 {w['direct']}）。"
          "權重是工程判斷：影響大且依據最弱的參數最值得量測。分數只用於排序，不代表機率或統計顯著性。", ""]
    rows_by_id = {r["assumption_id"]: r for r in study["rows"]}
    for g in study["groups"].values():
        rows = []
        for i, x in enumerate(g["priority"], 1):
            r = rows_by_id[x["assumption_id"]]
            live = book.records.get(r["assumption_id"])  # 文字欄位可編輯且不影響結果有效性：取目前紀錄，避免與 §3 不一致
            rows.append([i, r["assumption_id"], r["name"], r["basis_label"], f"{100 * x['priority_score']:.2f}",
                         live.future_verification if live else r["future_verification"]])
        L += [f"### {g['label']}", "", table(["優先", "假設", "名稱", "依據", "分數", "建議量測／取得資料"], rows), ""]
    unknown = [r for r in book.records.values() if r.basis.value == "unknown"]
    L += ["### 保留未知、未納入掃描的項目", "",
          "以下項目沒有數值，因此沒有掃描；它們決定 COP 與存量的邊界是否完整，應與上表一併安排取得：", "",
          table(["假設", "名稱", "取得方法"], [[r.assumption_id, r.name, r.future_verification] for r in unknown]), ""]
    return L


def _value(r: Any) -> str:
    if r.value is None:
        return r.value_text or "未知"
    return f"{num(r.value)} {r.unit}" + (f"（{r.value_text}）" if r.value_text else "")


def _range(r: Any) -> str:
    return "—" if r.range_low is None else f"{num(r.range_low)}–{num(r.range_high)}"
