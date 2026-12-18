"""工程驗證頁的顯示資料：誤差對數尺位置、驗算值顯示、歷史證據「項目 × 類別」對照表。

只做排版用的資料整理（不呼叫模型、不改任何數值）；位置皆為 0～1 的相對值，UI 乘上自己的像素寬度。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .plain import plain_number
from .presentation import Fmt
from .verification import HISTORICAL, Check

LOG_LOW_EXPONENT = -16
LOG_SPAN = 16.0
"""對數尺涵蓋 10⁻¹⁶（機器精度）到 1（100%）。"""
CATEGORY_ORDER = ("textbook", "self_derived", "model", "mixed")


def log_position(value: float) -> float:
    """誤差在對數尺上的位置（0～1）。"""
    return min(1.0, max(0.0, (math.log10(max(value, 1e-17)) - LOG_LOW_EXPONENT) / LOG_SPAN))


def log_marker(error: float, tolerance: float) -> tuple[float, float, bool]:
    """誤差對容許值的對數尺：(容許位置, 誤差位置, 是否在容許內)。"""
    return log_position(tolerance), log_position(error), error <= tolerance


def check_group(check: Check) -> str:
    """獨立驗算項目所屬群組（循環／管路）。"""
    return "管路" if "壓降" in check.name else "循環"


def check_values(check: Check, fmt: Fmt) -> tuple[str, str]:
    """(研究值, 獨立值) 的顯示文字：壓力用 kPa、質量流率用 g/s，不再顯示過長的 Pa／kg/s。"""
    def one(value: float) -> str:
        if check.unit == "Pa":
            return fmt.pressure_difference(value, 6)
        if check.unit == "kg/s":
            return fmt.mass_flow(value)
        return plain_number(value, 7)

    return one(check.actual), one(check.expected)


@dataclass(frozen=True)
class HistoryRow:
    """歷史證據對照表的一列；``cells`` 依 ``CATEGORY_ORDER`` 排列（沒有的為 None）。"""

    case: str
    item: str
    unit: str
    cells: tuple[str | None, ...]
    sources: tuple[str, ...]
    extras: tuple[str, ...]


def history_matrix() -> list[HistoryRow]:
    """把歷史證據整理成「項目 × 類別」：同一項目的教材印刷、自行推算、本工具模型、混搭並排。"""
    order: list[tuple[str, str]] = []
    values: dict[tuple[str, str], dict[str, tuple[str, str]]] = {}
    units: dict[tuple[str, str], str] = {}
    extras: dict[tuple[str, str], list[str]] = {}
    for e in HISTORICAL:
        base, _, tail = e.item.partition("（")
        tail = tail.rstrip("）")
        key = (e.case, base)
        if key not in order:
            order.append(key)
        units[key] = e.unit
        if e.category == "model" and tail not in ("模型", "純模型"):  # 粗糙度敏感度等附帶值
            extras.setdefault(key, []).append(f"{tail} {plain_number(e.value, 6)}")
            continue
        values.setdefault(key, {})[e.category] = (f"{plain_number(e.value, 6)}", e.source)
    rows = []
    for key in order:
        got = values.get(key, {})
        rows.append(HistoryRow(key[0], key[1], units[key], tuple(got[c][0] if c in got else None for c in CATEGORY_ORDER),
                               tuple(got[c][1] if c in got else "" for c in CATEGORY_ORDER), tuple(extras.get(key, ()))))
    return rows


def check_summary(checks: list[Check]) -> tuple[int, int, float, int]:
    """(通過項數, 總項數, 最大相對誤差, 距離容許值至少差幾個數量級)。"""
    passed = sum(1 for c in checks if c.passed)
    worst = max(c.error for c in checks)
    orders = min(math.floor(math.log10(c.tolerance / max(c.error, 1e-17))) for c in checks)
    return passed, len(checks), worst, orders
