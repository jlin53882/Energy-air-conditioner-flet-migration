"""參數修改前後比較報告（Markdown＋PDF）。只排版 application 產生的 Comparison，不做工程計算。"""

from __future__ import annotations

from domain.number_format import display_number, display_scientific

import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .pdf import markdown_to_pdf
from .writer import atomic_write


def _num(x: Any, digits: int = 5) -> str:
    if not isinstance(x, (int, float)) or isinstance(x, bool) or not math.isfinite(x):
        return "—"
    return display_number(x, f".{digits}g")


def _pct(x: Any) -> str:
    return "不適用" if not isinstance(x, (int, float)) or not math.isfinite(x) else f"{x:+.2f} %"


def _cell(text: Any) -> str:
    return display_scientific(str(text)).replace("|", "／").replace("\n", " ")


def comparison_markdown(cmp: Any, *, title: str = "參數修改前後比較") -> str:
    """比較結果轉 Markdown。

參數：
    cmp: application.engineering.comparison.Comparison。
    title: 標題。

回傳：
    Markdown 字串。"""
    lines = [f"# {title}", "",
             "> 本比較只使用已完成的模型結果；示範與類比參數下的數值變化不代表實機改善，也不是實機驗證。", "",
             f"狀態：{cmp.message}", "", "## 1. 比較基準", ""]
    lines += [f"- {k}：{v}" for k, v in cmp.baseline.items()] or ["- 尚未建立"]
    lines += ["", "## 2. 參數差異", ""]
    if cmp.parameters:
        lines += ["| 參數 | 符號 | 修改前 | 修改後 | 絕對變化 | 相對變化 | 單位 | 資料來源（前 → 後） | 影響案例與重算狀態 |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for p in cmp.parameters:
            lines.append("| " + " | ".join(_cell(x) for x in (
                f"{p['name']}（{p['parameter_id']}）", p["symbol"], _num(p["before"]), _num(p["after"]), _num(p["abs"], 4),
                _pct(p["rel_pct"]) if not p["note"] else p["note"], p["unit"], f"{p['source_before']} → {p['source_after']}",
                p["recompute"])) + " |")
    else:
        lines.append("與基準相比沒有參數變更。")
    lines += ["", "## 3. 工程結果差異", "",
              "比較等級：可直接比較／條件式比較（兩側都是探索情境）／比較受限／不可直接比較／最新結果尚未計算。", ""]
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in cmp.results:
        groups.setdefault(r["group"], []).append(r)
    for g, rows in groups.items():
        lines += [f"### {g}", "", "| 項目 | 修改前 | 修改後 | 絕對變化 | 相對變化 | 單位 | 比較是否成立 | 說明 |", "|---|---|---|---|---|---|---|---|"]
        for r in rows:
            before = r.get("before_text") if r.get("before_text") is not None else _num(r["before"])
            after = r.get("after_text") if r.get("after_text") is not None else _num(r["after"])
            lines.append("| " + " | ".join(_cell(x) for x in (r["label"], before, after, _num(r["abs"], 4), _pct(r["rel_pct"]),
                                                               r["unit"], r["level_label"], r["reason"])) + " |")
        lines.append("")
    lines += ["## 4. 工程解讀", ""]
    for it in cmp.interpretations:
        lines += [f"### {it.title}", "", it.summary, ""]
        for head, items in (("代表什麼", it.meaning), ("適用性", it.applicability), ("比較限制與問題", it.issues),
                            ("尚未確認", it.unconfirmed)):
            if items:
                lines += [f"**{head}**", "", *[f"- {x}" for x in items], ""]
    lines += ["## 5. 人工驗證", ""]
    lines += ([f"- 需要重新人工核對：{x}" for x in cmp.manual_recheck] if cmp.manual_recheck
              else ["- 沒有已核對、但因修改而過期的人工紀錄（目前人工核對紀錄若為 0 筆，所有項目仍待人工核對）。"])
    return "\n".join(lines) + "\n"


def write_comparison(cmp: Any, output_root: Path, *, make_pdf: bool = True) -> dict[str, str]:
    """寫出比較報告（原子寫入）。

參數：
    cmp: Comparison。
    output_root: 輸出根目錄。
    make_pdf: 是否同時產生 PDF。

回傳：
    {"markdown": 路徑, "pdf": 路徑（若有）}。"""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = output_root / f"comparison_{stamp}"
    folder.mkdir(parents=True, exist_ok=True)
    md = comparison_markdown(cmp)
    md_path = folder / "參數修改前後比較.md"
    atomic_write(md_path, md)
    out = {"markdown": str(md_path)}
    if make_pdf:
        pdf_path = folder / "參數修改前後比較.pdf"
        tmp = pdf_path.with_name(pdf_path.name + ".tmp")
        markdown_to_pdf(md, tmp, base_dir=folder, title="參數修改前後比較", work_dir=folder / ".formula_cache")
        os.replace(tmp, pdf_path)
        out["pdf"] = str(pdf_path)
    return out
