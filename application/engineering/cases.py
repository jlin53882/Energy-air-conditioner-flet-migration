"""第一階段工程案例：版本化案例文件、參數合併、輸入指紋與綁定。

案例文件（``engineering-case/1.0``）只包含資料：案例 ID、模式、設定、綁定（模型變數 → 參數 ID）、
案例專屬參數。載入時檢查 schema、欄位、數值有限性；不執行任何案例內容。
輸入指紋為「全域參數 + 案例文件」的正規化 JSON 之 SHA-256，用來判斷結果是否過期、並把人工
驗證紀錄綁定到特定輸入。
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from domain.engineering.parameters import CaseKind, Parameter, ParameterRegistry

CASE_SCHEMA_VERSION = "engineering-case/1.0"
CASE_IDS = ("C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08")
# 案例間的結果依賴（下游案例讀取上游案例的 raw 結果）。與 runner 中各 ``_run_cXX`` 讀取 ``previous`` 的方式一致，
# 由 tests/engineering 的依賴測試逐一核對。
CASE_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "C01": (), "C02": (), "C03": ("C01",), "C04": ("C01", "C03"), "C05": (), "C06": ("C05",), "C07": ("C01", "C05"), "C08": (),
}
MISSING_UPSTREAM = "missing"
# 全域參數文件中存放文獻與工程假設（AssumptionBook）的鍵；不影響計算與結果失效判斷，只供檢視、報告與敏感度範圍。
LITERATURE_KEY = "literature"
_ALLOWED_CASE_KEYS = {
    "schema_version", "case_id", "name", "case_kind", "model_mode", "settings", "variants", "bindings", "parameters",
    "notes", "source_cycle", "source_piping", "source_operating_point", "base_operating_point", "base_design_point",
    "system_register",
}
_ALLOWED_REFERENCE_STATES = {"ASHRAE", "IIR", "NBP", "DEF"}


class CaseValidationError(ValueError):
    """案例文件不合法。"""


def canonical_json(payload: Any) -> str:
    """正規化 JSON（排序鍵、無多餘空白、拒絕 NaN/Inf）。

參數：
    payload: 可序列化資料。

回傳：
    字串。"""
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def fingerprint(*payloads: Any) -> str:
    """多份資料的 SHA-256 指紋。

參數：
    payloads: 資料。

回傳：
    十六進位字串。"""
    digest = hashlib.sha256()
    for payload in payloads:
        digest.update(canonical_json(payload).encode("utf-8"))
        digest.update(b"\x1e")
    return digest.hexdigest()


def parameter_index(global_parameters: Mapping[str, Any], case_payload: Mapping[str, Any]) -> dict[str, Any]:
    """參數 ID → 參數文件（全域 + 案例專屬）。

參數：
    global_parameters: 全域參數文件。
    case_payload: 案例文件。

回傳：
    dict。"""
    index = {p["parameter_id"]: p for p in global_parameters.get("parameters", [])}
    index.update({p["parameter_id"]: p for p in case_payload.get("parameters", [])})
    return index


def dependency_fingerprint(global_parameters: Mapping[str, Any], case_payload: Mapping[str, Any], accessed: list[str],
                           upstream: Mapping[str, str], presence: list[str] | None = None) -> str:
    """案例結果的依賴指紋：案例文件 + 計算實際讀取的參數（值、來源、狀態）+ 上游案例的依賴指紋。

只要其中任一項改變，該案例結果就視為「參數已變更，需重新計算」；沒讀取的參數改變不影響此指紋。

參數：
    global_parameters: 全域參數文件。
    case_payload: 案例文件。
    accessed: 實際讀取的參數 ID。
    upstream: 上游案例 ID → 依賴指紋（未執行為 ``MISSING_UPSTREAM``）。
    presence: 只讀取「是否已知」的參數 ID（只比對值是否為 None）。

回傳：
    十六進位字串。"""
    index = parameter_index(global_parameters, case_payload)
    used = {pid: index.get(pid) for pid in sorted(set(accessed))}
    known = {pid: pid in index and index[pid].get("si_value") is not None for pid in sorted(set(presence or ()) - set(accessed))}
    return fingerprint({"case": dict(case_payload), "parameters": used, "known": known, "upstream": dict(sorted(upstream.items()))})


def _check_finite(value: Any, where: str) -> None:
    """遞迴檢查數值有限。"""
    if isinstance(value, bool):
        return
    if isinstance(value, float) and not math.isfinite(value):
        raise CaseValidationError(f"{where} 含非有限數值")
    if isinstance(value, Mapping):
        for key, item in value.items():
            _check_finite(item, f"{where}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _check_finite(item, f"{where}[{index}]")


@dataclass(frozen=True)
class CaseDocument:
    """已驗證的案例文件。"""

    payload: dict[str, Any]

    @property
    def case_id(self) -> str:
        """案例 ID。

回傳：
            字串。"""
        return str(self.payload["case_id"])

    @property
    def settings(self) -> dict[str, Any]:
        """設定。

回傳：
            dict。"""
        return dict(self.payload.get("settings", {}))

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> CaseDocument:
        """驗證並建立。

參數：
            payload: JSON 物件。

回傳：
            CaseDocument。

引發：
            CaseValidationError：schema、欄位或數值不合法時。"""
        if not isinstance(payload, Mapping):
            raise CaseValidationError("案例文件必須是 JSON 物件。")
        if payload.get("schema_version") != CASE_SCHEMA_VERSION:
            raise CaseValidationError(f"不支援的案例 schema：{payload.get('schema_version')!r}")
        unknown = set(payload) - _ALLOWED_CASE_KEYS
        if unknown:
            raise CaseValidationError(f"案例文件含未定義欄位：{sorted(unknown)}")
        if payload.get("case_id") not in CASE_IDS:
            raise CaseValidationError(f"案例 ID 不合法：{payload.get('case_id')!r}")
        try:
            CaseKind(payload.get("case_kind"))
        except ValueError as exc:
            raise CaseValidationError(f"案例類型不合法：{payload.get('case_kind')!r}") from exc
        settings = payload.get("settings", {})
        if settings.get("reference_state") not in _ALLOWED_REFERENCE_STATES:
            raise CaseValidationError("案例必須明確指定參考基準（ASHRAE/IIR/NBP/DEF），不可依賴全域設定。")
        if not str(settings.get("fluid", "")).strip():
            raise CaseValidationError("案例必須指定冷媒。")
        _check_finite(dict(payload), payload.get("case_id", "case"))
        for item in payload.get("parameters", []):
            Parameter.from_dict(item)
        return cls(json.loads(canonical_json(dict(payload))))


def load_registry(global_parameters: Mapping[str, Any], case: CaseDocument) -> ParameterRegistry:
    """合併全域參數與案例專屬參數（ID 不可重複，不覆寫全域參數）。

參數：
    global_parameters: 全域參數文件。
    case: 案例。

回傳：
    ParameterRegistry（案例類型取自案例文件）。"""
    base = ParameterRegistry.from_dict(global_parameters)
    registry = ParameterRegistry(CaseKind(case.payload["case_kind"]), dict(base.parameters))
    for item in case.payload.get("parameters", []):
        registry.add(Parameter.from_dict(item))
    return registry


class Bindings:
    """模型變數 → 參數 ID 的綁定，取值時同時提供來源字串。"""

    def __init__(self, registry: ParameterRegistry, bindings: Mapping[str, str]) -> None:
        """建立。

參數：
            registry: 參數。
            bindings: 綁定。

回傳：
            無。"""
        self.registry = registry
        self.bindings = dict(bindings)
        for name, pid in self.bindings.items():
            if pid not in registry.parameters:
                raise CaseValidationError(f"綁定 {name} 指向未登錄參數 {pid}")

    def v(self, name: str) -> float:
        """必填值。

參數：
            name: 模型變數。

回傳：
            數值。"""
        return self.registry.value(self.bindings[name])

    def opt(self, name: str) -> float | None:
        """選填值（未知為 None）。

參數：
            name: 模型變數。

回傳：
            數值或 None。"""
        pid = self.bindings.get(name)
        return None if pid is None else self.registry.optional(pid)

    def src(self, name: str) -> str:
        """來源字串。

參數：
            name: 模型變數。

回傳：
            字串。"""
        return self.registry.source(self.bindings[name])

    def sources(self, mapping: Mapping[str, str]) -> dict[str, str]:
        """公式變數 → 來源字串（mapping：公式變數 → 綁定名稱）。

參數：
            mapping: 對應。

回傳：
            dict。"""
        return {formula_var: self.src(name) for formula_var, name in mapping.items()}

    def used(self) -> list[dict[str, Any]]:
        """本案例使用的參數清單（報告用）。

回傳：
            清單。"""
        return [{"binding": name, **self.registry.get(pid).to_dict()} for name, pid in self.bindings.items()]
