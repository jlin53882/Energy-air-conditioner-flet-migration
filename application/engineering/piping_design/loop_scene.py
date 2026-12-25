"""冷凍循環示意圖場景（座標、元件、流向色與狀態點編號照樣稿 ``loopSvg()``，viewBox 460×300）。"""

from __future__ import annotations

import math

from .scene import Dot, Label, Poly, Scene

VIEW_W, VIEW_H = 460.0, 300.0
FLOWS = {"cond": ("hi", ((380, 150), (380, 60), (310, 60))), "liq": ("hi", ((150, 60), (70, 60), (70, 115))),
         "exv": ("lo", ((70, 185), (70, 240), (150, 240))), "suc": ("lo", ((310, 240), (380, 240), (380, 200)))}
KEY_OF = {"cond": "condenser", "liq": "liquid", "exv": "valve", "evap": "evaporator", "suc": "suction", "cmp": "compressor"}
NODES = (((310, 60), "2,3"), ((150, 60), "4"), ((70, 115), "5"), ((150, 240), "6,7"), ((310, 240), "8"), ((380, 200), "1"))
OUTDOOR_KEY_OF = {**KEY_OF, "liq": "", "exv": "liquid"}
OUTDOOR_NODES = (((310, 60), "2,3"), ((150, 60), "4"), ((70, 115), "5"), ((70, 185), "6"), ((150, 240), "7"), ((310, 240), "8"),
                 ((380, 200), "1"))
HITS = {"condenser": (150, 40, 160, 40), "valve": (50, 115, 80, 70), "evaporator": (150, 220, 160, 40),
        "compressor": (294, 149, 112, 52), "liquid": (10, 76, 40, 24), "suction": (322, 266, 70, 24)}
OUTDOOR_HITS = {**HITS, "liquid": (10, 206, 48, 28)}


def rounded_rect(x: float, y: float, w: float, h: float, r: float, steps: int = 6) -> tuple[tuple[float, float], ...]:
    """圓角矩形的頂點。"""
    pts: list[tuple[float, float]] = []
    for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        for i in range(steps + 1):
            a = math.radians(a0 + 90 * i / steps)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return tuple(pts)


def loop_scene(selected: str, scale: float, outdoor: bool = False) -> Scene:
    """建立示意圖；``selected`` 為元件鍵（compressor 等），``scale`` 為 viewBox→像素倍率。

    ``outdoor`` 為真時膨脹閥在室外機內，細管在閥與蒸發器之間。"""
    s = scale

    def p(x: float, y: float) -> tuple[float, float]:
        return x * s, y * s

    items: list = []
    for key, (color, pts) in FLOWS.items():
        on = bool(selected) and (OUTDOOR_KEY_OF if outdoor else KEY_OF)[key] == selected
        items.append(Poly(tuple(p(*q) for q in pts), color, (6 if on else 3) * s, opacity=1))
    on_of = lambda k: selected == k  # noqa: E731

    def comp(rect, key: str):
        on = on_of(key)
        x, y, w, h = rect
        items.append(Poly(tuple(p(*q) for q in rounded_rect(x, y, w, h, 6)), "prs" if on else "sf2", fill=True,
                          closed=True, stroke=False))
        items.append(Poly(tuple(p(*q) for q in rounded_rect(x, y, w, h, 6)), "pr" if on else "bd2",
                          (2.5 if on else 1.5) * s, closed=True))

    comp((150, 40, 160, 40), "condenser")
    comp((150, 220, 160, 40), "evaporator")
    v_on = on_of("valve")
    diamond = tuple(p(*q) for q in ((70, 115), (90, 150), (70, 185), (50, 150)))
    items.append(Poly(diamond, "prs" if v_on else "sf2", fill=True, closed=True, stroke=False))
    items.append(Poly(diamond, "pr" if v_on else "bd2", (2.5 if v_on else 1.5) * s, closed=True))
    c_on = on_of("compressor")
    items.append(Dot(*p(380, 175), 26 * s, "prs" if c_on else "sf2", "pr" if c_on else "bd2", (2.5 if c_on else 1.5) * s))
    for text, x, y, anchor in (("冷凝器", 230, 65, "middle"), ("膨脹閥", 98, 155, "start"), ("蒸發器", 230, 245, "middle"),
                               ("壓縮機", 300, 180, "start")):
        items.append(Label(x * s, y * s, text, 13, "ink", 500, mono=False, anchor=anchor))
    for text, x, y, anchor, key in (("細管", 16, 224, "start", "liquid") if outdoor else ("液管", 16, 92, "start", "liquid"), ("吸氣管", 330, 282, "start", "suction"),
                                    ("高壓側", 230, 24, "middle", ""), ("低壓側", 230, 292, "middle", "")):
        on = bool(key) and on_of(key)
        items.append(Label(x * s, y * s, text, 12, "pr" if on else "mu", 700 if on else 400, mono=False, anchor=anchor))
    for (x, y), name in OUTDOOR_NODES if outdoor else NODES:
        items.append(Dot(*p(x, y), 12 * s, "ink"))
        items.append(Label(x * s, (y + 4) * s, name, 11, "sf", 500, anchor="middle"))
    return Scene(VIEW_W * s, VIEW_H * s, (0, 0, VIEW_W * s, VIEW_H * s), (), tuple(items))


def route_scene(points: list[tuple[float, float]]) -> Scene:
    """多段路徑側視示意（viewBox 300×110）：水平方向是各段的水平投影，垂直方向是高程，兩軸各自縮放。"""
    xs, zs = [p[0] for p in points], [p[1] for p in points]
    width, height = max(xs) or 1.0, (max(zs) - min(zs)) or 1.0
    flat = max(zs) == min(zs)
    path = tuple((40 + 220 * x / width, 55.0 if flat else 92 - 74 * (z - min(zs)) / height) for x, z in points)
    marks = [Poly(rounded_rect(x - 2.5, y - 2.5, 5, 5, 2.5), "pr", fill=True, closed=True, stroke=False) for x, y in path]
    return Scene(300, 110, (0, 0, 300, 110), (), (
        Poly(path, "pr", 2.5), *marks,
        Label(34, path[0][1] + 3, "室外", 10, "mu", mono=False, anchor="end"),
        Label(266, path[-1][1] + 3, "室內", 10, "pr", mono=False, anchor="start")))


def geometry_scene(total_m: float, vertical_m: float, indoor_above: bool, horizontal_text: str, vertical_text: str) -> Scene:
    """室內外機高差示意（viewBox 150×96，畫法照樣稿 ``geo()``）。"""
    hy = max(10.0, min(70.0, vertical_m / (total_m or 1.0) * 80))
    yo = 84.0 if indoor_above else 14.0
    yi = 84.0 - hy if indoor_above else 14.0 + hy
    items = [
        Poly(((4, 92), (146, 92)), "bd2", 1),
        Poly(rounded_rect(6, yo - 10, 26, 18, 3), "sf3", fill=True, closed=True, stroke=False),
        Poly(rounded_rect(6, yo - 10, 26, 18, 3), "bd2", 1, closed=True),
        Poly(((32, yo), (112, yo), (112, yi)), "pr", 2.5),
        Poly(rounded_rect(104, yi - 10, 40, 18, 3), "prs", fill=True, closed=True, stroke=False),
        Poly(rounded_rect(104, yi - 10, 40, 18, 3), "pr", 1, closed=True),
        Label(19, yo + 3, "室外", 9, "mu", mono=False, anchor="middle"),
        Label(124, yi + 3, "室內", 9, "pr", mono=False, anchor="middle"),
        Label(72, yo - 4, horizontal_text, 9, "mu", anchor="middle"),
        Label(116, (yo + yi) / 2 + 3, vertical_text, 9, "mu"),
    ]
    return Scene(150, 96, (0, 0, 150, 96), (), tuple(items))
