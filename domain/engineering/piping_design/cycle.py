"""八狀態點循環：邊界（狀態 4、8）、位能修正、管路推進後的壓縮機入口與性能。

狀態點：1 壓縮機入口（吸氣管出口）、2 壓縮機出口（P_c、s₂ = s₁）、3 冷凝器入口（≡ 2）、4 冷凝器出口
（液管入口）、5 膨脹閥入口（液管出口）、6 膨脹閥出口（h₆ = h₅）、7 蒸發器入口（≡ 6）、8 蒸發器出口（吸氣管入口）。

計算順序（單向相依，無外層迭代）：
    Te、Tc、SC₄、SH₈、Qe → 狀態 4、8 → h₅ = h₄ − gZ → ṁ = Qe/(h₈ − h₄ + gZ)
    → 液管 → 吸氣管 → h₁ = h₈ + gZ、P₁ → s₁ → h₂ → W、Q_c、COP
室外節流時沒有液管：5 ≡ 4，細管是 6 → 7 的兩相段（h₆ = h₄、h₇ = h₄ − gZ），ṁ 的算式相同。
ṁ 與管徑、壓降無關，因此 25 組組合只需 10 次管路推進。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from domain.refrigeration.states import StateQueryError

from .common import GRAVITY, FailureCode, Metering, PipingDesignInputError
from .inputs import StudyConditions
from .properties import FluidModel
from .results import Baseline, Boundary, Performance, PipedCycle, StatePoint

LABELS = {
    "1": "壓縮機吸氣（吸氣管出口）", "2": "壓縮機排氣", "3": "冷凝器入口", "4": "冷凝器出口（液管入口）",
    "5": "膨脹閥入口（液管出口）", "6": "膨脹閥出口", "7": "蒸發器入口", "8": "蒸發器出口（吸氣管入口）",
}

OUTDOOR_LABELS = {
    **LABELS, "4": "冷凝器出口", "5": "膨脹閥入口", "6": "膨脹閥出口（細管入口）", "7": "蒸發器入口（細管出口）",
}


def state_labels(metering: Metering) -> dict[str, str]:
    """八個狀態點的名稱；室外節流時細管位於 6、7 之間。"""
    return OUTDOOR_LABELS if metering == Metering.OUTDOOR else LABELS


class CycleAssemblyError(ValueError):
    """循環組裝失敗（例如膨脹入口壓力不足）；帶有失敗代碼。"""

    def __init__(self, code: FailureCode, message: str) -> None:
        super().__init__(message)
        self.code = code


def _point(key: str, state: Mapping[str, float | str], source: str, coincides: str = "",
           labels: Mapping[str, str] = LABELS) -> StatePoint:
    """把物性服務回傳的狀態包成狀態點。

參數：
    key: 狀態編號。
    state: 狀態 dict。
    source: 決定此點的方式說明。
    coincides: 與哪一點重合（2≡3、6≡7；室外節流時 4≡5）。
    labels: 狀態點名稱。

回傳：
    StatePoint。"""
    quality = float(state["Q"])
    phase = str(state.get("phase", ""))
    return StatePoint(
        key, labels[key], float(state["P"]), float(state["T"]), float(state["H"]), float(state["S"]),
        float(state["D"]), quality if 0.0 <= quality <= 1.0 else None, phase, source, coincides,
    )


def solve_boundary(model: FluidModel, conditions: StudyConditions) -> Boundary:
    """求狀態 4、8、位能修正後的 h₅ 與質量流率。

參數：
    model: 物性模型。
    conditions: 研究條件。

回傳：
    Boundary。

引發：
    PipingDesignInputError：條件無法形成有效循環或超出物性適用範圍（例如 Tc 超過臨界溫度）時。"""
    conditions.validate()
    try:
        evap = model.state([("T", conditions.evaporating_temperature_k), ("Q", 1.0)], "蒸發飽和狀態")
        cond = model.state([("T", conditions.condensing_temperature_k), ("Q", 0.0)], "冷凝飽和狀態")
        p_e, p_c = float(evap["P"]), float(cond["P"])
        s4 = cond if conditions.subcooling_k == 0 else model.state(
            [("P", p_c), ("T", conditions.condensing_temperature_k - conditions.subcooling_k)], "冷凝器出口（狀態 4）")
        s8 = evap if conditions.superheat_k == 0 else model.state(
            [("P", p_e), ("T", conditions.evaporating_temperature_k + conditions.superheat_k)], "蒸發器出口（狀態 8）")
    except (StateQueryError, RuntimeError, ValueError) as error:
        raise PipingDesignInputError(
            f"無法計算此工況的物性（Tc 可能超過臨界溫度，或溫度超出 {model.fluid} 的適用範圍）：{error}"
        ) from error
    z = conditions.net_height_m
    h4, h8 = float(s4["H"]), float(s8["H"])
    h5 = h4 - GRAVITY * z
    effect = h8 - h5
    if effect <= 0 or h8 - h4 <= 0:
        raise PipingDesignInputError("此條件的冷凍效果不為正，請確認溫度、過熱度、過冷度與高差。")
    capacity = conditions.capacity_w
    return Boundary(
        evaporating_pressure_pa=p_e, condensing_pressure_pa=p_c,
        state4=_point("4", s4, "輸入：P_c、T_c − SC₄；物性查表",
                      "5" if conditions.metering == Metering.OUTDOOR else "", state_labels(conditions.metering)),
        state8=_point("8", s8, "輸入：P_e、T_e + SH₈；物性查表"),
        net_height_m=z, h5_j_kg=h5, mass_flow_study_kg_s=capacity / effect,
        mass_flow_baseline_kg_s=capacity / (h8 - h4),
    )


def complete_cycle(model: FluidModel, conditions: StudyConditions, boundary: Boundary, p5_pa: float, p1_pa: float,
                   mass_flow_kg_s: float, *, h5_j_kg: float | None = None, h1_j_kg: float | None = None,
                   sources: tuple[str, str] = ("液管推進", "吸氣管推進")) -> PipedCycle:
    """以細管算出的壓力與吸氣管出口壓力 P₁ 完成八狀態點循環與性能。

參數：
    model: 物性模型。
    conditions: 研究條件。
    boundary: 邊界。
    p5_pa: 室內節流為液管出口（狀態 5）壓力；室外節流為膨脹閥出口（狀態 6）壓力 P₆。
    p1_pa: 吸氣管出口（狀態 1）壓力。
    mass_flow_kg_s: 質量流率。
    h5_j_kg: 狀態 5 比焓（預設 h₄ − gZ）。
    h1_j_kg: 狀態 1 比焓（預設 h₈ + gZ）。
    sources: (狀態 5 來源說明, 狀態 1 來源說明)。

回傳：
    PipedCycle。

引發：
    CycleAssemblyError：膨脹入口壓力不高於蒸發壓力，或循環無效時。"""
    p_e, p_c = boundary.evaporating_pressure_pa, boundary.condensing_pressure_pa
    z = boundary.net_height_m
    h5 = boundary.h5_j_kg if h5_j_kg is None else h5_j_kg
    h1 = boundary.state8.enthalpy_j_kg + GRAVITY * z if h1_j_kg is None else h1_j_kg
    outdoor = conditions.metering == Metering.OUTDOOR
    labels = state_labels(conditions.metering)
    if outdoor and p5_pa >= p_c:
        raise CycleAssemblyError(FailureCode.INVALID_EXPANSION_PRESSURE, "細管壓降過大，膨脹閥沒有剩餘壓差可以節流。")
    if not outdoor and p5_pa <= p_e:
        raise CycleAssemblyError(FailureCode.INVALID_EXPANSION_PRESSURE, "膨脹閥入口壓力不高於蒸發壓力，無法節流。")
    try:
        s7 = model.state([("P", p_e), ("H", h5)], "蒸發器入口（狀態 7）")
        s5 = None if outdoor else model.state([("P", p5_pa), ("H", h5)], "膨脹閥入口（狀態 5）")
        s6 = (model.state([("P", p5_pa), ("H", boundary.state4.enthalpy_j_kg)], "膨脹閥出口（狀態 6）")
              if outdoor else s7)
        s1 = model.state([("P", p1_pa), ("H", h1)], "壓縮機入口（狀態 1）")
        s2s = model.state([("P", p_c), ("S", float(s1["S"]))], "等熵壓縮出口")
        h2 = h1 + (float(s2s["H"]) - h1) / conditions.isentropic_efficiency
        s2 = model.state([("P", p_c), ("H", h2)], "壓縮機出口（狀態 2）")
        dew_c = model.saturation(p_c).dew_temperature_k
    except (StateQueryError, RuntimeError, ValueError) as error:
        raise CycleAssemblyError(FailureCode.PROPERTY_OUT_OF_RANGE, f"無法完成循環物性：{error}") from error
    work_specific = h2 - h1
    if work_specific <= 0:
        raise CycleAssemblyError(FailureCode.NUMERICAL_FAILURE, "壓縮功不為正，循環無效。")
    capacity = mass_flow_kg_s * (boundary.state8.enthalpy_j_kg - h5)
    power = mass_flow_kg_s * work_specific
    rejection = mass_flow_kg_s * (h2 - boundary.state4.enthalpy_j_kg)
    states = {
        "1": _point("1", s1, f"{sources[1]}：h₁ = h₈ + gZ、P₁"),
        "2": _point("2", s2, "P_c、s₂ = s₁（ηis 100% 時）", coincides="3"),
        "3": _point("3", s2, "≡ 狀態 2（簡化重合）", coincides="2"),
        "4": boundary.state4,
        "8": boundary.state8,
    }
    if outdoor:
        states |= {
            "5": replace(boundary.state4, key="5", label=labels["5"], source="≡ 狀態 4（膨脹閥在室外機內）",
                         coincides_with="4"),
            "6": _point("6", s6, f"{sources[0]}：h₆ = h₄（等焓節流）、P₆", labels=labels),
            "7": _point("7", s7, "P_e、h₇ = h₄ − gZ", labels=labels),
        }
    else:
        states |= {
            "5": _point("5", s5, f"{sources[0]}：h₅ = h₄ − gZ、P₅"),
            "6": _point("6", s6, "h₆ = h₅（等焓節流）", coincides="7"),
            "7": _point("7", s6, "≡ 狀態 6（簡化重合）", coincides="6"),
        }
    states = {key: states[key] for key in sorted(states)}
    return PipedCycle(
        states=states, evaporating_pressure_pa=p_e, condensing_pressure_pa=p_c,
        performance=Performance(
            mass_flow_kg_s, capacity, power, rejection, capacity / power,
            rejection - capacity - power,
        ),
        reference_state=model.reference_state,
        condensing_dew_temperature_k=dew_c,
    )


def solve_baseline(model: FluidModel, conditions: StudyConditions, boundary: Boundary | None = None) -> Baseline:
    """無管路基準：管長、彎頭等效長度、高差全部為 0，P₁ = P₈ = P_e、P₅ = P₄ = P_c。

參數：
    model: 物性模型。
    conditions: 研究條件（長度與高差欄位被忽略，基準自行歸零）。
    boundary: 選用；省略時以歸零高差的條件重新求邊界。

回傳：
    Baseline。"""
    flat = replace(conditions, total_length_m=max(conditions.total_length_m, 1.0), vertical_length_m=0.0, route=())
    boundary = solve_boundary(model, flat) if boundary is None or boundary.net_height_m != 0 else boundary
    cycle = complete_cycle(
        model, conditions, boundary,
        boundary.evaporating_pressure_pa if conditions.metering == Metering.OUTDOOR else boundary.condensing_pressure_pa,
        boundary.evaporating_pressure_pa,
        boundary.mass_flow_baseline_kg_s, sources=("無管路基準", "無管路基準"),
    )
    return Baseline(boundary, cycle)
