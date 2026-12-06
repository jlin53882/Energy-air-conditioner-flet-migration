"""WP6 敏感度分析：單參數掃描、基準比較與少量多參數組合。

- 每個掃描點都重新求解（指定設計點與共同運轉點分開掃描，由呼叫端提供 ``evaluate``）；
- 掃描範圍必須附依據；沒有依據時標為「研究掃描區間」，不是信賴區間；
- 失敗點保留失敗原因，不以 0 填補、不默默丟棄；
- 排序依各參數造成的指標最大相對變化（只在同一模式、同一電力邊界下比較）。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class ScanVariable(Generic[T]):
    """掃描變數。"""

    key: str
    label: str
    unit: str
    base_value: float
    values: tuple[float, ...]
    basis: str
    apply: Callable[[T, float], T]
    range_kind: str = "研究掃描區間（無統計分布依據，非信賴區間）"


@dataclass(frozen=True)
class ScanPoint:
    """一個掃描點結果。"""

    variable: str
    value: float
    success: bool
    metrics: dict[str, float | None]
    reason: str = ""


@dataclass
class SensitivityResult:
    """敏感度結果。"""

    mode: str
    base_metrics: dict[str, float | None]
    points: list[ScanPoint] = field(default_factory=list)
    combinations: list[dict[str, Any]] = field(default_factory=list)
    ranking: list[dict[str, Any]] = field(default_factory=list)
    variables: list[dict[str, Any]] = field(default_factory=list)


def run_sensitivity(mode: str, base: T, variables: Sequence[ScanVariable[T]],
                    evaluate: Callable[[T], dict[str, float | None]], *, rank_metric: str,
                    combinations: Sequence[tuple[str, dict[str, float]]] = ()) -> SensitivityResult:
    """執行掃描。

參數：
    mode: 模式說明（例如「共同運轉點」「指定設計點」）。
    base: 基準輸入物件。
    variables: 掃描變數。
    evaluate: 輸入 → 指標（失敗時引發 ValueError/RuntimeError，或回傳含 ``_success: 0`` 與 ``_reason`` 的 dict）。
    rank_metric: 排序用指標鍵。
    combinations: (名稱, {變數鍵: 值}) 多參數組合。

回傳：
    SensitivityResult。

引發：
    RuntimeError：基準點本身求解失敗時（無法比較）。"""
    base_ok, base_metrics, base_reason = _safe(evaluate, base)
    if not base_ok:
        raise RuntimeError(f"敏感度基準點求解失敗：{base_reason}")
    result = SensitivityResult(mode, base_metrics)
    by_key = {v.key: v for v in variables}
    for var in variables:
        result.variables.append({"key": var.key, "label": var.label, "unit": var.unit, "base": var.base_value,
                                 "values": list(var.values), "basis": var.basis, "range_kind": var.range_kind})
        for value in var.values:
            ok, metrics, reason = _safe(evaluate, var.apply(base, value))
            result.points.append(ScanPoint(var.key, value, ok, metrics, reason))
    for name, settings in combinations:
        obj = base
        for key, value in settings.items():
            obj = by_key[key].apply(obj, value)
        ok, metrics, reason = _safe(evaluate, obj)
        result.combinations.append({"name": name, "settings": dict(settings), "success": ok, "metrics": metrics, "reason": reason})
    base_value = base_metrics.get(rank_metric)
    for var in variables:
        pts = [p for p in result.points if p.variable == var.key]
        valid = [p.metrics.get(rank_metric) for p in pts if p.success and p.metrics.get(rank_metric) is not None]
        failed = [p for p in pts if not p.success]
        if base_value and valid:
            spread = max(abs(v - base_value) for v in valid) / abs(base_value)  # type: ignore[operator]
            low, high = min(valid), max(valid)  # type: ignore[type-var]
        else:
            spread, low, high = None, None, None
        result.ranking.append({"key": var.key, "label": var.label, "metric": rank_metric, "max_relative_change": spread,
                               "min": low, "max": high, "valid_points": len(valid), "failed_points": len(failed)})
    result.ranking.sort(key=lambda r: -(r["max_relative_change"] or -1))
    return result


def _safe(evaluate: Callable[[Any], dict[str, float | None]], obj: Any) -> tuple[bool, dict[str, float | None], str]:
    """執行一點，捕捉求解失敗。"""
    try:
        metrics = evaluate(obj)
    except (ValueError, RuntimeError, ArithmeticError) as exc:
        return False, {}, str(exc)
    if metrics.get("_success", 1.0) == 0.0:
        reason = str(metrics.pop("_reason", "未通過驗收"))
        metrics.pop("_success", None)
        return False, metrics, reason
    metrics.pop("_success", None)
    metrics.pop("_reason", None)
    for key, value in metrics.items():
        if value is not None and isinstance(value, float) and not math.isfinite(value):
            return False, metrics, f"指標 {key} 非有限值"
    return True, metrics, ""
