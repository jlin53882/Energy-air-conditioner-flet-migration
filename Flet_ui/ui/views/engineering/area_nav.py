"""工程建模與驗證頁的任務區導覽：任務區定義（AREAS）、導覽列與子分頁列的控制項，以及狀態列／導覽列的排版。

任務區只決定導覽列的分組與子分頁列；分頁本身的建立與切換仍由 :mod:`workspace_view` 負責。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import flet as ft

from ...theme import TOKENS, chip_button_style
from .widgets import text

# 五個任務區：(區鍵, 區名稱, 區內分頁鍵)；區內分頁只有一頁時不顯示子分頁列
AREAS = (("overview", "總覽", ("overview",)), ("params", "參數試算", ("whatif", "parameters")),
         ("system", "系統細節", ("equipment", "piping", "charge", "steady")), ("verify", "驗證", ("verification",)),
         ("research", "研究與報告", ("analysis",)))
AREA_OF_TAB = {tab: area for area, _label, tabs in AREAS for tab in tabs}


def area_tabs(area: str) -> tuple[str, ...]:
    """任務區內的分頁鍵。

參數：
    area: 區鍵。

回傳：
    分頁鍵元組。"""
    return next(tabs for key, _label, tabs in AREAS if key == area)


def group(*items: ft.Control) -> ft.Row:
    """靠左的一組控制項（不含 expand，可放在自動換行的 Row 內）。

參數：
    items: 控制項。

回傳：
    ft.Row。"""
    return ft.Row(list(items), tight=True, spacing=TOKENS.spacing_sm, vertical_alignment=ft.CrossAxisAlignment.CENTER)


def bar(left: ft.Control, right: ft.Control) -> ft.Row:
    """左右兩組分開的列（SPACE_BETWEEN；自動換行時不需要 expand 佔位）。

參數：
    left: 左側控制項。
    right: 右側控制項。

回傳：
    ft.Row。"""
    return ft.Row([left, right], wrap=True, alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                  vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=TOKENS.spacing_sm)


def area_controls(current_area: str, is_stale: Callable[[str], bool], on_click: Callable[[str], None]) -> list[ft.Control]:
    """導覽列：五個任務區（文字按鈕；選中者以主色粗體與底線標示；區內失效時加「 ⚠」）。

參數：
    current_area: 目前任務區鍵。
    is_stale: 分頁鍵 → 依賴的結果是否失效。
    on_click: 任務區鍵 → 切換事件。

回傳：
    控制項清單。"""
    out: list[ft.Control] = []
    for area, label, tabs in AREAS:
        stale = any(is_stale(t) for t in tabs)
        selected = area == current_area
        out.append(ft.Container(
            content=text(label + (" ⚠" if stale else ""), size=TOKENS.body, selectable=False,
                         weight=ft.FontWeight.W_700 if selected else ft.FontWeight.W_400,
                         color=TOKENS.primary if selected else TOKENS.text_secondary),
            padding=ft.Padding.symmetric(horizontal=TOKENS.spacing_sm, vertical=6),
            border=ft.Border.only(bottom=ft.BorderSide(2, TOKENS.primary if selected else ft.Colors.TRANSPARENT)),
            tooltip="區內有失效結果" if stale else None,
            on_click=lambda _e, a=area: on_click(a), ink=True))
    return out


def subtab_controls(items: Sequence[tuple[str, str, ft.IconData]], current: str, is_stale: Callable[[str], bool],
                    on_click: Callable[[str], None]) -> list[ft.Control]:
    """子分頁膠囊列（目前區內的分頁；標示依賴案例是否有失效結果）。

參數：
    items: (分頁鍵, 標題, 圖示) 清單。
    current: 目前分頁鍵。
    is_stale: 分頁鍵 → 依賴的結果是否失效。
    on_click: 分頁鍵 → 切換事件。

回傳：
    控制項清單。"""
    out: list[ft.Control] = []
    for key, title, icon in items:
        stale = is_stale(key)
        out.append(ft.Button(content=title + (" ⚠" if stale else ""), icon=icon, style=chip_button_style(key == current),
                             on_click=lambda _e, k=key: on_click(k), tooltip="依賴的結果已失效" if stale else None))
    return out
