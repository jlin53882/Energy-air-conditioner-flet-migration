"""公式圖的共用介面（application 層）：公式條目、樣式、圖片提供者協定與快取服務。

各 UI（手算表、驗證頁、日後的 trace／explain）只透過 :class:`FormulaImageService` 取圖；繪圖實作由組合根注入
（infrastructure 的 ``figures``），本模組不匯入 Matplotlib。

公式一律以 LaTeX 子集描述（Matplotlib mathtext 可畫的範圍）：括號用 ``\\left( \\right)``，不用 ``\\big``；
中文下標寫成 ``\\text{直管}``。畫不出來時顯示 ``FormulaItem.text_fallback``。
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Protocol

STYLE_VERSION = "fm2"
"""公式圖樣式版本。快取鍵（記憶體）與 PDF 公式圖檔名共用；改字型、字級或版面時只需改這一處。"""

CACHE_LIMIT = 256


@dataclass(frozen=True)
class FormulaStyle:
    """公式圖樣式。

    屬性：
        fontsize: 字級（pt）。
        transparent: 透明背景＋黑字（UI 可用 ``Image.color`` 著色）；False 為白底（PDF、驗證頁、步驟導覽）。
        dpi: 輸出解析度；UI 以 ``96 / dpi`` 換算顯示尺寸。
    """

    fontsize: int = 15
    transparent: bool = False
    dpi: int = 150


DEFAULT_STYLE = FormulaStyle()
UI_STYLE = FormulaStyle(transparent=True)


@dataclass(frozen=True)
class FormulaItem:
    """一條要顯示的公式。

    屬性：
        id: 穩定識別（例如 ``manual.r32.07``）。
        latex: LaTeX 子集；空字串表示本來就是文字（直接顯示 text_fallback）。
        text_fallback: 純文字公式，畫不出來時使用。
        source: 來源說明（教學寫法、手算表、教材…）。
    """

    id: str
    latex: str
    text_fallback: str
    source: str = ""


class FormulaImageProvider(Protocol):
    """公式圖提供者（由 infrastructure 實作）。"""

    def image(self, latex: str, style: FormulaStyle) -> bytes | None:
        """把 LaTeX 畫成 PNG；畫不出來回傳 None。

參數：
    latex: LaTeX（不含 ``$``）。
    style: 樣式。

回傳：
    PNG bytes 或 None。"""
        ...


class FormulaImageService:
    """公式圖快取：相同樣式版本＋LaTeX＋樣式只畫一次（含失敗結果）。"""

    def __init__(self, provider: FormulaImageProvider | None) -> None:
        """建立。

參數：
    provider: 繪圖實作；None 時一律回傳 None（UI 退回文字）。

回傳：
    無。"""
        self._provider = provider
        self._cache: OrderedDict[tuple[str, str, FormulaStyle], bytes | None] = OrderedDict()
        self._lock = threading.RLock()
        self.render_count = 0

    def image(self, latex: str, style: FormulaStyle = DEFAULT_STYLE) -> bytes | None:
        """取得公式圖。

參數：
    latex: LaTeX。
    style: 樣式。

回傳：
    PNG bytes；沒有提供者、LaTeX 為空或畫不出來時 None。"""
        if self._provider is None or not latex.strip():
            return None
        key = (STYLE_VERSION, latex, style)
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
            self.render_count += 1
            try:
                data = self._provider.image(latex, style)
            except Exception:  # noqa: BLE001 - 繪圖失敗一律退回文字公式，不中斷畫面
                data = None
            self._cache[key] = data
            while len(self._cache) > CACHE_LIMIT:
                self._cache.popitem(last=False)
            return data

    def item_image(self, item: FormulaItem, style: FormulaStyle = DEFAULT_STYLE) -> bytes | None:
        """取得公式條目的圖。

參數：
    item: 公式條目。
    style: 樣式。

回傳：
    PNG bytes 或 None。"""
        return self.image(item.latex, style)
