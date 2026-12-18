"""把 :mod:`application.engineering.piping_design.scene` 的圖元畫成 Flet 原生向量畫布（含文字與虛線）。

SVG 圖片在 Flet 內中文字與虛線不能照 CSS 顯示，所以改用畫布：線、填色、圓點、文字都是向量，
文字走已註冊的 Noto Sans TC／IBM Plex Mono。
"""

from __future__ import annotations

import flet as ft
import flet.canvas as cv

from application.engineering.piping_design.scene import Dot, Label, Poly, Scene

from . import spec as ds
from .spec import C

_ALIGN = {"start": ft.Alignment.TOP_LEFT, "middle": ft.Alignment.TOP_CENTER, "end": ft.Alignment.TOP_RIGHT}


def _color(name: str, opacity: float = 1.0) -> str:
    value = getattr(C, name, name)
    return ft.Colors.with_opacity(opacity, value) if opacity < 1 else value


def _shapes(items: tuple) -> list[cv.Shape]:
    out: list[cv.Shape] = []
    for item in items:
        if isinstance(item, Poly):
            out.append(_poly(item))
        elif isinstance(item, Dot):
            out.append(cv.Circle(item.x, item.y, item.r, ft.Paint(color=_color(item.fill, item.opacity), style=ft.PaintingStyle.FILL)))
            if item.stroke:
                out.append(cv.Circle(item.x, item.y, item.r, ft.Paint(color=_color(item.stroke), style=ft.PaintingStyle.STROKE,
                                                                       stroke_width=item.stroke_width)))
        elif isinstance(item, Label):
            out.extend(_label(item))
    return out


def _poly(item: Poly) -> cv.Shape:
    elements: list = [cv.Path.MoveTo(*item.pts[0]), *[cv.Path.LineTo(x, y) for x, y in item.pts[1:]]]
    if item.closed:
        elements.append(cv.Path.Close())
    if item.fill:
        paint = ft.Paint(color=_color(item.color, item.opacity), style=ft.PaintingStyle.FILL)
    else:
        paint = ft.Paint(color=_color(item.color, item.opacity), style=ft.PaintingStyle.STROKE, stroke_width=item.width,
                         stroke_join=ft.StrokeJoin.ROUND, stroke_cap=ft.StrokeCap.ROUND,
                         stroke_dash_pattern=list(item.dash) or None)
    return cv.Path(elements, paint)


def _label(item: Label) -> list[cv.Shape]:
    def text(color: str, halo: bool = False) -> cv.Text:
        style = ft.TextStyle(size=item.size, color=_color(color), font_family=ds.MONO if item.mono else ds.SANS,
                             weight=ft.FontWeight.W_500 if item.weight >= 500 else ft.FontWeight.W_400,
                             foreground=ft.Paint(color=_color(color), style=ft.PaintingStyle.STROKE, stroke_width=3,
                                                 stroke_join=ft.StrokeJoin.ROUND) if halo else None)
        lift = item.size * 0.88  # 文字基線補償；轉 90° 的軸標題這個位移會變成橫向，所以要從 x 扣回來，否則壓到刻度數字
        return cv.Text(item.x - (lift if item.rotate else 0.0), item.y - lift, item.text, style, alignment=_ALIGN[item.anchor],
                       rotate=item.rotate or None)

    return ([text(item.halo, True)] if item.halo else []) + [text(item.color)]


def render_scene(scene: Scene) -> ft.Control:
    """畫布：繪圖區內的圖元裁切在繪圖區內，軸、標籤、狀態點不裁切。"""
    left, top, pw, ph = scene.plot
    clipped = cv.Canvas(_shapes(scene.clipped), width=scene.width, height=scene.height, left=-left, top=-top)
    plot = ft.Container(ft.Stack([clipped], width=pw, height=ph), left=left, top=top, width=pw, height=ph,
                        clip_behavior=ft.ClipBehavior.HARD_EDGE)
    overlay = cv.Canvas(_shapes(scene.overlay), width=scene.width, height=scene.height, left=0, top=0)
    return ft.Stack([plot, overlay], width=scene.width, height=scene.height)
