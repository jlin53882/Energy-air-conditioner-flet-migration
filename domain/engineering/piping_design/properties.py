"""沿程推進用的物性查詢契約（經注入的狀態服務，不直接匯入 CoolProp）。

查詢契約（共識）：
- 沿程實際狀態：``(P, H)``，明確的 reference state（預設 DEF）。
- 當地飽和：``(P, Q=0)``、``(P, Q=1)``。
- 已確認單相的黏度：``(T, D)``。黏度與 reference state 無關，但以 ``(P, H)`` 查會受焓基準影響。
- 不得以「黏度查得到」或 Q = −1 判斷單相；單相與否一律由飽和焓裕度判斷。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from domain.refrigeration.states import StateQueryError, query_state

from .common import ENTHALPY_TOLERANCE_J_KG, HOT_GAS_ROLE, LIQUID_ROLES, FailureCode


class PipingPropertyProvider(Protocol):
    """狀態與輸送性質服務（``ThermodynamicStateService`` 實作此協定）。"""

    def resolve_design_fluid(self, name: str) -> str: ...

    def calculate_state_si(
        self, fluid: str, known_si: Sequence[tuple[str, float]], reference_state: str = "DEF"
    ) -> Mapping[str, float | str]: ...

    def transport_properties_si(self, fluid: str, known_si: Sequence[tuple[str, float]]) -> Mapping[str, float]: ...


@dataclass(frozen=True)
class SaturationAt:
    """某壓力下的飽和狀態。混合冷媒的泡點與露點溫度不同（溫度滑移）。"""

    pressure_pa: float
    bubble_temperature_k: float
    dew_temperature_k: float
    h_liquid_j_kg: float
    h_vapor_j_kg: float
    rho_liquid_kg_m3: float
    rho_vapor_kg_m3: float


@dataclass(frozen=True)
class PipePoint:
    """管內某點的有效單相狀態（含黏度）。``on_boundary`` 表示落在飽和邊界的數值判定帶內。"""

    pressure_pa: float
    enthalpy_j_kg: float
    temperature_k: float
    saturation_temperature_k: float
    density_kg_m3: float
    viscosity_pa_s: float
    margin_k: float
    margin_enthalpy_j_kg: float
    on_boundary: bool


@dataclass(frozen=True)
class PointFailure:
    """無法得到有效管內狀態的原因。"""

    code: FailureCode
    message: str
    margin_enthalpy_j_kg: float | None = None


class FluidModel:
    """某流體與基準下的物性查詢（含快取與呼叫計數）。每個研究建立一個實例。"""

    def __init__(self, provider: PipingPropertyProvider, fluid: str, reference_state: str = "DEF") -> None:
        """建立。

參數：
    provider: 狀態與輸送性質服務。
    fluid: 流體名稱。
    reference_state: reference-state policy。

回傳：
    無。"""
        self.provider = provider
        self.fluid = fluid.strip()
        self.reference_state = reference_state
        self._states: dict[tuple, Mapping[str, float | str]] = {}
        self._saturation: dict[float, SaturationAt] = {}
        self._viscosity: dict[tuple[float, float], float] = {}
        self._saturation_viscosity: dict[float, tuple[float, float]] = {}
        self.state_queries = 0
        self.transport_queries = 0

    def state(self, known_si: Sequence[tuple[str, float]], description: str) -> Mapping[str, float | str]:
        """以既有 ``query_state`` 契約查詢狀態（快取）。

參數：
    known_si: 兩組已知性質。
    description: 錯誤訊息用說明。

回傳：
    狀態 dict。

引發：
    StateQueryError：無法計算時。"""
        key = tuple((code, float(value)) for code, value in known_si)
        cached = self._states.get(key)
        if cached is None:
            self.state_queries += 1
            cached = query_state(self.provider, self.fluid, known_si, self.reference_state, description)
            self._states[key] = cached
        return cached

    def saturation(self, pressure_pa: float) -> SaturationAt:
        """查詢某壓力下的飽和液與飽和氣（快取）。

參數：
    pressure_pa: 絕對壓力。

回傳：
    SaturationAt。

引發：
    StateQueryError：壓力超出飽和範圍（例如高於臨界壓力）時。"""
        cached = self._saturation.get(pressure_pa)
        if cached is None:
            liquid = self.state([("P", pressure_pa), ("Q", 0.0)], "當地飽和液")
            vapor = self.state([("P", pressure_pa), ("Q", 1.0)], "當地飽和氣")
            cached = SaturationAt(
                pressure_pa, float(liquid["T"]), float(vapor["T"]), float(liquid["H"]), float(vapor["H"]),
                float(liquid["D"]), float(vapor["D"]),
            )
            self._saturation[pressure_pa] = cached
        return cached

    def viscosity(self, temperature_k: float, density_kg_m3: float) -> float:
        """以 (T, D) 查詢單相黏度（快取）。

參數：
    temperature_k: 溫度。
    density_kg_m3: 密度。

回傳：
    動力黏度，單位 Pa·s。

引發：
    RuntimeError：輸送性質查詢失敗時。"""
        key = (temperature_k, density_kg_m3)
        cached = self._viscosity.get(key)
        if cached is None:
            self.transport_queries += 1
            cached = float(self.provider.transport_properties_si(
                self.fluid, [("T", temperature_k), ("D", density_kg_m3)]
            )["VISCOSITY"])
            self._viscosity[key] = cached
        return cached

    def saturation_viscosity(self, pressure_pa: float) -> tuple[float, float]:
        """某壓力下飽和液與飽和氣的黏度（快取）。

參數：
    pressure_pa: 絕對壓力。

回傳：
    (飽和液, 飽和氣) 動力黏度，單位 Pa·s。

引發：
    RuntimeError：輸送性質查詢失敗時。"""
        cached = self._saturation_viscosity.get(pressure_pa)
        if cached is None:
            self.transport_queries += 2
            liquid, vapor = (float(self.provider.transport_properties_si(
                self.fluid, [("P", pressure_pa), ("Q", quality)])["VISCOSITY"]) for quality in (0.0, 1.0))
            cached = self._saturation_viscosity[pressure_pa] = (liquid, vapor)
        return cached

    def point(self, role: str, pressure_pa: float, enthalpy_j_kg: float) -> PipePoint | PointFailure:
        """取得管內 (P, h) 的有效單相狀態；無效時回傳失敗原因，不丟出例外。

液管需為過冷液（飽和液焓裕度 > 容差）；吸氣管需為過熱蒸氣或飽和蒸氣（裕度 ≥ −容差）。
落在 ±容差內的點視為飽和邊界，以飽和性質代表。

參數：
    role: 管別；兩種液管需過冷，其餘需為蒸氣。
    pressure_pa: 絕對壓力。
    enthalpy_j_kg: 比焓。

回傳：
    PipePoint 或 PointFailure。"""
        if not (math.isfinite(pressure_pa) and math.isfinite(enthalpy_j_kg)):
            return PointFailure(FailureCode.NUMERICAL_FAILURE, "壓力或比焓不是有限值。")
        if pressure_pa <= 0:
            return PointFailure(FailureCode.NONPOSITIVE_PRESSURE, f"絕對壓力 {pressure_pa:.1f} Pa 不是正值。")
        try:
            sat = self.saturation(pressure_pa)
        except (StateQueryError, RuntimeError, ValueError) as error:
            return PointFailure(FailureCode.PROPERTY_OUT_OF_RANGE, f"無法查詢 {pressure_pa:.0f} Pa 的飽和性質：{error}")
        liquid = role in LIQUID_ROLES
        saturation_k = sat.bubble_temperature_k if liquid else sat.dew_temperature_k
        margin_h = (sat.h_liquid_j_kg - enthalpy_j_kg) if liquid else (enthalpy_j_kg - sat.h_vapor_j_kg)
        if margin_h < -ENTHALPY_TOLERANCE_J_KG:
            if liquid:
                return PointFailure(FailureCode.LIQUID_FLASH, "比焓超過飽和液焓：已進入兩相（閃蒸）。", margin_h)
            return PointFailure(FailureCode.SUCTION_NOT_VAPOR, "比焓低於飽和氣焓：熱氣已開始凝結。" if role == HOT_GAS_ROLE
                                else "比焓低於飽和氣焓：吸氣管已失去單相蒸氣。", margin_h)
        try:
            if margin_h <= ENTHALPY_TOLERANCE_J_KG:
                temperature = saturation_k
                density = sat.rho_liquid_kg_m3 if liquid else sat.rho_vapor_kg_m3
                on_boundary = True
            else:
                state = self.state([("P", pressure_pa), ("H", enthalpy_j_kg)], "管內狀態")
                if "twophase" in str(state.get("phase", "")):
                    return PointFailure(FailureCode.NUMERICAL_FAILURE, "物性服務在單相裕度內回報兩相。", margin_h)
                temperature = float(state["T"])
                density = float(state["D"])
                on_boundary = False
            viscosity = self.viscosity(temperature, density)
        except (StateQueryError, RuntimeError, ValueError) as error:
            return PointFailure(FailureCode.PROPERTY_OUT_OF_RANGE, f"無法查詢管內物性：{error}", margin_h)
        margin_k = (saturation_k - temperature) if liquid else (temperature - saturation_k)
        return PipePoint(
            pressure_pa, enthalpy_j_kg, temperature, saturation_k, density, viscosity,
            0.0 if on_boundary else margin_k, margin_h, on_boundary,
        )
