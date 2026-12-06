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
    L += _compressor_fit(ctx)
    L += _ua_study(ctx)
    return "\n".join(L)


def _compressor_fit(ctx: ReportContext) -> list[str]:
    study = (ctx.studies or {}).get("compressor_fit")
    L = ["## 8. 壓縮機類比效率擬合（選擇性研究，非本機性能曲線）", ""]
    if not study:
        return L + ["本次執行沒有產生壓縮機擬合研究（缺少轉錄資料或未執行）。", ""]
    d, ed = study["distribution"], study["external_distribution"]
    L += [f"**狀態：{study['status_label']}。** 第一階段共同運轉點仍使用固定效率基準模型，本節不改變任何案例結果。", "",
          "### 8.1 資料", "",
          table(["項目", "擬合資料", "外部比對"], [
              ["資料集", study["datasets"]["fit"]["dataset_id"], study["datasets"]["external"]["dataset_id"]],
              ["出處", study["datasets"]["fit"]["locator"], study["datasets"]["external"]["locator"]],
              ["點數", d["count"], ed["count"]],
              ["Te 範圍 °C", f"{num(d['te_c'][0], 4)}～{num(d['te_c'][1], 4)}", f"{num(ed['te_c'][0], 4)}～{num(ed['te_c'][1], 4)}"],
              ["Tc 範圍 °C", f"{num(d['tc_c'][0], 4)}～{num(d['tc_c'][1], 4)}", f"{num(ed['tc_c'][0], 4)}～{num(ed['tc_c'][1], 4)}"],
              ["壓縮比 PR", f"{num(d['pr'][0], 4)}～{num(d['pr'][1], 4)}", f"{num(ed['pr'][0], 4)}～{num(ed['pr'][1], 4)}"],
              ["η_is", f"{num(d['eta_is'][0], 4)}～{num(d['eta_is'][1], 4)}", f"{num(ed['eta_is'][0], 4)}～{num(ed['eta_is'][1], 4)}"],
              ["η_v", f"{num(d['eta_v'][0], 4)}～{num(d['eta_v'][1], 4)}", f"{num(ed['eta_v'][0], 4)}～{num(ed['eta_v'][1], 4)}"],
              ["η_em", f"{num(d['eta_em'][0], 4)}～{num(d['eta_em'][1], 4)}", f"{num(ed['eta_em'][0], 4)}～{num(ed['eta_em'][1], 4)}"]]), "",
          f"各點效率由轉錄的排氣溫度、質量流率與輸入功率以物性服務反算；報告列出的 η_is 可由排氣溫度重現（最大差 "
          f"{num(study['reproduction_max_diff_eta_is'], 3)}）。特徵：{study['feature_note']}。", "",
          "### 8.2 相關性（皮爾森係數）", "", "壓縮比與 Te、Tc 本身相關，因此不預設只用壓縮比解釋效率；候選式同時比較壓縮比式與 Te–Tc 式。", ""]
    c = study["correlations"]
    cols = ("pr", "te_c", "tc_c")
    L += [table(["", "PR", "Te", "Tc"], [[lab, *[num(c[k][x], 3) for x in cols]] for k, lab in
                                        (("eta_is", "η_is"), ("eta_v", "η_v"), ("eta_em", "η_em"), ("pr", "PR"))]), ""]
    L += ["### 8.3 候選式與交叉驗證", "", f"選式規則：{study['selection_rule']} LOO = 留一；LOGO = 整組蒸發溫度留出；"
          "外部 = 以 AREP #11 擬合式預測 TM-2013/414 重測值。", ""]
    for key, t in study["targets"].items():
        rows = [[r["name"] + ("（採用）" if r["name"] == t["selected"]["name"] else ""), r["formula"], r["n_params"], num(r["rmse"], 3),
                 num(r["loo_rmse"], 3), num(r["logo_rmse"], 3), num(r["external_rmse"], 3), num(r["external_bias"], 3),
                 num(r["external_rmse_bias_removed"], 3)] for r in t["candidates"]]
        sel, phys = t["selected"], t["physical_check"]
        L += [f"#### {t['label']}", "", table(["式", "形式", "參數數", "RMSE", "LOO", "LOGO", "外部 RMSE", "外部平均偏差", "扣偏差後外部 RMSE"], rows), "",
              "採用式係數（± 標準誤）：" + "、".join(f"c{i} = {num(v, 5)} ± {num(e, 2)}" for i, (v, e) in
                                                  enumerate(zip(sel["coefficients"], sel["std_errors"]))) +
              f"；設計矩陣條件數 {num(sel['condition_number'], 3)}；最大殘差 {num(sel['max_abs_residual'], 3)}。", "",
              f"物理範圍檢查（資料凸包內 {phys['grid_points']} 個格點）：{num(phys['min'], 4)}～{num(phys['max'], 4)}，"
              f"{'全部在 0 < η ≤ 1' if phys['within_0_1'] else '有格點超出 0 < η ≤ 1'}。", "",
              "各蒸發溫度組的平均殘差：" + "、".join(f"{k} °C：{num(v, 2)}" for k, v in sel["residual_by_te"].items()) + "。", ""]
    pw = study["power_relation"]
    L += ["### 8.4 冷媒側功率與輸入電功率", "", f"{pw['formula']}：a = {num(pw['a_w'], 4)} W、b = {num(pw['b'], 4)}、R² = {num(pw['r2'], 5)}、"
          f"RMSE {num(pw['rmse_w'], 3)} W、LOO RMSE {num(pw['loo_rmse_w'], 3)} W。{pw['note']}", "",
          figure(ctx, "compressor_fit", "類比效率擬合：量測反算值 vs 擬合式（對角線為一致）"), "",
          "### 8.5 在共同運轉點的比較（只供參考，不代入模型）", ""]
    ops = study.get("operating_points", [])
    if ops:
        L += [table(["運轉點", "Te °C", "Tc °C", "PR", "在資料範圍內", "η_is 擬合／固定", "η_v 擬合／固定", "η_em 擬合／固定", "警示"],
                    [[o["label"], num(o["te_c"], 4), num(o["tc_c"], 4), num(o["pr"], 4), "是" if o["inside_envelope"] else "否（外推）",
                      *[f"{num(o['predicted'][k], 3)}／{num(o['fixed'].get(k), 3)}" for k in ("eta_is", "eta_v", "eta_em")],
                      o["warning"] or "—"] for o in ops]), ""]
    else:
        L += ["沒有收斂的共同運轉點可評估。", ""]
    L += ["### 8.6 限制", "", *[f"- {x}" for x in study["limitations"]], "",
          "**結論：** 擬合式在資料範圍內的交叉驗證誤差小，但它描述的是類比壓縮機在其試驗條件下的效率趨勢；"
          "本機原廠資料（Hitachi E505DH-49A2W 性能表、操作包絡線）未取得，因此第一階段保留固定效率基準與其敏感度範圍。", ""]
    return L


def _ua_study(ctx: ReportContext) -> list[str]:
    study = (ctx.studies or {}).get("ua")
    L = ["## 9. 換熱器 UA：歷史資料反推與流量修正評估", ""]
    if not study:
        return L + ["本次執行沒有產生 UA 研究（缺少歷史設計點資料或未執行）。", ""]
    cond = study["condenser"]
    b = cond["backcalculation"]
    L += ["### 9.1 板式冷凝器：選型工況反推（校正，非驗證）", "", f"資料來源：{cond['design_source']}（資料類別 {cond['data_category']}）。"
          f"流動配置：{cond['flow_arrangement']}。", "",
          table(["項目", "值"], [["設計熱量 Q", f"{num(b['heat_w'], 6)} W"], ["水流量", f"{num(b['water_flow_kg_s'], 4)} kg/s"],
                                ["進水／出水溫度", f"{num(b['water_inlet_c'], 5)}／{num(b['water_outlet_c'], 5)} °C（出水 = 進水 + Q/(ṁ·c_p)）"],
                                ["冷凝溫度", f"{num(b['condensing_c'], 4)} °C"], ["端點溫差 ΔT1／ΔT2", f"{num(b['delta_t1_k'], 4)}／{num(b['delta_t2_k'], 4)} K"],
                                ["ΔT_lm（重算）／轉錄", f"{num(b['lmtd_k'], 5)}／{num(b['lmtd_reported_k'], 4)} K"],
                                ["反推 UA = Q/ΔT_lm", f"{num(b['ua_w_k'], 5)} W/K（以轉錄 LMTD 計為 {num(b['ua_reported_basis_w_k'], 5)} W/K）"],
                                ["NTU", num(b["ntu"], 4)]]), "",
          table(["一致性檢查", "結果", "說明"], [[c["check"], "通過" if c["passed"] else "未通過", c["detail"]] for c in b["checks"]]), "",
          cond["comparison"], "",
          "### 9.2 板式蒸發器", "", study["evaporator"]["reason"], "",
          "### 9.3 流量相關 UA 修正", "", f"公式（若採用）：{study['flow_correction']['formula']}。", "",
          study["flow_correction"]["reason"] or "已採用。", "",
          *([study["flow_correction"]["illustrative_note"], ""] if study["flow_correction"].get("illustrative_note") else []),
          "取得以下資料後才可建立：", "",
          *[f"- {x}" for x in study["flow_correction"]["data_needed"]], "", "### 9.4 限制", "", *[f"- {x}" for x in study["limitations"]], ""]
    return L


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
