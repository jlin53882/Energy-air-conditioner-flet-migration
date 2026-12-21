"""四大元件摘要與 P-h／T-s 熱力圖資料（與繪圖函式庫無關）。

每條路徑標明性質：
- ``calc``：由模型實際算出的狀態（壓縮沿等熵線、冷凝／蒸發為定壓線、節流為等焓線、管路為沿程取樣）。
- ``schematic``：只掌握端點、以直線連接的示意（圖上以虛線畫，並在圖例註明）。
同一份資料同時提供 h、P、T、s 四個座標，P-h 與 T-s 兩張圖共用，不各算一次。
"""

from __future__ import annotations

from dataclasses import dataclass

from domain.engineering.piping_design.cycle import LABELS
from domain.engineering.piping_design.properties import FluidModel
from domain.engineering.piping_design.results import PipedCycle, ValidCombination

from .presentation import DASH, Fmt, sci_or_zero

DOME_POINTS = 150
NEAR_CRITICAL_OFFSETS_K = (6.0, 3.0, 1.5, 0.8, 0.4, 0.2, 0.1, 0.05)
"""從臨界溫度往下的偏移：靠近臨界點加密，讓飽和線平滑接到臨界點。"""
PATH_POINTS = 14


@dataclass(frozen=True)
class DiagramPoint:
    """一個座標點（SI）。"""

    h: float
    p: float
    t: float
    s: float


@dataclass(frozen=True)
class DiagramPath:
    """一段過程線。"""

    name: str
    kind: str
    points: tuple[DiagramPoint, ...]


@dataclass(frozen=True)
class CycleDiagram:
    """一個循環（有管路案例或無管路基準）的路徑與標註點。"""

    title: str
    paths: tuple[DiagramPath, ...]
    labelled: tuple[tuple[str, DiagramPoint], ...]
    """(狀態編號, 座標)；2≡3、6≡7 合併成「2,3」「6,7」。"""
    note: str = ""
    evaporating: tuple[float, float] = (0.0, 0.0)
    """(蒸發飽和溫度 K, 蒸發壓力 Pa)。"""
    condensing: tuple[float, float] = (0.0, 0.0)
    """(冷凝飽和溫度 K, 冷凝壓力 Pa)。"""


@dataclass(frozen=True)
class Dome:
    """飽和液線與飽和氣線（共用於兩張圖）；兩條線在臨界點接起來（最後一點相同）。"""

    liquid: tuple[DiagramPoint, ...]
    vapor: tuple[DiagramPoint, ...]
    critical: DiagramPoint | None = None
    fluid: str = "R32"


def _pt(state) -> DiagramPoint:
    return DiagramPoint(float(state["H"]), float(state["P"]), float(state["T"]), float(state["S"]))


def build_dome(model: FluidModel, t_min_k: float, t_max_k: float) -> Dome:
    """飽和曲線（依物性模型逐點查詢；呼叫端負責快取）。

參數：
    model: 物性模型。
    t_min_k: 最低飽和溫度。
    t_max_k: 常規取樣上限（自動限制在臨界溫度以下）。

回傳：
    Dome。"""
    # 冷凝溫度加 25 K 可能超出所選冷媒的臨界溫度。
    t_crit = _critical_temperature(model, t_min_k)
    if t_crit is not None:
        t_max_k = min(t_max_k, t_crit - 0.1)
    liquid, vapor = [], []
    for i in range(DOME_POINTS):
        t = t_min_k + (t_max_k - t_min_k) * i / (DOME_POINTS - 1)
        liquid.append(_pt(model.state([("T", t), ("Q", 0.0)], "飽和液線")))
        vapor.append(_pt(model.state([("T", t), ("Q", 1.0)], "飽和氣線")))
    critical = None
    if t_crit is not None:
        for offset in NEAR_CRITICAL_OFFSETS_K:
            t = t_crit - offset
            if t > t_max_k:
                try:
                    liquid.append(_pt(model.state([("T", t), ("Q", 0.0)], "飽和液線")))
                    vapor.append(_pt(model.state([("T", t), ("Q", 1.0)], "飽和氣線")))
                except Exception:  # noqa: BLE001 - 靠近臨界點時個別點可能查不到，略過即可
                    continue
        try:
            liquid.append(_pt(model.state([("T", t_crit), ("Q", 0.0)], "飽和液線")))
            vapor.append(_pt(model.state([("T", t_crit), ("Q", 1.0)], "飽和氣線")))
        except Exception:  # noqa: BLE001
            pass
        if liquid and vapor:
            a, b = liquid[-1], vapor[-1]
            critical = DiagramPoint((a.h + b.h) / 2, (a.p + b.p) / 2, (a.t + b.t) / 2, (a.s + b.s) / 2)
            liquid.append(critical)
            vapor.append(critical)
    return Dome(tuple(liquid), tuple(vapor), critical, model.fluid)


def _critical_temperature(model: FluidModel, above_k: float) -> float | None:
    """能查到飽和狀態的最高溫度（二分法逼近臨界溫度，誤差約 1 mK；查不到時 None）。"""
    def ok(t: float) -> bool:
        try:
            model.state([("T", t), ("Q", 0.0)], "臨界溫度搜尋")
            model.state([("T", t), ("Q", 1.0)], "臨界溫度搜尋")
            return True
        except Exception:  # noqa: BLE001 - 超過臨界溫度時物性查詢失敗是預期行為
            return False

    lo, hi = above_k, above_k + 200.0
    if not ok(lo) or ok(hi):
        return None
    for _ in range(24):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if ok(mid) else (lo, mid)
    return lo


def _isobar(model: FluidModel, p: float, h_from: float, h_to: float, name: str) -> DiagramPath:
    pts = tuple(_pt(model.state([("P", p), ("H", h_from + (h_to - h_from) * i / (PATH_POINTS - 1))], name))
                for i in range(PATH_POINTS))
    return DiagramPath(name, "calc", pts)


def _pipe_path(model: FluidModel, line, name: str) -> DiagramPath:
    """管路沿程取樣（P、h 來自實際推進結果；s、T 以同一模型補查）。"""
    profile = line.profile
    step = max(1, (len(profile) - 1) // 8)
    indices = sorted({*range(0, len(profile), step), len(profile) - 1})
    pts = tuple(_pt(model.state([("P", profile[i].pressure_pa), ("H", profile[i].enthalpy_j_kg)], name)) for i in indices)
    return DiagramPath(name, "calc", pts)


def build_cycle_diagram(model: FluidModel, cycle: PipedCycle, title: str, combo: ValidCombination | None,
                        efficiency: float) -> CycleDiagram:
    """由一個有效循環組成路徑與標註點。

參數：
    model: 物性模型。
    cycle: 八狀態點循環。
    title: 圖例名稱。
    combo: 有管路的組合（提供液管、吸氣管沿程；無管路基準傳 None）。
    efficiency: 等熵效率（<1 時壓縮路徑改為示意）。

回傳：
    CycleDiagram。"""
    st = cycle.states
    p_e, p_c = cycle.evaporating_pressure_pa, cycle.condensing_pressure_pa
    p1, p2 = _pt_of(st["1"]), _pt_of(st["2"])
    paths: list[DiagramPath] = []
    if abs(efficiency - 1.0) < 1e-12:
        s1 = st["1"].entropy_j_kg_k
        comp = tuple(_pt(model.state([("P", p1.p + (p_c - p1.p) * i / (PATH_POINTS - 1)), ("S", s1)], "等熵壓縮"))
                     for i in range(PATH_POINTS))
        paths.append(DiagramPath("壓縮機 1→2（等熵線）", "calc", comp))
    else:
        paths.append(DiagramPath("壓縮機 1→2（端點示意）", "schematic", (p1, p2)))
    paths.append(_isobar(model, p_c, st["3"].enthalpy_j_kg, st["4"].enthalpy_j_kg, "冷凝器 3→4（定壓）"))
    if combo is not None:
        paths.append(_pipe_path(model, combo.liquid, "液管 4→5（沿程）"))
        paths.append(_pipe_path(model, combo.suction, "吸氣管 8→1（沿程）"))
    else:
        paths.append(DiagramPath("液管 4→5（無管路，重合）", "calc", (_pt_of(st["4"]),)))
    # 節流壓力區間從 P5 到 Pe：以實際 P5 起算，避免畫到 P_c 之上
    throttle = tuple(_pt(model.state([("P", st["5"].pressure_pa + (p_e - st["5"].pressure_pa) * i / (PATH_POINTS - 1)),
                                      ("H", st["5"].enthalpy_j_kg)], "等焓節流")) for i in range(PATH_POINTS))
    paths.append(DiagramPath("膨脹閥 5→6（等焓）", "calc", throttle))
    paths.append(_isobar(model, p_e, st["7"].enthalpy_j_kg, st["8"].enthalpy_j_kg, "蒸發器 7→8（定壓）"))
    labelled = (("1", p1), ("2,3", p2), ("4", _pt_of(st["4"])), ("5", _pt_of(st["5"])), ("6,7", _pt_of(st["6"])),
                ("8", _pt_of(st["8"])))
    evap_t = float(model.state([("P", p_e), ("Q", 0.5)], "蒸發飽和")["T"])
    cond_t = float(model.state([("P", p_c), ("Q", 0.5)], "冷凝飽和")["T"])
    return CycleDiagram(title, tuple(paths), labelled,
                        "實線＝由模型算出的過程；虛線＝只掌握端點的示意。2≡3、6≡7 為簡化重合點。",
                        (evap_t, p_e), (cond_t, p_c))


def _pt_of(point) -> DiagramPoint:
    return DiagramPoint(point.enthalpy_j_kg, point.pressure_pa, point.temperature_k, point.entropy_j_kg_k)


# ----- 四大元件摘要 -----
COMPONENTS = (
    ("compressor", "壓縮機"), ("condenser", "冷凝器"), ("liquid", "液管"), ("valve", "膨脹閥"),
    ("evaporator", "蒸發器"), ("suction", "吸氣管"),
)


def component_rows(key: str, result, combo, fmt: Fmt) -> list[list[str]]:
    """某元件的進出口與主要結果（無效時說明原因，不用基準數值冒充）。

參數：
    key: COMPONENTS 的鍵。
    result: StudyResult。
    combo: 目前組合（有效或無效）。
    fmt: 格式化器。

回傳：
    [項目, 數值] 列。"""
    cond = result.conditions
    base = result.baseline.cycle
    if not isinstance(combo, ValidCombination):
        if key in ("liquid", "suction"):
            line = result.liquid_lines if key == "liquid" else result.suction_lines
            ident = combo.key.liquid_size_id if key == "liquid" else combo.key.suction_size_id
            from .presentation import failure_message

            return [["狀態", failure_message_for(line[ident], fmt, failure_message)]]
        return [["狀態", "目前管徑組合無法完成循環：此元件沒有目前案例的結果。下方僅列無管路基準供對照。"],
                *_base_rows(key, base, fmt)]
    cycle = combo.cycle
    s = cycle.states
    perf = cycle.performance

    def point(k: str) -> str:
        p = s[k]
        return (f"{fmt.absolute_pressure(p.pressure_pa)}／{fmt.temperature(p.temperature_k)}／"
                f"{fmt.enthalpy(p.enthalpy_j_kg)}／{fmt.entropy(p.entropy_j_kg_k)}")

    if key == "compressor":
        work = s["2"].enthalpy_j_kg - s["1"].enthalpy_j_kg
        return [["入口 1（P／T／h／s）", point("1")], ["出口 2（P／T／h／s）", point("2")],
                ["壓縮比 P_c/P_1", f"{s['2'].pressure_pa / s['1'].pressure_pa:.3f}"],
                ["比功 h₂−h₁", fmt.enthalpy(work)], ["功率", fmt.power(perf.compressor_power_w)],
                ["等熵效率", f"{cond.isentropic_efficiency * 100:.0f}%（研究假設）"],
                ["熵差 s₂−s₁", f"{sci_or_zero(s['2'].entropy_j_kg_k - s['1'].entropy_j_kg_k, 1e-3)} J/(kg·K)（ηis = 100% 時應為 0）"]]
    if key == "condenser":
        return [["入口 3", point("3")], ["出口 4", point("4")], ["冷凝溫度", fmt.temperature(cond.condensing_temperature_k)],
                ["排熱量 ṁ(h₃−h₄)", fmt.power(perf.heat_rejection_w)], ["出口過冷度 SC₄", fmt.delta_t(cond.subcooling_k)]]
    if key == "valve":
        q = s["6"].quality
        return [["入口 5", point("5")], ["出口 6", point("6")],
                ["等焓驗證 h₆−h₅", f"{sci_or_zero(s['6'].enthalpy_j_kg - s['5'].enthalpy_j_kg, 1e-3)} J/kg"],
                ["出口乾度 x", DASH if q is None else f"{q:.4f}"]]
    if key == "evaporator":
        return [["入口 7", point("7")], ["出口 8", point("8")], ["蒸發溫度", fmt.temperature(cond.evaporating_temperature_k)],
                ["製冷量 ṁ(h₈−h₇)", fmt.power(perf.capacity_w)], ["出口過熱度 SH₈", fmt.delta_t(cond.superheat_k)]]
    line = combo.liquid if key == "liquid" else combo.suction
    rows = [["管徑／內徑", f"{line.tube.label}（{fmt.diameter(line.tube.inner_diameter_m)}）"],
            ["總壓差（P_in−P_out）", fmt.pressure_difference(line.dp_total_pa, 2)],
            ["摩擦＋彎頭／靜壓", f"{fmt.pressure_difference(line.dp_friction_with_elbows_pa, 2)}／"
                              f"{fmt.pressure_difference(line.dp_elevation_pa, 2)}"],
            ["最大流速", fmt.velocity(line.max_velocity_m_s)]]
    if key == "liquid":
        rows.append(["最低過冷度 @ 位置", f"{fmt.delta_t(line.min_margin_k)} @ {fmt.length(line.min_margin_position_m)}"])
        rows.append(["閃蒸", "全程維持過冷（未閃蒸）"])
    else:
        from .presentation import oil_assessment_at

        oil, item = oil_assessment_at(combo, 7.62)
        rows.append(["回油（7.62 m/s）", "不適用（無吸氣上升段）" if item is None else
                     f"上升段最低流速 {fmt.velocity(oil.min_riser_velocity_m_s)}；需求比例 {item.demand_ratio * 100:.1f}%"
                     "（僅流速篩查）"])
    return rows


def failure_message_for(line, fmt: Fmt, message_fn) -> str:
    """單條管路無效原因（組合無效時使用）。

參數：
    line: 管路結果。
    fmt: 格式化器。
    message_fn: failure_message。

回傳：
    原因文字。"""
    return message_fn(line, fmt)


def _base_rows(key: str, base: PipedCycle, fmt: Fmt) -> list[list[str]]:
    s = base.states
    mapping = {"compressor": ("1", "2"), "condenser": ("3", "4"), "valve": ("5", "6"), "evaporator": ("7", "8")}
    if key not in mapping:
        return []
    a, b = mapping[key]
    return [[f"（無管路基準）入口 {a}", f"{fmt.absolute_pressure(s[a].pressure_pa)}／{fmt.enthalpy(s[a].enthalpy_j_kg)}"],
            [f"（無管路基準）出口 {b}", f"{fmt.absolute_pressure(s[b].pressure_pa)}／{fmt.enthalpy(s[b].enthalpy_j_kg)}"]]


__all__ = ["COMPONENTS", "LABELS", "CycleDiagram", "Dome", "build_cycle_diagram", "build_dome", "component_rows"]
