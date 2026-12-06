"""物性查詢追蹤：包裝既有 ``ThermodynamicStateProvider``，把每次查詢寫入 Calculation Trace。

- 物性一律經既有狀態服務（CoolProp）取得，本模組不直接匯入 CoolProp。
- 每次查詢記錄：流體、輸入 pair、相態、參考基準、物性引擎與版本、輸出與單位。
- CoolProp 內部的閃蒸／相平衡迭代不可見；trace 只記錄呼叫與結果，不假造內部過程。
- 快取 key 含流體、輸入 pair 數值與參考基準，不會跨基準或跨流體污染；快取命中時仍記錄
  一筆標示 ``cached`` 的查詢，使 trace 完整。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from domain.refrigeration.states import ThermodynamicStateProvider, query_state
from domain.thermodynamics.reference_state import coolprop_version

from .trace import CalculationStep, CalculationTrace, StepKind, TracedValue

PROPERTY_UNITS = {"P": "Pa", "T": "K", "H": "J/kg", "S": "J/(kg·K)", "D": "kg/m³", "Q": "1", "V": "m³/kg", "U": "J/kg"}
PROPERTY_NAMES = {"P": "絕對壓力", "T": "溫度", "H": "比焓", "S": "比熵", "D": "密度", "Q": "乾度", "V": "比容", "U": "比內能"}
SATURATION_STRATEGY = (
    "混合冷媒（如 R410A）：蒸發溫度 Te 定義為蒸發壓力下的露點（Q = 1），冷凝溫度 Tc 定義為冷凝壓力下的泡點"
    "（Q = 0）；壓力皆為絕對壓力。單相狀態 CoolProp 的乾度 −1 為單相標記，不是實際乾度。"
)


class TransportPropertyProvider(Protocol):
    """輸送性質服務（由 ThermodynamicStateService 實作）。"""

    def transport_properties_si(self, fluid: str, known_si: Sequence[tuple[str, float]]) -> Mapping[str, float]: ...


class TracedPropertyProvider:
    """有追蹤與快取的物性服務。每個 run 建立一個實例，trace 綁定於實例。"""

    def __init__(self, provider: ThermodynamicStateProvider, trace: CalculationTrace | None = None,
                 transport: TransportPropertyProvider | None = None) -> None:
        """建立。

參數：
    provider: 既有狀態服務。
    trace: 演算紀錄。
    transport: 輸送性質服務（預設為 provider 本身，若它實作 transport_properties_si）。

回傳：
    無。"""
        self.provider = provider
        self.trace = trace
        self.transport = transport if transport is not None else (
            provider if hasattr(provider, "transport_properties_si") else None
        )
        self._cache: dict[tuple, Mapping[str, float | str]] = {}
        self._transport_cache: dict[tuple, Mapping[str, float]] = {}
        self.query_count = 0

    def with_trace(self, trace: CalculationTrace | None) -> TracedPropertyProvider:
        """回傳寫入另一份 trace、但共用查詢快取的物性服務（求解器試探點用）。

參數：
    trace: 目標演算紀錄。

回傳：
    TracedPropertyProvider。"""
        other = TracedPropertyProvider(self.provider, trace, self.transport)
        other._cache = self._cache
        other._transport_cache = self._transport_cache
        return other

    @property
    def engine(self) -> str:
        """物性引擎與版本。

回傳：
            字串。"""
        return f"CoolProp {coolprop_version()}（HEOS 後端，經 ThermodynamicStateService）"

    def calculate_state_si(self, fluid: str, known_si: Sequence[tuple[str, float]],
                           reference_state: str = "DEF") -> Mapping[str, float | str]:
        """實作 ThermodynamicStateProvider；記錄查詢。

參數：
            fluid: 流體。
            known_si: 兩組已知性質。
            reference_state: 參考基準。

回傳：
            狀態 dict。"""
        key = (fluid.strip(), tuple((code, float(value)) for code, value in known_si), str(reference_state))
        cached = key in self._cache
        if not cached:
            self._cache[key] = self.provider.calculate_state_si(fluid, known_si, reference_state)
        state = self._cache[key]
        self.query_count += 1
        self._record(fluid, known_si, reference_state, state, cached)
        return state

    def state(self, fluid: str, known_si: Sequence[tuple[str, float]], reference_state: str,
              description: str) -> Mapping[str, float | str]:
        """以既有 ``query_state`` 錯誤契約查詢並記錄（標題為 description）。

參數：
            fluid: 流體。
            known_si: 已知性質。
            reference_state: 參考基準。
            description: 狀態說明。

回傳：
            狀態 dict。"""
        self._pending_title = description
        try:
            return query_state(self, fluid, known_si, reference_state, description)
        finally:
            self._pending_title = None

    _pending_title: str | None = None

    def _record(self, fluid: str, known_si: Sequence[tuple[str, float]], reference_state: str,
                state: Mapping[str, float | str], cached: bool) -> None:
        """寫入物性查詢步驟。"""
        if self.trace is None:
            return
        pair = " , ".join(code for code, _ in known_si)
        outputs = []
        for code in ("P", "T", "H", "S", "D", "Q"):
            if code in state:
                value = float(state[code])
                note = "單相標記（非實際乾度）" if code == "Q" and value == -1.0 else PROPERTY_NAMES[code]
                outputs.append(TracedValue(code, value, PROPERTY_UNITS[code], "CoolProp", note))
        self.trace.add(CalculationStep(
            step_id="", kind=StepKind.PROPERTY,
            title=self._pending_title or f"物性查詢 {fluid}({pair})",
            purpose=f"以 ({pair}) 查詢 {fluid} 狀態",
            inputs=[TracedValue(code, float(value), PROPERTY_UNITS.get(code, ""), "輸入", PROPERTY_NAMES.get(code, code))
                    for code, value in known_si],
            outputs=outputs,
            assumptions=[SATURATION_STRATEGY],
            references=[self.engine],
            data={
                "fluid": fluid, "input_pair": pair, "phase": str(state.get("phase", "")),
                "reference_state": str(reference_state), "engine": self.engine, "cached": cached,
                "internal_iterations": "CoolProp 內部閃蒸／相平衡迭代不可見，僅記錄呼叫與結果",
            },
        ))

    def transport_si(self, fluid: str, known_si: Sequence[tuple[str, float]], description: str) -> Mapping[str, float]:
        """查詢輸送性質（黏度、熱傳導率、cp）並記錄。

參數：
            fluid: 流體。
            known_si: 已知性質。
            description: 說明。

回傳：
            dict。

引發：
            RuntimeError：沒有輸送性質服務或 CoolProp 無法計算時。"""
        if self.transport is None:
            raise RuntimeError("沒有提供輸送性質服務，無法查詢黏度。")
        key = (fluid.strip(), tuple((code, float(value)) for code, value in known_si))
        cached = key in self._transport_cache
        if not cached:
            self._transport_cache[key] = self.transport.transport_properties_si(fluid, known_si)
        values = self._transport_cache[key]
        if self.trace is not None:
            self.trace.add(CalculationStep(
                step_id="", kind=StepKind.PROPERTY, title=description,
                purpose=f"查詢 {fluid} 輸送性質",
                inputs=[TracedValue(code, float(value), PROPERTY_UNITS.get(code, ""), "輸入") for code, value in known_si],
                outputs=[
                    TracedValue("mu", float(values["VISCOSITY"]), "Pa·s", "CoolProp", "動力黏度"),
                    TracedValue("k", float(values["CONDUCTIVITY"]), "W/(m·K)", "CoolProp", "熱傳導率"),
                    TracedValue("cp", float(values["CPMASS"]), "J/(kg·K)", "CoolProp", "定壓比熱"),
                ],
                references=[self.engine],
                data={"fluid": fluid, "cached": cached, "reference_state": "不適用（輸送性質與基準無關）"},
            ))
        return values
