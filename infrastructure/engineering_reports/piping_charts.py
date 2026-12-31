"""管徑比較圖與銅管剖面圖（Matplotlib）。

只負責把 ``ChartSpec`` 畫成 PNG：無值的類別不畫柱、不連線，改在軸上標示原因；零線與參考線有名稱與單位。
"""

from __future__ import annotations

from domain.number_format import display_number

from typing import Any

from application.engineering.piping_design.comparison import friction_grade

from .figures import SERIES, TEXT, TEXT2, _png, _style, configure_fonts

_GAP_COLOR = "#8a8a8a"


def render_chart(spec: Any) -> bytes | None:
    """畫分類軸長條圖。

參數：
    spec: ChartSpec（categories、series、gaps、ref_lines…）。

回傳：
    PNG bytes；失敗時為 None。"""
    import matplotlib.pyplot as plt

    configure_fonts()
    if not any(v is not None for series in spec.series for v in series.values):
        fig, ax = plt.subplots(figsize=(6.4, 4.0), dpi=130)
        ax.set_axis_off()
        ax.set_title(spec.title, loc="left", fontsize=12)
        reason = "、".join(dict.fromkeys(g for g in spec.gaps if g)) or "沒有可繪製的有效值"
        ax.text(0.5, 0.5, reason, transform=ax.transAxes, ha="center", color=TEXT2, wrap=True)
        return _png(fig)
    if getattr(spec, "kind", "bar") == "line":
        return _render_line(spec, plt)
    fig, ax = plt.subplots(figsize=(6.4, 4.0), dpi=130)
    count = len(spec.series)
    width = 0.8 / max(count, 1)
    xs = range(len(spec.categories))
    for index, series in enumerate(spec.series):
        offset = (index - (count - 1) / 2.0) * width
        for x, value in zip(xs, series.values):
            if value is None:
                continue
            color = SERIES[index % len(SERIES)]
            if spec.key.startswith("dt_") and spec.ref_lines:
                color = {"ok": "#2E7D4F", "wa": "#B7791F", "hi": "#C2410C"}[friction_grade(value, spec.ref_lines)]
            ax.bar(x + offset, value, width * 0.92, color=color,
                   label=series.name if x == _first_index(series.values) else None)
            ax.annotate(display_number(value, '.3g'), (x + offset, value), ha="center", va="bottom" if value >= 0 else "top",
                        fontsize=7, color=TEXT, xytext=(0, 2 if value >= 0 else -2), textcoords="offset points")
    for label, value in spec.ref_lines:
        ax.axhline(value, color=TEXT2, linestyle="--", linewidth=1.0)
        ax.annotate(label, (1.0, value), xycoords=("axes fraction", "data"), ha="right", va="bottom", fontsize=7,
                    color=TEXT2, xytext=(-2, 2), textcoords="offset points")
    if spec.signed or any(v is not None and v < 0 for s in spec.series for v in s.values):
        ax.axhline(0, color=TEXT, linewidth=0.8)
    ax.set_xlim(-0.5, len(spec.categories) - 0.5)
    ax.set_xticks(list(xs))
    ax.set_xticklabels(spec.categories, fontsize=8)
    _style(ax, spec.title, "管徑", spec.ylabel)
    for x, gap in zip(xs, spec.gaps or ("",) * len(spec.categories)):
        if gap:
            ax.annotate(f"×\n{gap}", (x, 0.02), xycoords=("data", "axes fraction"), ha="center", va="bottom",
                        fontsize=7, color=_GAP_COLOR)
    if spec.zero_based and not spec.signed:
        low, high = ax.get_ylim()
        ax.set_ylim(min(0.0, low), high * 1.08 if high > 0 else high)
    else:
        low, high = ax.get_ylim()
        pad = (high - low) * 0.08
        ax.set_ylim(low - pad, high + pad)
    if count > 1:
        ax.legend(fontsize=7, frameon=False, loc="best")
    fig.text(0.01, 0.005, spec.caption, fontsize=6, color=TEXT2, ha="left", va="bottom")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    return _png(fig)


def _render_line(spec: Any, plt: Any) -> bytes | None:
    """數值軸折線：無值處斷線（不內插、不當零），並在該 X 位置標出原因。"""
    fig, ax = plt.subplots(figsize=(6.4, 4.0), dpi=130)
    xs = list(spec.xs)
    for index, series in enumerate(spec.series):
        ys = [float("nan") if v is None else v for v in series.values]
        ax.plot(xs, ys, marker="o" if len(xs) <= 40 else None, markersize=3.5, linewidth=1.6, color=SERIES[index % len(SERIES)], label=series.name)
    for label, value in spec.ref_lines:
        ax.axhline(value, color=TEXT2, linestyle="--", linewidth=1.0)
        ax.annotate(label, (1.0, value), xycoords=("axes fraction", "data"), ha="right", va="bottom", fontsize=7,
                    color=TEXT2, xytext=(-2, 2), textcoords="offset points")
    for x, gap in zip(xs, spec.gaps or ("",) * len(xs)):
        if gap:
            ax.annotate("×", (x, 0.02), xycoords=("data", "axes fraction"), ha="center", fontsize=8, color=_GAP_COLOR)
    ax.ticklabel_format(useOffset=False, style="plain", axis="both")
    _style(ax, spec.title, spec.xlabel, spec.ylabel)
    if len(spec.series) > 1:
        ax.legend(fontsize=7, frameon=False, loc="best")
    gap_notes = sorted({g for g in spec.gaps if g})
    if gap_notes:
        ax.text(0.01, 0.98, "× " + "／".join(gap_notes), transform=ax.transAxes, va="top", fontsize=7, color=_GAP_COLOR)
    fig.text(0.01, 0.005, spec.caption, fontsize=6, color=TEXT2, ha="left", va="bottom")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    return _png(fig)


def _first_index(values: tuple) -> int:
    return next((i for i, v in enumerate(values) if v is not None), -1)


def render_sections(entries: list[tuple[str, float, float | None]]) -> bytes | None:
    """同一比例的 2～6 分銅管剖面（銅壁與流通區）。

參數：
    entries: (標籤, 外徑 mm, 內徑 mm 或 None)。

回傳：
    PNG bytes。"""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle

    configure_fonts()
    fig, ax = plt.subplots(figsize=(7.2, 2.6), dpi=130)
    x = 0.0
    for label, od, idia in entries:
        r_out = od / 2.0
        x += r_out
        ax.add_patch(Circle((x, 0), r_out, facecolor="#b87333", edgecolor=TEXT, linewidth=0.8))
        if idia is not None:
            ax.add_patch(Circle((x, 0), idia / 2.0, facecolor="white", edgecolor=TEXT, linewidth=0.6))
        text = f"{label}\nOD {od:.2f}\n" + ("ID 待核對" if idia is None else f"ID {idia:.3f}\n壁厚 {(od - idia) / 2:.3f}")
        ax.annotate(text, (x, -r_out), ha="center", va="top", fontsize=6.5, color=TEXT, xytext=(0, -3), textcoords="offset points")
        x += r_out + 2.0
    ax.set_xlim(-1, x)
    ax.set_ylim(-max(o for _l, o, _i in entries) / 2 - 9, max(o for _l, o, _i in entries) / 2 + 2)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title("2～6 分軟質盤管剖面（同一比例，單位 mm；工程示意，非施工尺寸）", fontsize=9, color=TEXT)
    fig.tight_layout()
    return _png(fig)
