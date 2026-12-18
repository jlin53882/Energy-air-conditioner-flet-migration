"""向量圖場景：與 UI 工具無關的圖元（折線、填色多邊形、圓點、文字），由 UI 以原生畫布繪出。

座標單位為像素（原點在左上）；顏色以樣稿色名表示（``pr``、``mu``、``hi``…），UI 依設計代號換成色碼。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

Point = tuple[float, float]


@dataclass(frozen=True)
class Poly:
    """折線或填色多邊形。"""

    pts: tuple[Point, ...]
    color: str = "ink"
    width: float = 1.0
    dash: tuple[float, ...] = ()
    fill: bool = False
    opacity: float = 1.0
    closed: bool = False
    stroke: bool = True


@dataclass(frozen=True)
class Dot:
    """圓點（可有邊線）。"""

    x: float
    y: float
    r: float
    fill: str
    stroke: str = ""
    stroke_width: float = 0.0
    opacity: float = 1.0


@dataclass(frozen=True)
class Label:
    """文字；``anchor`` 為 start／middle／end，``y`` 為基線。"""

    x: float
    y: float
    text: str
    size: float = 11
    color: str = "mu"
    weight: int = 400
    mono: bool = True
    anchor: str = "start"
    rotate: float = 0.0
    """旋轉（弧度，繞 x、y）。"""
    halo: str = ""
    """非空時先以此色畫粗邊（樣稿 ``paint-order:stroke``），讓文字壓在線上仍清楚。"""


@dataclass(frozen=True)
class Scene:
    """一張圖：``clipped`` 只在繪圖區內顯示，``overlay`` 不裁切。"""

    width: float
    height: float
    plot: tuple[float, float, float, float]
    """(左, 上, 寬, 高)。"""
    clipped: tuple
    overlay: tuple


def smooth(points: list[Point], steps: int = 6) -> tuple[Point, ...]:
    """向心 Catmull-Rom（α=0.5）取樣成折線（點距不均時不起角）。"""
    if len(points) < 3:
        return tuple(points)
    p = list(points)
    out: list[Point] = [p[0]]

    def dist(u: Point, v: Point) -> float:
        return max(1e-6, math.hypot(v[0] - u[0], v[1] - u[1]))

    for i in range(len(p) - 1):
        p1, p2 = p[i], p[i + 1]
        p0 = p[i - 1] if i > 0 else (2 * p1[0] - p2[0], 2 * p1[1] - p2[1])
        p3 = p[i + 2] if i + 2 < len(p) else (2 * p2[0] - p1[0], 2 * p2[1] - p1[1])
        d1, d2, d3 = dist(p0, p1), dist(p1, p2), dist(p2, p3)
        r1, r2, r3 = math.sqrt(d1), math.sqrt(d2), math.sqrt(d3)
        b1 = [(d1 * p2[k] - d2 * p0[k] + (2 * d1 + 3 * r1 * r2 + d2) * p1[k]) / (3 * r1 * (r1 + r2)) for k in (0, 1)]
        b2 = [(d3 * p1[k] - d2 * p3[k] + (2 * d3 + 3 * r3 * r2 + d2) * p2[k]) / (3 * r3 * (r3 + r2)) for k in (0, 1)]
        for s in range(1, steps + 1):
            t = s / steps
            u = 1 - t
            out.append(tuple(u ** 3 * p1[k] + 3 * u * u * t * b1[k] + 3 * u * t * t * b2[k] + t ** 3 * p2[k] for k in (0, 1)))
    return tuple(out)


def nice_ticks(a: float, b: float, n: int) -> list[float]:
    """整齊刻度（1、2、2.5、5、10 倍）。"""
    r = (b - a) / n
    p = 10 ** math.floor(math.log10(r))
    st = next(k * p for k in (1, 2, 2.5, 5, 10) if k * p >= r)
    out, v = [], math.ceil(a / st - 1e-9) * st
    while v <= b + 1e-9:
        out.append(round(v, 10))
        v += st
    return out


def decimals(ticks: list[float]) -> int:
    """刻度需要的小數位。"""
    st = abs(ticks[1] - ticks[0]) if len(ticks) > 1 else 1.0
    d = max(0, math.ceil(-math.log10(st) - 1e-9))
    return d + (1 if str(round(st, 10)).replace("0.", "").lstrip("0").startswith("25") else 0)


def arrow(x: float, y: float, angle_deg: float, color: str = "pr") -> Poly:
    """流向箭頭（樣稿：三角形 -6,-5／6,0／-6,5 轉向）。"""
    a = math.radians(angle_deg)
    c, s = math.cos(a), math.sin(a)
    pts = tuple((x + px * c - py * s, y + px * s + py * c) for px, py in ((-6, -5), (6, 0), (-6, 5)))
    return Poly(pts, color, fill=True, stroke=False, closed=True)
