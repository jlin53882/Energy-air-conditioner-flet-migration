"""P-h／T-s 熱力圖（Matplotlib）：飽和線通到臨界點、三區淡底、蒸發／冷凝飽和壓力虛線、流向箭頭、
無管路基準最上層，以及各元件的放大視窗。

只負責繪圖；資料（飽和線、各循環過程線、狀態點）由 application 的 ``diagrams`` 準備。
"""

from __future__ import annotations

from chart.axis_format import scientific_axes
from domain.number_format import display_number

from typing import Any

from application.engineering.piping_design.thermo_scene import overview_bounds, phase_labels, pressure_ticks

from .figures import TEXT, TEXT2, configure_fonts

CYCLE = "#115E63"
BASELINE = "#D32F2F"
REGION_LIQUID = "#d7ecf7"
REGION_TWO = "#eef0ee"
REGION_VAPOR = "#fdebc8"
SAT = "#7c7c7c"
ISO = "#9a9a9a"
FIG_SIZE = (9.6, 5.6)
DPI = 120

# 元件 → 放大視窗涵蓋的狀態點
COMPONENT_POINTS = {"compressor": ("1", "2,3"), "condenser": ("2,3", "4"), "liquid": ("4", "5"),
                    "valve": ("5", "6,7"), "evaporator": ("6,7", "8"), "suction": ("8", "1")}
OUTDOOR_POINTS = {**COMPONENT_POINTS, "condenser": ("2,3", "4,5"), "valve": ("4,5", "6"), "liquid": ("6", "7"), "evaporator": ("7", "8")}
PATH_COMPONENT = {"壓縮機": "compressor", "冷凝器": "condenser", "液管": "liquid", "細管": "liquid", "膨脹閥": "valve",
                  "蒸發器": "evaporator", "吸氣管": "suction"}
# 標號偏移（點，x 右為正、y 上為正）
LABEL_OFFSET = {
    "ph": {"1": (14, -20), "2,3": (10, 10), "4": (-22, 14), "5": (14, -22), "6,7": (-34, -18), "4,5": (-22, 14), "6": (-34, 12), "7": (8, -22), "8": (-18, 16)},
    "ts": {"1": (14, -18), "2,3": (10, 8), "4": (-22, 12), "5": (-22, -18), "6,7": (-34, -16), "4,5": (-22, 12), "6": (-34, 12), "7": (8, -20), "8": (-20, 14)},
}


def _fmt_t(value_c: float) -> str:
    return display_number(round(value_c, 2), 'g')


def _view(points: list[tuple[float, float]], pad: float = 0.18) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    dx = max(max(xs) - min(xs), 1e-9)
    dy = max(max(ys) - min(ys), 1e-9)
    return min(xs) - pad * dx, max(xs) + pad * dx, min(ys) - pad * dy, max(ys) + pad * dy


def _arrow(ax: Any, pts: list[tuple[float, float]], color: str, lw: float) -> None:
    """在過程線螢幕長度的中點加流向箭頭（太短的線不加）。"""
    disp = ax.transData.transform(pts)
    lengths = [0.0]
    for i in range(1, len(disp)):
        lengths.append(lengths[-1] + float(((disp[i] - disp[i - 1]) ** 2).sum() ** 0.5))
    if lengths[-1] < 46:
        return
    half = lengths[-1] / 2
    i = 1
    while lengths[i] < half:
        i += 1
    span = (lengths[i] - lengths[i - 1]) or 1.0
    t = (half - lengths[i - 1]) / span
    ux = pts[i - 1][0] + (pts[i][0] - pts[i - 1][0]) * t
    uy = pts[i - 1][1] + (pts[i][1] - pts[i - 1][1]) * t
    back = max(0.0, t - 0.08)
    bx = pts[i - 1][0] + (pts[i][0] - pts[i - 1][0]) * back
    by = pts[i - 1][1] + (pts[i][1] - pts[i - 1][1]) * back
    ax.annotate("", xy=(ux, uy), xytext=(bx, by), zorder=6,
                arrowprops={"arrowstyle": "-|>", "color": color, "lw": 0, "mutation_scale": 15 + lw * 2})


def render_thermo_diagram(dome: Any, diagrams: list[Any], kind: str, selected: str = "", zoom: str = "",
                          p_scale: float = 1.0, p_label: str = "kPa(abs)") -> bytes | None:
    """畫 P-h（絕對壓力、對數軸）或 T-s 圖。

參數：
    dome: Dome（飽和液線、飽和氣線與臨界點）。
    diagrams: CycleDiagram 清單（第一個為目前案例，第二個若有為無管路基準）。
    kind: ``ph`` 或 ``ts``。
    selected: 強調的狀態編號（例如 ``2,3``）；空字串表示依 ``zoom`` 強調元件。
    zoom: 元件鍵（compressor…suction）；空字串為整個循環。
    p_scale: 壓力刻度換算（kPa → 顯示單位）；只影響刻度文字。
    p_label: 壓力單位文字。

回傳：
    PNG bytes。"""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.ticker import FixedLocator, FuncFormatter, MaxNLocator, NullLocator

    configure_fonts()
    ph = kind == "ph"
    fig = plt.figure(figsize=FIG_SIZE, dpi=DPI, layout="constrained")
    ax = fig.add_subplot(1, 1, 1)

    def xy(pt: Any) -> tuple[float, float]:
        return (pt.h / 1000.0, pt.p / 1000.0) if ph else (pt.s / 1000.0, pt.t - 273.15)

    current = diagrams[0]
    baseline = diagrams[1] if len(diagrams) > 1 else None
    liquid = [xy(p) for p in dome.liquid]
    vapor = [xy(p) for p in dome.vapor]
    crit = xy(dome.critical) if dome.critical is not None else None
    label_pts = {key: xy(point) for key, point in current.labelled}

    # ----- 視窗 -----
    points = OUTDOOR_POINTS if current.outdoor else COMPONENT_POINTS
    zoomed = bool(zoom) and zoom in points
    if zoomed:
        window = [label_pts[k] for k in points[zoom] if k in label_pts]
        for diagram in diagrams:
            for path in diagram.paths:
                if PATH_COMPONENT.get(path.name.split(" ")[0]) == zoom:
                    window += [xy(p) for p in path.points]
        for diagram in diagrams:
            lab = {key: xy(point) for key, point in diagram.labelled}
            window += [lab[k] for k in points[zoom] if k in lab]
        x0, x1, y0, y1 = _view(window)
    else:
        x0, x1, y0, y1 = overview_bounds(dome, diagrams, ph)

    if ph and not zoomed:
        ax.set_yscale("log")
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)

    # ----- 三區淡底與飽和線 -----
    if liquid and vapor and crit is not None:
        top = crit[1]
        low = y0 if not (ph and not zoomed) else y0 / 2
        ax.fill(*zip(*(liquid + [(x0 - (x1 - x0), top), (x0 - (x1 - x0), low)])), color=REGION_LIQUID, alpha=0.55,
                lw=0, zorder=1)
        ax.fill(*zip(*(liquid + vapor[::-1])), color=REGION_TWO, alpha=0.9, lw=0, zorder=1)
        ax.fill(*zip(*(vapor + [(x1 + (x1 - x0), top), (x1 + (x1 - x0), low)])), color=REGION_VAPOR, alpha=0.5, lw=0,
                zorder=1)
        ax.plot(*zip(*(liquid + vapor[::-1][1:])), color=SAT, lw=1.3, zorder=2)
        ax.plot([crit[0]], [crit[1]], "o", color=SAT, ms=4, zorder=2)
    else:
        for line in (liquid, vapor):
            ax.plot(*zip(*line), color=SAT, lw=1.3, zorder=2)

    # ----- 蒸發、冷凝飽和壓力（溫度）虛線 -----
    iso = []
    for diagram_t, diagram_p, name in ((current.evaporating, current.evaporating, "蒸發"),
                                       (current.condensing, current.condensing, "冷凝")):
        t_k, p_pa = diagram_t
        if p_pa <= 0:
            continue
        shown = p_pa / 1000.0 if ph else t_k - 273.15
        label = f"{name} {_fmt_t(t_k - 273.15)} °C・{p_pa / 1000.0 * p_scale:.{1 if p_scale == 1 else 3}f} {p_label}"
        iso.append((shown, label, name))
        ax.axhline(shown, color=ISO, lw=1.0, ls=(0, (2, 4)), zorder=2)
    if not zoomed:
        mid_x = x0 + (x1 - x0) * 0.48
        for shown, label, name in iso:
            above = name == "冷凝"
            ax.annotate(label, (mid_x, shown), xytext=(0, 6 if above else -14), textcoords="offset points",
                        ha="center", fontsize=9, color=TEXT2, zorder=3)
        regions = phase_labels(dome, current, ph, (x0, x1, y0, y1))
        for x, y, name in regions:
            ax.text(x, y, name, ha="center", va="center", fontsize=11, color=TEXT2, alpha=0.9, zorder=2)
        if crit is not None:
            ax.annotate("臨界點", crit, xytext=(7, 6), textcoords="offset points", fontsize=9, color=TEXT2)
    else:
        for shown, label, name in iso:
            if not (min(y0, y1) < shown < max(y0, y1)):
                continue
            if name == "冷凝":
                ax.annotate(label, (x0, shown), xytext=(6, 5), textcoords="offset points", ha="left", fontsize=9,
                            color=TEXT2, zorder=3)
            else:
                ax.annotate(label, (x1, shown), xytext=(-6, -14), textcoords="offset points", ha="right", fontsize=9,
                            color=TEXT2, zorder=3)

    # ----- 循環線：目前案例，再疊基準（最上層） -----
    for path in current.paths:
        pts = [xy(p) for p in path.points]
        if len(pts) < 2:
            continue
        comp = PATH_COMPONENT.get(path.name.split(" ")[0])
        on = zoomed and comp == zoom
        lw = 4.2 if on else 2.6
        ax.plot(*zip(*pts), color=CYCLE, lw=lw, ls="-" if path.kind == "calc" else "--", zorder=4,
                solid_capstyle="round", alpha=1.0 if (on or not zoomed) else 0.7)
        _arrow(ax, pts, CYCLE, lw)
    if baseline is not None:
        for path in baseline.paths:
            pts = [xy(p) for p in path.points]
            if len(pts) < 2:
                continue
            ax.plot(*zip(*pts), color=BASELINE, lw=3.0, ls=(0, (6, 3)), zorder=8)

    # ----- 軸與刻度 -----
    if ph and not zoomed:
        ax.yaxis.set_major_locator(FixedLocator(pressure_ticks(y0, y1)))
        ax.yaxis.set_minor_locator(NullLocator())
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: _p_text(v, p_scale)))
        ax.xaxis.set_major_locator(MaxNLocator(6))
    else:
        ax.xaxis.set_major_locator(MaxNLocator(6, steps=[1, 2, 2.5, 5, 10]))
        ax.yaxis.set_major_locator(MaxNLocator(6, steps=[1, 2, 2.5, 5, 10]))
        ax.xaxis.set_major_formatter(_plain_formatter(x1 - x0))  # 不用 +2.752e2 這種偏移與 e 記號
        ax.yaxis.set_major_formatter(_plain_formatter(abs(y1 - y0), p_scale if ph else 1.0))
    ax.set_xlabel("比焓 h（kJ/kg）" if ph else "比熵 s（kJ/(kg·K)）", color=TEXT2, fontsize=11)
    ax.set_ylabel(f"壓力 P（{p_label}{'，對數軸' if ph and not zoomed else ''}）" if ph else "溫度 T（°C）",
                  color=TEXT2, fontsize=11)
    ax.grid(True, color="#dddddd", lw=0.7, zorder=0)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#bdbdbd")
    ax.tick_params(colors=TEXT2, labelsize=10)

    # ----- 狀態點與標號 -----
    want = set(selected.split(",")) if selected else set()
    comp_pts = set(points.get(zoom, ())) if zoomed else set()
    offsets = LABEL_OFFSET["ph" if ph else "ts"]
    for key, (x, y) in label_pts.items():
        if not (min(x0, x1) - 1e-9 <= x <= max(x0, x1) + 1e-9 and min(y0, y1) <= y <= max(y0, y1)):
            continue
        on = bool(want & set(key.split(","))) or key in comp_pts
        ax.plot([x], [y], "o", ms=9 if on else 7, mfc=TEXT if on else CYCLE, mec="white", mew=1.8, zorder=9)
        dx, dy = (10, 10) if zoomed else offsets.get(key, (10, 10))
        far = (dx * dx + dy * dy) ** 0.5 > 16 and not zoomed
        ax.annotate(key, (x, y), xytext=(dx, dy), textcoords="offset points", fontsize=11, fontweight="bold",
                    color=TEXT, zorder=10, ha="left" if dx >= 0 else "right",
                    arrowprops={"arrowstyle": "-", "color": "#888888", "lw": 0.8, "shrinkA": 0, "shrinkB": 5}
                    if far else None)

    title = f"{dome.fluid} P-h 圖" if ph else f"{dome.fluid} T-s 圖"
    ax.set_title(title, color=TEXT, fontsize=13, loc="left")
    if baseline is not None and not zoomed:
        gap = _baseline_gap(current, baseline)
        ax.text(0.5, 1.02, f"紅色虛線＝無管路基準，與目前案例的最大管端壓差比例約 {gap:.1f}%，選{'細管' if current.outdoor else '液管'}或吸氣管看放大。",
                transform=ax.transAxes, ha="center", va="bottom", fontsize=9.5, color=BASELINE)
    handles = [Line2D([], [], color=CYCLE, lw=2.6, label="目前案例（含管路）"),
               Line2D([], [], color=CYCLE, lw=2.0, ls="--", label="節流（等焓）")]
    if baseline is not None:
        handles.append(Line2D([], [], color=BASELINE, lw=3.0, ls=(0, (6, 3)), label="無管路基準"))
    handles += [Line2D([], [], color=SAT, lw=1.3, label="飽和線"),
                Line2D([], [], color=ISO, lw=1.0, ls=(0, (2, 4)), label="蒸發／冷凝飽和壓力" if ph else "蒸發／冷凝飽和溫度")]
    fig.legend(handles=handles, loc="outside lower center", ncol=len(handles), fontsize=9.5, frameon=False)
    return _png_keep_size(fig)


def _plain_formatter(span: float, scale: float = 1.0) -> Any:
    """依視窗大小決定小數位的刻度文字（不使用偏移或 e 記號）。"""
    import math

    from matplotlib.ticker import FuncFormatter

    digits = max(0, math.ceil(-math.log10(max(span * scale, 1e-12) / 5)))
    return FuncFormatter(lambda v, _p: f"{v * scale:.{digits}f}")


def _p_text(value_kpa: float, scale: float) -> str:
    shown = value_kpa * scale
    if scale == 1.0:
        return display_number(shown, 'g')
    return f"{shown:.0f}" if shown >= 100 else f"{shown:.1f}" if shown >= 10 else f"{shown:.2f}"


def _baseline_gap(current: Any, baseline: Any) -> float:
    """目前案例與無管路基準在狀態 1、5 的壓力差百分比（取較大者；室外節流改比狀態 1、6）。"""
    cur = {key: p for key, p in current.labelled}
    base = {key: p for key, p in baseline.labelled}
    gaps = [abs(base[k].p - cur[k].p) / base[k].p * 100.0 for k in ("1", "6" if current.outdoor else "5") if k in cur and k in base and base[k].p]
    return max(gaps) if gaps else 0.0


def _png_keep_size(fig: Any) -> bytes:
    """輸出 PNG（保持圖面尺寸，不再呼叫 tight_layout）。"""
    import io

    import matplotlib.pyplot as plt

    scientific_axes(fig)
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=DPI, facecolor="white")
    plt.close(fig)
    return buffer.getvalue()


__all__ = ["render_thermo_diagram"]
