"""第一階段報告圖表（Matplotlib，Agg 後端，靜態 PNG）。

- 不打包字型：只使用系統已安裝的 CJK 字型（依序尋找 WenQuanYi Zen Hei、Noto Sans CJK）；找不到時退回預設字型並在
  回傳的警示中說明（中文可能無法顯示）。
- P-h／T-s 圖重用專案既有的熱力圖繪製函式，由組合根以 ``cycle_diagram`` 注入（infrastructure 不匯入 Flet_ui）。
- 每張圖的數據都直接取自案例結果，不另行模擬或補點。
"""

from __future__ import annotations

from chart.axis_format import scientific_axes

import io
import threading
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
CJK_FONT_CANDIDATES = ("WenQuanYi Zen Hei", "Noto Sans CJK TC", "Noto Sans CJK JP", "Noto Sans CJK SC",
                       "Microsoft JhengHei", "Noto Sans TC")  # 後兩者為 Windows 內建／常見字型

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
    path.write_bytes(_png(fig))
    return path


def _png(fig: Any) -> bytes:
    """Figure → PNG bytes 並關閉。"""
    configure_fonts()
    scientific_axes(fig)
    fig.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=160, facecolor="white")
    plt.close(fig)
    return buffer.getvalue()


# ------------------------------------------------------------------ 各圖（每張圖只依賴列出的案例）
def _cycle(diagram: str):
    """C01-D 循環 P-h／T-s 圖（重用既有熱力圖函式）。"""
    def build(outcomes: Mapping[str, Any], cycle_diagram: CycleDiagram | None) -> Any:
        c01 = outcomes.get("C01")
        if c01 is None or "C01-D" not in c01.raw:
            return None
        if cycle_diagram is None:
            raise FigureUnavailable(f"未注入熱力圖繪製函式，未產生 {diagram} 圖")
        run = c01.raw["C01-D"]
        points = [{"input_type": "P-h", "P_Pa": s.pressure_pa, "H_J_kg": s.enthalpy_j_kg, "label": s.key if i < 4 else ""}
                  for i, s in enumerate(run.cycle.cycle_path)]
        fig = cycle_diagram(run.cycle.fluid, diagram, points, run.cycle.reference_state)
        fig.set_size_inches(8, 5.5)
        ax = fig.axes[0]
        ax.set_title("")  # 既有函式的置中標題，改由下方靠左標題取代
        ax.set_title(f"C01-D R410A 指定設計點 {diagram} 圖（理論示範，ASHRAE 基準）", loc="left", fontsize=11)
        return fig
    return build


def _c03_scan(outcomes: Mapping[str, Any], _cd: Any) -> Any:
    """C03 吸氣管壓降掃描。"""
    c03 = outcomes.get("C03")
    if c03 is None or "suction_scan" not in c03.raw:
        return None
    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    series: dict[str, list[tuple[float, float]]] = {}
    for p in c03.raw["suction_scan"]:
        if p.dp_total_pa is not None:
            series.setdefault(p.diameter_label, []).append((p.length_m, p.dp_total_pa / 1000.0))
    for i, (label, pts) in enumerate(series.items()):
        pts.sort()
        ax.plot([x for x, _ in pts], [y for _, y in pts], color=SERIES[i % 3], linewidth=2, marker="o", markersize=6, label=label)
        ax.annotate(label, pts[-1], textcoords="offset points", xytext=(6, 0), color=TEXT, fontsize=9, va="center")
    _style(ax, "C03 吸氣管壓降掃描（長度為示範情境）", "管長 L [m]", "Δp [kPa]")
    ax.legend(frameon=False, fontsize=9)
    return fig


def _c04_inventory(outcomes: Mapping[str, Any], _cd: Any) -> Any:
    """C04 完整示範存量分布。"""
    c04 = outcomes.get("C04")
    if c04 is None or "inventory_complete_demo" not in c04.raw:
        return None
    inv = c04.raw["inventory_complete_demo"]
    lines = [x for x in inv.lines if x.counted and x.mass_kg is not None]
    lines.sort(key=lambda x: x.mass_kg)
    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    ax.barh([f"{x.item_id} {x.component}" for x in lines], [x.mass_kg * 1000 for x in lines], color=SERIES[0], height=0.6)
    for i, x in enumerate(lines):
        ax.text(x.mass_kg * 1000, i, f" {x.mass_kg * 1000:.0f} g", va="center", color=TEXT, fontsize=9)
    _style(ax, f"C04 完整示範存量分布（已知小計 {inv.known_subtotal_kg:.3f} kg，容積為示範）", "質量 [g]", "")
    return fig


def _c05_cop(outcomes: Mapping[str, Any], _cd: Any) -> Any:
    """C05 三種邊界 COP。"""
    c05 = outcomes.get("C05")
    if c05 is None:
        return None
    variants = [k for k in c05.raw if c05.raw[k]["result"].cops]
    fig, ax = plt.subplots(figsize=(8, 4.6))
    width = 0.25
    for j, b in enumerate(("循環", "主機", "系統")):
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
    return fig


def _c06_tank(outcomes: Mapping[str, Any], _cd: Any) -> Any:
    """C06 冰水桶時間響應。"""
    c06 = outcomes.get("C06")
    if c06 is None:
        return None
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
    return fig


def _c07_tornado(outcomes: Mapping[str, Any], _cd: Any) -> Any:
    """C07 龍捲風圖。"""
    c07 = outcomes.get("C07")
    if c07 is None or c07.raw.get("operating_point") is None:
        return None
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
    return fig


def _c07_design(outcomes: Mapping[str, Any], _cd: Any) -> Any:
    """C07 設計點 COP 對 Te／Tc。"""
    c07 = outcomes.get("C07")
    design = None if c07 is None else c07.raw.get("design_point")
    if design is None:
        return None
    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    for i, key in enumerate(("Te", "Tc")):
        pts = sorted([(p.value - 273.15, p.metrics["COP_cycle"]) for p in design.points if p.variable == key and p.success]
                     + [(next(v["base"] for v in design.variables if v["key"] == key) - 273.15, design.base_metrics["COP_cycle"])])
        ax.plot([x for x, _ in pts], [y for _, y in pts], color=SERIES[i], linewidth=2, marker="o", markersize=6,
                label=f"改變 {key}（其餘固定）")
    _style(ax, "C07 指定設計點循環 COP 對 Te／Tc（C01-D 基準）", "溫度 [°C]", "COP_cycle [—]")
    ax.legend(frameon=False, fontsize=9)
    return fig


class FigureUnavailable(RuntimeError):
    """圖無法產生（例如未注入繪圖函式）。"""


# 圖名 → (標題, 依賴案例, 建構函式)。UI 依「依賴案例的依賴指紋」快取，報告匯出用同一組函式。
FIGURES: dict[str, tuple[str, tuple[str, ...], Callable[[Mapping[str, Any], CycleDiagram | None], Any]]] = {
    "C01_ph": ("C01-D P-h 圖", ("C01",), _cycle("P-h")),
    "C01_ts": ("C01-D T-s 圖", ("C01",), _cycle("T-s")),
    "C03_scan": ("C03 吸氣管壓降掃描", ("C03",), _c03_scan),
    "C04_inventory": ("C04 存量分布", ("C04",), _c04_inventory),
    "C05_cop": ("C05 COP 邊界", ("C05",), _c05_cop),
    "C06_tank": ("C06 冰水桶時間響應", ("C06",), _c06_tank),
    "C07_tornado": ("C07 敏感度龍捲風圖", ("C07",), _c07_tornado),
    "C07_design": ("C07 設計點 COP 對 Te／Tc", ("C07",), _c07_design),
}
# Matplotlib pyplot 不是執行緒安全；UI 背景執行緒與匯出共用此鎖，一次只畫一張圖。
_MPL_LOCK = threading.RLock()


def render_figure(name: str, outcomes: Mapping[str, Any], cycle_diagram: CycleDiagram | None = None) -> bytes | None:
    """產生單一圖表的 PNG（資料不足時 None）。

參數：
    name: 圖名（``FIGURES`` 的鍵）。
    outcomes: 案例結果（含 raw）。
    cycle_diagram: 既有熱力圖函式。

回傳：
    PNG bytes 或 None。

引發：
    FigureUnavailable、或繪圖本身的例外（呼叫端決定如何揭露）。"""
    _title, _deps, builder = FIGURES[name]
    with _MPL_LOCK:
        configure_fonts()
        try:
            fig = builder(outcomes, cycle_diagram)
        except BaseException:
            plt.close("all")  # 建構失敗時不留下未關閉的 figure
            raise
        return None if fig is None else _png(fig)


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
    for name in FIGURES:
        try:
            png = render_figure(name, outcomes, cycle_diagram)
        except FigureUnavailable as exc:
            warnings.append(str(exc))
            continue
        except Exception as exc:  # noqa: BLE001 - 圖表失敗不可中斷報告，但必須揭露
            warnings.append(f"{FIGURES[name][0]} 產生失敗：{type(exc).__name__}: {exc}")
            continue
        if png is not None:
            path = out_dir / f"{name}.png"
            path.write_bytes(png)
            figs[name] = path
    return figs, warnings


def _math_rc() -> dict[str, Any]:
    """公式圖的 mathtext 字型：rm／bf 用 CJK 字型（中文下標與直立英文），it 維持 DejaVu Sans 斜體。"""
    name = configure_fonts()
    if name is None:
        return {}
    return {"mathtext.fontset": "custom", "mathtext.rm": name, "mathtext.bf": f"{name}:bold",
            "mathtext.sf": name, "mathtext.tt": name, "mathtext.it": "DejaVu Sans:italic"}


def _draw_formula(latex: str, target: Any, fmt: str, fontsize: int, dpi: int, transparent: bool, pad: float = 0.04) -> None:
    fig = plt.figure(figsize=(0.01, 0.01))
    try:
        fig.text(0, 0, f"${latex}$", fontsize=fontsize, color="black")
        fig.savefig(target, format=fmt, dpi=dpi, bbox_inches="tight", pad_inches=pad,
                    facecolor="none" if transparent else "white", transparent=transparent)
    finally:
        plt.close(fig)


def render_formula_png(latex: str, path: Path, fontsize: int = 15, transparent: bool = False) -> bool:
    """以 Matplotlib mathtext 將 LaTeX 公式轉 PNG（失敗回傳 False，由呼叫端改用文字公式）。

參數：
    latex: LaTeX 字串（不含 $）。
    path: 輸出路徑。
    fontsize: 字級。
    transparent: 透明背景（預設白底）。

回傳：
    是否成功。"""
    with _MPL_LOCK, plt.rc_context(_math_rc()):
        try:
            _draw_formula(latex, path, "png", fontsize, 200, transparent)
            return True
        except Exception:  # noqa: BLE001 - mathtext 不支援的語法 → 文字公式
            return False


def formula_png_bytes(latex: str, fontsize: int = 15, transparent: bool = False, dpi: int = 150) -> bytes | None:
    """LaTeX 公式 → PNG bytes（UI 用；失敗回傳 None，由呼叫端改顯示文字公式）。

參數：
    latex: LaTeX 字串（不含 $）。
    fontsize: 字級。
    transparent: 透明背景（預設白底）。
    dpi: 解析度。

回傳：
    PNG bytes 或 None。"""
    with _MPL_LOCK, plt.rc_context(_math_rc()):
        buffer = io.BytesIO()
        try:
            _draw_formula(latex, buffer, "png", fontsize, dpi, transparent)
        except Exception:  # noqa: BLE001 - mathtext 不支援的語法 → 文字公式
            return None
        return buffer.getvalue()


class MatplotlibFormulaProvider:
    """:class:`application.engineering.formula_image.FormulaImageProvider` 的 Matplotlib 實作。"""

    def image(self, latex: str, style: Any) -> bytes | None:
        """畫公式圖。

參數：
    latex: LaTeX。
    style: FormulaStyle。

回傳：
    PNG bytes 或 None。"""
        return formula_png_bytes(latex, style.fontsize, style.transparent, style.dpi)


def uncertainty_png(study: Mapping[str, Any]) -> bytes | None:
    """不確定參數敏感度：依輸出組別分面的長條圖（相對變化 = |y(上限) − y(下限)| / |y(基準)|）。

參數：
    study: ``application.engineering.uncertainty.run_uncertainty_study`` 的結果。

回傳：
    PNG bytes（沒有可畫的資料時 None）。"""
    groups = [(g["label"], g["ranking"][:8]) for g in study.get("groups", {}).values() if g.get("ranking")]
    if not groups:
        return None
    names = {r["assumption_id"]: f"{r['name']}（{r['assumption_id']}）" for r in study.get("rows", [])}
    with _MPL_LOCK:
        configure_fonts()
        try:
            heights = [max(len(items), 2) * 0.42 + 0.9 for _l, items in groups]
            fig, axes = plt.subplots(len(groups), 1, figsize=(8.5, sum(heights)), gridspec_kw={"height_ratios": heights})
            for ax, (label, items) in zip(axes if len(groups) > 1 else [axes], groups):
                items = list(reversed(items))
                values = [100.0 * x["max_rel_change"] for x in items]
                ax.barh(range(len(items)), values, color=SERIES[0], height=0.6)
                for i, v in enumerate(values):
                    ax.text(v, i, f" {v:.1f} %", va="center", fontsize=8, color=TEXT)
                ax.set_yticks(range(len(items)), [names.get(x["assumption_id"], x["assumption_id"]) for x in items], fontsize=8)
                ax.set_xlim(0, max(values) * 1.25 if values and max(values) > 0 else 1)
                _style(ax, f"{label}：組內最大相對變化", "相對變化 [%]（範圍非統計信賴區間）", "")
            return _png(fig)
        except BaseException:
            plt.close("all")
            raise


def compressor_fit_png(study: Mapping[str, Any]) -> bytes | None:
    """壓縮機類比效率擬合：量測反算值 vs 擬合值（擬合資料與外部重測資料分色；對角線為完全一致）。

參數：
    study: ``application.engineering.compressor_study.run_compressor_fit_study`` 的結果。

回傳：
    PNG bytes（沒有資料時 None）。"""
    targets = study.get("targets", {})
    if not targets or not study.get("points"):
        return None
    with _MPL_LOCK:
        configure_fonts()
        try:
            fig, axes = plt.subplots(1, len(targets), figsize=(11.0, 3.9))
            for ax, (key, t) in zip(axes, targets.items()):
                for pts, color, label, marker in ((study["points"], SERIES[0], "AREP #11（擬合資料）", "o"),
                                                  (study.get("external_points", []), SERIES[1], "TM-2013/414（外部比對）", "s")):
                    ax.scatter([p[key] for p in pts], [p[f"pred_{key}"] for p in pts], s=16, color=color, label=label, marker=marker,
                               edgecolors="white", linewidths=0.6)
                vals = [p[key] for p in study["points"]] + [p[key] for p in study.get("external_points", [])]
                lo, hi = min(vals) - 0.01, max(vals) + 0.01
                ax.plot([lo, hi], [lo, hi], color=TEXT2, linewidth=1.0)
                ax.set_xlim(lo, hi)
                ax.set_ylim(lo, hi)
                sel = t["selected"]
                _style(ax, f"{t['label']}（LOGO RMSE {sel['logo_rmse']:.4f}）", "由量測反算", "擬合式預測")
            axes[0].legend(fontsize=7, frameon=False, loc="upper left")
            fig.suptitle("類比壓縮機（Copeland ZP21K5E-PFV）效率擬合：非本機性能曲線", fontsize=10, color=TEXT)
            return _png(fig)
        except BaseException:
            plt.close("all")
            raise


def scan_png(xs: list[float], ys: list[float | None], outside: list[bool], title: str, xlabel: str, ylabel: str,
             partial: list[bool] | None = None, scopes: list[Any] | None = None) -> bytes | None:
    """單參數掃描圖：缺值為缺口（不插值、不連線），超出適用範圍的點以空心方形標示。

參數：
    xs: 參數值（顯示單位）。
    ys: 指標值（失敗或未知為 None）。
    outside: 該點是否超出模型適用範圍。
    title: 標題。
    xlabel: X 軸（含單位）。
    ylabel: Y 軸（含單位）。
    partial: 該點是否為部分邊界 COP（以三角形標示）。
    scopes: 該點的分母範圍；相鄰兩點範圍不同時斷線（不能直接比較）。

回傳：
    PNG bytes；沒有任何可畫的點時 None。"""
    if not any(y is not None for y in ys):
        return None
    nan = float("nan")
    line = [nan if y is None else y for y in ys]
    with _MPL_LOCK:
        configure_fonts()
        try:
            fig, ax = plt.subplots(figsize=(7.2, 4.0))
            cut_x, cut_y = [], []
            for i, (x, y) in enumerate(zip(xs, line)):
                if i and scopes is not None and scopes[i] != scopes[i - 1]:
                    cut_x.append(x)
                    cut_y.append(nan)
                cut_x.append(x)
                cut_y.append(y)
            ax.plot(cut_x, cut_y, color=SERIES[0], linewidth=1.6)
            flags = partial or [False] * len(xs)
            styles = ((False, False, "o", SERIES[0], "適用範圍內"), (True, False, "s", "white", "超出適用範圍"),
                      (False, True, "^", SERIES[0], "部分邊界 COP（分母不完整）"), (True, True, "^", "white", "部分邊界 COP，且超出適用範圍"))
            for out_flag, part_flag, marker, face, label in styles:
                pts = [(x, y) for x, y, o, p in zip(xs, ys, outside, flags) if y is not None and o is out_flag and p is part_flag]
                if pts:
                    ax.plot([p[0] for p in pts], [p[1] for p in pts], marker, color=SERIES[0], markerfacecolor=face,
                            linestyle="none", markersize=7, label=label)
            _style(ax, title, xlabel, ylabel)
            ax.legend(frameon=False, fontsize=9)
            return _png(fig)
        except BaseException:
            plt.close("all")
            raise
