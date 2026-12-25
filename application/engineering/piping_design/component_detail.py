"""冷凍循環頁的元件詳情：進出口狀態卡（P、T、h、s）、元件導出量、管路壓降組成。

只整理成純文字與數值結構，由 UI 直接顯示；不含任何繪圖或 UI 物件。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from domain.engineering.piping_design.results import ValidCombination

from .plain import plain_number
from .presentation import DASH, Fmt, is_outdoor, oil_assessment_at, sci_or_zero, thin_check

# 元件鍵 → (顯示名稱, 入口狀態點, 出口狀態點, 出口狀態點標示)
COMPONENT_IO = {
    "compressor": ("壓縮機", "1", "2", "2,3"), "condenser": ("冷凝器", "3", "4", "4"),
    "liquid": ("液管", "4", "5", "5"), "valve": ("膨脹閥", "5", "6", "6,7"),
    "evaporator": ("蒸發器", "7", "8", "8"), "suction": ("吸氣管", "8", "1", "1"),
}
OUTDOOR_IO = {**COMPONENT_IO, "condenser": ("冷凝器", "3", "4", "4,5"), "valve": ("膨脹閥", "5", "6", "6"),
              "liquid": ("細管", "6", "7", "7")}
"""室外節流：膨脹閥在細管之前。"""


HEATING_IO = {
    "compressor": ("壓縮機", "1", "2", "2"), "suction": ("熱氣管", "2", "3", "3"), "condenser": ("室內機", "3", "4", "4"),
    "liquid": ("細管", "4", "5", "5"), "valve": ("膨脹閥", "5", "6", "6"), "evaporator": ("室外機", "6", "1", "1"),
}
"""暖房：同一組管子流向相反；鍵沿用冷房的粗管 ``suction`` 與細管 ``liquid``。"""


def component_io(outdoor: bool, heating: bool = False) -> dict[str, tuple[str, str, str, str]]:
    """元件的名稱與進出口狀態點（依膨脹閥位置與運轉模式）。"""
    if heating:
        return HEATING_IO
    return OUTDOOR_IO if outdoor else COMPONENT_IO


def component_order(outdoor: bool, heating: bool = False) -> tuple[str, ...]:
    """沿冷媒流向的元件順序。"""
    if heating:
        return tuple(HEATING_IO)
    return OUTDOOR_ORDER if outdoor else ORDER


ORDER = ("compressor", "condenser", "liquid", "valve", "evaporator", "suction")
OUTDOOR_ORDER = ("compressor", "condenser", "valve", "liquid", "evaporator", "suction")


@dataclass(frozen=True)
class StateCard:
    """一個狀態點的進出口卡片。"""

    number: str
    position: str
    rows: tuple[tuple[str, str, str], ...]
    """(符號, 數值, 單位)。"""


@dataclass(frozen=True)
class Derived:
    """元件導出量。"""

    label: str
    value: str
    unit: str = ""
    note: str = ""
    wide: bool = False
    tag: str = ""
    """非空表示以標籤樣式顯示：``ok`` 或 ``neutral``。"""


@dataclass(frozen=True)
class ComponentDetail:
    """元件詳情。"""

    key: str
    name: str
    inlet: StateCard | None = None
    outlet: StateCard | None = None
    derived: tuple[Derived, ...] = ()
    pressure_bar: tuple[tuple[str, float], ...] = ()
    """(名稱, 壓降 Pa)：直管摩擦、彎頭、靜壓（靜壓帶號）。"""
    message: str = ""
    """無法顯示（管徑組合無效）時的原因。"""
    extras: dict[str, str] = field(default_factory=dict)


def _split_pressure(fmt: Fmt, pascal: float) -> tuple[str, str]:
    text = fmt.absolute_pressure(pascal)
    value, _, unit = text.partition(" ")
    return value, unit


def state_card(point, number: str, fmt: Fmt) -> StateCard:
    """狀態點卡片。

參數：
    point: StatePoint。
    number: 顯示用編號（例如 ``2,3``）。
    fmt: 格式化器。

回傳：
    StateCard。"""
    p_value, p_unit = _split_pressure(fmt, point.pressure_pa)
    t_value, _, t_unit = fmt.temperature(point.temperature_k).partition(" ")
    h_value, _, h_unit = fmt.enthalpy(point.enthalpy_j_kg).partition(" ")
    s_value, _, s_unit = fmt.entropy(point.entropy_j_kg_k).partition(" ")
    label = point.label.split("（")[0] if point.label else ""
    return StateCard(number, label, (("P", p_value, p_unit), ("T", t_value, t_unit), ("h", h_value, h_unit),
                                     ("s", s_value, s_unit)))


def component_detail(key: str, result, combo, fmt: Fmt, oil_ref: float = 7.62) -> ComponentDetail:
    """某元件的詳情（無效組合只給原因，不用無管路基準冒充）。

參數：
    key: ``ORDER`` 的鍵。
    result: StudyResult。
    combo: 目前組合（有效或無效）。
    fmt: 格式化器。
    oil_ref: 回油參考流速。

回傳：
    ComponentDetail。"""
    name, a, b, _out = component_io(is_outdoor(result.conditions))[key]
    cond = result.conditions
    if not isinstance(combo, ValidCombination):
        from .presentation import failure_message

        if key in ("liquid", "suction"):
            lines = result.liquid_lines if key == "liquid" else result.suction_lines
            ident = combo.key.liquid_size_id if key == "liquid" else combo.key.suction_size_id
            return ComponentDetail(key, name, message=failure_message(lines[ident], fmt))
        return ComponentDetail(key, name, message="目前管徑組合無法完成循環，此元件沒有目前案例的結果。")
    cycle = combo.cycle
    s = cycle.states
    perf = cycle.performance
    inlet, outlet = state_card(s[a], a, fmt), state_card(s[b], _out, fmt)
    d: list[Derived] = []
    bar: tuple[tuple[str, float], ...] = ()
    if key == "compressor":
        d = [Derived("壓縮比 P_c/P₁", f"{s['2'].pressure_pa / s['1'].pressure_pa:.3f}"),
             Derived("比功 h₂−h₁", *fmt.enthalpy(s["2"].enthalpy_j_kg - s["1"].enthalpy_j_kg).split(" ", 1)),
             Derived("功率", *fmt.power(perf.compressor_power_w).split(" ", 1)),
             Derived("等熵效率", f"{cond.isentropic_efficiency * 100:.0f}", "%（研究假設）"),
             Derived("熵差 s₂−s₁", sci_or_zero(s["2"].entropy_j_kg_k - s["1"].entropy_j_kg_k, 1e-3), "J/(kg·K)",
                     "η_is 100% 時理論為 0；差值在數值誤差內", wide=True)]
    elif key == "condenser":
        d = [Derived("冷凝溫度", *fmt.temperature(cond.condensing_temperature_k).split(" ", 1)),
             Derived("排熱量 ṁ(h₃−h₄)", *fmt.power(perf.heat_rejection_w).split(" ", 1)),
             Derived("出口過冷 SC₄", *fmt.delta_t(cond.subcooling_k).split(" ", 1))]
    elif key == "valve":
        q = s["6"].quality
        d = [Derived("等焓驗證 h₆−h₅", sci_or_zero(s["6"].enthalpy_j_kg - s["5"].enthalpy_j_kg, 1e-3), "J/kg",
                     "差值為 0，符合等焓"),
             Derived("出口乾度 x₆", DASH if q is None else f"{q:.4f}"),
             Derived("閥壓差 P₅−P₆", *fmt.pressure_difference(s["5"].pressure_pa - s["6"].pressure_pa).split(" ", 1))]
    elif key == "evaporator":
        d = [Derived("蒸發溫度", *fmt.temperature(cond.evaporating_temperature_k).split(" ", 1)),
             Derived("製冷量 ṁ(h₈−h₇)", *fmt.power(perf.capacity_w).split(" ", 1)),
             Derived("出口過熱 SH₈", *fmt.delta_t(cond.superheat_k).split(" ", 1))]
    else:
        line = combo.liquid if key == "liquid" else combo.suction
        d = [Derived("管徑／內徑", line.tube.label, f"ID {fmt.diameter(line.tube.inner_diameter_m)}"),
             Derived("總壓差", *fmt.pressure_difference(line.dp_total_pa, 2).split(" ", 1)),
             Derived("最大流速", *fmt.velocity(line.max_velocity_m_s).split(" ", 1))]
        bar = (("直管摩擦", line.dp_friction_pa), ("彎頭", line.dp_elbows_pa), ("靜壓", line.dp_elevation_pa))
        if line.two_phase:
            bar = (*bar, ("加速", line.dp_acceleration_pa))
            label, value, note = thin_check(line, fmt)
            d.append(Derived(label.removeprefix("細管"), value, note))
            d.append(Derived("乾度 入口→出口", f"{line.profile[0].quality:.3f} → {line.profile[-1].quality:.3f}"))
            d.append(Derived("流態", "閥後兩相（均相流估算）", tag="neutral"))
        elif key == "liquid":
            d.append(Derived("最低過冷度", fmt.delta_t(line.min_margin_k).split(" ", 1)[0],
                             f"{fmt.delta_t(line.min_margin_k).split(' ', 1)[-1]} @ {fmt.length(line.min_margin_position_m)}"))
            d.append(Derived("閃蒸", "全程維持過冷（未閃蒸）", tag="ok"))
        else:
            oil, item = oil_assessment_at(combo, oil_ref)
            text = ("不適用（無吸氣上升段）" if item is None else
                    f"上升段最低流速 {fmt.velocity(oil.min_riser_velocity_m_s)}；需求比例 {item.demand_ratio * 100:.0f}%（僅流速篩查）")
            d.append(Derived(f"回油（{plain_number(oil_ref, 6)} m/s）", text, tag="neutral", wide=True))
    return ComponentDetail(key, name, inlet, outlet, tuple(d), bar)


__all__ = ["COMPONENT_IO", "ORDER", "ComponentDetail", "Derived", "StateCard", "component_detail", "component_io", "component_order",
           "state_card"]
