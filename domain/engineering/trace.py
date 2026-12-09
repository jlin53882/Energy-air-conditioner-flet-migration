"""Calculation Trace：由實際運算路徑產生的演算紀錄。

設計原則（第一階段工程建模，見 ``docs/engineering_phase1/model_specification.md``）：

- 每個紀錄步驟都由實際執行的計算函式寫入（例如 :meth:`Formula.evaluate`、物性查詢包裝、
  求解器殘差函式），不在計算完成後以另一套公式補寫。
- 數值以完整浮點精度保存；顯示時的四捨五入只發生在報告／UI 的格式化層。
- ``DetailLevel.SUMMARY`` 只減少大量重複步驟（例如求解器每次函數評估內的公式步驟），
  不改變任何數值結果；求解器摘要、殘差與終止原因永遠保留。
- 可序列化為 JSON（含 schema 版本），報告與 UI 讀同一份 run 的 trace。
"""

from __future__ import annotations

from domain.number_text import plain
import math
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

TRACE_SCHEMA_VERSION = "engineering-trace/1.0"


class DetailLevel(str, Enum):
    """Trace 詳細程度；不影響數值結果。"""

    FULL = "full"
    SUMMARY = "summary"


class StepKind(str, Enum):
    """演算步驟類型。"""

    FORMULA = "formula"
    PROPERTY = "property"
    SOLVER = "solver"
    CHECK = "check"
    GROUP = "group"
    NOTE = "note"


def format_full(value: float | None) -> str:
    """以足以人工核對的精度（12 位有效數字）輸出數值；None 顯示為「未知」。

參數：
    value: 數值。

回傳：
    字串。"""
    if value is None:
        return "未知"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return plain(float(value), 12)


@dataclass(frozen=True)
class TracedValue:
    """演算中的一個量：符號、數值（canonical SI）、單位與來源。"""

    symbol: str
    value: float | None
    unit: str
    source: str = ""
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        """序列化。

回傳：
    dict。"""
        return asdict(self)


@dataclass
class CalculationStep:
    """一個演算步驟。``data`` 放物性查詢、求解器或檢查的結構化細節（必須可 JSON 序列化）。"""

    step_id: str
    kind: StepKind
    title: str
    parent_id: str | None = None
    purpose: str = ""
    formula_id: str | None = None
    formula_version: str | None = None
    equation_latex: str = ""
    equation_text: str = ""
    rearranged_text: str = ""
    substitution_text: str = ""
    inputs: list[TracedValue] = field(default_factory=list)
    outputs: list[TracedValue] = field(default_factory=list)
    unit_check: str = ""
    assumptions: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)

    def output(self, symbol: str) -> float | None:
        """取得某輸出值。

參數：
    symbol: 輸出符號。

回傳：
    數值。

引發：
    KeyError：沒有該輸出時。"""
        for item in self.outputs:
            if item.symbol == symbol:
                return item.value
        raise KeyError(symbol)

    def to_dict(self) -> dict[str, Any]:
        """序列化。

回傳：
    dict。"""
        payload = asdict(self)
        payload["kind"] = self.kind.value
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> CalculationStep:
        """反序列化。

參數：
    payload: :meth:`to_dict` 的輸出。

回傳：
    CalculationStep。"""
        data = dict(payload)
        data["kind"] = StepKind(data["kind"])
        data["inputs"] = [TracedValue(**item) for item in data.get("inputs", [])]
        data["outputs"] = [TracedValue(**item) for item in data.get("outputs", [])]
        return cls(**data)


class CalculationTrace:
    """一次計算的演算紀錄（步驟依執行順序編號，ID 穩定可重現）。"""

    # False 表示這份紀錄不保存任何步驟（見 NullTrace）；公式與物性查詢據此略過步驟的建立，數值不受影響
    enabled = True

    def __init__(self, trace_id: str, title: str = "", detail: DetailLevel = DetailLevel.FULL) -> None:
        """建立空紀錄。

參數：
    trace_id: 穩定 ID 前綴（例如案例 ID）。
    title: 說明。
    detail: 詳細程度。

回傳：
    無。"""
        self.trace_id = trace_id
        self.title = title
        self.detail = detail
        self.steps: list[CalculationStep] = []
        self._parents: list[str] = []
        self._counter = 0
        self._suppress = 0
        self.suppressed_steps = 0

    # ----- 建立步驟 -----
    def _next_id(self) -> str:
        """產生下一個步驟 ID。

回傳：
    ID 字串。"""
        self._counter += 1
        return f"{self.trace_id}.S{self._counter:04d}"

    @property
    def recording(self) -> bool:
        """目前是否記錄一般步驟（SUMMARY 模式下，求解器內部函數評估不記錄）。

回傳：
    bool。"""
        return self._suppress == 0

    def add(self, step: CalculationStep, *, essential: bool = False) -> CalculationStep:
        """加入步驟（自動指定 ID 與父步驟）。

參數：
    step: 步驟（step_id 會被覆寫）。
    essential: 即使在抑制區段也必須記錄（例如求解器摘要）。

回傳：
    加入後的步驟。"""
        if not self.recording and not essential:
            self.suppressed_steps += 1
            return step
        step.step_id = self._next_id()
        if step.parent_id is None and self._parents:
            step.parent_id = self._parents[-1]
        self.steps.append(step)
        return step

    @contextmanager
    def group(self, title: str, purpose: str = "", **data: Any) -> Iterator[CalculationStep]:
        """建立群組步驟；區段內新增的步驟以它為父步驟。

參數：
    title: 群組標題。
    purpose: 計算目的。
    data: 附加資料。

回傳：
    群組步驟（context manager）。"""
        step = self.add(CalculationStep(step_id="", kind=StepKind.GROUP, title=title, purpose=purpose, data=dict(data)))
        pushed = self.recording
        if pushed:
            self._parents.append(step.step_id)
        try:
            yield step
        finally:
            if pushed:
                self._parents.pop()

    @contextmanager
    def suppressed(self) -> Iterator[None]:
        """SUMMARY 模式下抑制區段內的一般步驟（FULL 模式不抑制）。

回傳：
    context manager。"""
        active = self.detail is DetailLevel.SUMMARY
        if active:
            self._suppress += 1
        try:
            yield
        finally:
            if active:
                self._suppress -= 1

    def note(self, title: str, text: str, *, warnings: list[str] | None = None) -> CalculationStep:
        """加入說明步驟（假設、適用範圍等，不含數值計算）。

參數：
    title: 標題。
    text: 說明。
    warnings: 警示。

回傳：
    步驟。"""
        return self.add(
            CalculationStep(step_id="", kind=StepKind.NOTE, title=title, purpose=text, warnings=list(warnings or []))
        )

    def check(self, title: str, passed: bool, detail: str, *, values: list[TracedValue] | None = None) -> CalculationStep:
        """加入檢查步驟（物理範圍、殘差等）。

參數：
    title: 標題。
    passed: 是否通過。
    detail: 檢查內容與判定依據。
    values: 相關數值。

回傳：
    步驟。"""
        return self.add(
            CalculationStep(
                step_id="", kind=StepKind.CHECK, title=title, purpose=detail,
                outputs=list(values or []), data={"passed": bool(passed)},
                warnings=[] if passed else [f"檢查未通過：{title}"],
            ),
            essential=True,
        )

    # ----- 查詢 -----
    def find(self, *, formula_id: str | None = None, title: str | None = None) -> list[CalculationStep]:
        """依公式 ID 或標題尋找步驟。

參數：
    formula_id: 公式 ID。
    title: 標題（完全相符）。

回傳：
    步驟清單。"""
        return [
            step for step in self.steps
            if (formula_id is None or step.formula_id == formula_id) and (title is None or step.title == title)
        ]

    def children(self, parent_id: str) -> list[CalculationStep]:
        """回傳直接子步驟。

參數：
    parent_id: 父步驟 ID。

回傳：
    步驟清單。"""
        return [step for step in self.steps if step.parent_id == parent_id]

    @property
    def warnings(self) -> list[str]:
        """所有步驟的警示（依序、去重）。

回傳：
    清單。"""
        seen: list[str] = []
        for step in self.steps:
            for warning in step.warnings:
                if warning not in seen:
                    seen.append(warning)
        return seen

    # ----- 序列化 -----
    def to_dict(self) -> dict[str, Any]:
        """序列化。

回傳：
    dict（含 schema 版本）。"""
        return {
            "schema_version": TRACE_SCHEMA_VERSION,
            "trace_id": self.trace_id,
            "title": self.title,
            "detail": self.detail.value,
            "suppressed_steps": self.suppressed_steps,
            "steps": [step.to_dict() for step in self.steps],
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> CalculationTrace:
        """反序列化並檢查 schema 版本。

參數：
    payload: :meth:`to_dict` 的輸出。

回傳：
    CalculationTrace。

引發：
    ValueError：schema 版本不符時。"""
        if payload.get("schema_version") != TRACE_SCHEMA_VERSION:
            raise ValueError(f"不支援的 trace schema：{payload.get('schema_version')!r}")
        trace = cls(str(payload["trace_id"]), str(payload.get("title", "")), DetailLevel(payload.get("detail", "full")))
        trace.steps = [CalculationStep.from_dict(item) for item in payload.get("steps", [])]
        trace._counter = len(trace.steps)
        trace.suppressed_steps = int(payload.get("suppressed_steps", 0))
        return trace


class NullTrace(CalculationTrace):
    """快速模式用的演算紀錄：計算路徑、公式、物性查詢與檢查完全相同，但不保存任何步驟。

    只省略紀錄，不改變任何數值。需要完整演算時，以同一組輸入改用一般的 :class:`CalculationTrace` 重新計算即可
    得到相同數值與完整步驟（動態模擬對選定時間點重現單步演算即採此做法）。
    """

    enabled = False

    def __init__(self, trace_id: str = "fast") -> None:
        """建立。

參數：
    trace_id: ID 前綴。

回傳：
    無。"""
        super().__init__(trace_id, detail=DetailLevel.SUMMARY)

    def add(self, step: CalculationStep, *, essential: bool = False) -> CalculationStep:
        """不保存步驟，只計數。

參數：
    step: 步驟。
    essential: 忽略。

回傳：
    原步驟（未指定 ID）。"""
        self.suppressed_steps += 1
        return step
