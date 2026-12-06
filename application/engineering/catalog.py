"""工程公式目錄的呈現資料（計算驗證分頁用）：公式、量綱檢查、SymPy 公式變形，以及各案例實際使用情形。

本模組只讀取 domain 的公式目錄與案例 Trace；公式變形由 SymPy 依同一條公式推導，不另寫公式。
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from typing import Any

from domain.engineering.formulas import CATALOG, catalog_by_id
from domain.engineering.trace import StepKind


def formula_rows() -> list[dict[str, Any]]:
    """公式目錄（全部公式）。

回傳：
    清單：ID、版本、名稱、純文字、LaTeX、結果與變數（名稱、單位、說明）、出處、假設、量綱檢查。"""
    rows = []
    for f in CATALOG:
        try:
            dims = f.dimension_check()
        except Exception as exc:  # noqa: BLE001 - 呈現檢查失敗本身
            dims = f"量綱檢查失敗：{exc}"
        rows.append({
            "formula_id": f.formula_id, "version": f.version, "title": f.title, "text": f.text, "latex": f.latex,
            "result": (f.result.name, f.result.unit, f.result.description),
            "variables": [(v.name, v.unit, v.description) for v in f.variables],
            "reference": f.reference, "assumptions": list(f.assumptions), "dimension_check": dims,
            "original_text": f.original_text,
        })
    return rows


@lru_cache(maxsize=128)
def formula_variants(formula_id: str) -> tuple[dict[str, Any], ...]:
    """以 SymPy 把公式改寫為每個變數的形式（按需計算並快取）。

參數：
    formula_id: 公式 ID。

回傳：
    每個變數一筆：變數、解（LaTeX）、定義域條件、是否唯一；無法解析求解時記錄原因。"""
    f = catalog_by_id()[formula_id]
    out = []
    for v in (f.result, *f.variables):
        try:
            solved = f.solve_for(v.name)
            out.append({"variable": v.name, "unit": v.unit, **solved, "error": ""})
        except Exception as exc:  # noqa: BLE001 - 隱式／超越方程式無封閉解
            out.append({"variable": v.name, "unit": v.unit, "solutions": [], "conditions": [], "unique": False,
                        "error": f"無封閉形式解（{type(exc).__name__}）"})
    return tuple(out)


def formula_usage(outcomes: Mapping[str, Any]) -> dict[str, list[tuple[str, str]]]:
    """公式在各案例 Trace 中的使用位置。

參數：
    outcomes: 案例 ID → CaseOutcome。

回傳：
    公式 ID → [(案例, 步驟 ID)]。"""
    usage: dict[str, list[tuple[str, str]]] = {}
    for cid, outcome in outcomes.items():
        for step in outcome.trace.steps:
            if step.kind is StepKind.FORMULA and step.formula_id:
                usage.setdefault(step.formula_id, []).append((cid, step.step_id))
    return usage
