"""工程假設與文獻依據（Assumption Book）。

每筆工程假設記錄：名稱、符號、單位、數值與合理範圍、文獻（標題、作者或機構、年份、DOI／網址）、
定位（章節、頁碼、表或式）、適用條件、工程理由、與目前設備條件的差異、可能的模型誤差、驗證狀態與
未來驗證方法。

依據分類（``BasisKind``）：
- ``direct``：文獻直接適用（同類物性、同一定義）；
- ``analog``：類比推估——只取得相似設備的資料，**不得**視為目前設備的實際性能；
- ``exploratory``：探索性研究情境——沒有可靠來源，範圍只供研究掃描；
- ``unknown``：保留未知，不給數值。

範圍是「研究掃描範圍」或「類比設備在其量測工況內的分布範圍」，**不是統計信賴區間**；
載入時拒絕把範圍描述成信賴區間的文字。

本模組不匯入 CoolProp、flet、matplotlib，只處理資料與一致性檢查。
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field, replace
from enum import Enum
from typing import Any

ASSUMPTION_SCHEMA_VERSION = "engineering-assumptions/1.0"


class BasisKind(str, Enum):
    """假設的依據分類。"""

    DIRECT = "direct"
    ANALOG = "analog"
    EXPLORATORY = "exploratory"
    UNKNOWN = "unknown"


BASIS_LABELS = {
    BasisKind.DIRECT: "文獻直接適用",
    BasisKind.ANALOG: "類比推估（相似設備，非本機實際性能）",
    BasisKind.EXPLORATORY: "探索性研究情境（無可靠來源）",
    BasisKind.UNKNOWN: "保留未知",
}

# 報告必須區分的資料類別（對應參數來源分類；F 未知另列）。
DATA_CATEGORY_LABELS = {
    "A": "實測資料",
    "B": "原廠資料",
    "C": "歷史設計資料",
    "L": "文獻推估",
    "D": "理論計算",
    "E": "研究假設",
    "F": "未知（不補值）",
}


class LiteratureStatus(str, Enum):
    """假設的查證／驗證狀態。"""

    SOURCE_CONFIRMED = "source_confirmed"
    PARTIAL = "partially_confirmed"
    NOT_ACCESSIBLE = "source_not_accessible"
    NO_SOURCE = "no_source"
    USER_CONFIRMED = "user_confirmed"


LITERATURE_STATUS_LABELS = {
    LiteratureStatus.SOURCE_CONFIRMED: "已讀取原文並核對引用內容（非實機驗證）",
    LiteratureStatus.PARTIAL: "部分欄位已核對（未核對欄位見文獻紀錄）",
    LiteratureStatus.NOT_ACCESSIBLE: "來源無法取得，未核對",
    LiteratureStatus.NO_SOURCE: "未找到可靠來源",
    LiteratureStatus.USER_CONFIRMED: "使用者已人工確認（記錄於修改紀錄）",
}

_CI_WORDING = re.compile(r"信賴區間|置信區間|confidence interval", re.IGNORECASE)
_NEGATION = re.compile(r"非|不是|不可|不得|並非|\bnot\b", re.IGNORECASE)


def claims_confidence_interval(text: str) -> bool:
    """文字是否把範圍描述成信賴區間（前 8 字內有否定詞者視為否定敘述，例如「非統計信賴區間」）。

參數：
    text: 文字。

回傳：
    布林。"""
    for match in _CI_WORDING.finditer(text):
        if not _NEGATION.search(text[max(0, match.start() - 8):match.start()]):
            return True
    return False


class AssumptionError(ValueError):
    """工程假設資料不合法。"""


@dataclass(frozen=True)
class Reference:
    """一筆文獻（只登錄實際讀取並核對過的欄位；未核對欄位列在 ``unverified_fields``）。"""

    reference_id: str
    title: str
    authors: tuple[str, ...]
    organization: str
    year: int | None
    kind: str
    url: str
    doi: str = ""
    publication: str = ""
    accessed: str = ""
    access_method: str = ""
    verified_fields: tuple[str, ...] = ()
    unverified_fields: tuple[str, ...] = ()
    notes: str = ""

    def __post_init__(self) -> None:
        """檢查必要欄位。

回傳：
    無。

引發：
    AssumptionError：缺少 ID、標題、作者／機構或網址時。"""
        if not self.reference_id or not self.title:
            raise AssumptionError("文獻必須有 ID 與標題")
        if not self.authors and not self.organization:
            raise AssumptionError(f"文獻 {self.reference_id} 必須有作者或機構")
        if not self.url and not self.doi:
            raise AssumptionError(f"文獻 {self.reference_id} 必須有 DOI 或網址")

    @property
    def citation(self) -> str:
        """簡短引用字串。

回傳：
    字串。"""
        who = "、".join(self.authors) if self.authors else self.organization
        year = str(self.year) if self.year else "年份未載"
        locator = f"DOI {self.doi}" if self.doi else self.url
        pub = f"，{self.publication}" if self.publication else ""
        return f"{who}（{year}）。{self.title}{pub}。{locator}"

    def to_dict(self) -> dict[str, Any]:
        """序列化。

回傳：
    dict。"""
        data = asdict(self)
        for key in ("authors", "verified_fields", "unverified_fields"):
            data[key] = list(data[key])
        return data

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> Reference:
        """反序列化。

參數：
    payload: dict。

回傳：
    Reference。"""
        data = dict(payload)
        unknown = set(data) - set(cls.__dataclass_fields__)
        if unknown:
            raise AssumptionError(f"文獻欄位不合法：{sorted(unknown)}")
        for key in ("authors", "verified_fields", "unverified_fields"):
            data[key] = tuple(data.get(key) or ())
        return cls(**data)


@dataclass(frozen=True)
class AssumptionRecord:
    """一筆工程假設。``value`` 與範圍以 SI 表示；``parameter_ids`` 為模型實際使用的參數。"""

    assumption_id: str
    name: str
    symbol: str
    unit: str
    basis: BasisKind
    data_category: str
    status: LiteratureStatus
    value: float | None = None
    value_text: str = ""
    range_low: float | None = None
    range_high: float | None = None
    range_basis: str = ""
    parameter_ids: tuple[str, ...] = ()
    reference_ids: tuple[str, ...] = ()
    locator: str = ""
    applicable_conditions: str = ""
    rationale: str = ""
    condition_difference: str = ""
    possible_error: str = ""
    future_verification: str = ""
    sensitivity: bool = False
    notes: str = ""

    def __post_init__(self) -> None:
        """依依據分類檢查欄位完整性。

回傳：
    無。

引發：
    AssumptionError：欄位不一致或範圍被描述為信賴區間時。"""
        aid = self.assumption_id
        if not aid or not self.name:
            raise AssumptionError("假設必須有 ID 與名稱")
        if self.data_category not in DATA_CATEGORY_LABELS:
            raise AssumptionError(f"假設 {aid} 的資料類別不合法：{self.data_category}")
        for number in (self.value, self.range_low, self.range_high):
            if number is not None and (isinstance(number, bool) or not math.isfinite(float(number))):
                raise AssumptionError(f"假設 {aid} 含非有限數值")
        if self.basis is BasisKind.UNKNOWN:
            if self.value is not None:
                raise AssumptionError(f"假設 {aid} 標為保留未知時不可有數值")
        elif self.value is None and not self.value_text:
            raise AssumptionError(f"假設 {aid} 必須有數值或模型描述")
        if self.basis in (BasisKind.DIRECT, BasisKind.ANALOG):
            if not self.reference_ids or not self.locator:
                raise AssumptionError(f"假設 {aid}（{self.basis.value}）必須有文獻與章節／頁碼／表號定位")
        if self.basis is BasisKind.ANALOG and not self.condition_difference:
            raise AssumptionError(f"類比推估 {aid} 必須說明與目前設備條件的差異")
        if not self.future_verification:
            raise AssumptionError(f"假設 {aid} 必須說明未來驗證方法")
        if (self.range_low is None) != (self.range_high is None):
            raise AssumptionError(f"假設 {aid} 範圍必須同時有上下限")
        if self.range_low is not None:
            if not self.range_basis:
                raise AssumptionError(f"假設 {aid} 的範圍必須說明依據")
            if self.range_low > self.range_high:  # type: ignore[operator]
                raise AssumptionError(f"假設 {aid} 範圍下限大於上限")
            if self.value is not None and not (self.range_low <= self.value <= self.range_high):  # type: ignore[operator]
                raise AssumptionError(f"假設 {aid} 的數值不在範圍內")
        if self.sensitivity and (self.range_low is None or len(self.parameter_ids) != 1):
            raise AssumptionError(f"假設 {aid} 納入敏感度時必須有範圍且只對應一個參數")
        for text in (self.range_basis, self.rationale, self.notes):
            if claims_confidence_interval(text):
                raise AssumptionError(f"假設 {aid}：缺乏統計依據的範圍不可描述為信賴區間")

    @property
    def basis_label(self) -> str:
        """依據分類標籤。

回傳：
    字串。"""
        return BASIS_LABELS[self.basis]

    @property
    def category_label(self) -> str:
        """資料類別標籤。

回傳：
    字串。"""
        return DATA_CATEGORY_LABELS[self.data_category]

    @property
    def status_label(self) -> str:
        """查證狀態標籤。

回傳：
    字串。"""
        return LITERATURE_STATUS_LABELS[self.status]

    def to_dict(self) -> dict[str, Any]:
        """序列化。

回傳：
    dict。"""
        data = asdict(self)
        data["basis"] = self.basis.value
        data["status"] = self.status.value
        data["parameter_ids"] = list(self.parameter_ids)
        data["reference_ids"] = list(self.reference_ids)
        return data

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> AssumptionRecord:
        """反序列化。

參數：
    payload: dict。

回傳：
    AssumptionRecord。"""
        data = dict(payload)
        unknown = set(data) - set(cls.__dataclass_fields__)
        if unknown:
            raise AssumptionError(f"假設欄位不合法：{sorted(unknown)}")
        try:
            data["basis"] = BasisKind(data["basis"])
            data["status"] = LiteratureStatus(data["status"])
        except (KeyError, ValueError) as exc:
            raise AssumptionError(f"假設 {data.get('assumption_id')!r} 的 basis／status 不合法：{exc}") from exc
        for key in ("parameter_ids", "reference_ids"):
            value = data.get(key) or ()
            if not isinstance(value, (list, tuple)) or not all(isinstance(x, str) for x in value):
                raise AssumptionError(f"假設 {data.get('assumption_id')!r} 的 {key} 必須是字串清單")
            data[key] = tuple(value)
        if not isinstance(data.get("sensitivity", False), bool):
            raise AssumptionError(f"假設 {data.get('assumption_id')!r} 的 sensitivity 必須是布林值")
        try:
            return cls(**data)
        except TypeError as exc:
            raise AssumptionError(f"假設 {data.get('assumption_id')!r} 欄位不完整：{exc}") from exc


# 使用者可在介面修改的文字欄位（數值經由參數修改流程，以便標示結果失效）。
EDITABLE_TEXT_FIELDS = ("status", "future_verification", "notes")


@dataclass
class AssumptionBook:
    """文獻與工程假設集合。"""

    references: dict[str, Reference] = field(default_factory=dict)
    records: dict[str, AssumptionRecord] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """檢查文獻引用存在。

回傳：
    無。

引發：
    AssumptionError：假設引用不存在的文獻時。"""
        for record in self.records.values():
            missing = [r for r in record.reference_ids if r not in self.references]
            if missing:
                raise AssumptionError(f"假設 {record.assumption_id} 引用不存在的文獻：{missing}")

    def for_parameter(self, parameter_id: str) -> list[AssumptionRecord]:
        """與某參數相關的假設。

參數：
    parameter_id: 參數 ID。

回傳：
    清單。"""
        return [r for r in self.records.values() if parameter_id in r.parameter_ids]

    def sensitivity_records(self) -> list[AssumptionRecord]:
        """納入不確定參數敏感度分析的假設。

回傳：
    清單（依 ID 排序）。"""
        return [self.records[k] for k in sorted(self.records) if self.records[k].sensitivity]

    def consistency(self, parameters: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
        """假設數值與目前參數值是否一致（使用者可能已修改參數）。

參數：
    parameters: 參數 ID → 參數文件。

回傳：
    假設 ID → 狀態文字。"""
        out: dict[str, str] = {}
        for aid, record in self.records.items():
            notes = []
            for pid in record.parameter_ids:
                item = parameters.get(pid)
                if item is None:
                    notes.append(f"{pid} 不存在")
                    continue
                current = item.get("si_value")
                if record.value is None:
                    if record.basis is BasisKind.UNKNOWN and current is not None:
                        notes.append(f"{pid} 目前有值 {current}（假設為保留未知，表示使用者另給情境值）")
                elif current is None:
                    notes.append(f"{pid} 目前為未知")
                elif not math.isclose(float(current), record.value, rel_tol=1e-9, abs_tol=1e-15):
                    notes.append(f"{pid} 目前值 {current} ≠ 假設值 {record.value}（使用者已修改）")
            out[aid] = "；".join(notes) if notes else "一致"
        return out

    def with_text(self, assumption_id: str, **changes: Any) -> AssumptionBook:
        """回傳修改文字欄位後的新集合（只允許 ``EDITABLE_TEXT_FIELDS``）。

參數：
    assumption_id: 假設 ID。
    changes: 欄位 → 新值。

回傳：
    新 AssumptionBook。

引發：
    AssumptionError：欄位不允許修改或假設不存在時。"""
        if assumption_id not in self.records:
            raise AssumptionError(f"假設 {assumption_id} 不存在")
        bad = set(changes) - set(EDITABLE_TEXT_FIELDS)
        if bad:
            raise AssumptionError(f"只能修改 {EDITABLE_TEXT_FIELDS}；不允許：{sorted(bad)}")
        if "status" in changes:
            changes["status"] = LiteratureStatus(changes["status"])
        records = dict(self.records)
        records[assumption_id] = replace(records[assumption_id], **changes)
        return AssumptionBook(dict(self.references), records)

    def to_dict(self) -> dict[str, Any]:
        """序列化。

回傳：
    dict。"""
        return {"schema_version": ASSUMPTION_SCHEMA_VERSION,
                "references": [r.to_dict() for r in self.references.values()],
                "assumptions": [a.to_dict() for a in self.records.values()]}

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any] | None) -> AssumptionBook:
        """反序列化並檢查 schema（None 表示沒有文獻資料）。

參數：
    payload: dict 或 None。

回傳：
    AssumptionBook。

引發：
    AssumptionError：schema 不符或 ID 重複時。"""
        if payload is None:
            return cls()
        if payload.get("schema_version") != ASSUMPTION_SCHEMA_VERSION:
            raise AssumptionError(f"不支援的假設 schema：{payload.get('schema_version')!r}")
        refs = _unique((Reference.from_dict(r) for r in payload.get("references", [])), "reference_id")
        recs = _unique((AssumptionRecord.from_dict(a) for a in payload.get("assumptions", [])), "assumption_id")
        return cls(refs, recs)


def _unique(items: Iterable[Any], key: str) -> dict[str, Any]:
    """建立 ID → 物件（拒絕重複 ID）。"""
    out: dict[str, Any] = {}
    for item in items:
        k = getattr(item, key)
        if k in out:
            raise AssumptionError(f"ID 重複：{k}")
        out[k] = item
    return out
