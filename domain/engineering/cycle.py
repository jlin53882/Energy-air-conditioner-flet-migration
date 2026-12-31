"""模型 A：指定設計點的單級蒸氣壓縮循環（沿用既有 ``solve_vapor_compression_cycle``）。

演算紀錄來源：
- 物性查詢：以 :class:`TracedPropertyProvider` 作為求解器的狀態服務，每次查詢都是求解器實際的呼叫；
- 焓差、流率、COP 等關係式：求解器經 ``CycleRecorder`` 回報「實際計算值與輸入」，本模組以同一
  公式目錄的 :class:`Formula` 寫入 trace，並檢查公式值與求解器值一致（相對差 ≤ 1e-12），
  不一致時引發 :class:`TraceConsistencyError`，不輸出拼湊的演算。

狀態點：1 吸氣、2s 等熵排氣、2 實際排氣、3 冷凝器出口、4 膨脹後；忽略管路壓降與熱損失
（設備端口＝管路端口，第一版）。
"""

from __future__ import annotations

from domain.number_format import display_number

import math
from dataclasses import dataclass, field
from typing import Any

from domain.refrigeration.vapor_compression import (
    VaporCompressionInputs,
    VaporCompressionResult,
    solve_vapor_compression_cycle,
)
from domain.state_points import ThermoStatePoint

from . import formulas as F
from .properties import SATURATION_STRATEGY, TracedPropertyProvider
from .trace import CalculationTrace, TracedValue


class TraceConsistencyError(RuntimeError):
    """演算紀錄公式值與實際計算值不一致（程式錯誤，不可忽略）。"""


_RELATIONS: dict[str, tuple[F.Formula, str, str]] = {
    "h2": (F.CYC_H2, "實際排氣比焓 h2", "h2"),
    "h4": (F.CYC_H4, "膨脹後比焓 h4（等焓節流）", "h4"),
    "q_e": (F.CYC_QE, "單位質量冷凍效果 q_e", "q_e"),
    "w_r": (F.CYC_WR, "單位質量壓縮功 w_r", "w_r"),
    "q_c": (F.CYC_QC, "單位質量排熱 q_c", "q_c"),
    "Q_e": (F.GEN_RATE, "冷凍能力 Q_e = ṁ_r·q_e", "Q_e"),
    "m_r": (F.GEN_MDOT, "冷媒質量流率 ṁ_r = Q_e/q_e", "m_r"),
    "W_r": (F.GEN_RATE, "冷媒側壓縮功率 W_r = ṁ_r·w_r", "W_r"),
    "Q_c": (F.GEN_RATE, "排熱量 Q_c = ṁ_r·q_c", "Q_c"),
    "COP_cooling": (F.COP_SPEC, "循環冷房 COP = q_e/w_r", "COP_cycle,c"),
    "COP_heating": (F.COP_SPEC, "循環熱泵 COP = q_c/w_r", "COP_cycle,h"),
    "PR": (F.CYC_PR, "壓縮比（絕對壓力）", "PR"),
}


class FormulaRecorder:
    """把求解器回報的關係式寫成公式步驟並檢查一致性。"""

    def __init__(self, trace: CalculationTrace, sources: dict[str, str]) -> None:
        """建立。

參數：
    trace: 演算紀錄。
    sources: 變數 → 來源。

回傳：
    無。"""
        self.trace = trace
        self.sources = sources
        self.values: dict[str, float] = {}

    def relation(self, relation: str, value: float, **inputs: float) -> None:
        """記錄一個關係式。

參數：
    relation: 關係式鍵。
    value: 求解器實際值。
    inputs: 實際輸入。

回傳：
    無。

引發：
    TraceConsistencyError：公式值與求解器值不一致。"""
        formula, title, symbol = _RELATIONS[relation]
        traced = formula.evaluate(self.trace, title=title, result_symbol=symbol, sources=self.sources, **inputs)
        if not math.isclose(traced, value, rel_tol=1e-12, abs_tol=1e-12):
            raise TraceConsistencyError(f"{relation}：公式 {formula.formula_id} 值 {traced} 與求解器值 {value} 不一致")
        self.values[relation] = value


@dataclass(frozen=True)
class StateRow:
    """狀態點表的一列。``quality`` 只在兩相狀態有值（單相為 None，不顯示 CoolProp 的 −1 標記）。"""

    key: str
    label: str
    pressure_pa: float
    temperature_k: float
    enthalpy_j_kg: float
    entropy_j_kgk: float
    density_kg_m3: float
    quality: float | None
    phase: str

    @classmethod
    def from_point(cls, point: ThermoStatePoint) -> StateRow:
        """由狀態點建立。

參數：
            point: ThermoStatePoint。

回傳：
            StateRow。"""
        quality = point.quality if 0.0 <= point.quality <= 1.0 else None
        return cls(point.key or "", point.label or "", point.pressure_pa, point.temperature_k, point.enthalpy_j_kg,
                   point.entropy_j_kgk, point.density_kg_m3, quality, str(point.phase.value if hasattr(point.phase, "value") else point.phase))


@dataclass(frozen=True)
class CycleRunResult:
    """模型 A 結果。系統量在提供冷量或流率時才有值。"""

    inputs: dict[str, Any]
    cycle: VaporCompressionResult
    states: tuple[StateRow, ...]
    discharge_temperature_k: float
    evaporator_inlet_temperature_k: float
    energy_residual_w: float | None
    checks: tuple[tuple[str, bool, str], ...]
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def summary(self) -> dict[str, Any]:
        """主要結果（SI）。

回傳：
            dict。"""
        c = self.cycle
        return {
            "fluid": c.fluid, "reference_state": c.reference_state,
            "evaporating_pressure_pa": c.evaporating_pressure_pa, "condensing_pressure_pa": c.condensing_pressure_pa,
            "pressure_ratio": c.pressure_ratio, "refrigerating_effect_j_kg": c.refrigerating_effect_j_kg,
            "compressor_work_j_kg": c.compressor_work_j_kg, "heat_rejection_j_kg": c.heat_rejection_j_kg,
            "cop_cycle_cooling": c.cop_cooling, "cop_cycle_heating": c.cop_heating,
            "mass_flow_kg_s": c.mass_flow_kg_s, "refrigeration_capacity_w": c.refrigeration_capacity_w,
            "compressor_power_w": c.compressor_power_w, "heat_rejection_w": c.heat_rejection_w,
            "suction_volume_flow_m3_s": c.suction_volume_flow_m3_s,
            "discharge_temperature_k": self.discharge_temperature_k,
            "evaporator_inlet_temperature_k": self.evaporator_inlet_temperature_k,
            "energy_residual_w": self.energy_residual_w,
        }


def run_design_point_cycle(
    properties: TracedPropertyProvider,
    inputs: VaporCompressionInputs,
    trace: CalculationTrace,
    *,
    sources: dict[str, str] | None = None,
) -> CycleRunResult:
    """執行模型 A 並寫入完整演算紀錄。

參數：
    properties: 有追蹤的物性服務（trace 應與本函式相同）。
    inputs: 設計點輸入（Te 為露點、Tc 為泡點，溫度 K，SH/SC 為溫差 K）。
    trace: 演算紀錄。
    sources: 變數 → 來源（例如 {"eta_is": "P.CMP.ETA_IS｜E 研究假設"}）。

回傳：
    CycleRunResult。

引發：
    ValueError：輸入不合理、物性查詢失敗或循環無效時（不以絕對值或裁切掩蓋）。"""
    sources = dict(sources or {})
    with trace.group("模型 A：指定設計點蒸氣壓縮循環", "由 Te、Tc、SH、SC、η_is 與冷量或流率求循環性能",
                     fluid=inputs.fluid, reference_state=str(inputs.reference_state)):
        trace.note("飽和溫度與壓力基準", SATURATION_STRATEGY)
        trace.note("模型 A 假設", "忽略管路壓降與熱損失；壓縮機絕熱；節流等焓；穩態。"
                   "指定 Te/Tc 只驗證熱力學計算，不代表已完成設備匹配。")
        recorder = FormulaRecorder(trace, sources)
        cycle = solve_vapor_compression_cycle(properties, inputs, recorder=recorder)

        states = tuple(StateRow.from_point(cycle.states[k]) for k in ("1", "2s", "2", "3", "4"))
        residual = None
        if cycle.heat_rejection_w is not None:
            residual = F.CYC_RESID.evaluate(
                trace, title="冷媒循環能量殘差 Q_c − Q_e − W_r",
                Q_c=cycle.heat_rejection_w, Q_e=cycle.refrigeration_capacity_w, W=cycle.compressor_power_w,
            )
        checks: list[tuple[str, bool, str]] = []

        def check(title: str, passed: bool, detail: str, values: list[TracedValue] | None = None) -> None:
            """記錄檢查。"""
            checks.append((title, passed, detail))
            trace.check(title, passed, detail, values=values)

        p1, p2, p3, p4 = (cycle.states[k] for k in ("1", "2", "3", "4"))
        check("Te < Tc", inputs.evaporating_temperature_k < inputs.condensing_temperature_k, "蒸發溫度必須低於冷凝溫度")
        check("吸氣為過熱或飽和蒸氣", inputs.superheat_k == 0 or not (0.0 <= p1.quality <= 1.0),
              f"SH = {inputs.superheat_k} K；狀態 1 相態 {getattr(p1.phase, "value", p1.phase)}")
        check("冷凝器出口為過冷或飽和液", inputs.subcooling_k == 0 or not (0.0 <= p3.quality <= 1.0),
              f"SC = {inputs.subcooling_k} K；狀態 3 相態 {getattr(p3.phase, "value", p3.phase)}")
        check("排氣為過熱蒸氣", not (0.0 <= p2.quality <= 1.0), f"狀態 2 溫度 {p2.temperature_k:.3f} K")
        check("膨脹後為兩相", 0.0 < p4.quality < 1.0, f"狀態 4 乾度 {p4.quality}")
        check("冷凍效果與壓縮功為正", cycle.refrigerating_effect_j_kg > 0 and cycle.compressor_work_j_kg > 0,
              "q_e > 0 且 w_r > 0")
        if residual is not None:
            scale = max(abs(cycle.heat_rejection_w or 0.0), 1.0)
            check("冷媒循環能量守恆", abs(residual) <= 1e-9 * scale,
                  f"|Q_c − Q_e − W_r| = {display_number(abs(residual), '.3e')} W ≤ 10⁻⁹ × {display_number(scale, '.6g')} W（純公式關係，浮點容許）",
                  [TracedValue("R", residual, "W")])
        warnings = [title for title, passed, _ in checks if not passed]
        if inputs.evaporating_temperature_k < 273.15:
            warnings.append("蒸發溫度低於 0 °C：水側蒸發器有結凍風險（本模型不是防凍控制器）")
    return CycleRunResult(
        inputs={
            "fluid": inputs.fluid, "evaporating_temperature_k": inputs.evaporating_temperature_k,
            "condensing_temperature_k": inputs.condensing_temperature_k, "superheat_k": inputs.superheat_k,
            "subcooling_k": inputs.subcooling_k, "isentropic_efficiency": inputs.isentropic_efficiency,
            "refrigeration_capacity_w": inputs.refrigeration_capacity_w, "mass_flow_kg_s": inputs.mass_flow_kg_s,
            "reference_state": str(inputs.reference_state),
        },
        cycle=cycle, states=states,
        discharge_temperature_k=p2.temperature_k, evaporator_inlet_temperature_k=p4.temperature_k,
        energy_residual_w=residual, checks=tuple(checks), warnings=tuple(warnings),
    )
