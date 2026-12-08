"""依實際內容寬度（不是螢幕解析度）決定單欄或雙欄。

寬度由主頁面以 ``on_size_change`` 回報內容區大小。斷點 900 px：側欄收合後 1280 與 1366 的視窗仍有足夠寬度並排
參數表單與比較表；再窄時兩欄的表格都需要水平捲動，改為單欄。
"""

from __future__ import annotations

from dataclasses import dataclass

import flet as ft

from ...theme import TOKENS

NARROW_BELOW = 900


@dataclass
class Viewport:
    """工程頁內容區寬度（0 表示尚未回報，視為寬版）。"""

    width: float = 0.0

    @property
    def narrow(self) -> bool:
        """是否使用單欄。

回傳：
            布林。"""
        return 0 < self.width < NARROW_BELOW


def columns(viewport: Viewport, left: ft.Control, right: ft.Control, *, flex: tuple[int, int] = (2, 3)) -> ft.Control:
    """寬版並排（依 ``flex`` 分配寬度），窄版上下排列。

參數：
    viewport: 內容區。
    left: 左欄（窄版在上）。
    right: 右欄。
    flex: 寬度比例。

回傳：
    控制項。"""
    if viewport.narrow:
        return ft.Column([left, right], spacing=TOKENS.spacing_md, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
    return ft.Row([ft.Container(left, expand=flex[0]), ft.Container(right, expand=flex[1])], spacing=TOKENS.spacing_md,
                  vertical_alignment=ft.CrossAxisAlignment.START)
