"""可收合區塊與收合卡片（說明區塊、分頁內的收合內容共用；展開狀態記在呼叫端的 ``open_sections``）。"""

from __future__ import annotations

from typing import Any

import flet as ft

from ...theme import TOKENS
from .widgets import safe_update, text


class Collapsible(ft.Column):
    """可收合區塊（預設收合，內容仍建立）；展開狀態記在呼叫端的 ``open_sections``，重建後保留。"""

    def __init__(self, title: str, *controls: ft.Control, section_key: str, open_sections: set[str],
                 icon: ft.IconData | None = None) -> None:
        """建立（預設收合，內容仍建立）。

參數：
            title: 標題。
            controls: 內容控制項。
            section_key: 展開狀態鍵（同一區塊在不同重建之間保持一致）。
            open_sections: 記住展開狀態的集合（呼叫端持有，重建後保留）。
            icon: 標題圖示（None = 不顯示）。

回傳：
            無。"""
        super().__init__(spacing=TOKENS.spacing_xs)
        self.section_key, self._open_sections = section_key, open_sections
        self.is_open = section_key in open_sections
        self._chevron = ft.Icon(ft.Icons.EXPAND_MORE if self.is_open else ft.Icons.CHEVRON_RIGHT, size=18, color=TOKENS.text_secondary)
        head = [ft.Icon(icon, size=18, color=TOKENS.primary)] if icon is not None else []
        self._body = ft.Column(list(controls), spacing=TOKENS.spacing_sm, visible=self.is_open)
        self._title_button = ft.TextButton(content=ft.Row([self._chevron, *head, text(title, weight=ft.FontWeight.W_600, selectable=False)],
                                                          spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                                           on_click=self._toggle)
        self.controls = [self._title_button, self._body]

    def _toggle(self, _e: Any) -> None:
        """展開／收合（只改 visible，並記住狀態）。

參數：
            _e: 點擊事件（未使用）。

回傳：
            無。"""
        self.is_open = not self.is_open
        if self.is_open:
            self._open_sections.add(self.section_key)
        else:
            self._open_sections.discard(self.section_key)
        self._body.visible = self.is_open
        self._chevron.icon = ft.Icons.EXPAND_MORE if self.is_open else ft.Icons.CHEVRON_RIGHT
        safe_update(self)


def collapsible_card(title: str, *controls: ft.Control, section_key: str, open_sections: set[str],
                     icon: ft.IconData | None = None) -> ft.Container:
    """收合卡片（預設收合）：外框與背景同說明區塊。

參數：
    title: 標題。
    controls: 內容控制項。
    section_key: 展開狀態鍵。
    open_sections: 記住展開狀態的集合。
    icon: 標題圖示。

回傳：
    ft.Container。"""
    return ft.Container(Collapsible(title, *controls, section_key=section_key, open_sections=open_sections, icon=icon),
                        padding=TOKENS.spacing_sm, bgcolor=TOKENS.surface, border=ft.Border.all(1, TOKENS.border),
                        border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
