"""參數來源管理（Parameter Registry）。

每個參數保存穩定 ID、符號、原始值與單位、canonical SI 值、來源分類、來源定位、適用工況、
推導依據、驗證狀態與（有依據時才有的）上下限。未知值以 ``None`` 表示，不以 0 代替；
必填參數未知時由 :meth:`ParameterRegistry.require` 回傳具名缺口。

來源分類（不是統計信心水準，也不是可信度排名）：
A 實測、B 原廠、C 歷史設計、L 文獻推估、D 理論推算、E 研究假設、F 未知。
L 文獻推估的完整依據（文獻、定位、適用條件、與本機差異）記錄於 ``domain.engineering.assumptions``；
類比推估（相似設備資料）也標為 L，但不代表本機實際性能。
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field, replace
from enum import Enum
from typing import Any

REGISTRY_SCHEMA_VERSION = "engineering-parameters/1.0"


class SourceType(str, Enum):
    """參數來源分類。"""

    MEASURED = "A"
    MANUFACTURER = "B"
    HISTORICAL_DESIGN = "C"
    LITERATURE = "L"
    DERIVED = "D"
    ASSUMPTION = "E"
    UNKNOWN = "F"


SOURCE_LABELS = {
    SourceType.MEASURED: "A 實測",
    SourceType.MANUFACTURER: "B 原廠",
    SourceType.HISTORICAL_DESIGN: "C 歷史設計",
    SourceType.LITERATURE: "L 文獻推估",
    SourceType.DERIVED: "D 理論推算",
    SourceType.ASSUMPTION: "E 研究假設",
    SourceType.UNKNOWN: "F 未知",
}


class VerificationStatus(str, Enum):
    """參數驗證狀態。"""

    UNVERIFIED = "unverified"
    SECONDARY = "secondary_summary"
    CALIBRATED = "calibrated"
    CROSS_CHECKED = "cross_checked"
    VERIFIED = "verified"


STATUS_LABELS = {
    VerificationStatus.UNVERIFIED: "未驗證",
    VerificationStatus.SECONDARY: "二手摘要，原始資料待核對",
    VerificationStatus.CALIBRATED: "已校正（非獨立驗證）",
    VerificationStatus.CROSS_CHECKED: "已交叉核對",
    VerificationStatus.VERIFIED: "已驗證",
}


class CaseKind(str, Enum):
    """案例類型；不同類型的參數不可無提示混用。"""

    HISTORICAL = "historical"
    THEORETICAL_DEMO = "theoretical_demo"
    USER_DEFINED = "user_defined"
    FUTURE_MEASURED = "future_measured"


CASE_KIND_LABELS = {
    CaseKind.HISTORICAL: "歷史資料案例",
    CaseKind.THEORETICAL_DEMO: "理論示範案例",
    CaseKind.USER_DEFINED: "使用者自訂案例",
    CaseKind.FUTURE_MEASURED: "未來實測案例",
}


class MissingParameterError(ValueError):
    """必填參數未知（具名缺口）。"""

    def __init__(self, missing: Iterable[str], context: str = "") -> None:
        """記錄缺少的參數 ID。

參數：
    missing: 參數 ID。
    context: 需要這些參數的計算。

回傳：
    無。"""
        self.missing = tuple(missing)
        self.context = context
        super().__init__(f"{context or '計算'}缺少必填參數：{', '.join(self.missing)}")


class ParameterRangeError(ValueError):
    """參數超出有依據的上下限（不靜默裁切）。"""


@dataclass(frozen=True)
class Parameter:
    """一個工程參數。``si_value`` 為 None 表示未知。"""

    parameter_id: str
    name: str
    symbol: str
    si_value: float | None
    si_unit: str
    source_type: SourceType
    source_locator: str
    raw_value: str = ""
    raw_unit: str = ""
    applicable_condition: str = ""
    derivation: str = ""
    used_in_calibration: bool = False
    status: VerificationStatus = VerificationStatus.UNVERIFIED
    lower: float | None = None
    upper: float | None = None
    bounds_basis: str = ""
    version: str = "1"
    notes: str = ""

    def __post_init__(self) -> None:
        """檢查數值有限、上下限有依據。

回傳：
    無。

引發：
    ValueError：數值非有限、上下限無依據或值超出上下限時。"""
        if self.si_value is not None:
            if isinstance(self.si_value, bool) or not math.isfinite(float(self.si_value)):
                raise ValueError(f"參數 {self.parameter_id} 的值必須是有限數值或 None（未知）。")
        if (self.lower is not None or self.upper is not None) and not self.bounds_basis:
            raise ValueError(f"參數 {self.parameter_id} 設定上下限時必須提供依據（bounds_basis）。")
        if self.si_value is not None:
            if self.lower is not None and self.si_value < self.lower:
                raise ParameterRangeError(f"參數 {self.parameter_id} = {self.si_value} 低於下限 {self.lower}（{self.bounds_basis}）")
            if self.upper is not None and self.si_value > self.upper:
                raise ParameterRangeError(f"參數 {self.parameter_id} = {self.si_value} 高於上限 {self.upper}（{self.bounds_basis}）")
        if self.source_type is SourceType.UNKNOWN and self.si_value is not None:
            raise ValueError(f"參數 {self.parameter_id} 來源標為 F 未知時不可有數值。")

    @property
    def is_known(self) -> bool:
        """是否有數值。

回傳：
            bool。"""
        return self.si_value is not None

    @property
    def source_label(self) -> str:
        """來源說明（分類 + 定位 + 狀態）。

回傳：
            字串。"""
        return f"{self.parameter_id}｜{SOURCE_LABELS[self.source_type]}｜{self.source_locator}｜{STATUS_LABELS[self.status]}"

    def to_dict(self) -> dict[str, Any]:
        """序列化。

回傳：
            dict。"""
        payload = asdict(self)
        payload["source_type"] = self.source_type.value
        payload["status"] = self.status.value
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> Parameter:
        """反序列化。

參數：
            payload: dict。

回傳：
            Parameter。"""
        data = dict(payload)
        data["source_type"] = SourceType(data["source_type"])
        data["status"] = VerificationStatus(data.get("status", "unverified"))
        allowed = set(cls.__dataclass_fields__)
        unknown = set(data) - allowed
        if unknown:
            raise ValueError(f"參數欄位不合法：{sorted(unknown)}")
        return cls(**data)


@dataclass
class ParameterRegistry:
    """一個案例使用的參數集合。"""

    case_kind: CaseKind
    parameters: dict[str, Parameter] = field(default_factory=dict)
    # 讀取紀錄（依賴追蹤）：記下計算實際讀過的參數 ID，讓上層判斷「修改哪個參數會使哪個結果失效」。
    # 計算流程是決定性的，結果只取決於實際讀過的參數，因此此集合即為結果的完整參數依賴。
    accessed: set[str] = field(default_factory=set, compare=False, repr=False)
    # 只讀取「是否已知」的參數（例如列出未知參數）：結果只取決於值是否為 None，不取決於數值本身。
    presence_accessed: set[str] = field(default_factory=set, compare=False, repr=False)

    def add(self, parameter: Parameter) -> Parameter:
        """加入參數（ID 不可重複）。

參數：
            parameter: 參數。

回傳：
            參數。

引發：
            ValueError：ID 重複時。"""
        if parameter.parameter_id in self.parameters:
            raise ValueError(f"參數 ID 重複：{parameter.parameter_id}")
        self.parameters[parameter.parameter_id] = parameter
        return parameter

    def get(self, parameter_id: str) -> Parameter:
        """取得參數。

參數：
            parameter_id: ID。

回傳：
            Parameter。

引發：
            KeyError：不存在時。"""
        self.accessed.add(parameter_id)
        return self.parameters[parameter_id]

    def value(self, parameter_id: str) -> float:
        """取得必填參數數值；未知時引發具名缺口。

參數：
            parameter_id: ID。

回傳：
            SI 數值。

引發：
            MissingParameterError：未登錄或未知時。"""
        self.accessed.add(parameter_id)
        if parameter_id not in self.parameters or self.parameters[parameter_id].si_value is None:
            raise MissingParameterError([parameter_id])
        return float(self.parameters[parameter_id].si_value)  # type: ignore[arg-type]

    def optional(self, parameter_id: str) -> float | None:
        """取得選填參數；未登錄或未知時回傳 None（不以 0 代替）。

參數：
            parameter_id: ID。

回傳：
            數值或 None。"""
        self.accessed.add(parameter_id)
        parameter = self.parameters.get(parameter_id)
        return None if parameter is None or parameter.si_value is None else float(parameter.si_value)

    def require(self, parameter_ids: Iterable[str], context: str = "") -> dict[str, float]:
        """一次取得多個必填參數；任一未知時列出全部缺口。

參數：
            parameter_ids: ID 清單。
            context: 計算說明。

回傳：
            ID → 數值。

引發：
            MissingParameterError：有缺口時。"""
        ids = list(parameter_ids)
        self.accessed.update(ids)
        missing = [pid for pid in ids if pid not in self.parameters or self.parameters[pid].si_value is None]
        if missing:
            raise MissingParameterError(missing, context)
        return {pid: float(self.parameters[pid].si_value) for pid in ids}  # type: ignore[arg-type]

    def source(self, parameter_id: str) -> str:
        """來源說明字串（給 trace 用）。

參數：
            parameter_id: ID。

回傳：
            字串。"""
        self.accessed.add(parameter_id)
        parameter = self.parameters.get(parameter_id)
        return parameter.source_label if parameter else f"{parameter_id}｜未登錄"

    def with_value(self, parameter_id: str, si_value: float | None, *, reason: str,
                   source_type: SourceType = SourceType.ASSUMPTION) -> ParameterRegistry:
        """回傳修改某參數值的新 registry（敏感度掃描用）；修改後來源改標為指定分類並記錄理由。

參數：
            parameter_id: ID。
            si_value: 新值。
            reason: 修改理由（例如「敏感度掃描點」）。
            source_type: 新的來源分類（預設 E 研究假設，不會把假設升級為實測）。

回傳：
            新 registry。"""
        original = self.get(parameter_id)
        updated = replace(
            original, si_value=si_value, source_type=source_type,
            source_locator=f"{reason}（原值 {original.si_value}，原來源 {SOURCE_LABELS[original.source_type]}）",
            status=VerificationStatus.UNVERIFIED, lower=None, upper=None, bounds_basis="",
        )
        clone = ParameterRegistry(self.case_kind, dict(self.parameters), self.accessed, self.presence_accessed)  # 共用讀取紀錄
        clone.parameters[parameter_id] = updated
        return clone

    def unknown_ids(self) -> list[str]:
        """未知參數 ID。

回傳：
            清單。"""
        self.presence_accessed.update(self.parameters)  # 結果取決於全部參數「是否已知」
        return [pid for pid, p in self.parameters.items() if p.si_value is None]

    def to_dict(self) -> dict[str, Any]:
        """序列化。

回傳：
            dict。"""
        return {
            "schema_version": REGISTRY_SCHEMA_VERSION,
            "case_kind": self.case_kind.value,
            "parameters": [p.to_dict() for p in self.parameters.values()],
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> ParameterRegistry:
        """反序列化並檢查 schema。

參數：
            payload: dict。

回傳：
            ParameterRegistry。

引發：
            ValueError：schema 不符時。"""
        if payload.get("schema_version") != REGISTRY_SCHEMA_VERSION:
            raise ValueError(f"不支援的參數 schema：{payload.get('schema_version')!r}")
        registry = cls(CaseKind(payload["case_kind"]))
        for item in payload.get("parameters", []):
            registry.add(Parameter.from_dict(item))
        return registry
