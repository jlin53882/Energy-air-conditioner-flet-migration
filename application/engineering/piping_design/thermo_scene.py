"""P-h／T-s 圖的場景（版面、刻度、畫法照樣稿 t1.js ``chart()``；飽和線與循環取自 CoolProp 實算資料）。"""

from __future__ import annotations

import math
from dataclasses import replace

from .component_detail import component_io, component_order
from .diagrams import CycleDiagram, DiagramPath, DiagramPoint, Dome
from .scene import Dot, Label, Point, Poly, Scene, arrow, decimals, nice_ticks

PATH_PREFIX = {"compressor": "壓縮機", "condenser": "冷凝器", "liquid": "液管", "valve": "膨脹閥", "evaporator": "蒸發器",
               "suction": "吸氣管"}
OFF_PH = {"1": (14, 20), "2": (10, -10), "3": (14, 20), "4": (-23, -14), "5": (14, 22), "6": (-34, 18), "7": (8, 22), "8": (-18, -16)}
OFF_TS = {"1": (14, 18), "2": (10, -8), "3": (14, 18), "4": (-22, -12), "5": (-22, 18), "6": (-34, 16), "7": (8, 20), "8": (-20, -14)}
ZOOMABLE = ("liquid", "suction")


def _xy(point: DiagramPoint, ph: bool) -> tuple[float, float]:
    """(h kJ/kg, P kPa) 或 (s kJ/(kg·K), T °C)。"""
    return (point.h / 1e3, point.p / 1e3) if ph else (point.s / 1e3, point.t - 273.15)


def _path_of(diagram: CycleDiagram, key: str) -> DiagramPath | None:
    prefix = "細管" if key == "liquid" and diagram.outdoor else PATH_PREFIX[key]
    if key == "suction" and diagram.heating:
        prefix = "熱氣管"
    return next((p for p in diagram.paths if p.name.startswith(prefix)), None)


def _label_point(diagram: CycleDiagram, name: str) -> DiagramPoint | None:
    return next((p for n, p in diagram.labelled if n == name or name in n.split(",")), None)


def overview_bounds(dome: Dome, diagrams: list[CycleDiagram], ph: bool) -> tuple[float, float, float, float]:
    """全圖含兩循環和臨界點，低溫尾端僅保留循環下方一段，避免壓縮主要工況。"""
    points = [_xy(pt, ph) for diagram in diagrams for path in diagram.paths for pt in path.points]
    points.extend(_xy(pt, ph) for diagram in diagrams for _, pt in diagram.labelled)
    if dome.critical:
        points.append(_xy(dome.critical, ph))
    ys = [math.log(y) if ph else y for _, y in points]
    span = max(max(ys) - min(ys), 0.1 if ph else 1.0)
    low, high = min(ys) - 0.27 * span, max(ys) + 0.14 * span
    if ph:
        low, high = math.exp(low), math.exp(high)
    xs = [x for x, _ in points]
    for branch in (dome.liquid, dome.vapor):
        xs.extend(x for x, y in (_xy(pt, ph) for pt in branch) if low <= y <= high)
    pad = max(max(xs) - min(xs), 0.01) * 0.15
    return min(xs) - pad, max(xs) + pad, low, high


def pressure_ticks(lo: float, hi: float) -> list[float]:
    """從十進位常用刻度中選出對數軸上間距足夠的壓力值。"""
    gap = math.log(hi / lo) / 10
    result = []
    for exp in range(math.floor(math.log10(lo)), math.floor(math.log10(hi)) + 1):
        for digit in (1, 1.5, 2, 3, 4, 5, 7):
            value = digit * 10 ** exp
            if lo <= value <= hi and (not result or math.log(value / result[-1]) >= gap):
                result.append(value)
    return result if len(result) >= 3 else nice_ticks(lo, hi, 5)


def phase_labels(dome: Dome, current: CycleDiagram, ph: bool, bounds: tuple[float, float, float, float]) -> list[tuple[float, float, str]]:
    """沿飽和線取橫切面，在可見相區內放文字。"""
    if dome.critical is None:
        return []
    x0, x1, y0, _ = bounds
    top = _xy(dome.critical, ph)[1]
    evap, cond = (t[1] / 1000 if ph else t[0] - 273.15 for t in (current.evaporating, current.condensing))
    labels = []
    for lower, upper, middle in ((cond, top, False), (y0, evap, True)):
        target = math.sqrt(lower * upper) if ph else (lower + upper) / 2
        j = min(range(len(dome.liquid)), key=lambda k: abs(_xy(dome.liquid[k], ph)[1] - target))
        left, y = _xy(dome.liquid[j], ph)
        right = _xy(dome.vapor[j], ph)[0]
        if not lower < y < upper:
            continue
        if middle:
            labels.append(((left + right) / 2, y, "兩相"))
        else:
            cycle_right = max(_xy(pt, ph)[0] for _, pt in current.labelled)
            labels.extend([((x0 + left) / 2, y, "過冷液"), ((max(right, cycle_right) + x1) / 2, y, "過熱蒸氣")])
    return labels


def _tick_text(values: list[float], factor: float) -> list[str]:
    scaled = [v * factor for v in values]
    step = min((b - a for a, b in zip(scaled, scaled[1:], strict=False)), default=1.0)
    digits = max(0, math.ceil(-math.log10(step)) + 1)
    if factor == 1:
        digits = max(digits, decimals(values))
    return [f"{v:.{digits}f}".rstrip("0").rstrip(".") if digits else f"{v:.0f}" for v in scaled]


def _zoom_box(component: str, current: CycleDiagram, baseline: CycleDiagram, ph: bool):
    pts: list[tuple[float, float]] = []
    path = _path_of(current, component)
    if path:
        pts += [_xy(p, ph) for p in path.points]
    for diagram in (current, baseline):
        for name in component_io(diagram.outdoor, diagram.heating)[component][1:3]:
            point = _label_point(diagram, name)
            if point:
                pts.append(_xy(point, ph))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    px = max((max(xs) - min(xs)) * 0.14, abs(max(xs)) * 1e-6, 1e-6)
    py = max((max(ys) - min(ys)) * 0.14, abs(max(ys)) * 1e-6, 1e-6)
    return min(xs) - px, max(xs) + px, min(ys) - py, max(ys) + py


def _sat_liquid(dome: Dome, value: float, ph: bool, along_p: bool = True) -> float:
    """飽和液線上與給定壓力（或溫度）同高處的 h（或 s）。"""
    pts = [_xy(p, ph) for p in dome.liquid]
    pts.sort(key=lambda q: q[1])
    for a, b in zip(pts, pts[1:], strict=False):
        if a[1] <= value <= b[1] and b[1] > a[1]:
            return a[0] + (b[0] - a[0]) * (value - a[1]) / (b[1] - a[1])
    return pts[0][0]


def _limit_path(poly: Poly, width: float, height: float) -> Poly:
    """在畫布外留一圈再裁切，避免極長的虛線耗盡 Flutter 繪圖時間。

    線段先在矩形各邊的交點分段，再將圖外部分沿邊投影。連接線落在
    畫布外，既不會跨越可視區，也能保留填色多邊形的繞行方向。
    """
    result: list[Point] = []
    bounds = ((-8, width + 8), (-8, height + 8))

    def add(x: float, y: float) -> None:
        point = (min(width + 8, max(-8, x)), min(height + 8, max(-8, y)))
        if not result or result[-1] != point:
            result.append(point)

    pts = poly.pts + poly.pts[:1] if poly.closed else poly.pts
    add(*pts[0])
    for start, end in zip(pts, pts[1:], strict=False):
        cuts = []
        for left, right, limits in zip(start, end, bounds, strict=True):
            for edge in limits:
                if left < edge < right or right < edge < left:
                    cuts.append((edge - left) / (right - left))
        for t in sorted(cuts):
            add(start[0] + t * (end[0] - start[0]), start[1] + t * (end[1] - start[1]))
        add(*end)
    return replace(poly, pts=tuple(result))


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
    ph_h = h - m["t"] - m["b"]
    log = False
    if zoom:
        x0, x1, y0, y1 = _zoom_box(component, current, baseline, ph)
    else:
        log = ph
        x0, x1, y0, y1 = overview_bounds(dome, [current, baseline], ph)

    yt = pressure_ticks(y0, y1) if log else nice_ticks(y0, y1, 6)
    ytext = _tick_text(yt, p_factor if ph else 1)
    m["l"] = max(m["l"], 30 + 7 * max(map(len, ytext), default=0))
    pw = w - m["l"] - m["r"]

    def sx(v: float) -> float:
        return m["l"] + (v - x0) / (x1 - x0) * pw

    def sy(v: float) -> float:
        if log:
            return h - m["b"] - math.log(v / y0) / math.log(y1 / y0) * ph_h
        return h - m["b"] - (v - y0) / (y1 - y0) * ph_h

    def scr(pt: DiagramPoint) -> tuple[float, float]:
        a, b = _xy(pt, ph)
        return sx(a), sy(b)

    xt = nice_ticks(x0, x1, 6)
    while len(xt) > 2 and pw * (xt[1] - xt[0]) / (x1 - x0) < 8 * max(map(len, _tick_text(xt, 1))):
        xt = xt[::2]
    over: list = []
    for v, label in zip(yt, ytext, strict=True):
        over.append(Label(m["l"] - 6, sy(v) + 4, label, 11, "mu", anchor="end"))
    for v, label in zip(xt, _tick_text(xt, 1), strict=True):
        over.append(Label(sx(v), h - m["b"] + 16, label, 11, "mu",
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
        clip.append(Poly((*liq_side, (-8, top), (-8, liq[0][1])), "los", fill=True, opacity=0.45, closed=True, stroke=False))
        clip.append(Poly(tuple(loop), "sf2", fill=True, opacity=0.8, closed=True, stroke=False))
        clip.append(Poly((*vap_side, (w + 8, vap[0][1]), (w + 8, top)), "was", fill=True, opacity=0.35, closed=True, stroke=False))
        clip.append(Poly(tuple(loop), "mu", 1.2, opacity=0.7))
    else:
        for branch in (dome.liquid, dome.vapor):
            if branch:
                clip.append(Poly(tuple(map(scr, branch)), "mu", 1.2))
    p_e, p_c = current.evaporating, current.condensing
    isos = [(p_e[1] / 1e3 if ph else p_e[0] - 273.15, "蒸發", p_e), (p_c[1] / 1e3 if ph else p_c[0] - 273.15, "冷凝", p_c)]
    unit = p_label.replace("(abs)", "")
    iso_text = []
    for _, name, (temperature, pressure) in isos:
        temp = f"{temperature - 273.15:.2f}".rstrip("0").rstrip(".")
        iso_text.append(f"{name} {temp} °C・{pressure / 1e3 * p_factor:.{1 if p_factor == 1 else 3}f} {unit}")
    for v, _n, _t in isos:
        y = sy(v)
        if m["t"] <= y <= h - m["b"]:
            clip.append(Poly(((m["l"], y), (w - m["r"], y)), "mu", 1.0, dash=(2, 4)))
    if not zoom:
        regions = phase_labels(dome, current, ph, (x0, x1, y0, y1))
        for a, b, t in regions:
            x = sx(a)
            if t == "過熱蒸氣":
                x = min(w - m["r"] - 28, max(x, max(scr(pt)[0] for _, pt in current.labelled) + 32))
            clip.append(Label(x, sy(b), t, 12, "mu", mono=False, anchor="middle", halo="sf"))
        if crit is not None:
            clip.append(Dot(*scr(crit), 3, "mu"))
            clip.append(Label(scr(crit)[0] + 7, scr(crit)[1] - 7, "臨界點", 11, "mu", mono=False))
    want = set(point.split(",")) if point else set(component_io(current.outdoor, current.heating)[component][1:3])
    arrows: list = []
    for key in component_order(current.outdoor, current.heating):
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
        for key in component_order(baseline.outdoor, baseline.heating):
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
            cx = m["l"] + pw * 0.48
            over.append(Label(cx, y - 7 if i else y + 16, iso_text[i], 11.5, "ink2", mono=False, anchor="middle", halo="sf"))
        elif i:
            over.append(Label(m["l"] + 6, y - 6, iso_text[i], 11.5, "ink2", mono=False, halo="sf"))
        else:
            over.append(Label(w - m["r"] - 6, y + 15, iso_text[i], 11.5, "ink2", mono=False, anchor="end", halo="sf"))
    if zoom and component == "liquid" and dome.liquid and not current.outdoor:
        pts = [_label_point(current, "4"), _label_point(current, "5")]
        vals = sorted(_sat_liquid(dome, _xy(q, ph)[1], ph) for q in pts if q)
        if vals and vals[0] > x1 and pw > 275:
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
        if zoom and key == "5" and ph:
            o = (-18, -10)
        lx = min(w - m["r"] - len(name) * 8, max(m["l"], x + o[0]))
        ly = max(m["t"] + 12, min(h - m["b"] - 3, y + o[1]))
        if math.hypot(*o) > 16 and not zoom:
            tw = len(name) * 7.5
            over.append(Poly(((x, y), (lx + tw - 2 if o[0] < 0 else lx - 1, ly - 4)), "mu", 0.8))
        over.append(Dot(x, y, 6.5 if on else 4.5, "ink" if on else "pr", "sf", 2))
        over.append(Label(lx, ly, name, 12, "ink", 500, halo="sf"))
    if zoom:
        clip = [_limit_path(item, w, h) if isinstance(item, Poly) else item for item in clip]
    return Scene(w, h, (m["l"], m["t"], pw, ph_h), tuple(clip), tuple(over))


def baseline_gap(current: CycleDiagram, baseline: CycleDiagram) -> tuple[float, float, float, float, float, float]:
    """無管路基準與目前案例在吸氣、液管出口壓力的差：(蒸發基準, 吸氣 P1, 冷凝基準, 液管出口 P5, 最小差%, 最大差%)，壓力單位 Pa。

    室外節流時第三、四項改為蒸發基準與膨脹閥出口 P6。"""
    p = {name: pt.p for name, pt in current.labelled}
    pe, pc = baseline.evaporating[1], baseline.condensing[1]
    if current.outdoor:  # 細管在低壓側：比較閥出口 P6 與蒸發壓力
        pc, p["5"] = pe, p["6"]
    gaps = sorted(abs(a - b) / b * 100 for a, b in ((p["1"], pe), (p["5"], pc)))
    return pe, p["1"], pc, p["5"], gaps[0], gaps[1]
