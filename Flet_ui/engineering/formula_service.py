"""公式圖服務的組合根：各工程 UI 共用同一個快取服務（繪圖實作在此注入）。"""

from __future__ import annotations

from application.engineering.formula_image import FormulaImageService

_SERVICE: FormulaImageService | None = None


def formula_service() -> FormulaImageService:
    """取得行程內共用的公式圖服務。

回傳：
    FormulaImageService（第一次呼叫時建立）。"""
    global _SERVICE
    if _SERVICE is None:
        from infrastructure.engineering_reports.figures import MatplotlibFormulaProvider

        _SERVICE = FormulaImageService(MatplotlibFormulaProvider())
    return _SERVICE
