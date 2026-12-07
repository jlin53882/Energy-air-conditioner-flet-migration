"""參數試算的差異列與輸入解析（純函式，不匯入 Flet）：修改後數值的待重算規則、變化欄格式與限制原因。"""

from __future__ import annotations

import math
from typing import Any

from .presentation import fmt

PENDING = "待重算"
DIFF_NOTE = "數值增加不代表實機改善。"


def parse_number(raw: str) -> float:
    """解析輸入的數值（必須是有限數字）。

參數：
    raw: 輸入文字（已去除前後空白且非空）。

回傳：
    浮點數。

引發：
    ValueError：不是數字，或不是有限值。"""
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"「{raw}」不是數字") from None
    if not math.isfinite(value):
        raise ValueError("數值必須是有限數字")
    return value


def _change(row: dict[str, Any]) -> str:
    """差異表的「變化」欄：相對變化（%）；絕對溫度只有溫差（K）；不可比較時 —。

參數：
    row: 比較列（comparison.result_rows 的一列）。

回傳：
    字串。"""
    if row.get("rel_pct") is not None:
        return f"{row['rel_pct']:+.2f} %"
    if row.get("abs") is not None:
        unit = "K" if row.get("unit") == "°C" else str(row.get("unit", ""))
        return f"{row['abs']:+.3g} {unit}".rstrip()
    return "—"


def diff_rows(cmp: Any, variant: str) -> list[list[str]]:
    """差異表列：項目（附單位）、基準、修改後、變化、比較是否成立。待重算的列「修改後」顯示待重算，不顯示舊值。

參數：
    cmp: Comparison。
    variant: 變體 ID。

回傳：
    列清單（已格式化字串）。"""
    rows = []
    for r in cmp.summary_rows(variant):
        before = r["before_text"] if r.get("before_text") is not None else fmt(r["before"], 5)
        if r["level"] == "pending":
            after = PENDING
        else:
            after = r["after_text"] if r.get("after_text") is not None else fmt(r["after"], 5)
        unit = r.get("unit")
        label = f"{r['label']}（{unit}）" if unit not in (None, "", "—", "1") else r["label"]
        rows.append([label, before, after, _change(r), r["level_label"]])
    return rows


def limit_reasons(cmp: Any, variant: str) -> list[str]:
    """差異表中非「可直接比較」列的限制原因（去重，保留順序）。

參數：
    cmp: Comparison。
    variant: 變體 ID。

回傳：
    原因字串清單。"""
    out: list[str] = []
    for r in cmp.summary_rows(variant):
        if r["level"] != "direct" and r.get("reason") and r["reason"] not in out:
            out.append(r["reason"])
    return out
