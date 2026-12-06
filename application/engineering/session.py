"""第一階段工程頁的工作階段：輸入編輯、執行、結果過期判斷、人工核對、存檔／載入與匯出。

UI 只呈現本物件的狀態與呼叫其方法，不重算任何公式。執行、匯出與檔案存取皆由組合根注入，
因此本模組可在無 Flet 環境下測試。
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from domain.engineering.parameters import CaseKind, Parameter, ParameterRegistry, SourceType

from .cases import CASE_IDS, fingerprint
from .verification import MANUAL_STATES, ManualCheckBook, ManualCheckRecord, VerificationRow

SESSION_SCHEMA_VERSION = "engineering-session/1.0"


class DocumentStore(Protocol):
    """JSON 文件存取（由 infrastructure 提供）。"""

    def read(self, name: str) -> dict[str, object] | None: ...

    def write(self, name: str, document: Mapping[str, object]) -> None: ...


RunFn = Callable[[dict[str, Any], dict[str, Any], Callable[[str], None], Callable[[], bool]], tuple[dict[str, Any], list[VerificationRow]]]
ExportFn = Callable[[dict[str, Any], dict[str, Any], dict[str, Any], list[VerificationRow], ManualCheckBook, Callable[[str], None]], dict[str, Any]]


@dataclass
class RunSnapshot:
    """一次執行的結果與其輸入指紋。"""

    fingerprint: str
    outcomes: dict[str, Any]
    verification: list[VerificationRow]


@dataclass
class EngineeringSession:
    """工程頁狀態。"""

    params: dict[str, Any]
    cases: dict[str, Any]
    run_fn: RunFn
    export_fn: ExportFn
    store: DocumentStore | None = None
    manual: ManualCheckBook = field(default_factory=ManualCheckBook)
    last_run: RunSnapshot | None = None
    edits: list[dict[str, Any]] = field(default_factory=list)
    _cancel: bool = False

    # ------------------------------------------------------------ 輸入
    @property
    def fingerprint(self) -> str:
        """目前輸入指紋。

回傳：
            字串。"""
        return fingerprint(self.params, {k: self.cases[k] for k in sorted(self.cases)})

    @property
    def results_stale(self) -> bool:
        """結果是否對應目前輸入。

回傳：
            無結果或指紋不同時 True。"""
        return self.last_run is None or self.last_run.fingerprint != self.fingerprint

    def case_parameters(self, case_id: str) -> list[dict[str, Any]]:
        """案例使用到的參數（綁定 + 案例專屬參數），含來源與狀態。

參數：
            case_id: 案例 ID。

回傳：
            清單（每列含 binding、parameter_id 與參數欄位）。"""
        case = self.cases[case_id]
        registry = ParameterRegistry.from_dict(self.params)
        local = {p["parameter_id"]: p for p in case.get("parameters", [])}
        bindings: dict[str, str] = {}
        for variant in case.get("variants", []):
            for name, pid in variant.get("bindings", {}).items():
                bindings.setdefault(f"{variant['variant_id']}:{name}", pid)
        bindings.update(case.get("bindings", {}))
        rows, seen = [], set()
        for name, pid in bindings.items():
            seen.add(pid)
            item = local.get(pid) or registry.get(pid).to_dict()
            rows.append({"binding": name, **item, "scope": "案例" if pid in local else "全域"})
        for pid, item in local.items():
            if pid not in seen:
                rows.append({"binding": "—", **item, "scope": "案例"})
        return rows

    def set_parameter(self, parameter_id: str, value: float | None, reason: str) -> None:
        """修改參數值（來源改為「研究假設」並記錄理由；未知可設為 None）。

參數：
            parameter_id: 參數 ID。
            value: 新 SI 值或 None。
            reason: 修改理由（必填）。

回傳：
            無。

引發：
            ValueError：理由空白、參數不存在或新值超出依據範圍時。"""
        if not reason.strip():
            raise ValueError("修改參數必須填寫理由。")
        container = self._locate(parameter_id)
        original = Parameter.from_dict(container[parameter_id])
        reg = ParameterRegistry(CaseKind.USER_DEFINED, {parameter_id: original})
        updated = reg.with_value(parameter_id, value, reason=f"使用者修改：{reason.strip()}", source_type=SourceType.ASSUMPTION)
        container[parameter_id] = updated.get(parameter_id).to_dict()
        self._write_back(parameter_id, container[parameter_id])
        self.edits.append({"parameter_id": parameter_id, "from": original.si_value, "to": value, "reason": reason.strip()})

    def _locate(self, parameter_id: str) -> dict[str, dict[str, Any]]:
        """找到參數所在文件（回傳 ID → 參數 dict 的暫時檢視）。"""
        for item in self.params.get("parameters", []):
            if item["parameter_id"] == parameter_id:
                return {parameter_id: item}
        for case in self.cases.values():
            for item in case.get("parameters", []):
                if item["parameter_id"] == parameter_id:
                    return {parameter_id: item}
        raise ValueError(f"參數 {parameter_id} 不存在")

    def _write_back(self, parameter_id: str, payload: dict[str, Any]) -> None:
        """把修改後的參數寫回原文件位置。"""
        for doc in (self.params, *self.cases.values()):
            for i, item in enumerate(doc.get("parameters", [])):
                if item["parameter_id"] == parameter_id:
                    doc["parameters"][i] = payload
                    return

    # ------------------------------------------------------------ 執行
    def run(self, progress: Callable[[str], None] | None = None) -> RunSnapshot:
        """執行全部案例（在背景執行緒呼叫）。

參數：
            progress: 進度回呼。

回傳：
            RunSnapshot。"""
        self._cancel = False
        fp = self.fingerprint
        params, cases = copy.deepcopy(self.params), copy.deepcopy(self.cases)
        outcomes, rows = self.run_fn(params, cases, progress or (lambda _m: None), lambda: self._cancel)
        snapshot = RunSnapshot(fp, outcomes, rows)
        self.last_run = snapshot
        return snapshot

    def cancel(self) -> None:
        """要求取消（在目前案例完成後停止）。

回傳：
            無。"""
        self._cancel = True

    def export(self, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
        """匯出最近一次執行（結果過期時拒絕）。

參數：
            progress: 進度回呼。

回傳：
            寫出摘要。

引發：
            ValueError：沒有結果或結果已過期時。"""
        if self.last_run is None or self.results_stale:
            raise ValueError("結果與目前輸入不一致（或尚未執行），請先重新執行再匯出。")
        return self.export_fn(self.params, self.cases, self.last_run.outcomes, self.last_run.verification, self.manual,
                              progress or (lambda _m: None))

    # ------------------------------------------------------------ 人工核對
    def set_manual_check(self, row: VerificationRow, status: str, reviewer: str, date: str, method: str, comment: str) -> None:
        """寫入人工核對紀錄（綁定目前輸入指紋）。

參數：
            row: 驗證列。
            status: 狀態（MANUAL_STATES）。
            reviewer: 核對者。
            date: 日期。
            method: 核對方式。
            comment: 結論。

回傳：
            無。

引發：
            ValueError：結果已過期、狀態不合法或已核對卻未填核對者時。"""
        if self.results_stale:
            raise ValueError("結果已過期：請先以目前輸入重新執行，再做人工核對。")
        if status not in MANUAL_STATES:
            raise ValueError(f"狀態必須是 {MANUAL_STATES}")
        if status != "未核對" and not reviewer.strip():
            raise ValueError("請填寫核對者。")
        key = ManualCheckBook.key(row)
        self.manual.records[key] = ManualCheckRecord(key, self.fingerprint, status, reviewer.strip(), date.strip(), method.strip(), comment.strip())

    # ------------------------------------------------------------ 存檔／載入
    def to_document(self) -> dict[str, Any]:
        """工作階段文件。

回傳：
            dict。"""
        return {"schema_version": SESSION_SCHEMA_VERSION, "parameters": self.params, "cases": self.cases,
                "edits": self.edits, "manual_checks": self.manual.to_dict()}

    def save(self, name: str = "engineering_phase1_session") -> None:
        """存檔。

參數：
            name: 文件名稱。

回傳：
            無。"""
        if self.store is None:
            raise ValueError("未設定存檔位置")
        self.store.write(name, self.to_document())

    def load(self, name: str = "engineering_phase1_session") -> bool:
        """載入（不存在時回傳 False；schema 或案例不合法時引發 ValueError）。

參數：
            name: 文件名稱。

回傳：
            是否載入。"""
        if self.store is None:
            raise ValueError("未設定存檔位置")
        doc = self.store.read(name)
        if doc is None:
            return False
        if doc.get("schema_version") != SESSION_SCHEMA_VERSION:
            raise ValueError("不支援的工作階段 schema")
        ParameterRegistry.from_dict(doc["parameters"])
        unknown = set(doc["cases"]) - set(CASE_IDS)
        if unknown:
            raise ValueError(f"未知案例：{sorted(unknown)}")
        self.params, self.cases = doc["parameters"], doc["cases"]
        self.edits = list(doc.get("edits", []))
        self.manual = ManualCheckBook.from_dict(doc.get("manual_checks"))
        self.last_run = None
        return True
