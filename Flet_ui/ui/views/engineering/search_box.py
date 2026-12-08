"""即時搜尋欄：停止輸入 200 ms 後才套用，且只更新結果區（輸入欄本身不重建，不打斷中文輸入法組字）。"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import flet as ft

from ...theme import style_text_field

DEBOUNCE_S = 0.2


class SearchBox:
    """保留同一個 ``TextField`` 的搜尋欄；分頁重建時重複使用 ``field``。"""

    def __init__(self, label: str, on_query: Callable[[str], None], *, hint: str = "", value: str = "") -> None:
        """建立。

參數：
            label: 欄位標籤。
            on_query: 套用關鍵字（只更新結果區，不要重建整個分頁）。
            hint: 提示文字。
            value: 初值。

回傳：
            無。"""
        self.on_query = on_query
        self.applied = value
        self._token = 0
        self.field = style_text_field(ft.TextField(label=label, hint_text=hint, value=value, dense=True, on_change=self._changed,
                                                   on_submit=lambda _e: self.apply()), dense=True)

    def _changed(self, _event: object) -> None:
        """輸入中：排定延遲套用（較新的輸入會取消較舊的排定）。"""
        self._token += 1
        token = self._token
        try:
            page = self.field.page
        except RuntimeError:  # 尚未掛載（測試）
            page = None
        if page is None or not hasattr(page, "run_task"):
            self.apply()
            return

        async def later() -> None:
            await asyncio.sleep(DEBOUNCE_S)
            if token == self._token:
                self.apply()

        page.run_task(later)

    def apply(self) -> None:
        """立即套用目前文字。

回傳：
            無。"""
        value = self.field.value or ""
        if value != self.applied:
            self.applied = value
            self.on_query(value)

    def clear(self) -> None:
        """清除關鍵字。

回傳：
            無。"""
        self._token += 1
        self.field.value = ""
        self.apply()
