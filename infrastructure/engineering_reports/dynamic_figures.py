"""第二階段圖表（Matplotlib）：時間序列、案例比較與敏感度。

只把模型輸出畫成圖，不做任何工程計算；未知值（None）畫成缺口，不補 0。溫度以 °C、功率以 kW 顯示（顯示用換算）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .figures import SERIES, _png, _style, configure_fonts, plt
from domain.number_text import plain

NAN = float("nan")


def _c(values: Sequence[Any]) -> list[float]:
    return [NAN if v is None else v - 273.15 for v in values]


def _kw(values: Sequence[Any]) -> list[float]:
    return [NAN if v is None else v / 1000.0 for v in values]


def _shade_off(ax: Any, minutes: list[float], on: Sequence[Any]) -> None:
    """停機時段以淺灰底標示。"""
    start = None
    for i, flag in enumerate(on):
        if not flag and start is None:
            start = minutes[i]
        if flag and start is not None:
            ax.axvspan(start, minutes[i], color="#f1f1f1", linewidth=0)
            start = None
    if start is not None:
        ax.axvspan(start, minutes[-1], color="#f1f1f1", linewidth=0)


def timeseries_png(columns: Mapping[str, Sequence[Any]], title: str) -> bytes:
    """一個情境的時間序列（溫度、熱量與功率、頻率與瞬時 COP）。

參數：
    columns: 含衍生欄的時間序列。
    title: 圖標題。

回傳：
    PNG bytes。"""
    configure_fonts()
    minutes = [t / 60.0 for t in columns["time_s"]]
    has_room = any(v is not None for v in columns.get("room_k", []))
    fig, axes = plt.subplots(3, 1, figsize=(9.0, 9.2), sharex=True)
    ax = axes[0]
    _shade_off(ax, minutes, columns["compressor_on"])
    ax.plot(minutes, _c(columns["cold_tank_k"]), color=SERIES[0], label="冰水桶")
    ax.plot(minutes, _c(columns["hot_tank_k"]), color=SERIES[1], label="熱水桶")
    if has_room:
        ax.plot(minutes, _c(columns["room_k"]), color=SERIES[2], label="室溫")
    ax.plot(minutes, _c(columns["Te_k"]), color=SERIES[0], linestyle=":", label="蒸發溫度")
    ax.plot(minutes, _c(columns["Tc_k"]), color=SERIES[1], linestyle=":", label="冷凝溫度")
    _style(ax, f"{title}：溫度（灰底＝壓縮機停機）", "", "°C")
    ax.legend(loc="upper right", ncol=5, fontsize=8, frameon=False)
    ax = axes[1]
    _shade_off(ax, minutes, columns["compressor_on"])
    ax.plot(minutes, _kw(columns["Q_cool_useful_w"]), color=SERIES[0], label="有效冷量（FCU 全熱）")
    ax.plot(minutes, _kw(columns["Q_fcu_latent_w"]), color=SERIES[4], label="FCU 潛熱")
    ax.plot(minutes, _kw(columns["Q_heat_useful_w"]), color=SERIES[1], label="有效熱量（負載取熱）")
    ax.plot(minutes, _kw(columns["Q_outdoor_reject_w"]), color=SERIES[3], linestyle="--", label="室外排熱（非有效熱）")
    ax.plot(minutes, _kw(columns["P_comp_el_w"]), color="#191919", label="壓縮機電功率")
    _style(ax, "熱量與電功率", "", "kW")
    ax.legend(loc="upper right", ncol=3, fontsize=8, frameon=False)
    ax = axes[2]
    _shade_off(ax, minutes, columns["compressor_on"])
    ax.plot(minutes, columns["frequency_hz"], color=SERIES[5], label="壓縮機頻率 Hz")
    twin = ax.twinx()
    twin.plot(minutes, [NAN if v is None else v for v in columns["cop_cycle"]], color=SERIES[0], label="瞬時循環 COP")
    twin.plot(minutes, [NAN if v is None else v for v in columns["cop_system_cooling"]], color=SERIES[1],
              label="瞬時系統冷房 COP（部分邊界）")
    twin.set_ylabel("COP", color="#666666")
    twin.tick_params(colors="#666666")
    for side in ("top",):
        twin.spines[side].set_visible(False)
    _style(ax, "頻率與瞬時 COP（停機時 COP 未定義，畫成缺口）", "模擬時間（分鐘）", "Hz")
    lines = ax.get_lines() + twin.get_lines()
    ax.legend(lines, [line.get_label() for line in lines], loc="upper right", ncol=3, fontsize=8, frameon=False)
    return _png(fig)


def comparison_png(title: str, labels: Sequence[str], electric_kwh: Sequence[float | None], cooling_kwh: Sequence[float | None],
                   cop: Sequence[float | None], flagged: Sequence[bool]) -> bytes:
    """案例比較長條圖（已知電能、有效冷量、系統冷房整段 COP）。不可直接比較的變體以斜線標示。"""
    configure_fonts()
    fig, axes = plt.subplots(1, 3, figsize=(11.0, 0.5 * len(labels) + 2.2), sharey=True)
    y = list(range(len(labels)))
    for ax, values, name, color in ((axes[0], electric_kwh, "已知電能 kWh", "#191919"), (axes[1], cooling_kwh, "有效冷量 kWh", SERIES[0]),
                                    (axes[2], cop, "系統冷房整段 COP（部分邊界）", SERIES[1])):
        bars = ax.barh(y, [0.0 if v is None else v for v in values], color=color, height=0.6)
        for bar, flag, value in zip(bars, flagged, values):
            if flag:
                bar.set_hatch("///")
                bar.set_alpha(0.55)
            ax.text(bar.get_width(), bar.get_y() + bar.get_height() / 2, " 未知" if value is None else f" {plain(value, 3)}", va="center", fontsize=8)
        _style(ax, name, "", "")
        ax.set_yticks(y)
        ax.set_yticklabels(labels, fontsize=8)
        ax.invert_yaxis()
        ax.margins(x=0.18)
    fig.suptitle(f"{title}（斜線＝與基準不可直接比較）", fontsize=11, x=0.01, ha="left")
    return _png(fig)


def sensitivity_png(rows: Sequence[Mapping[str, Any]]) -> bytes | None:
    """單參數掃描的敏感度（系統冷房整段 COP 在掃描區間兩端相對基準的變化）。"""
    usable = [r for r in rows if r["spans"]["cop_system_cooling"]["relative"] is not None]
    if not usable:
        return None
    configure_fonts()
    fig, ax = plt.subplots(figsize=(9.0, 0.45 * len(usable) + 1.8))
    for i, r in enumerate(usable):
        span = r["spans"]["cop_system_cooling"]
        base = span["base"]
        low, high = (v / base - 1.0 for v in span["values"])
        ax.barh(i, low * 100, color=SERIES[0], height=0.6)
        ax.barh(i, high * 100, color=SERIES[1], height=0.6)
    ax.axvline(0.0, color="#666666", linewidth=0.8)
    ax.set_yticks(range(len(usable)))
    ax.set_yticklabels([f"{r['name']}（{plain(r['values'][0])}–{plain(r['values'][1])} {r['unit']}）" for r in usable], fontsize=8)
    ax.invert_yaxis()
    _style(ax, "單參數掃描：系統冷房整段 COP 相對基準的變化（藍＝區間下限、橘＝上限）", "相對基準的變化 %", "")
    return _png(fig)


def save_png(data: bytes, path: Path) -> Path:
    """原子寫出 PNG。"""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path
