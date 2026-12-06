"""第一階段報告圖表（Matplotlib，Agg 後端，靜態 PNG）。

- 不打包字型：只使用系統已安裝的 CJK 字型（依序尋找 WenQuanYi Zen Hei、Noto Sans CJK）；找不到時退回預設字型並在
  回傳的警示中說明（中文可能無法顯示）。
- P-h／T-s 圖重用專案既有的熱力圖繪製函式，由組合根以 ``cycle_diagram`` 注入（infrastructure 不匯入 Flet_ui）。
- 每張圖的數據都直接取自案例結果，不另行模擬或補點。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

# 參考調色盤（淺色表面）前三個類別色：固定順序指派。
SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17")
TEXT, TEXT2, GRID = "#191919", "#666666", "#e3e3e3"
CJK_FONT_CANDIDATES = ("WenQuanYi Zen Hei", "Noto Sans CJK TC", "Noto Sans CJK JP", "Noto Sans CJK SC")

CycleDiagram = Callable[[str, str, list[dict[str, Any]], str], Any]


def configure_fonts() -> str | None:
    """設定 Matplotlib 使用系統 CJK 字型。

回傳：
    使用的字型名稱；找不到時 None。"""
    names = {f.name for f in font_manager.fontManager.ttflist}
    for name in CJK_FONT_CANDIDATES:
        if name in names:
            plt.rcParams["font.sans-serif"] = [name, "DejaVu Sans"]
            # 以字型清單作為 family：Matplotlib 逐字回退，CJK 字型缺的字（例如 − U+2212）改用 DejaVu Sans
            plt.rcParams["font.family"] = [name, "DejaVu Sans"]
            plt.rcParams["axes.unicode_minus"] = False
            return name
    return None


def _style(ax: Any, title: str, xlabel: str, ylabel: str) -> None:
    """共用軸樣式（淡格線、無上右框）。"""
    ax.set_title(title, color=TEXT, fontsize=12, loc="left")
    ax.set_xlabel(xlabel, color=TEXT2)
    ax.set_ylabel(ylabel, color=TEXT2)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#bdbdbd")
    ax.tick_params(colors=TEXT2)


def _save(fig: Any, path: Path) -> Path:
    """儲存並關閉（存檔前重新套用 CJK 字型：既有繪圖模組匯入時會覆寫全域字型清單）。"""
    configure_fonts()
    fig.tight_layout()
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)
    return path


def build_figures(outcomes: Mapping[str, Any], out_dir: Path, cycle_diagram: CycleDiagram | None = None) -> tuple[dict[str, Path], list[str]]:
    """產生全部圖表。

參數：
    outcomes: 案例結果（含 raw）。
    out_dir: 圖檔目錄（呼叫端保證已建立且位於輸出根目錄內）。
    cycle_diagram: 既有熱力圖函式 (fluid, diagram, points, reference_state) → matplotlib Figure。

回傳：
    (圖名 → 路徑, 警示)。"""
    warnings: list[str] = []
    if configure_fonts() is None:
        warnings.append("系統未找到 CJK 字型：圖中中文可能無法顯示")
    figs: dict[str, Path] = {}
    c01 = outcomes.get("C01")
    if c01 is not None and "C01-D" in c01.raw:
        run = c01.raw["C01-D"]
        points = [{"input_type": "P-h", "P_Pa": s.pressure_pa, "H_J_kg": s.enthalpy_j_kg, "label": s.key if i < 4 else ""}
                  for i, s in enumerate(run.cycle.cycle_path)]
        for name, diagram, pts in (("C01_ph", "P-h", points), ("C01_ts", "T-s", points)):
            if cycle_diagram is None:
                warnings.append(f"未注入熱力圖繪製函式，未產生 {diagram} 圖")
                continue
            try:
                fig = cycle_diagram(run.cycle.fluid, diagram, pts, run.cycle.reference_state)
                fig.set_size_inches(8, 5.5)
                ax = fig.axes[0]
                ax.set_title("")  # 既有函式的置中標題，改由下方靠左標題取代
                ax.set_title(f"C01-D R410A 指定設計點 {diagram} 圖（理論示範，ASHRAE 基準）", loc="left", fontsize=11)
                figs[name] = _save(fig, out_dir / f"{name}.png")
            except Exception as exc:  # noqa: BLE001 - 圖表失敗不可中斷報告，但必須揭露
                warnings.append(f"{diagram} 圖產生失敗：{type(exc).__name__}: {exc}")
    c03 = outcomes.get("C03")
    if c03 is not None and "suction_scan" in c03.raw:
        scan = c03.raw["suction_scan"]
        fig, ax = plt.subplots(figsize=(7.5, 4.5))
        series: dict[str, list[tuple[float, float]]] = {}
        for p in scan:
            if p.dp_total_pa is not None:
                series.setdefault(p.diameter_label, []).append((p.length_m, p.dp_total_pa / 1000.0))
        for i, (label, pts) in enumerate(series.items()):
            pts.sort()
            ax.plot([x for x, _ in pts], [y for _, y in pts], color=SERIES[i % 3], linewidth=2, marker="o", markersize=6, label=label)
            ax.annotate(label, pts[-1], textcoords="offset points", xytext=(6, 0), color=TEXT, fontsize=9, va="center")
        _style(ax, "C03 吸氣管壓降掃描（長度為示範情境）", "管長 L [m]", "Δp [kPa]")
        ax.legend(frameon=False, fontsize=9)
        figs["C03_scan"] = _save(fig, out_dir / "C03_scan.png")
    c04 = outcomes.get("C04")
    if c04 is not None and "inventory_complete_demo" in c04.raw:
        inv = c04.raw["inventory_complete_demo"]
        lines = [x for x in inv.lines if x.counted and x.mass_kg is not None]
        lines.sort(key=lambda x: x.mass_kg)
        fig, ax = plt.subplots(figsize=(7.5, 4.8))
        ax.barh([f"{x.item_id} {x.component}" for x in lines], [x.mass_kg * 1000 for x in lines], color=SERIES[0], height=0.6)
        for i, x in enumerate(lines):
            ax.text(x.mass_kg * 1000, i, f" {x.mass_kg * 1000:.0f} g", va="center", color=TEXT, fontsize=9)
        _style(ax, f"C04 完整示範存量分布（已知小計 {inv.known_subtotal_kg:.3f} kg，容積為示範）", "質量 [g]", "")
        figs["C04_inventory"] = _save(fig, out_dir / "C04_inventory.png")
    c05 = outcomes.get("C05")
    if c05 is not None:
        variants = [k for k in c05.raw if c05.raw[k]["result"].cops]
        boundaries = ("循環", "主機", "系統")
        fig, ax = plt.subplots(figsize=(8, 4.6))
        width = 0.25
        for j, b in enumerate(boundaries):
            xs, ys = [], []
            for i, k in enumerate(variants):
                cop = next((c for c in c05.raw[k]["result"].cops if c.boundary == b), None)
                if cop is not None and cop.value is not None:
                    xs.append(i + (j - 1) * width)
                    ys.append(cop.value)
                    mark = "" if cop.status == "complete" else "*"
                    ax.text(xs[-1], ys[-1], f"{cop.value:.2f}{mark}", ha="center", va="bottom", fontsize=8, color=TEXT)
            ax.bar(xs, ys, width=width - 0.03, color=SERIES[j], label=f"{b} COP")
        ax.set_xticks(range(len(variants)), variants)
        _style(ax, "C05 共同運轉點 COP（三種邊界；* = 部分邊界，未含未知電力）", "", "COP [—]")
        ax.legend(frameon=False, fontsize=9, ncols=3)
        figs["C05_cop"] = _save(fig, out_dir / "C05_cop.png")
    c06 = outcomes.get("C06")
    if c06 is not None:
        fig, ax = plt.subplots(figsize=(7.5, 4.5))
        for i, (key, label) in enumerate((("demo", "§10.1 示範（9 kW 入、12 kW 出）"), ("from_operating_point", "C05-WQ 熱流延伸（固定熱流）"))):
            resp = c06.raw.get(key)
            if resp is None:
                continue
            ax.plot([s.time_s / 60 for s in resp.series], [s.temperature_k - 273.15 for s in resp.series], color=SERIES[i],
                    linewidth=2, label=label)
        ax.axhline(1.0, color="#999999", linestyle="--", linewidth=1)
        ax.text(0, 1.0, " 模型停止溫度 1 °C", va="bottom", color=TEXT2, fontsize=8)
        _style(ax, "C06 冰水桶時間響應（顯式 Euler，完全混合）", "時間 [min]", "桶溫 [°C]")
        ax.legend(frameon=False, fontsize=9)
        figs["C06_tank"] = _save(fig, out_dir / "C06_tank.png")
    c07 = outcomes.get("C07")
    if c07 is not None and c07.raw.get("operating_point") is not None:
        res = c07.raw["operating_point"]
        base = res.base_metrics["COP_unit"]
        rows = [r for r in res.ranking if r["min"] is not None]
        rows.reverse()
        fig, ax = plt.subplots(figsize=(8, 5))
        for i, r in enumerate(rows):
            lo, hi = r["min"] - base, r["max"] - base
            ax.barh(i, hi - lo, left=lo, color=SERIES[0], height=0.55)
            ax.text(max(hi, 0), i, f" {r['min']:.2f}–{r['max']:.2f}", va="center", fontsize=8, color=TEXT)
        ax.axvline(0, color="#666666", linewidth=1)
        ax.set_yticks(range(len(rows)), [r["label"] for r in rows])
        _style(ax, f"C07 主機 COP 對各參數的敏感度（基準 {base:.3f}；研究掃描區間）", "COP_unit − 基準", "")
        figs["C07_tornado"] = _save(fig, out_dir / "C07_tornado.png")
        design = c07.raw.get("design_point")
        if design is not None:
            fig, ax = plt.subplots(figsize=(7.5, 4.5))
            for i, key in enumerate(("Te", "Tc")):
                pts = sorted([(p.value - 273.15, p.metrics["COP_cycle"]) for p in design.points if p.variable == key and p.success]
                             + [(next(v["base"] for v in design.variables if v["key"] == key) - 273.15, design.base_metrics["COP_cycle"])])
                ax.plot([x for x, _ in pts], [y for _, y in pts], color=SERIES[i], linewidth=2, marker="o", markersize=6,
                        label=f"改變 {key}（其餘固定）")
            _style(ax, "C07 指定設計點循環 COP 對 Te／Tc（C01-D 基準）", "溫度 [°C]", "COP_cycle [—]")
            ax.legend(frameon=False, fontsize=9)
            figs["C07_design"] = _save(fig, out_dir / "C07_design.png")
    return figs, warnings


def render_formula_png(latex: str, path: Path, fontsize: int = 15) -> bool:
    """以 Matplotlib mathtext 將 LaTeX 公式轉 PNG（失敗回傳 False，由呼叫端改用文字公式）。

參數：
    latex: LaTeX 字串（不含 $）。
    path: 輸出路徑。
    fontsize: 字級。

回傳：
    是否成功。"""
    fig = plt.figure(figsize=(0.01, 0.01))
    try:
        fig.text(0, 0, f"${latex}$", fontsize=fontsize)
        fig.savefig(path, dpi=200, bbox_inches="tight", pad_inches=0.04, facecolor="white")
        return True
    except Exception:  # noqa: BLE001 - mathtext 不支援的語法 → 文字公式
        return False
    finally:
        plt.close(fig)


def finite(value: Any) -> bool:
    """數值有限。

參數：
    value: 值。

回傳：
    bool。"""
    return isinstance(value, (int, float)) and math.isfinite(value)
