"""樣稿元件（Flet 原生）：外框、狀態小標籤、卡片、按鈕組、KPI、欄位、標籤、說明行；數值取自 :mod:`spec`。

六個分頁只用這裡的元件，不使用 Flet 預設 Material 外觀。下標（``<sub>``）以縮小並下移的 Text 組成。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

import flet as ft

from domain.number_format import display_scientific

from . import spec as ds
from .spec import C

W4, W5, W7 = ft.FontWeight.W_400, ft.FontWeight.W_500, ft.FontWeight.W_700
_SUB = re.compile(r"<sub>(.*?)</sub>")


def txt(value: str, size: float = ds.BODY, color: str = C.ink, weight: ft.FontWeight = W4, mono: bool = False,
        height: float | None = None, align: ft.TextAlign | None = None, selectable: bool = False,
        no_wrap: bool = False) -> ft.Text:
    """單一文字（中文 Noto Sans TC、數字 IBM Plex Mono）。"""
    return ft.Text(display_scientific(value), size=size, color=color, weight=weight, font_family=ds.MONO if mono else ds.SANS,
                   text_align=align, selectable=selectable, no_wrap=no_wrap,
                   style=ft.TextStyle(height=height) if height is not None else None)


_SUB_RX = re.compile(r"([A-Za-z\u0394\u03b7\u03c1\u03bc\u1e41\u03b5]+)_(\{([^}]+)\}|[A-Za-z0-9]+)|"
                     r"([A-Za-z\u0394\u03b7\u03c1\u1e41])([\u2080-\u2089]+)")
_DIGITS = "\u2080\u2081\u2082\u2083\u2084\u2085\u2086\u2087\u2088\u2089"


def subs(value: str) -> str:
    """純文字下標（``X_e``、``X_{in}``、``h₄``）轉成 ``<sub>``（樣稿 ``H.subs`` 的做法）。"""
    def repl(m: re.Match) -> str:
        if m.group(1):
            return f"{m.group(1)}<sub>{m.group(3) or m.group(2)}</sub>"
        return m.group(4) + "<sub>" + "".join(str(_DIGITS.index(c)) for c in m.group(5)) + "</sub>"

    return _SUB_RX.sub(repl, value)


def rich(value: str, size: float = ds.BODY, color: str = C.ink, weight: ft.FontWeight = W4, mono: bool = False,
         sub_mono: bool = False) -> ft.Control:
    """含下標的文字：真下標（縮小並下移）；沒有下標時為單一 Text，長句可換行（逐小段排進可換行的列）。"""
    value = subs(display_scientific(value))
    if "<sub>" not in value:
        return txt(value, size, color, weight, mono)
    parts: list[ft.Control] = []
    last = 0

    def plain(chunk: str) -> None:
        step = 4 if len(value) > 16 else len(chunk) or 1
        for k in range(0, len(chunk), step):
            parts.append(txt(chunk[k:k + step], size, color, weight, mono))

    for m in _SUB.finditer(value):
        if m.start() > last:
            plain(value[last:m.start()])
        parts.append(ft.Container(txt(m.group(1), size * 0.72, color, weight, sub_mono), offset=ft.Offset(0, 0.28)))
        last = m.end()
    if last < len(value):
        plain(value[last:])
    return ft.Row(parts, spacing=0, run_spacing=0, tight=True, wrap=len(value) > 16,
                  vertical_alignment=ft.CrossAxisAlignment.CENTER)


def num(value: str, unit: str = "", size: float = ds.BODY, color: str = C.ink, weight: ft.FontWeight = W4,
        unit_color: str = C.mu) -> ft.Control:
    """數值（等寬）＋單位（0.82em、灰、左距 3）。"""
    parts: list[ft.Control] = [txt(value, size, color, weight, mono=True)]
    if unit:
        parts.append(ft.Container(txt(unit, size * ds.UNIT_SCALE, unit_color), margin=ft.Margin.only(left=3)))
    return ft.Row(parts, spacing=0, tight=True, vertical_alignment=ft.CrossAxisAlignment.END)


_NUM_RX = re.compile(r"([+\u2212-]?\d+(?:[./]\d+)*)")


def trim_number(value: str) -> str:
    """去掉小數尾端的零（``15.00`` → ``15``、``10.50`` → ``10.5``）；整數與分數不動。"""
    return re.sub(r"(\d+\.\d*?)0+(?=\D|$)", lambda m: m.group(1).rstrip("."), value)


def mixed(value: str, size: float = ds.BODY, color: str = C.ink, weight: ft.FontWeight = W5) -> ft.Control:
    """數字用等寬、其餘用 Noto Sans TC（樣稿把數值包成 ``.m``）。"""
    parts: list[ft.Control] = []
    for piece in _NUM_RX.split(trim_number(display_scientific(value))):
        if not piece:
            continue
        numeric = bool(_NUM_RX.fullmatch(piece))
        parts.append(txt(piece, size, color, weight if numeric else W4, mono=numeric))
    return ft.Row(parts, spacing=0, tight=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)


def border(color: str = C.bd, width: float = 1) -> ft.Border:
    return ft.Border.all(width, color)


def box(content: ft.Control | None, bg: str | None = None, bd: str | None = None, radius: float = ds.CARD_RADIUS,
        pad: tuple[float, float] | float | None = None, width: float | None = None, height: float | None = None,
        expand: bool | int | None = None, bd_width: float = 1, on_click: Callable | None = None, margin=None,
        tooltip: str | None = None, alignment=None) -> ft.Container:
    """通用盒子：底色、邊框、圓角、內距（上下, 左右）。"""
    padding = ft.Padding.symmetric(vertical=pad[0], horizontal=pad[1]) if isinstance(pad, tuple) else pad
    return ft.Container(content, bgcolor=bg, border=border(bd, bd_width) if bd else None,
                        border_radius=ft.BorderRadius.all(radius), padding=padding, width=width, height=height,
                        expand=expand, on_click=on_click, margin=margin, tooltip=tooltip, alignment=alignment)


def chip(label: str, kind: str = "", dot: bool = False) -> ft.Control:
    """狀態小標籤（膠囊；kind: w／ok／er／pr／空白）。"""
    bg, fg, bd = {"w": (C.was, C.wa, None), "ok": (C.oks, C.ok, None), "er": (C.ers, C.er, None),
                  "pr": (C.prs, C.pr, None), "": (C.sf2, C.ink2, C.bd)}[kind]
    row: list[ft.Control] = []
    if dot:
        row.append(ft.Container(width=7, height=7, border_radius=ft.BorderRadius.all(4), bgcolor=fg))
    row.append(txt(label, ds.CHIP, fg, no_wrap=True))
    return box(ft.Row(row, spacing=5, tight=True, vertical_alignment=ft.CrossAxisAlignment.CENTER), bg, bd,
               radius=999, pad=(2, 10))


def tag(label: str, kind: str = "") -> ft.Control:
    """小標籤（4px 圓角；kind: ok／w／er／lo／pr／hi）。"""
    bg, fg = {"ok": (C.oks, C.ok), "w": (C.was, C.wa), "er": (C.ers, C.er), "lo": (C.los, C.lo),
              "pr": (C.prs, C.pr), "hi": (C.his, C.hi), "": (C.sf3, C.ink2)}[kind]
    return box(rich(label, ds.TAG, fg), bg, radius=4, pad=(1, 7))


def button(label: str, on_click: Callable | None = None, kind: str = "", disabled: bool = False, small: bool = False,
           kbd: str = "") -> ft.Control:
    """按鈕（kind: pri 主色／ghost／空白）；min-height 36（小：28）。"""
    bg, fg, bd = {"pri": (C.pr, C.on, C.pr), "ghost": (None, C.pr, None), "": (C.sf, C.ink, C.bd2)}[kind]
    row: list[ft.Control] = [txt(label, 12.5 if small else ds.BTN, fg, W5)]
    if kbd:
        row.append(box(txt(kbd, 11, fg, mono=True), None, fg, radius=4, pad=(0, 4)))
    return ft.Container(ft.Row(row, spacing=6, tight=True, alignment=ft.MainAxisAlignment.CENTER,
                               vertical_alignment=ft.CrossAxisAlignment.CENTER),
                        bgcolor=bg, border=border(bd) if bd else None, border_radius=ft.BorderRadius.all(8),
                        padding=ft.Padding.symmetric(vertical=2 if small else 6, horizontal=8 if small else 14),
                        height=28 if small else 36, opacity=0.45 if disabled else 1,
                        on_click=None if disabled else on_click, ink=False)


def seg(items: Sequence[tuple[str, str]], on: str, on_pick: Callable[[str], None], small: bool = False) -> ft.Control:
    """按鈕組（切換鈕）：外框 1px bd2、8px 圓角、按鈕間 1px bd 分隔、選取＝主色底白字。"""
    cells: list[ft.Control] = []
    for index, (value, label) in enumerate(items):
        selected = value == on
        cell = ft.Container(txt(label, ds.SEG_SM if small else ds.SEG, C.on if selected else C.ink2, W4),
                            bgcolor=C.pr if selected else None, alignment=ft.Alignment.CENTER,
                            padding=ft.Padding.symmetric(vertical=3 if small else 5, horizontal=10 if small else 12),
                            height=28 if small else 32, on_click=lambda _e, v=value: on_pick(v),
                            border=None if index == len(items) - 1 else ft.Border.only(right=ft.BorderSide(1, C.bd)))
        cells.append(cell)
    return ft.Container(ft.Row(cells, spacing=0, tight=True), border=border(C.bd2), bgcolor=C.sf,
                        border_radius=ft.BorderRadius.all(8), clip_behavior=ft.ClipBehavior.HARD_EDGE)


def card(title: str | ft.Control | None, *body: ft.Control, sub: str = "", right: ft.Control | None = None,
         flat: bool = False, gap: float = 0, pad: tuple[float, float] | None = None) -> ft.Control:
    """卡片：白底、1px bd、8px 圓角、內距 14／16；標題列 h2 15px＋副標 12px＋右側動作，下距 10。"""
    items: list[ft.Control] = []
    if title is not None:
        head: list[ft.Control] = [title if isinstance(title, ft.Control) else txt(title, ds.H2, C.ink, W5)]
        head.append(ft.Container(txt(sub, ds.SUB, C.mu) if sub else None, expand=True))
        if right is not None:
            head.append(right)
        items.append(ft.Container(ft.Row(head, spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                                  margin=ft.Margin.only(bottom=10)))
    items.extend(body)
    return box(ft.Column(items, spacing=gap, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
               C.sf2 if flat else C.sf, None if flat else C.bd, pad=pad or (ds.CARD_PAD_Y, ds.CARD_PAD_X))


def kpi(label: str, value: str, unit: str = "", note: str | ft.Control = "", main: bool = False) -> ft.Control:
    """KPI 卡：標籤 12px 灰、數值 22px 等寬 500、單位、備註 12px 灰；main＝prs 底、數值主色。"""
    value_row: list[ft.Control] = [txt(value, ds.KPI_VALUE, C.pr if main else C.ink, W5, mono=True, height=1.3)]
    if unit:
        value_row.append(ft.Container(txt(unit, 12, C.mu), margin=ft.Margin.only(left=4, bottom=3)))
    body: list[ft.Control] = [rich(label, 12, C.mu), ft.Row(value_row, spacing=0, tight=True,
                                                             vertical_alignment=ft.CrossAxisAlignment.END)]
    if note:
        body.append(note if isinstance(note, ft.Control) else txt(note, 12, C.mu))
    return box(ft.Column(body, spacing=0, tight=True), C.prs if main else C.sf, None if main else C.bd,
               pad=(ds.KPI_PAD_Y, ds.KPI_PAD_X), expand=True, height=124)


def kpi_row(*cards: ft.Control) -> ft.Control:
    """KPI 列（auto-fit 150px 最小寬、間距 10）。"""
    return ft.Row(list(cards), spacing=ds.KPI_GAP, vertical_alignment=ft.CrossAxisAlignment.START)


def hint(value: str, color: str = C.mu) -> ft.Control:
    return txt(value, ds.HINT, color)


def callout(kind: str, icon: str, body: ft.Control) -> ft.Control:
    """提示列（w／er／info）。"""
    bg, fg = {"w": (C.was, C.wa), "er": (C.ers, C.er), "info": (C.los, C.lo)}[kind]
    if isinstance(body, ft.Text):
        body.expand = True
    return box(ft.Row([txt(icon, ds.TABLE, fg, W7), body], spacing=10, vertical_alignment=ft.CrossAxisAlignment.START),
               bg, radius=8, pad=(10, 12))


def two_col(left: ft.Control, right: ft.Control, lw: int = 5, rw: int = 7) -> ft.Control:
    """grid2：5fr／7fr，間距 14。"""
    return ft.Row([ft.Container(left, expand=lw), ft.Container(right, expand=rw)], spacing=ds.GRID_GAP,
                  vertical_alignment=ft.CrossAxisAlignment.START)


def field(label: str, value: str, unit: str, on_change: Callable[[str], None], width: float | None = None,
          expand: bool = False, on_submit: Callable[[], None] | None = None) -> ft.Control:
    """欄位（標籤 12px ink2、36px 高、bd2 邊框、等寬 14px 輸入、單位 12px 灰）。"""
    entry = ft.TextField(value=value, dense=True, border=ft.InputBorder.NONE, expand=True,
                         content_padding=ft.Padding.symmetric(vertical=0, horizontal=0), text_size=14,
                         text_style=ft.TextStyle(font_family=ds.MONO, size=14, color=C.ink), cursor_color=C.pr,
                         on_change=lambda e: on_change(e.control.value), on_submit=(lambda _e: on_submit()) if on_submit else None)
    frame = ft.Container(ft.Row([entry, txt(unit, 12, C.mu, no_wrap=True)], spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                         height=36, padding=ft.Padding.symmetric(horizontal=8), bgcolor=C.sf, border=border(C.bd2),
                         border_radius=ft.BorderRadius.all(6))
    return ft.Container(ft.Column([rich(label, 12, C.ink2), frame], spacing=3, tight=True), width=width, expand=expand or None)
