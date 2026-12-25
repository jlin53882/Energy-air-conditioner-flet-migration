"""把 :class:`comparison.ChartSpec` 排成樣稿的向量圖場景（直立長條圖、折線圖）。

版面、刻度、字級、線寬照樣稿 ``lib.js`` 的 ``H.vbars``／``H.line``；無效、缺資料與不適用的管徑
畫成紅底格或灰字，不畫成 0、不連線、不內插。
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence

from domain.engineering.piping_design.catalog import SIZE_IDS, catalog_entry

from .comparison import ChartSeries, ChartSpec
from .scene import Dot, Label, Poly, Scene, nice_ticks

REF_COLORS = ("wa", "hi", "lo")
CHAR_W = 6.6  # 11px 字級的等寬數字／字母約略寬度（px）
NA_PREFIX = "不適用"


def _fmt(step: float) -> Callable[[float], str]:
    digits = next((n for n in range(10) if math.isclose(round(step, n), step)), 10)
    return lambda v: f"{v:.{digits}f}" if digits else f"{v:.0f}"


def _step(span: float) -> float:
    r = span / 4
    p = 10 ** math.floor(math.log10(r))
    return next(k * p for k in (1, 2, 2.5, 5, 10) if k * p >= r)


def _ref_legend(refs: Sequence[tuple[str, float]], width: float, right: float, colors: Sequence[str]) -> list:
    out, x = [], width - right
    for index, (label, _value) in reversed(list(enumerate(refs))):
        color = colors[index % len(colors)]
        x -= sum(7 if c.isascii() else 12 for c in label) + 30
        out += [Poly(((x, 9), (x + 20, 9)), color, 1.5, (5, 3)), Label(x + 24, 13, label, 11, color, mono=False)]
        x -= 6
    return out


def vbars_scene(spec: ChartSpec, width: float, height: float, colors: Sequence[str], *, mark: int | None = None,
                labels: bool = True, y_range: tuple[float, float] | None = None, totals_last: bool = False,
                label_fmt: Callable[[float], str] | None = None, color_of: Callable[[float], str] | None = None,
                ref_colors: Sequence[str] | None = None) -> Scene:
    """直立分組長條：``totals_last`` 時最後一個數列改畫成黑色短橫與數字（壓差分解的總壓差）。"""
    refs = spec.ref_lines
    two_line = all("\n" in c for c in spec.categories)
    left, right, top, bottom = 46, 10, 34 if refs else 18, 42 if two_line else 30
    series = list(spec.series[:-1] if totals_last else spec.series)
    totals = spec.series[-1].values if totals_last else ()
    values = [v for s in series for v in s.values if v is not None] + [v for v in totals if v is not None] + [v for _l, v in refs]
    y0, y1 = min([0.0, *values]), max([0.0, *values])
    if y_range:
        y0, y1 = y_range
    elif values:
        pad = (y1 - y0) * 0.12
        y1 += pad
        if y0 < 0:
            y0 -= pad
    if y1 - y0 <= 1e-12:  # 全部無效或全部相同：給一個可畫的範圍
        y1 = y0 + 1.0
    step = _step(y1 - y0)
    text_of = _fmt(step)
    left = max(left, 26 + CHAR_W * max(len(text_of(y0)), len(text_of(y1))))
    plot_h = height - top - bottom

    def y_of(v: float) -> float:
        return height - bottom - (v - y0) / (y1 - y0) * plot_h

    n = len(spec.categories)
    cw = (width - left - right) / n
    gw = cw * 0.72
    bw = gw / max(1, len(series))
    items: list = []
    tick = math.ceil(y0 / step - 1e-9) * step
    while tick <= y1 + 1e-9:
        items += [Poly(((left, y_of(tick)), (width - right, y_of(tick))), "bd"), Label(left - 5, y_of(tick) + 4, text_of(tick), 11,
                                                                                         anchor="end")]
        tick += step
    items.append(Poly(((left, y_of(0)), (width - right, y_of(0))), "bd2"))
    ref_color = list(ref_colors or REF_COLORS)
    for index, (_label, value) in enumerate(refs):
        items.append(Poly(((left, y_of(value)), (width - right, y_of(value))), ref_color[index % len(ref_color)], 1.5, (6, 4)))
    if refs:
        items += _ref_legend(refs, width, right, ref_color)

    def hits_ref(y: float) -> bool:
        return any(y - 13 < y_of(v) < y + 3 for _l, v in refs)

    for i, category in enumerate(spec.categories):
        cx = left + cw * i + cw / 2
        first, _, second = category.partition("\n")
        items.append(Label(cx, height - bottom + 14, first, 11, "ink2", mono=False, anchor="middle"))
        if second:
            items.append(Label(cx, height - bottom + 28, second, 11, anchor="middle"))
        gap = spec.gaps[i] if i < len(spec.gaps) else ""
        if gap and gap.startswith(NA_PREFIX):
            items.append(Label(cx, y_of(0) - 6, NA_PREFIX, 11, "mu", mono=False, anchor="middle"))
            continue
        if gap:
            items += [Poly(((cx - gw / 2, top), (cx + gw / 2, top), (cx + gw / 2, height - bottom), (cx - gw / 2, height - bottom)),
                           "ers", fill=True, closed=True, stroke=False),
                      Label(cx, (height - bottom + top) / 2, gap, 11, "er", mono=False, anchor="middle")]
            continue
        for j, s in enumerate(series):
            v = s.values[i]
            if v is None:
                continue
            x = cx - gw / 2 + bw * j
            color = color_of(v) if color_of else colors[j % len(colors)]
            y_top, y_base = min(y_of(v), y_of(0)), max(y_of(v), y_of(0))
            items.append(Poly(((x + 1, y_top), (x + bw - 1, y_top), (x + bw - 1, y_base), (x + 1, y_base)), color, fill=True,
                              closed=True, stroke=False))
            if labels:
                ly = y_of(v) - 4 if v >= 0 else y_of(v) + 12
                fill = "ink"
                if hits_ref(ly + 4) and abs(y_of(v) - y_of(0)) > 24:
                    ly = y_of(v) + 15 if v >= 0 else y_of(v) - 6
                    fill = "on" if color == "pr" else "ink"
                elif hits_ref(ly):
                    ly = y_of(v) - 16 if v >= 0 else y_of(v) + 24
                items.append(Label(x + bw / 2, ly, (label_fmt or text_of_value)(v), 11, fill, anchor="middle"))
        if totals and totals[i] is not None:
            v = totals[i]
            items += [Poly(((cx - gw / 2 - 3, y_of(v)), (cx + gw / 2 + 3, y_of(v))), "ink", 2.5),
                      Label(cx, y_of(v) - 6, text_of_value(v), 11, "ink", anchor="middle", halo="sf")]
        if mark == i:
            items.append(Label(cx, top - 5, "目前", 11, "pr", 500, mono=False, anchor="middle"))
    items.append(Label(11, (height - bottom + top) / 2, spec.ylabel, 12, "ink2", 500, mono=False, anchor="middle",
                       rotate=-math.pi / 2))
    return Scene(width, height, (left, top, width - left - right, plot_h), (), tuple(items))


def text_of_value(v: float) -> str:
    """長條頂的數值：兩位小數（樣稿 ``toFixed``），整數值不補零。"""
    return f"{v:.2f}".rstrip("0").rstrip(".") if abs(v) >= 100 else f"{v:.2f}"


def line_scene(spec: ChartSpec, width: float, height: float, colors: Sequence[str], *, y_range: tuple[float, float] | None = None,
               x_range: tuple[float, float] | None = None, x_text: Callable[[float], str] | None = None, dot_r: float = 3.2,
               ref_colors: Sequence[str] | None = None, margins: dict | None = None, x_ticks: Sequence[float] | None = None,
               y_text: Callable[[float], str] | None = None, y_ticks: Sequence[float] | None = None) -> Scene:
    """折線圖（樣稿 ``H.line``）：無值處斷線並標「×」，參考線虛線，圖例列在繪圖區上方。"""
    refs = spec.ref_lines
    m = {"l": 56, "r": 14, "t": 14 + (16 if refs else 0), "b": 40, **(margins or {})}
    if refs and margins and "t" in margins:
        m["t"] += 16  # 參考線圖例佔一列
    xs = list(spec.xs) if spec.xs else [float(i) for i in range(len(spec.categories))]
    pts = [(x, v) for s in spec.series for x, v in zip(xs, s.values, strict=False) if v is not None]
    x0, x1 = x_range or (min(xs), max(xs))
    if y_range:
        y0, y1 = y_range
    else:
        lo = min([v for _x, v in pts] + [r for _l, r in refs] or [0.0])
        hi = max([v for _x, v in pts] + [r for _l, r in refs] or [1.0])
        pad = (hi - lo or abs(lo) or 1) * 0.12
        y0, y1 = lo - pad, hi + pad
    if x1 == x0:
        x1 = x0 + 1
    yt, xt = (list(y_ticks) if y_ticks else nice_ticks(y0, y1, 5)), list(x_ticks) if x_ticks else nice_ticks(x0, x1, 6)
    if y_text and len({y_text(v) for v in yt}) != len(yt):
        y_text = None
    ytext = y_text or _fmt(abs(yt[1] - yt[0]) if len(yt) > 1 else 1)
    xtext = x_text or _fmt(abs(xt[1] - xt[0]) if len(xt) > 1 else 1)
    # 軸標題在 x=13（轉 90°），刻度文字靠右貼著繪圖區：左邊距要放得下最長的刻度文字，否則兩者疊在一起
    m["l"] = max(m["l"], 13 + 9 + 6 + CHAR_W * max((len(ytext(v)) for v in yt), default=0))
    plot_w, plot_h = width - m["l"] - m["r"], height - m["t"] - m["b"]
    # X 刻度文字比刻度間距寬時，在第一個空格換行（與樣稿直立長條圖的兩行標籤同做法），並多留一行高度
    gap = plot_w * min((abs(b - a) for a, b in zip(xt, xt[1:], strict=False)), default=x1 - x0) / (x1 - x0)
    split = any(len(xtext(v)) * CHAR_W > gap - 4 for v in xt)
    if split:
        m["b"] += 13
        plot_h -= 13

    def lines_of(text: str) -> list[str]:
        if not split:
            return [text]
        size = re.match(r"^(\d+\s*分)\s+(.+)$", text)  # 管徑「2分 1/4 in」→「2分」＋「1/4 in」
        return list(size.groups()) if size else text.replace(" ", "\n", 1).split("\n")

    widest = max((len(part) for v in xt for part in lines_of(xtext(v))), default=0) if split else 0
    stride = max(1, math.ceil((widest * CHAR_W * 0.91 + 2) / gap)) if split else 1  # 連換行後都放不下時，隔幾個刻度才標一個

    def sx(v: float) -> float:
        return m["l"] + (v - x0) / (x1 - x0) * plot_w

    def sy(v: float) -> float:
        return height - m["b"] - (v - y0) / (y1 - y0) * plot_h

    items: list = []
    for v in yt:
        items += [Poly(((m["l"], sy(v)), (width - m["r"], sy(v))), "bd"), Label(m["l"] - 6, sy(v) + 4, ytext(v), 11, anchor="end")]
    for index, v in enumerate(xt):
        items.append(Poly(((sx(v), m["t"]), (sx(v), height - m["b"])), "bd", 1, (2, 3)))
        if index % stride:
            continue
        items += [Label(sx(v), height - m["b"] + 15 + 13 * row, part, 10 if split else 11, anchor="middle") for row, part in enumerate(lines_of(xtext(v)))]
    if y0 < 0 < y1:
        items.append(Poly(((m["l"], sy(0)), (width - m["r"], sy(0))), "bd2"))
    for index, (_label, value) in enumerate(refs):
        items.append(Poly(((m["l"], sy(value)), (width - m["r"], sy(value))), (ref_colors or REF_COLORS)[index % len(ref_colors or REF_COLORS)], 1.5, (6, 4)))
    if refs:
        items += _ref_legend(refs, width, m["r"], ref_colors or REF_COLORS)
    items += [Label((width + m["l"] - m["r"]) / 2, height - 6, spec.xlabel, 12, "ink2", 500, mono=False, anchor="middle"),
              Label(13, (height - m["b"] + m["t"]) / 2, spec.ylabel, 12, "ink2", 500, mono=False, anchor="middle",
                    rotate=-math.pi / 2)]
    for j, s in enumerate(spec.series):
        color = colors[j % len(colors)]
        run: list[tuple[float, float]] = []
        dots: list[tuple[float, float]] = []
        for x, v in zip(xs, s.values, strict=False):
            if v is None:
                if len(run) > 1:
                    items.append(Poly(tuple(run), color, 2.2))
                run = []
                items.append(Label(sx(x), height - m["b"] - 6, "×", 13, "er", mono=False, anchor="middle"))
                continue
            run.append((sx(x), sy(v)))
            dots.append((sx(x), sy(v)))
        if len(run) > 1:
            items.append(Poly(tuple(run), color, 2.2))
        if dot_r or len(dots) == 1:
            items += [Dot(px, py, dot_r or 2, color, color, 1.5) for px, py in dots]
    return Scene(width, height, (m["l"], m["t"], plot_w, plot_h), (), tuple(items))


def tube_scene(width: float) -> Scene:
    """五種銅管剖面（同比例；外徑淡色環、內徑白底，樣稿 ``#tube``）。"""
    entries = [catalog_entry(sid) for sid in SIZE_IDS]
    scale = min(4.2, (width - 20) / 5 / 20)
    items: list = []
    for i, e in enumerate(entries):
        cx = width / 10 * (2 * i + 1)
        outer = e.outer_diameter_m * 1000
        inner = e.inner_diameter_in * 25.4 if e.inner_diameter_in is not None else None
        items.append(Dot(cx, 78, outer / 2 * scale, "wa", opacity=0.55))
        if inner is not None:
            items.append(Dot(cx, 78, inner / 2 * scale, "sf", "wa", 1.0))
        items += [Label(cx, 150, f"{e.label} {e.nominal_label}", 11, "ink2", mono=False, anchor="middle"),
                  Label(cx, 165, f"ID {inner:.2f}" if inner is not None else "ID —", 11, anchor="middle")]
    return Scene(width, 170, (0, 0, width, 170), (), tuple(items))


PROFILE_COLORS = ("pr", "lo", "wa", "hi", "ok")


def profile_scene(spec: ChartSpec, width: float, height: float, *, shade: tuple[float, float], joint: float, labels: Sequence[tuple[str, float]],
                  total: float, show_min: bool = False, y_decimals: int = 2) -> Scene:
    """沿程剖面（樣稿 ``drawProf``）：垂直段底色、水平／垂直交接虛線、區段名稱、最低點標示。"""
    ref_colors = ("er", "wa")
    base = line_scene(spec, width, height, PROFILE_COLORS, x_range=(0.0, total), dot_r=0 if len(spec.xs) > 40 else 1.6, ref_colors=ref_colors,
                      x_ticks=nice_ticks(0.0, total, 6), y_text=lambda v: f"{v:.{y_decimals}f}", margins={"t": 14, "b": 40})
    left, right = base.plot[0], 14.0
    bottom = height - base.plot[1] - base.plot[3]  # 下邊距（含換行後多出的一行）
    span = width - left - right

    def sx(v: float) -> float:
        return left + v / total * span

    head = Poly(((sx(shade[0]), 14), (sx(shade[1]), 14), (sx(shade[1]), height - bottom), (sx(shade[0]), height - bottom)), "sf2", fill=True,
                closed=True, stroke=False)
    tail: list = [Poly(((sx(joint), 14), (sx(joint), height - bottom)), "ink2", 1, (4, 3))]
    if not 0 < joint < total:
        tail = []
    for text, x in labels:
        if min(sx(x) - left, width - right - sx(x)) > len(text) * 6:
            tail.append(Label(sx(x), base.plot[1] + 12, text, 11, "ink2", mono=False, anchor="middle"))
    values = spec.series[0].values
    if show_min:
        index = min(range(len(values)), key=lambda i: values[i])
        plot_top, plot_h = base.plot[1], base.plot[3]
        pool = [*values, *(v for _l, v in spec.ref_lines)]
        lo, hi = min(pool), max(pool)
        pad = (hi - lo or abs(lo) or 1) * 0.12
        y0, y1 = lo - pad, hi + pad
        cx, cy = sx(spec.xs[index]), plot_top + (1 - (values[index] - y0) / (y1 - y0)) * plot_h
        unit = spec.ylabel.split("（")[-1].rstrip("）")
        at_left = cx < left + span / 2
        tail += [Dot(cx, cy, 6, "hi", "hi", 1.5),
                 Label(cx + (8 if at_left else -8), cy + (20 if cy < plot_top + plot_h / 2 else -15), f"最低 {values[index]:.2f} {unit}", 11, "hi", 500,
                       anchor="start" if at_left else "end", halo="sf")]
    return Scene(width, height, base.plot, (), (head, *base.overlay, *tail))


_SUPERSCRIPT = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")


def convergence_scene(points: Sequence[tuple[int, float]], width: float, height: float) -> Scene:
    """COP 對 N=400 的相對誤差（對數軸）隨分段數下降；虛線是 COP 收斂門檻 10⁻⁴（樣稿 ``drawCv``）。"""
    if not points:
        return Scene(width, height, (0, 0, width, height), (), (Label(width / 2, height / 2, "無有效資料", anchor="middle"),))
    xs = tuple(math.log2(n) for n, _e in points)
    logs = [math.log10(e) for _, e in points if e > 0]
    low, high = math.floor(min([-11, *logs])) - 1, math.ceil(max([-4, *logs])) + 1
    # 零誤差無法取對數，另留一列並標明為零。
    zero = any(e == 0 for _, e in points)
    values = tuple(math.log10(e) if e > 0 else low - 1 for _, e in points)
    ticks = list(range(-4, low - 1, -max(2, math.ceil((high - low) / 5))))
    ticks.extend(range(-2, high, 2))
    if zero:
        ticks.append(low - 1)
    ticks.sort()
    spec = ChartSpec("conv", "COP 收斂", "log₁₀ 相對誤差", tuple(str(n) for n, _e in points), (ChartSeries("COP 相對誤差", values),), (),
                     (("門檻 10⁻⁴", -4.0),), kind="line", xs=xs, xlabel="")
    return line_scene(spec, width, height, ("pr",), y_range=(low - 1.5 if zero else low, high),
                      x_range=(min(xs) - 0.15, max(xs) + 0.15), x_ticks=xs,
                      x_text=lambda v: f"N={round(2 ** v)}", y_ticks=ticks,
                      y_text=lambda v: "0" if v == low - 1 else "10" + f"{round(v)}".translate(_SUPERSCRIPT), ref_colors=("wa",))
