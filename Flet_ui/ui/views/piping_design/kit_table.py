"""樣稿表格與小元件：表格（表頭 12px 灰、儲存格 13px 等寬、列底線）、徽章、狀態點膠囊鈕、圖例。"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import flet as ft

from . import spec as ds
from .kit import W5, box, rich, txt
from .spec import C


def badge(label: str, ghost: bool = False) -> ft.Control:
    """徽章：最小寬 24、高 20、膠囊；ghost＝無底灰邊。"""
    return ft.Container(txt(label, 11, C.mu if ghost else C.sf, W5, mono=True), width=24 if len(label) < 3 else None,
                        alignment=ft.Alignment.CENTER if len(label) < 3 else None,
                        padding=ft.Padding.symmetric(horizontal=0 if len(label) < 3 else 6, vertical=2), bgcolor=None if ghost else C.ink,
                        border=ft.Border.all(1, C.bd2) if ghost else None, border_radius=ft.BorderRadius.all(999))


@dataclass(frozen=True)
class Col:
    """欄：標題、權重、是否靠左（文字欄）。"""

    title: str
    flex: float = 1
    left: bool = False


def table(cols: Sequence[Col], rows: Sequence[Sequence[str | ft.Control]], on: set[int] | None = None,
          dim: set[int] | None = None, on_row: Callable[[int], None] | None = None) -> ft.Control:
    """表格：``on`` 為標亮列（prs 底）、``dim`` 為淡色列；數字欄靠右等寬，文字欄靠左 Noto Sans TC。"""
    def cell(col: Col, value: str | ft.Control, header: bool = False, muted: bool = False) -> ft.Control:
        align = ft.Alignment.CENTER_LEFT if col.left else ft.Alignment.CENTER_RIGHT
        if isinstance(value, ft.Control):
            inner = value
        elif header:
            inner = txt(value, ds.TABLE_HEAD, C.mu, W5, no_wrap=True)
        elif col.left:
            inner = rich(value, ds.TABLE, C.mu if muted else C.ink)
        else:
            inner = txt("—" if value == "N/A" else value, ds.TABLE, C.mu if muted else C.ink, mono=True, no_wrap=True)
        return ft.Container(inner, expand=max(1, round(col.flex * 10)), alignment=align,
                            padding=ft.Padding.symmetric(vertical=6 if header else 7, horizontal=10))

    out: list[ft.Control] = [ft.Container(ft.Row([cell(c, c.title, True) for c in cols], spacing=0),
                                          border=ft.Border.only(bottom=ft.BorderSide(1, C.bd2)))]
    for index, row in enumerate(rows):
        selected, muted = index in (on or set()), index in (dim or set())
        line = ft.Container(ft.Row([cell(c, v, muted=muted) for c, v in zip(cols, row, strict=True)], spacing=0),
                            bgcolor=C.prs if selected else None,
                            border=None if index == len(rows) - 1 else ft.Border.only(bottom=ft.BorderSide(1, C.bd)),
                            on_click=(lambda _e, i=index: on_row(i)) if on_row else None)
        out.append(line)
    return ft.Column(out, spacing=0)


def pill(label: str, selected: bool, on_click: Callable) -> ft.Control:
    """狀態點膠囊鈕（min-width 34、高 26、等寬 12px）；選取＝深色底。"""
    return ft.Container(txt(label, 12, C.sf if selected else C.ink2, W5, mono=True),
                        padding=ft.Padding.symmetric(horizontal=9, vertical=4),
                        bgcolor=C.ink if selected else C.sf, border=ft.Border.all(1, C.ink if selected else C.bd2),
                        border_radius=ft.BorderRadius.all(999), on_click=on_click)


def legend_item(label: str, color: str, style: str = "solid") -> ft.Control:
    """圖例項：18×3 色線（solid／dashed／dotted）＋說明 12px ink2。"""
    dash = {"solid": [18], "dashed": [5, 3, 5], "dotted": [2, 3, 2, 3, 2, 3, 2]}[style]
    segs = [ft.Container(width=w, height=3, bgcolor=color if i % 2 == 0 else None) for i, w in enumerate(dash)]
    return ft.Row([ft.Row(segs, spacing=0, tight=True), txt(label, 12, C.ink2)], spacing=5, tight=True,
                  vertical_alignment=ft.CrossAxisAlignment.CENTER)


def sub_card(content: ft.Control) -> ft.Control:
    """sf2 底、8px 圓角、內距 9/12 的小卡（進出口卡）。"""
    return box(content, C.sf2, radius=8, pad=(9, 12), expand=True)


def scroll_table(cols, rows, width, minimum, **kwargs):
    """Keep numeric cells readable when the available width shrinks."""
    grid = table(cols, rows, **kwargs)
    if width >= minimum:
        return grid
    return ft.Row([ft.Container(grid, width=minimum)], scroll=ft.ScrollMode.AUTO)
