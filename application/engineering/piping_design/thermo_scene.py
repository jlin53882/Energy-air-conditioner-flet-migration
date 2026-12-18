"""P-h／T-s 圖的場景（版面、刻度、畫法照樣稿 t1.js ``chart()``；飽和線與循環取自 CoolProp 實算資料）。"""

from __future__ import annotations

import math

from .component_detail import COMPONENT_IO, ORDER
from .diagrams import CycleDiagram, DiagramPath, DiagramPoint, Dome
from .scene import Dot, Label, Poly, Scene, arrow, decimals, nice_ticks

PATH_PREFIX = {"compressor": "壓縮機", "condenser": "冷凝器", "liquid": "液管", "valve": "膨脹閥", "evaporator": "蒸發器",
               "suction": "吸氣管"}
OFF_PH = {"1": (14, 20), "2": (10, -10), "4": (14, -14), "5": (14, 22), "6": (-34, 18), "8": (-18, -16)}
OFF_TS = {"1": (14, 18), "2": (10, -8), "4": (-22, -12), "5": (-22, 18), "6": (-34, 16), "8": (-20, -14)}
BIG = 4000.0
ZOOMABLE = ("liquid", "suction")


def _xy(point: DiagramPoint, ph: bool) -> tuple[float, float]:
    """(h kJ/kg, P kPa) 或 (s kJ/(kg·K), T °C)。"""
    return (point.h / 1e3, point.p / 1e3) if ph else (point.s / 1e3, point.t - 273.15)


def _path_of(diagram: CycleDiagram, key: str) -> DiagramPath | None:
    return next((p for p in diagram.paths if p.name.startswith(PATH_PREFIX[key])), None)


def _label_point(diagram: CycleDiagram, name: str) -> DiagramPoint | None:
    return next((p for n, p in diagram.labelled if n == name or name in n.split(",")), None)


def _fmt_p(value: float, factor: float, log: bool, decimals_: int) -> str:
    if factor == 1:
        return str(int(round(value))) if log else f"{value:.{decimals_}f}"
    scaled = value * factor
    return f"{scaled:.0f}" if log else f"{scaled:.1f}".rstrip("0").rstrip(".")


def _zoom_box(component: str, current: CycleDiagram, baseline: CycleDiagram, ph: bool):
    pts: list[tuple[float, float]] = []
    path = _path_of(current, component)
    if path:
        pts += [_xy(p, ph) for p in path.points]
    for diagram in (current, baseline):
        for name in COMPONENT_IO[component][1:3]:
            point = _label_point(diagram, name)
            if point:
                pts.append(_xy(point, ph))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    px = (max(xs) - min(xs)) * 0.12 or abs(max(xs)) * 0.002
    py = (max(ys) - min(ys)) * 0.12 or abs(max(ys)) * 0.002
    return min(xs) - px, max(xs) + px, min(ys) - py, max(ys) + py


def _sat_liquid(dome: Dome, value: float, ph: bool, along_p: bool = True) -> float:
    """飽和液線上與給定壓力（或溫度）同高處的 h（或 s）。"""
    pts = [_xy(p, ph) for p in dome.liquid]
    pts.sort(key=lambda q: q[1])
    for a, b in zip(pts, pts[1:], strict=False):
        if a[1] <= value <= b[1] and b[1] > a[1]:
            return a[0] + (b[0] - a[0]) * (value - a[1]) / (b[1] - a[1])
    return pts[0][0]


def thermo_scene(dome: Dome, current: CycleDiagram, baseline: CycleDiagram, *, mode: str, width: float, height: float,
                 component: str, point: str, with_baseline: bool, p_factor: float = 1.0,
                 p_label: str = "kPa(abs)") -> Scene:
    """建立 P-h（mode=ph）或 T-s（mode=ts）圖。

參數：
    dome: 飽和線。
    current: 目前案例。
    baseline: 無管路基準。
    mode: ``ph`` 或 ``ts``。
    width, height: 圖寬高（px）。
    component: 目前選取元件鍵。
    point: 選取的狀態點（空字串＝依元件）。
    with_baseline: 是否疊上無管路基準。
    p_factor: 壓力刻度換算倍率（只影響刻度文字）。
    p_label: 壓力單位文字。

回傳：
    Scene。"""
    ph = mode == "ph"
    zoom = component in ZOOMABLE and not point
    m = {"l": 72 if zoom else 62, "r": 18, "t": 16, "b": 40}
    w, h = width, height
    pw, ph_h = w - m["l"] - m["r"], h - m["t"] - m["b"]
    log = False
    if zoom:
        x0, x1, y0, y1 = _zoom_box(component, current, baseline, ph)
    elif ph:
        x0, x1, y0, y1, log = 200.0, 600.0, 700.0, 6000.0, True
    else:
        x0, x1, y0, y1 = 1.0, 2.3, -10.0, 95.0

    def sx(v: float) -> float:
        return m["l"] + (v - x0) / (x1 - x0) * pw

    def sy(v: float) -> float:
        if log:
            return h - m["b"] - math.log(v / y0) / math.log(y1 / y0) * ph_h
        return h - m["b"] - (v - y0) / (y1 - y0) * ph_h

    def scr(pt: DiagramPoint) -> tuple[float, float]:
        a, b = _xy(pt, ph)
        return sx(a), sy(b)

    yt = [800, 1000, 1500, 2000, 3000, 5000] if log else nice_ticks(y0, y1, 6)
    xt = [200, 300, 400, 500, 600] if (ph and not zoom) else nice_ticks(x0, x1, 6)
    yd = 0 if log else decimals(yt)
    xd = decimals(xt)
    over: list = []
    for v in yt:
        over.append(Label(m["l"] - 6, sy(v) + 4, _fmt_p(v, p_factor, log, yd) if ph else f"{v:.{yd}f}", 11, "mu",
                          anchor="end"))
    for v in xt:
        over.append(Label(sx(v), h - m["b"] + 16, f"{v:.{xd}f}", 11, "mu",
                          anchor="end" if sx(v) > w - m["r"] - 20 else "middle"))
    over.append(Label((w + m["l"]) / 2, h - 4, "比焓 h（kJ/kg）" if ph else "比熵 s（kJ/(kg·K)）", 12, "ink2", 500,
                      mono=False, anchor="middle"))
    over.append(Label(12, (h - m["b"]) / 2, f"壓力 P（{p_label}{'，對數軸' if log else ''}）" if ph else "溫度 T（°C）",
                      12, "ink2", 500, mono=False, anchor="middle", rotate=-math.pi / 2))
    clip: list = []
    for v in yt:
        clip.append(Poly(((m["l"], sy(v)), (w - m["r"], sy(v))), "bd", 0.8))
    for v in xt:
        clip.append(Poly(((sx(v), m["t"]), (sx(v), h - m["b"])), "bd", 0.8))
    crit = dome.critical
    if crit is not None:
        cx, cy = scr(crit)
        liq = [scr(p) for p in dome.liquid]
        vap = [scr(p) for p in dome.vapor]
        top = cy
        liq_side = [*liq]
        vap_side = list(reversed(vap))
        loop = [*liq, *reversed(vap[:-1])]
        clip.append(Poly((*liq_side, (-BIG, top), (-BIG, BIG)), "los", fill=True, opacity=0.45, closed=True, stroke=False))
        clip.append(Poly(tuple(loop), "sf2", fill=True, opacity=0.8, closed=True, stroke=False))
        clip.append(Poly((*vap_side, (BIG, BIG), (BIG, top)), "was", fill=True, opacity=0.35, closed=True, stroke=False))
        clip.append(Poly(tuple(loop), "mu", 1.2, opacity=0.7))
    p_e, p_c = current.evaporating, current.condensing
    isos = [(p_e[1] / 1e3 if ph else p_e[0] - 273.15, "蒸發", p_e), (p_c[1] / 1e3 if ph else p_c[0] - 273.15, "冷凝", p_c)]
    unit = p_label.replace("(abs)", "")
    iso_text = [f"{name} {t[0] - 273.15:.0f} °C・{t[1] / 1e3 * p_factor:.1f} {unit}" for _v, name, t in isos]
    for v, _n, _t in isos:
        y = sy(v)
        if m["t"] <= y <= h - m["b"]:
            clip.append(Poly(((m["l"], y), (w - m["r"], y)), "mu", 1.0, dash=(2, 4)))
    if not zoom:
        regions = [(245, 4300, "過冷液"), (360, 800, "兩相"), (578, 1250, "過熱蒸氣")] if ph else \
            [(1.10, 62, "過冷液"), (1.85, 2.5, "兩相"), (2.23, 30, "過熱蒸氣")]
        for a, b, t in regions:
            clip.append(Label(sx(a), sy(b), t, 12, "mu", mono=False, anchor="middle"))
        if crit is not None:
            clip.append(Dot(*scr(crit), 3, "mu"))
            clip.append(Label(scr(crit)[0] + 7, scr(crit)[1] + 12, "臨界點", 11, "mu", mono=False))
    want = set(point.split(",")) if point else {COMPONENT_IO[component][1], COMPONENT_IO[component][2]}
    arrows: list = []
    for key in ORDER:
        path = _path_of(current, key)
        if path is None or len(path.points) < 2:
            continue
        pts = [scr(p) for p in path.points]
        on = key == component and not point
        full = on or bool(point) or not zoom
        clip.append(Poly(tuple(pts), "pr", 4.6 if on else 2.6, dash=(7, 4) if key == "valve" else (),
                         opacity=1 if full else 0.6))
        total, cum = 0.0, [0.0]
        for a, b in zip(pts, pts[1:], strict=False):
            total += math.hypot(b[0] - a[0], b[1] - a[1])
            cum.append(total)
        if total > 46:
            half = total / 2
            i = next(i for i in range(1, len(cum)) if cum[i] >= half)
            t = (half - cum[i - 1]) / ((cum[i] - cum[i - 1]) or 1)
            a, b = pts[i - 1], pts[i]
            mx, my = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
            if m["l"] < mx < w - m["r"] and m["t"] < my < h - m["b"]:
                arrows.append(arrow(mx, my, math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))))
    clip.extend(arrows)
    if with_baseline:
        seq: list[tuple[float, float]] = []
        for key in ("compressor", "condenser", "liquid", "valve", "evaporator", "suction"):
            path = _path_of(baseline, key)
            if path:
                seq += [scr(p) for p in path.points]
        if len(seq) > 1:
            clip.append(Poly(tuple(seq), "hi", 2.4, dash=(7, 4)))
    for i, (v, _n, _t) in enumerate(isos):
        y = sy(v)
        if y < m["t"] + 4 or y > h - m["b"] - 4:
            continue
        if not zoom:
            cx = sx(360 if ph else 1.40)
            over.append(Label(cx, y - 7 if i else y + 16, iso_text[i], 11.5, "ink2", mono=False, anchor="middle", halo="sf"))
        elif i:
            over.append(Label(m["l"] + 6, y - 6, iso_text[i], 11.5, "ink2", mono=False, halo="sf"))
        else:
            over.append(Label(w - m["r"] - 6, y + 15, iso_text[i], 11.5, "ink2", mono=False, anchor="end", halo="sf"))
    if zoom and component == "liquid" and dome.liquid:
        pts = [_label_point(current, "4"), _label_point(current, "5")]
        vals = sorted(_sat_liquid(dome, _xy(q, ph)[1], ph) for q in pts if q)
        if vals:
            rng = (f"h ≈ {vals[0]:.0f}–{vals[-1]:.0f} kJ/kg" if ph else f"s ≈ {vals[0]:.4f}–{vals[-1]:.4f} kJ/(kg·K)")
            over.append(Label(w - m["r"] - 6, h - m["b"] - 10, f"飽和液線在右側圖外（{rng}）→", 11, "mu", mono=False,
                              anchor="end"))
    offs = OFF_PH if ph else OFF_TS
    for name, pt in current.labelled:
        x, y = scr(pt)
        if x < m["l"] - 2 or x > w - m["r"] + 2 or y < m["t"] - 2 or y > h - m["b"] + 2:
            continue
        on = bool(want & set(name.split(",")))
        key = name.split(",")[0]
        o = ((12, 16) if key == "1" and not ph else (10, -10)) if zoom else offs[key]
        lx, ly = x + o[0], y + o[1]
        if math.hypot(*o) > 16 and not zoom:
            tw = len(name) * 7.5
            over.append(Poly(((x, y), (lx + tw - 2 if o[0] < 0 else lx - 1, ly - 4)), "mu", 0.8))
        over.append(Dot(x, y, 6.5 if on else 4.5, "ink" if on else "pr", "sf", 2))
        over.append(Label(lx, ly, name, 12, "ink", 500))
    return Scene(w, h, (m["l"], m["t"], pw, ph_h), tuple(clip), tuple(over))


def baseline_gap(current: CycleDiagram, baseline: CycleDiagram) -> tuple[float, float, float, float, float, float]:
    """無管路基準與目前案例在吸氣、液管出口壓力的差：(蒸發基準, 吸氣 P1, 冷凝基準, 液管出口 P5, 最小差%, 最大差%)，壓力單位 Pa。"""
    p = {name: pt.p for name, pt in current.labelled}
    pe, pc = baseline.evaporating[1], baseline.condensing[1]
    gaps = sorted(abs(a - b) / b * 100 for a, b in ((p["1"], pe), (p["5"], pc)))
    return pe, p["1"], pc, p["5"], gaps[0], gaps[1]
