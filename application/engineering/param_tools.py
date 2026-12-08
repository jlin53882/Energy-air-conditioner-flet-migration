"""參數輸入檢查、範圍分類、影響預覽與搜尋（只讀 session，不計算模型）。

範圍分兩種：``bounds_basis`` 註明「物理」者是硬限制（超出即拒絕）；其餘上下限與工程假設的範圍是研究建議區間，
超出只提醒，不當成安全界線。
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .cases import CASE_DEPENDENCIES
from .comparison import delta
from .glossary import terms_for_parameter

HARD_MARK = "物理"


@dataclass(frozen=True)
class Range:
    """一組上下限（SI）。"""

    low: float | None
    high: float | None
    basis: str

    def contains(self, value: float) -> bool:
        """值是否在範圍內。

參數：
            value: SI 值。

回傳：
            布林。"""
        return (self.low is None or value >= self.low) and (self.high is None or value <= self.high)


def limits(session: Any, parameter_id: str) -> tuple[Range | None, list[Range]]:
    """(物理硬限制, 研究建議範圍)。取自專案預設參數（修改後的參數不帶上下限）與工程假設。

參數：
    session: 工程案例。
    parameter_id: 參數 ID。

回傳：
    tuple。"""
    hard: Range | None = None
    research: list[Range] = []
    for item in (session.original_parameter(parameter_id), session.parameter_index().get(parameter_id)):
        if item and (item.get("lower") is not None or item.get("upper") is not None):
            found = Range(item.get("lower"), item.get("upper"), str(item.get("bounds_basis") or ""))
            if HARD_MARK in found.basis:
                hard = found
            else:
                research.append(found)
            break
    for record in session.assumption_book.records.values():
        if list(record.parameter_ids) == [parameter_id] and record.range_low is not None and record.range_high is not None:
            research.append(Range(record.range_low, record.range_high, f"假設 {record.assumption_id}：{record.range_basis}"))
    return hard, research


def check_new_value(session: Any, parameter_id: str, value: float | None) -> list[str]:
    """檢查新值；回傳超出研究建議範圍的提醒。

參數：
    session: 工程案例。
    parameter_id: 參數 ID。
    value: SI 值或 None（未知）。

回傳：
    提醒清單。

引發：
    ValueError：不是有限數值，或超出物理硬限制。"""
    if value is None:
        return []
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError("數值必須是有限數字（不接受 NaN 或無限大）。")
    hard, research = limits(session, parameter_id)
    if hard is not None and not hard.contains(value):
        raise ValueError(f"超出物理限制 {hard.low}–{hard.high}（SI；{hard.basis}）。")
    return [f"超出研究建議範圍 {r.low}–{r.high}（SI；{r.basis}）。這不是安全界線，結果屬外推。" for r in research if not r.contains(value)]


def change_preview(before: float | None, after: float | None, *, temperature: bool = False) -> tuple[float | None, float | None, str]:
    """(差值, 百分比, 說明)；基準為 0 或未知時不算百分比，絕對溫度只算溫差。

參數：
    before: 目前值（SI）。
    after: 新值（SI）。
    temperature: 是否為絕對溫度。

回傳：
    tuple。"""
    return delta(before, after, temperature=temperature)


def impact(session: Any, parameter_id: str, value: float | None) -> tuple[list[str], list[str]]:
    """(正式套用會失效的有效案例, 其中依規劃器需要重算的案例)。

參數：
    session: 工程案例。
    parameter_id: 參數 ID。
    value: 新值（None = 改為未知）。

回傳：
    tuple。"""
    current = (session.parameter_index().get(parameter_id) or {}).get("si_value")
    affected = session.affected_by(parameter_id, presence_change=(value is None) != (current is None))
    return affected, [c for c in session.cases if c in affected]


def dependents(session: Any, parameter_id: str) -> tuple[str, ...]:
    """已有結果、且讀取此參數的案例（含下游；不論目前是否有效），依執行順序。

參數：
    session: 工程案例。
    parameter_id: 參數 ID。

回傳：
    tuple。"""
    hit: set[str] = set()
    for cid, upstream in CASE_DEPENDENCIES.items():
        outcome = session.outcomes.get(cid)
        local = any(p["parameter_id"] == parameter_id for p in session.cases.get(cid, {}).get("parameters", []))
        reads = outcome is not None and (parameter_id in outcome.accessed_parameters or parameter_id in outcome.presence_parameters)
        if local or reads or any(d in hit for d in upstream):
            hit.add(cid)
    return tuple(c for c in CASE_DEPENDENCIES if c in hit and c in session.outcomes)


# ------------------------------------------------------------ 搜尋
@dataclass(frozen=True)
class ParameterRow:
    """搜尋用的一列參數。"""

    parameter_id: str
    data: Mapping[str, Any]
    haystack: str

    @property
    def unknown(self) -> bool:
        """是否未知。

回傳：
            布林。"""
        return self.data.get("si_value") is None


def parameter_rows_for_search(session: Any) -> list[ParameterRow]:
    """全部參數（同一 ID 一列）與可搜尋文字：ID、名稱、符號、出處、相關術語中英文與符號。

參數：
    session: 工程案例。

回傳：
    清單。"""
    out: list[ParameterRow] = []
    seen: set[str] = set()
    for p in session.all_parameters():
        pid = str(p["parameter_id"])
        if pid in seen:
            continue
        seen.add(pid)
        words = [pid, str(p.get("name") or ""), str(p.get("symbol") or "")]
        for term in terms_for_parameter(pid):
            words += [term.zh, term.en, term.symbol]
        out.append(ParameterRow(pid, p, " ".join(words).casefold()))
    return out


def filter_parameters(rows: Iterable[ParameterRow], *, query: str = "", group: str = "all", source: str = "all",
                      unknown_only: bool = False) -> list[ParameterRow]:
    """依關鍵字（空白分隔需全部符合）、設備分類、來源與「只看未知」篩選。

參數：
    rows: ``parameter_rows_for_search`` 的結果。
    query: 關鍵字。
    group: 分類鍵（ID 片段；"all" 不限）。
    source: 來源代碼（"all" 不限）。
    unknown_only: 只看未知。

回傳：
    清單。"""
    words = query.casefold().split()
    return [r for r in rows
            if all(w in r.haystack for w in words)
            and (group == "all" or group.casefold() in r.parameter_id.casefold())
            and (source == "all" or r.data.get("source_type") == source)
            and (not unknown_only or r.unknown)]
