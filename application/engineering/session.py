"""工程建模與驗證頁的共用工程案例狀態：輸入、增量執行、案例層級的結果失效、人工核對、快取、存檔／載入與匯出。

八個 UI 分頁共用同一個 :class:`EngineeringSession`；UI 只呈現本物件的狀態並呼叫其方法，不重算任何公式。

結果失效（依賴追蹤）
    每個案例結果記錄「計算實際讀取的參數」與上游案例的依賴指紋（見 :func:`~application.engineering.cases.dependency_fingerprint`）。
    以目前輸入重算同一指紋，若不同則該案例「參數已變更，需重新計算」；下游案例透過上游指紋連帶失效。
    沒被讀取的參數改變不影響結果，因此不會讓無關案例失效。

增量執行與世代
    ``begin_run`` 只挑選失效或未執行的案例（加上其失效的上游），在背景執行後以 ``commit`` 併回。
    每次執行有遞增的 token，並記下開始時的工作案例 ID；載入／新建案例或較新的執行開始後，舊執行的結果一律丟棄，
    不會覆蓋目前案例。執行期間若參數又被修改，併回的結果依指紋自動顯示為失效，不會被當成有效結果。
"""

from __future__ import annotations

import copy
import logging
import math
import re
import threading
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from domain.engineering.assumptions import AssumptionBook, AssumptionError
from domain.engineering.parameters import CaseKind, Parameter, ParameterRegistry, SourceType

from .cases import (
    CASE_DEPENDENCIES,
    CASE_IDS,
    LITERATURE_KEY,
    MISSING_UPSTREAM,
    CaseDocument,
    dependency_fingerprint,
    fingerprint,
)
from .comparison import Baseline, Comparison, compare, extract_metrics, make_baseline
from .param_tools import check_new_value
from .session_state import AuxJob, CaseExistsError, SessionStateMixin
from .verification import MANUAL_STATES, ManualCheckBook, ManualCheckRecord, VerificationRow

SESSION_SCHEMA_VERSION = "engineering-session/1.1"
_ACCEPTED_SCHEMAS = {"engineering-session/1.0", SESSION_SCHEMA_VERSION}
CASE_STORE_PREFIX = "engcase_"
DEFAULT_CASE_KEY = "default"
_CASE_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
# 同一程序內重算時，CoolProp 閃蒸迭代受呼叫歷史影響，物性值約有 1e-13–1e-12 的相對差；
# 經相減的差值欄位（例如「模型 − 歷史」）可放大到約 1e-7。重現比對採相對容差 1e-6（遠小於任何參數修改造成的變化）。
REPRO_REL_TOL = 1e-6

NOT_RUN, VALID, STALE = "not_run", "valid", "stale"
VALIDITY_LABELS = {NOT_RUN: "尚未計算", VALID: "有效", STALE: "參數已變更，需重新計算"}
DISPLAY_MODES = ("basic", "full")
PREFERENCES_NAME = "engineering_ui_preferences"  # 基礎解讀／完整工程（只影響顯示）


KEEP: Any = object()  # set_manual_check：省略的欄位保留既有紀錄的值


class ResultSnapshot(dict):
    """結果快照（案例 ID → 結果）；``params`` 為同一把鎖內取得的全域參數副本（衍生計算需要輸入時使用）。"""

    params: dict[str, Any]


class DocumentStore(Protocol):
    """JSON 文件存取（由 infrastructure 提供）。"""

    def read(self, name: str) -> dict[str, object] | None: ...

    def write(self, name: str, document: Mapping[str, object]) -> None: ...


RunFn = Callable[[dict[str, Any], dict[str, Any], tuple[str, ...], dict[str, Any], Callable[[str], None], Callable[[], bool]],
                 dict[str, Any]]
VerifyFn = Callable[[dict[str, Any], dict[str, Any]], list[VerificationRow]]  # (結果, 案例文件)
ExportFn = Callable[..., dict[str, Any]]
FigureFn = Callable[[str, dict[str, Any]], "bytes | None"]
# (全域參數, 案例, 進度, 取消) → 不確定參數敏感度結果（application.engineering.uncertainty）
UncertaintyFn = Callable[[dict[str, Any], dict[str, Any], Callable[[str], None], Callable[[], bool]], dict[str, Any]]


@dataclass
class RunJob:
    """一次背景執行（只持有輸入快照，不碰 UI）。"""

    token: int
    workspace_id: str
    targets: tuple[str, ...]
    params: dict[str, Any]
    cases: dict[str, Any]
    previous: dict[str, Any]
    cancelled: bool = False
    progress_case: str = ""


@dataclass
class CommitResult:
    """併回結果。``accepted`` 為 False 時結果已被丟棄（過期執行）。"""

    accepted: bool
    ran: tuple[str, ...]
    reason: str = ""


@dataclass
class EngineeringSession(SessionStateMixin):
    """單一工程案例的共用狀態（八個分頁共用）。"""

    params: dict[str, Any]
    cases: dict[str, Any]
    run_fn: RunFn
    verify_fn: VerifyFn
    export_fn: ExportFn
    store: DocumentStore | None = None
    figure_fn: FigureFn | None = None
    figure_deps: dict[str, tuple[str, ...]] = field(default_factory=dict)
    formula_image_fn: Callable[[str], "bytes | None"] | None = None
    uncertainty_fn: UncertaintyFn | None = None
    uncertainty: dict[str, Any] | None = None
    uncertainty_fp: str = ""
    uncertainty_running: bool = False
    studies_fn: Callable[[dict[str, Any], Any], dict[str, Any]] | None = None
    comparison_export_fn: Callable[[Comparison], dict[str, str]] | None = None
    display_mode: str = "basic"
    manual: ManualCheckBook = field(default_factory=ManualCheckBook)
    edits: list[dict[str, Any]] = field(default_factory=list)
    case_key: str = DEFAULT_CASE_KEY
    case_title: str = "示範案例（第一階段預設輸入）"
    outcomes: dict[str, Any] = field(default_factory=dict)
    verification: list[VerificationRow] = field(default_factory=list)
    saved_result_digests: dict[str, Any] = field(default_factory=dict)
    workspace_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    revision: int = 0
    run_state: str = "not_run"  # not_run／running／cancelled／done／failed（最近一次計算）
    model_version: str = "engineering-phase1/1.0"
    baseline_auto: Baseline | None = None  # 修改參數前自動保留（連續修改未重算時沿用同一份）
    baseline_manual: Baseline | None = None  # 使用者設定的研究比較基準（優先使用）
    baseline_notice: str = ""
    _comparison_memo: tuple[tuple[Any, ...], Comparison] | None = None
    manual_version: int = 0  # 人工核對紀錄每次寫入或載入時遞增（比較結果快取鍵用）
    result_version: int = 0
    _defaults: tuple[dict[str, Any], dict[str, Any]] | None = None
    _token: int = 0
    _active: RunJob | None = None
    _fp_memo: tuple[tuple[int, int], dict[str, str | None]] | None = None
    _cache: dict[tuple[Any, ...], Any] = field(default_factory=dict)
    _formula_cache: dict[tuple[str, str], Any] = field(default_factory=dict)
    cache_stats: dict[str, int] = field(default_factory=lambda: {"hits": 0, "misses": 0})
    _lock: threading.Lock = field(default_factory=threading.Lock)
    manual_drafts: dict[str, dict[str, str]] = field(default_factory=dict)  # 尚未記錄的人工驗算輸入
    saved_at: str | None = None
    _clean_digest: str = ""
    _owned_key: str | None = None  # 本工作階段載入或儲存過的案例代號（可直接覆寫）
    _aux: AuxJob | None = None
    scan_export_fn: Callable[[dict[str, Any]], dict[str, str]] | None = None
    # (x, y（缺值 None）, 超出適用範圍, 標題, x 軸, y 軸) → PNG
    scan_figure_fn: Callable[..., "bytes | None"] | None = None

    def __post_init__(self) -> None:
        """保存預設輸入（「新建案例」用）。"""
        if self._defaults is None:
            self._defaults = (copy.deepcopy(self.params), copy.deepcopy(self.cases))
        self.mark_clean(None)

    # ------------------------------------------------------------ 指紋與失效
    @property
    def fingerprint(self) -> str:
        """目前全部輸入的指紋（匯出中繼資料用）。

回傳：
            字串。"""
        return fingerprint(self.params, {k: self.cases[k] for k in sorted(self.cases)})

    def current_fingerprints(self) -> dict[str, str | None]:
        """以目前輸入重算各案例的依賴指紋（未執行為 None）；依 (revision, result_version) 記憶。

回傳：
            案例 ID → 指紋。"""
        key = (self.revision, self.result_version)
        if self._fp_memo is not None and self._fp_memo[0] == key:
            return self._fp_memo[1]
        fps: dict[str, str | None] = {}
        for cid in CASE_DEPENDENCIES:
            outcome = self.outcomes.get(cid)
            if outcome is None or cid not in self.cases:
                fps[cid] = None
                continue
            upstream = {d: (fps.get(d) or MISSING_UPSTREAM) if d in self.outcomes else MISSING_UPSTREAM for d in CASE_DEPENDENCIES[cid]}
            fps[cid] = dependency_fingerprint(self.params, self.cases[cid], outcome.accessed_parameters, upstream,
                                              outcome.presence_parameters)
        self._fp_memo = (key, fps)
        return fps

    def case_validity(self, case_id: str) -> str:
        """案例結果狀態：not_run／valid／stale。

參數：
            case_id: 案例 ID。

回傳：
            字串（標籤見 ``VALIDITY_LABELS``）。"""
        outcome = self.outcomes.get(case_id)
        if outcome is None:
            return NOT_RUN
        return VALID if self.current_fingerprints().get(case_id) == outcome.dependency_fingerprint else STALE

    def valid_outcome(self, case_id: str) -> Any | None:
        """有效的案例結果（失效或未執行時 None；UI 不得顯示失效結果為有效）。

參數：
            case_id: 案例 ID。

回傳：
            CaseOutcome 或 None。"""
        return self.outcomes.get(case_id) if self.case_validity(case_id) == VALID else None

    def stale_cases(self) -> list[str]:
        """已失效的案例。

回傳：
            清單。"""
        return [c for c in self.cases if self.case_validity(c) == STALE]

    @property
    def all_valid(self) -> bool:
        """全部案例皆已執行且有效。

回傳：
            布林。"""
        return all(self.case_validity(c) == VALID for c in self.cases)

    @property
    def results_stale(self) -> bool:
        """是否有任何案例未執行或已失效。

回傳：
            布林。"""
        return not self.all_valid

    def affected_by(self, parameter_id: str, *, presence_change: bool = True) -> list[str]:
        """修改此參數會使哪些「目前有效」的案例失效（含下游；修改前的預覽）。

參數：
            parameter_id: 參數 ID。
            presence_change: 修改是否會改變「已知／未知」（未確定時 True，保守列出）。

回傳：
            案例 ID 清單。"""
        hit: set[str] = set()
        for cid in CASE_DEPENDENCIES:
            o = self.outcomes.get(cid)
            local = any(p["parameter_id"] == parameter_id for p in self.cases.get(cid, {}).get("parameters", []))
            reads = o is not None and (parameter_id in o.accessed_parameters
                                       or (presence_change and parameter_id in o.presence_parameters))
            if reads or local or any(d in hit for d in CASE_DEPENDENCIES[cid]):
                if o is not None:
                    hit.add(cid)
        return [c for c in CASE_DEPENDENCIES if c in hit and self.case_validity(c) == VALID]

    # ------------------------------------------------------------ 輸入
    def case_parameters(self, case_id: str) -> list[dict[str, Any]]:
        """案例使用到的參數（綁定 + 案例專屬參數），含來源與狀態。

參數：
            case_id: 案例 ID。

回傳：
            清單（每列含 binding、parameter_id、scope 與參數欄位）。"""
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
        outcome = self.outcomes.get(case_id)
        if outcome is not None:  # 計算時直接以 ID 讀取、未經綁定的全域參數也列出
            for pid in outcome.accessed_parameters:
                if pid not in seen and pid not in local and pid in registry.parameters:
                    seen.add(pid)
                    rows.append({"binding": "（直接讀取）", **registry.parameters[pid].to_dict(), "scope": "全域"})
        return rows

    def all_parameters(self) -> list[dict[str, Any]]:
        """全部參數（全域 + 各案例專屬），附「使用此參數的案例」。

回傳：
            清單。"""
        users: dict[str, set[str]] = {}
        for cid in self.cases:
            for row in self.case_parameters(cid):
                users.setdefault(row["parameter_id"], set()).add(cid)
        rows = [{**p, "scope": "全域", "cases": sorted(users.get(p["parameter_id"], ()))} for p in self.params.get("parameters", [])]
        for cid, case in self.cases.items():
            rows += [{**p, "scope": f"案例 {cid}", "cases": [cid]} for p in case.get("parameters", [])]
        return rows

    def set_parameter(self, parameter_id: str, value: float | None, reason: str) -> list[str]:
        """修改參數值（來源改為「研究假設」並記錄理由；未知可設為 None）。

參數：
            parameter_id: 參數 ID。
            value: 新 SI 值或 None。
            reason: 修改理由（必填）。

回傳：
            因此失效的案例。

引發：
            ValueError：理由空白、參數不存在或新值不合法時。"""
        if not reason.strip():
            raise ValueError("修改參數必須填寫理由。")
        check_new_value(self, parameter_id, value)
        return self._apply_value(parameter_id, value, f"使用者修改：{reason.strip()}", SourceType.ASSUMPTION, reason.strip())

    def _apply_value(self, parameter_id: str, value: float | None, locator: str, source_type: SourceType, reason: str,
                     **extra: Any) -> list[str]:
        """寫入參數新值並記錄修改；回傳因此失效的案例。"""
        valid_before = [c for c in self.cases if self.case_validity(c) == VALID]
        container = self._locate(parameter_id)
        self._capture_auto_baseline()
        original = Parameter.from_dict(container[parameter_id])
        reg = ParameterRegistry(CaseKind.USER_DEFINED, {parameter_id: original})
        updated = reg.with_value(parameter_id, value, reason=locator, source_type=source_type)
        payload = updated.get(parameter_id).to_dict()
        Parameter.from_dict(payload)
        self._write_back(parameter_id, payload)
        self.edits.append({"parameter_id": parameter_id, "from": original.si_value, "to": value, "reason": reason,
                           "before": original.to_dict(), **extra})
        self.revision += 1
        return [c for c in valid_before if self.case_validity(c) != VALID]

    # ------------------------------------------------------------ 工程假設（文獻依據）
    @property
    def assumption_book(self) -> AssumptionBook:
        """目前工作案例的文獻與工程假設（存在全域參數文件中，隨存檔／匯出保存）。

回傳：
            AssumptionBook（沒有資料時為空集合）。"""
        return AssumptionBook.from_dict(self.params.get(LITERATURE_KEY))

    def parameter_index(self) -> dict[str, dict[str, Any]]:
        """參數 ID → 參數文件（全域＋各案例）。

回傳：
            dict。"""
        index = {p["parameter_id"]: p for p in self.params.get("parameters", [])}
        for case in self.cases.values():
            index.update({p["parameter_id"]: p for p in case.get("parameters", [])})
        return index

    def update_assumption(self, assumption_id: str, reason: str, **changes: Any) -> None:
        """修改工程假設的文字欄位（查證狀態、未來驗證方法、備註）；不影響計算結果。

參數：
            assumption_id: 假設 ID。
            reason: 修改理由（必填）。
            changes: 欄位 → 新值（只允許查證狀態、未來驗證方法、備註）。

回傳：
            無。

引發：
            ValueError：理由空白、欄位不允許或內容不合法時。"""
        if not reason.strip():
            raise ValueError("修改工程假設必須填寫理由。")
        try:
            book = self.assumption_book.with_text(assumption_id, **changes)
        except (AssumptionError, ValueError) as exc:
            raise ValueError(str(exc)) from exc
        self.params[LITERATURE_KEY] = book.to_dict()
        self.edits.append({"assumption_id": assumption_id, "changes": {k: str(v) for k, v in changes.items()}, "reason": reason.strip()})
        self.revision += 1

    def apply_assumption_value(self, assumption_id: str, reason: str) -> list[str]:
        """把參數恢復為工程假設的數值（來源標為 L 文獻推估或假設紀錄的資料類別），結果依依賴追蹤失效。

參數：
            assumption_id: 假設 ID。
            reason: 理由（必填）。

回傳：
            因此失效的案例。

引發：
            ValueError：理由空白、假設不存在、沒有數值或對應多個參數時。"""
        if not reason.strip():
            raise ValueError("套用工程假設必須填寫理由。")
        record = self.assumption_book.records.get(assumption_id)
        if record is None:
            raise ValueError(f"工程假設 {assumption_id} 不存在")
        if record.value is None or len(record.parameter_ids) != 1:
            raise ValueError(f"工程假設 {assumption_id} 沒有單一參數數值可套用")
        source = SourceType(record.data_category) if record.data_category != "F" else SourceType.ASSUMPTION
        locator = f"假設 {assumption_id}｜{record.basis_label}｜{record.locator or record.range_basis}（套用理由：{reason.strip()}）"
        return self._apply_value(record.parameter_ids[0], record.value, locator, source, reason.strip(), assumption_id=assumption_id)

    # ------------------------------------------------------------ 不確定參數敏感度
    def uncertainty_input_fingerprint(self) -> str:
        """不確定參數敏感度的輸入指紋：參數值＋案例＋各假設的範圍（文字欄位修改不影響）。

回傳：
            字串。"""
        book = self.assumption_book
        ranges = [[r.assumption_id, list(r.parameter_ids), r.range_low, r.range_high, r.basis.value] for r in book.sensitivity_records()]
        params = {k: v for k, v in self.params.items() if k != LITERATURE_KEY}
        return fingerprint(params, {k: self.cases[k] for k in sorted(self.cases)}, ranges)

    @property
    def uncertainty_valid(self) -> bool:
        """目前的不確定參數敏感度結果是否對應目前輸入。

回傳：
            布林。"""
        return self.uncertainty is not None and self.uncertainty_fp == self.uncertainty_input_fingerprint()

    def run_uncertainty(self, progress: Callable[[str], None] | None = None,
                        cancelled: Callable[[], bool] | None = None) -> bool:
        """執行不確定參數敏感度（背景執行緒呼叫；以輸入快照計算，完成時只在同一工作案例下併回）。

參數：
            progress: 進度回呼。
            cancelled: 取消查詢。

回傳：
            是否併回（工作案例已切換時為 False）。

引發：
            ValueError：未設定計算函式或已在執行時。"""
        if self.uncertainty_fn is None:
            raise ValueError("未設定不確定參數敏感度計算")
        if self.uncertainty_running:
            raise ValueError("不確定參數敏感度正在計算中")
        try:
            aux = self.acquire_aux("uncertainty")
        except RuntimeError as exc:
            raise ValueError(str(exc)) from exc
        with self._lock:
            self.uncertainty_running = True
            workspace, fp = self.workspace_id, self.uncertainty_input_fingerprint()
            params, cases = copy.deepcopy(self.params), copy.deepcopy(self.cases)
        try:
            result = self.uncertainty_fn(params, cases, progress or (lambda _m: None),
                                         lambda: aux.cancelled or bool(cancelled and cancelled()))
        finally:
            self.release_aux(aux)
            with self._lock:
                self.uncertainty_running = False
        with self._lock:
            if workspace != self.workspace_id or result.get("cancelled"):
                return False
            self.uncertainty, self.uncertainty_fp = result, fp
            self.result_version += 1
        return True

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

    # ------------------------------------------------------------ 執行（增量、背景、世代）
    @property
    def running(self) -> bool:
        """是否有執行中的工作。

回傳：
            布林。"""
        return self._active is not None

    def plan(self, case_ids: Iterable[str] | None = None) -> tuple[str, ...]:
        """要執行的案例：指定案例（None = 全部）中未執行或失效者，加上其未執行或失效的上游。

參數：
            case_ids: 想取得有效結果的案例。

回傳：
            依執行順序的案例 ID。"""
        wanted = set(self.cases if case_ids is None else case_ids)
        need: set[str] = set()

        def visit(cid: str) -> None:
            if cid in need or cid not in self.cases:
                return
            for dep in CASE_DEPENDENCIES[cid]:
                visit(dep)
            if self.case_validity(cid) != VALID or any(d in need for d in CASE_DEPENDENCIES[cid]):
                need.add(cid)

        for cid in wanted:
            visit(cid)
        return tuple(c for c in CASE_DEPENDENCIES if c in need)

    def begin_run(self, case_ids: Iterable[str] | None = None, *, force: bool = False) -> RunJob:
        """建立背景執行工作（在 UI 執行緒呼叫）。

參數：
            case_ids: 想取得有效結果的案例（None = 全部）。
            force: True 時即使結果有效也重算指定案例。

回傳：
            RunJob（targets 可能為空，代表結果都有效）。

引發：
            RuntimeError：已有執行中的工作時。"""
        with self._lock:
            if self._active is not None:
                if self._active.workspace_id != self.workspace_id:
                    raise RuntimeError("前一個工作案例的計算仍在背景收尾（會在目前案例完成後停止），請稍候再計算")
                raise RuntimeError("已有計算在執行中")
            if self._aux is not None:
                raise RuntimeError("暫時試算、掃描或敏感度分析執行中，請等它完成或取消後再計算")
            targets = self.plan(case_ids)
            if force and case_ids is not None:
                targets = tuple(c for c in CASE_DEPENDENCIES if c in set(targets) | (set(case_ids) & set(self.cases)))
            self._token += 1
            previous = {c: o for c, o in self.outcomes.items() if c not in targets and self.case_validity(c) == VALID}
            job = RunJob(self._token, self.workspace_id, targets, copy.deepcopy(self.params), copy.deepcopy(self.cases), previous)
            self._active = job if targets else None
            if targets:
                self.run_state = "running"
            return job

    def execute(self, job: RunJob, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
        """執行工作（背景執行緒；只讀 job 的快照）。

參數：
            job: 工作。
            progress: 進度回呼。

回傳：
            本次執行的案例結果。"""
        if not job.targets:
            return {}

        def on_progress(case_id: str) -> None:
            job.progress_case = case_id
            if progress:
                progress(case_id)

        return self.run_fn(job.params, job.cases, job.targets, job.previous, on_progress, lambda: job.cancelled)

    def commit(self, job: RunJob, fresh: Mapping[str, Any] | None, error: Exception | None = None) -> CommitResult:
        """把背景結果併回（UI 執行緒）。舊工作或舊工作案例的結果一律丟棄。

參數：
            job: 工作。
            fresh: 執行結果（失敗時 None）。
            error: 執行例外。

回傳：
            CommitResult。"""
        with self._lock:
            if self._active is job:
                self._active = None
            if job.workspace_id != self.workspace_id:
                return CommitResult(False, (), "工作案例已切換，舊案例的計算結果已丟棄")
            if job.token != self._token:
                return CommitResult(False, (), "已有較新的計算，舊結果已丟棄")
            if error is not None or fresh is None:
                self.run_state = "failed"
                return CommitResult(False, (), f"{type(error).__name__}: {error}" if error else "沒有結果")
            self.run_state = "cancelled" if job.cancelled else "done"
            if not fresh:
                return CommitResult(True, (), "已取消，沒有案例完成" if job.cancelled else "結果皆有效，不需重新計算")
            self.outcomes.update(fresh)
            self.verification = self.verify_fn(self.outcomes, self.cases) if self.outcomes else []
            self.result_version += 1
            self._prune_cache()
            return CommitResult(True, tuple(fresh), "已取消，部分案例未執行" if job.cancelled else "")

    def run(self, progress: Callable[[str], None] | None = None, case_ids: Iterable[str] | None = None,
            *, force: bool = False) -> CommitResult:
        """同步執行（命令列與測試用）：begin_run → execute → commit。

參數：
            progress: 進度回呼。
            case_ids: 想取得有效結果的案例（None = 全部）。
            force: 強制重算指定案例。

回傳：
            CommitResult。"""
        job = self.begin_run(case_ids, force=force)
        try:
            fresh = self.execute(job, progress)
        except Exception as exc:  # noqa: BLE001 - 交給 commit 統一回報
            return self.commit(job, None, exc)
        return self.commit(job, fresh)

    def cancel(self) -> None:
        """要求取消目前工作（在目前案例完成後停止）。

回傳：
            無。"""
        if self._active is not None:
            self._active.cancelled = True
        if self._aux is not None:
            self._aux.cancelled = True

    @property
    def progress_case(self) -> str:
        """目前執行中的案例。

回傳：
            案例 ID 或空字串。"""
        return self._active.progress_case if self._active is not None else ""

    # ------------------------------------------------------------ 快取（圖表、衍生呈現資料）
    def peek_cached(self, kind: str, deps: Iterable[str]) -> Any:
        """只讀取已快取的衍生結果（不產生；未快取或依賴失效時 None）。

參數：
            kind: 快取種類。
            deps: 依賴案例。

回傳：
            值或 None。"""
        deps = tuple(deps)
        with self._lock:
            if any(self.case_validity(d) != VALID for d in deps):
                return None
            fps = self.current_fingerprints()
            return self._cache.get((kind, *[fps[d] for d in deps]))

    def cached(self, kind: str, deps: Iterable[str], build: Callable[[Mapping[str, Any]], Any]) -> Any:
        """依「依賴案例的目前依賴指紋」快取衍生結果；依賴未有效時不快取並回傳 None。

快取鍵（指紋）與交給 ``build`` 的結果快照在同一把鎖內取得，所以背景產生期間即使有新結果併回，
存入的值也一定對應鍵所代表的那組結果（不會把舊結果的圖存在新指紋下）。

參數：
            kind: 快取種類（例如圖名）。
            deps: 依賴案例。
            build: 產生函式（參數為結果快照）。

回傳：
            值或 None。"""
        deps = tuple(deps)
        with self._lock:
            fps = self.current_fingerprints()
            if any(self.case_validity(d) != VALID for d in deps):
                return None
            key = (kind, *[fps[d] for d in deps])
            if key in self._cache:
                self.cache_stats["hits"] += 1
                return self._cache[key]
            self.cache_stats["misses"] += 1
            snapshot = ResultSnapshot(self.outcomes)
            snapshot.params = copy.deepcopy(self.params)  # 與指紋同一把鎖內取得的輸入快照
            workspace = self.workspace_id
        value = build(snapshot)
        with self._lock:
            if workspace == self.workspace_id:  # 計算期間切換案例：舊案例的值不進新案例的快取
                self._cache[key] = value
        return value

    def discard_cached(self, kind: str) -> None:
        """移除某一種快取（取消的背景工作可能已在取消前寫入結果）。

參數：
            kind: 快取種類。

回傳：
            無。"""
        with self._lock:
            for key in [k for k in self._cache if k[0] == kind]:
                del self._cache[key]

    def set_display_mode(self, mode: str, *, persist: bool = True) -> None:
        """切換資訊顯示模式（basic 基礎解讀／full 完整工程）。只改顯示：不改輸入版本、不使結果失效、不重新計算。

參數：
            mode: "basic" 或 "full"。
            persist: 是否寫入使用者偏好（下次開啟沿用）。

回傳：
            無。

引發：
            ValueError：模式不合法時。"""
        if mode not in DISPLAY_MODES:
            raise ValueError(f"顯示模式只能是 {', '.join(DISPLAY_MODES)}")
        self.display_mode = mode
        if persist and self.store is not None:
            try:
                self.store.write(PREFERENCES_NAME, {"schema_version": "engineering-ui-preferences/1.0", "display_mode": mode})
            except OSError as exc:  # 偏好寫入失敗不影響計算與顯示，但要留下紀錄
                logging.getLogger(__name__).warning("顯示模式偏好未能保存：%s", exc)

    def load_preferences(self) -> None:
        """讀取使用者偏好（顯示模式）；沒有或不合法時維持預設「基礎解讀」。

回傳：
            無。"""
        if self.store is None:
            return
        try:
            doc = self.store.read(PREFERENCES_NAME) or {}
        except (OSError, ValueError):
            return
        mode = doc.get("display_mode")
        if mode in DISPLAY_MODES:
            self.display_mode = str(mode)

    def engineering_studies(self, cancelled: Callable[[], bool] | None = None) -> dict[str, Any] | None:
        """壓縮機類比效率擬合與 UA 研究（依 C05 有效結果快取；C05 失效時 None）。

參數：
            cancelled: 取消查詢；研究本身無法中途中斷，取消後的結果不寫入快取。

回傳：
            dict 或 None。

引發：
            RuntimeError：已取消。"""
        if self.studies_fn is None:
            return None
        fn = self.studies_fn

        def build(snap: Any) -> Any:
            value = None if cancelled and cancelled() else fn(snap.params, snap["C05"].results)
            if cancelled and cancelled():
                raise RuntimeError("研究已取消")  # 例外讓 cached() 不保存
            return value

        return self.cached("studies", ("C05",), build)

    def interpretation_bundle(self) -> dict[str, Any]:
        """目前有效結果的工程解讀（快取依各案例依賴指紋；結果失效即重算，不呼叫模型）。

回傳：
            dict（c05：{變體: [Interpretation]}、charge、piping、sensitivity、verification、status）。"""
        from . import interpretation as interp
        from .runner import to_jsonable
        from .verification import matrix_summary

        out: dict[str, Any] = {}
        if self.case_validity("C05") == VALID:
            out["c05"] = self.cached("interp:C05", ("C05",), lambda snap: interp.c05_interpretations(to_jsonable(snap["C05"].results)))
        if self.case_validity("C04") == VALID:
            out["charge"] = self.cached("interp:C04", ("C04",), lambda snap: interp.interpret_charge(to_jsonable(snap["C04"].results)))
        if self.case_validity("C03") == VALID:
            out["piping"] = self.cached("interp:C03", ("C03",), lambda snap: interp.interpret_piping(to_jsonable(snap["C03"].results)))
        out["sensitivity"] = interp.interpret_sensitivity(self.uncertainty if self.uncertainty_valid else None)
        manual_done = sum(1 for r in self.verification if self.manual_status(r).get("status") not in (None, "未核對")
                          and not self.manual_status(r).get("stale"))
        out["verification"] = interp.interpret_verification(matrix_summary(self.verification) if self.verification else None, manual_done)
        states = {}
        for cid in self.cases:
            o = self.outcomes.get(cid)
            res = self.case_results(cid) if cid == "C05" and self.case_validity(cid) == VALID else None
            outside = any(isinstance(v, dict) and (v.get("result") or {}).get("applicability") == "outside" for v in (res or {}).values())
            solver_failed = any(isinstance(v, dict) and (v.get("result") or {}) and not (v.get("result") or {}).get("success")
                                for v in (res or {}).values())
            states[cid] = {"validity": self.case_validity(cid), "status": o.status if o is not None else None,
                           "applicability_outside": outside, "solver_failed": solver_failed}
        out["status"] = interp.model_status(states, manual_done, run_state=self.run_state if not self.running else "running",
                                            progress_case=self.progress_case)
        return out

    def case_results(self, case_id: str) -> dict[str, Any] | None:
        """有效案例結果的 JSON 相容形式（UI 呈現用；同一結果只轉換一次）。

參數：
            case_id: 案例 ID。

回傳：
            dict；失效或未執行時 None。"""
        from .runner import to_jsonable

        if case_id not in self.outcomes:
            return None
        return self.cached(f"results:{case_id}", (case_id,), lambda snap: to_jsonable(snap[case_id].results))

    def manual_guide(self) -> list[Any]:
        """核心人工驗算指南 12 主題（數值取自目前有效結果與驗證列；人工狀態在讀取時合併，不代填）。

回傳：
            GuideTopic 清單。"""
        from dataclasses import replace as _replace

        from .manual_guide import TOPICS, build_topic, comparison_rows

        rows = list(self.verification)
        out = []
        for t in TOPICS:
            built = self.cached(f"guide:{t.topic_id}", t.cases,
                                lambda snap, t=t: build_topic(t, snap, rows, {c: True for c in t.cases}))
            if built is None:
                missing = [c for c in t.cases if self.case_validity(c) != VALID]
                built = build_topic(t, {}, [], {c: c not in missing for c in t.cases})
            out.append(_replace(built, comparisons=comparison_rows(built.rows, self.manual_status)) if built.available else built)
        return out

    def glossary_completeness(self) -> dict[str, Any]:
        """術語完整性檢查（以目前有效結果的實際欄位盤點；不重新計算模型）。

回傳：
            glossary.completeness_report() 結果。"""
        from .glossary import completeness_report, result_field_keys

        results = [r for c in sorted(self.outcomes) if self.case_validity(c) == VALID and (r := self.case_results(c)) is not None]
        return completeness_report(result_field_keys(results))

    def figure(self, name: str) -> bytes | None:
        """取得圖表 PNG（同一組有效結果只產生一次）。可在背景執行緒呼叫。

參數：
            name: 圖名。

回傳：
            PNG bytes；依賴案例未有效或資料不足時 None。"""
        if self.figure_fn is None or name not in self.figure_deps:
            return None
        return self.cached(f"figure:{name}", self.figure_deps[name], lambda snap: self.figure_fn(name, snap))

    def formula_image(self, latex: str) -> bytes | None:
        """公式 LaTeX 圖（與結果無關，依 LaTeX 快取）。

參數：
            latex: LaTeX。

回傳：
            PNG bytes 或 None。"""
        if self.formula_image_fn is None:
            return None
        key = ("formula", latex)
        if key not in self._formula_cache:
            self._formula_cache[key] = self.formula_image_fn(latex)
        return self._formula_cache[key]

    def figure_cached(self, name: str) -> bool:
        """圖表是否已在快取中（UI 決定是否需背景產生）。

參數：
            name: 圖名。

回傳：
            布林。"""
        deps = self.figure_deps.get(name, ())
        if any(self.case_validity(d) != VALID for d in deps):
            return False
        fps = self.current_fingerprints()
        return (f"figure:{name}", *[fps[d] for d in deps]) in self._cache

    def _prune_cache(self) -> None:
        """移除依賴指紋已不是目前結果的快取。"""
        live = {o.dependency_fingerprint for o in self.outcomes.values()}
        for key in list(self._cache):
            if any(fp not in live for fp in key[1:]):
                del self._cache[key]

    # ------------------------------------------------------------ 匯出與人工核對
    def row_case(self, row: VerificationRow) -> str | None:
        """驗證列所屬案例（列的 case_id 可為變體，例如 C05-WQ → C05；全域列為 None）。

參數：
            row: 驗證列。

回傳：
            案例 ID 或 None。"""
        base = row.case_id.split("-")[0]
        return base if base in self.cases else None

    def row_fingerprint(self, row: VerificationRow) -> str:
        """人工核對綁定的指紋：案例列綁定該案例的依賴指紋；全域列綁定冷媒與參考基準設定。

參數：
            row: 驗證列。

回傳：
            字串。"""
        case_id = self.row_case(row)
        if case_id is not None:
            return self.current_fingerprints().get(case_id) or "not-run"
        settings = sorted({(c["settings"]["fluid"], c["settings"]["reference_state"]) for c in self.cases.values()})
        return fingerprint({"global_row": row.verification_id, "settings": settings})

    def row_valid(self, row: VerificationRow) -> bool:
        """驗證列所依據的結果是否有效。

參數：
            row: 驗證列。

回傳：
            布林。"""
        case_id = self.row_case(row)
        return self.case_validity(case_id) == VALID if case_id is not None else bool(self.outcomes)

    def export(self, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
        """匯出目前結果（任何案例未執行或失效時拒絕）。

參數：
            progress: 進度回呼。

回傳：
            寫出摘要。

引發：
            ValueError：結果不完整或已失效時。"""
        return self.prepare_export()(progress)

    def prepare_export(self) -> Callable[..., dict[str, Any]]:
        """在呼叫當下取得輸入、結果、人工紀錄與各列指紋的快照，回傳只使用快照的匯出工作。

背景匯出期間使用者仍可修改或切換案例，因此報告不可再讀取目前的工作階段。

回傳：
            ``work(progress=None) -> 寫出摘要``。

引發：
            ValueError：結果不完整或已失效時。"""
        with self._lock:
            if not self.all_valid:
                missing = [c for c in self.cases if self.case_validity(c) != VALID]
                raise ValueError(f"以下案例未計算或參數已變更，需重新計算後才能匯出：{', '.join(missing)}")
            params, cases, manual = copy.deepcopy((self.params, self.cases, self.manual))
            outcomes, rows = dict(self.outcomes), list(self.verification)
            prints = {(r.verification_id, r.case_id, r.check): self.row_fingerprint(r) for r in rows}
            uncertainty = copy.deepcopy(self.uncertainty) if self.uncertainty_valid else None

        def work(progress: Callable[[str], None] | None = None) -> dict[str, Any]:
            return self.export_fn(params, cases, outcomes, rows, manual, progress or (lambda _m: None),
                                  lambda r: prints[(r.verification_id, r.case_id, r.check)], uncertainty=uncertainty)

        return work

    def set_manual_check(self, row: VerificationRow, status: str, reviewer: str, date: str, method: str, comment: str, *,
                         manual_result: float | None | object = KEEP, unit: str | object = KEEP, data_source: str | object = KEEP,
                         notes: str | object = KEEP) -> None:
        """寫入人工核對紀錄（綁定該列的依賴指紋）。

參數：
            row: 驗證列。
            status: 狀態（MANUAL_STATES）。
            reviewer: 核對者。
            date: 日期。
            method: 核對方式。
            comment: 結論。
            manual_result: 使用者手算結果（None = 清除；省略 = 保留既有紀錄的值；系統不代填）。
            unit: 手算結果單位（預設同驗證列）。
            data_source: 手算使用的資料來源（物性表、型錄、量測…）。
            notes: 備註。

回傳：
            無。

引發：
            ValueError：結果已失效、狀態不合法、已核對卻未填核對者，或手算結果非有限數值時。"""
        if not self.row_valid(row):
            raise ValueError("此列依據的結果參數已變更，需重新計算後才能做人工核對。")
        if status not in MANUAL_STATES:
            raise ValueError(f"狀態必須是 {MANUAL_STATES}")
        if status != "未核對" and not reviewer.strip():
            raise ValueError("請填寫核對者。")
        key = ManualCheckBook.key(row)
        old = self.manual.records.get(key)
        if manual_result is KEEP:
            manual_result = old.manual_result if old is not None else None
        if unit is KEEP:
            unit = old.unit if old is not None and old.unit else row.unit
        if data_source is KEEP:
            data_source = old.data_source if old is not None else ""
        if notes is KEEP:
            notes = old.notes if old is not None else ""
        if manual_result is not None and (isinstance(manual_result, bool) or not math.isfinite(float(manual_result))):
            raise ValueError("手算結果必須是有限數值。")
        if manual_result is not None and str(unit).strip() and str(unit).strip() != row.unit:
            raise ValueError(f"請以本列單位「{row.unit}」填寫人工結果（誤差直接與模型值相減，不做單位換算）。")
        err_abs = err_rel = None
        if manual_result is not None and row.model is not None:
            err_abs = abs(float(manual_result) - row.model)
            err_rel = err_abs / abs(row.model) if row.model != 0 else None
        if key in self.manual_drafts:  # 同一列另有未記錄草稿：之後要經確認才能用草稿覆寫這筆新紀錄
            self.manual_drafts[key]["superseded"] = "1"
        self.manual.records[key] = ManualCheckRecord(
            key, self.row_fingerprint(row), status, reviewer.strip(), date.strip(), method.strip(), comment.strip(),
            case_id=row.case_id, item=row.check, formula_version=row.formula_source, model_version=self.model_version,
            manual_result=None if manual_result is None else float(manual_result), unit=(str(unit) or row.unit).strip(),
            data_source=str(data_source).strip(), error_abs=err_abs, error_rel=err_rel, notes=str(notes).strip())
        self.manual_version += 1

    def manual_status(self, row: VerificationRow) -> dict[str, Any]:
        """該列的人工核對狀態（指紋不符時為過期）。

參數：
            row: 驗證列。

回傳：
            dict。"""
        return self.manual.status_for(row, self.row_fingerprint(row))

    # ------------------------------------------------------------ 工程案例管理（存檔／載入／新建）
    def result_digests(self) -> dict[str, dict[str, Any]]:
        """有效結果的重現快照：依賴指紋＋全部結果欄位（存檔後重新載入並重算時比對）。

回傳：
            案例 ID → {"dependency": 指紋, "values": {路徑: 值}}。"""
        out = {}
        for c in self.cases:
            if self.case_validity(c) == VALID:
                out[c] = {"dependency": self.outcomes[c].dependency_fingerprint, "values": _flatten(self.case_results(c))}
        return out

    def reproduction_check(self, rel_tol: float = REPRO_REL_TOL) -> dict[str, str]:
        """與存檔時結果比較（數值相對容差見 ``REPRO_REL_TOL``）。

參數：
            rel_tol: 相對容差。

回傳：
            案例 ID → 一致／不一致（列出欄位數）／輸入不同／尚未重算／存檔時無結果。"""
        now = self.result_digests()
        out = {}
        for cid in self.cases:
            saved = self.saved_result_digests.get(cid)
            if not isinstance(saved, dict):
                out[cid] = "存檔時無結果"
            elif cid not in now:
                out[cid] = "尚未重算"
            elif saved.get("dependency") != now[cid]["dependency"]:
                out[cid] = "輸入不同（不可比較）"
            else:
                diffs = _compare(saved.get("values", {}), now[cid]["values"], rel_tol)
                out[cid] = "一致" if not diffs else f"不一致（{len(diffs)} 個欄位，例如 {diffs[0]}）"
        return out

    def to_document(self) -> dict[str, Any]:
        """工程案例文件（輸入、修改紀錄、人工核對、結果摘要指紋）。

回傳：
            dict。"""
        return {"schema_version": SESSION_SCHEMA_VERSION, "case_key": self.case_key, "case_title": self.case_title,
                "parameters": self.params, "cases": self.cases, "edits": self.edits, "manual_checks": self.manual.to_dict(),
                "result_digests": self.result_digests(), "manual_drafts": self.manual_drafts,
                "comparison_baselines": {k: b.to_dict() for k, b in (("auto", self.baseline_auto), ("manual", self.baseline_manual))
                                         if b is not None}}  # 顯示模式只存在使用者偏好（單一來源），不隨案例保存

    @staticmethod
    def store_name(case_key: str) -> str:
        """案例代號 → 文件名稱。

參數：
            case_key: 案例代號（小寫英數、底線、連字號）。

回傳：
            文件名稱。

引發：
            ValueError：代號不合法時。"""
        if not _CASE_KEY.fullmatch(case_key or ""):
            raise ValueError("案例代號只允許小寫英數、底線、連字號（1–41 字元，英數開頭）。")
        return CASE_STORE_PREFIX + case_key

    def save(self, case_key: str | None = None, case_title: str | None = None, *, overwrite: bool = False) -> str:
        """存檔（可另存為新代號）。

參數：
            case_key: 案例代號（None = 目前代號）。
            case_title: 顯示名稱（None = 不變）。
            overwrite: 允許覆寫本工作階段沒有載入或儲存過的既有存檔。

回傳：
            文件名稱。

引發：
            CaseExistsError：代號已有其他存檔且未允許覆寫。"""
        if self.store is None:
            raise ValueError("未設定存檔位置")
        target = case_key or self.case_key
        name = self.store_name(target)
        if not overwrite and target != self._owned_key and self.case_exists(target):
            raise CaseExistsError(f"案例代號 {target} 已有存檔；覆寫會取代原檔內容。請確認覆寫，或改用其他代號。")
        before = (self.case_key, self.case_title, self.baseline_auto, self.baseline_manual)
        if case_key and case_key != self.case_key:
            self.case_key = case_key
            # 另存為：同一工作內容換代號，比較基準跟著換代號（基準內容不變）
            self.baseline_auto = replace(self.baseline_auto, case_key=case_key) if self.baseline_auto else None
            self.baseline_manual = replace(self.baseline_manual, case_key=case_key) if self.baseline_manual else None
            self._comparison_memo = None
        if case_title is not None and case_title.strip():
            self.case_title = case_title.strip()
        now = self.timestamp()
        try:
            self.store.write(name, {**self.to_document(), "saved_at": now})
        except Exception:
            # 寫入失敗：還原代號與基準，記憶體狀態與磁碟一致
            self.case_key, self.case_title, self.baseline_auto, self.baseline_manual = before
            self._comparison_memo = None
            raise
        self._owned_key = target
        self.mark_clean(now)
        return name

    def saved_cases(self) -> list[str]:
        """已存檔的案例代號。

回傳：
            清單（store 不支援列出時為空）。"""
        lister = getattr(self.store, "names", None)
        if lister is None:
            return []
        return [n[len(CASE_STORE_PREFIX):] for n in lister(CASE_STORE_PREFIX)]

    def load(self, case_key: str | None = None) -> bool:
        """載入案例（不存在時 False）。載入後切換工作案例：舊結果與進行中執行的結果都不再使用。

參數：
            case_key: 案例代號（None = 目前代號）。

回傳：
            是否載入。

引發：
            ValueError：schema 或案例不合法時。"""
        if self.store is None:
            raise ValueError("未設定存檔位置")
        key = case_key or self.case_key
        doc = self.store.read(self.store_name(key))
        if doc is None:
            return False
        if doc.get("schema_version") not in _ACCEPTED_SCHEMAS:
            raise ValueError("不支援的工作階段 schema")
        if not isinstance(doc.get("parameters"), dict) or not isinstance(doc.get("cases"), dict):
            raise ValueError("存檔缺少 parameters 或 cases")
        unknown = set(doc["cases"]) - set(CASE_IDS)
        if unknown:
            raise ValueError(f"未知案例：{sorted(unknown)}")
        try:
            ParameterRegistry.from_dict(doc["parameters"])
            AssumptionBook.from_dict(doc["parameters"].get(LITERATURE_KEY))
            for payload in doc["cases"].values():
                CaseDocument.from_dict(payload)
        except AssumptionError as exc:
            raise ValueError(f"存檔的工程假設不合法：{exc}") from exc
        except (KeyError, TypeError) as exc:
            raise ValueError(f"存檔內容不完整：{type(exc).__name__}: {exc}") from exc
        try:
            manual = ManualCheckBook.from_dict(doc.get("manual_checks"))  # 先解析，失敗時不切換工作內容
        except (KeyError, TypeError) as exc:
            raise ValueError(f"存檔的人工核對紀錄不完整：{type(exc).__name__}: {exc}") from exc
        self._switch_workspace(doc["parameters"], doc["cases"])
        self.case_key = key
        self.case_title = str(doc.get("case_title") or key)
        self.edits = list(doc.get("edits", []))
        self.manual = manual
        self.manual_version += 1
        self.saved_result_digests = dict(doc.get("result_digests", {}))
        self._restore_baselines(doc.get("comparison_baselines"))
        drafts = doc.get("manual_drafts")
        self.manual_drafts = {str(k): dict(v) for k, v in drafts.items() if isinstance(v, dict)} if isinstance(drafts, dict) else {}
        for draft_key, draft in self.manual_drafts.items():
            # 舊存檔的草稿沒有追蹤標記，無法知道它是否早於同一列的紀錄：要求重新確認後才能覆寫
            if not draft.get("tracked") and draft_key in self.manual.records:
                draft["superseded"] = "1"
        self._owned_key = key
        saved_at = doc.get("saved_at")
        self.mark_clean(str(saved_at) if saved_at else "時間未記錄（舊格式）")
        return True

    def new_case(self, case_key: str, case_title: str) -> None:
        """以第一階段預設輸入建立新工程案例（未存檔）。

參數：
            case_key: 案例代號。
            case_title: 顯示名稱。

回傳：
            無。"""
        self.store_name(case_key)
        assert self._defaults is not None
        self._switch_workspace(copy.deepcopy(self._defaults[0]), copy.deepcopy(self._defaults[1]))
        self.case_key, self.case_title = case_key, case_title.strip() or case_key
        self.edits, self.manual, self.saved_result_digests = [], ManualCheckBook(), {}
        self._owned_key = None
        self.mark_clean(None)

    # ------------------------------------------------------------ 修改前後比較
    def _valid_results(self) -> dict[str, Any]:
        return {c: self.case_results(c) for c in self.cases if self.case_validity(c) == VALID}

    def _new_baseline(self, kind: str) -> Baseline | None:
        valid = [c for c in self.cases if self.case_validity(c) == VALID]
        if not valid:
            return None
        fps = self.current_fingerprints()
        return make_baseline(kind, case_key=self.case_key, workspace_id=self.workspace_id, model_version=self.model_version,
                             input_fingerprint=self.fingerprint, case_fingerprints={c: str(fps[c]) for c in valid},
                             case_status={c: self.outcomes[c].status for c in valid}, parameters=self.all_parameters(),
                             results=self._valid_results(), result_version=self.result_version)

    def _capture_auto_baseline(self) -> None:
        """修改參數前保留最後一次有效結果；連續修改但尚未重算時沿用同一份基準（不以未完成計算的編輯作為新基準）。"""
        b = self.baseline_auto
        if b is not None and b.workspace_id == self.workspace_id and b.result_version == self.result_version:
            return
        new = self._new_baseline("auto")
        if new is None:
            return
        if b is not None and b.workspace_id == self.workspace_id and not set(b.case_fingerprints) <= set(new.case_fingerprints):
            return  # 只有部分案例重算（或只完成研究計算）：不以範圍較小的結果取代原基準
        self.baseline_auto = new

    @property
    def active_baseline(self) -> Baseline | None:
        """目前使用的比較基準（使用者設定者優先）。

回傳：
            Baseline 或 None。"""
        return self.baseline_manual or self.baseline_auto

    def set_manual_baseline(self) -> Baseline:
        """把目前有效結果設為研究比較基準（再次呼叫即重新設定）。

回傳：
            Baseline。

引發：
            ValueError：沒有有效結果時。"""
        b = self._new_baseline("manual")
        if b is None:
            raise ValueError("目前沒有有效結果，請先計算後再設為比較基準。")
        self.baseline_manual = b
        self._comparison_memo = None
        return b

    def clear_baseline(self, kind: str = "all") -> None:
        """清除比較基準。

參數：
            kind: manual／auto／all。

回傳：
            無。"""
        if kind in ("manual", "all"):
            self.baseline_manual = None
        if kind in ("auto", "all"):
            if self.baseline_auto is not None:
                self.baseline_clears += 1  # 自動基準會寫入案例檔：使用者清除它是未儲存的變更
            self.baseline_auto = None
        self.baseline_notice = ""
        self._comparison_memo = None

    def manual_recheck_items(self) -> list[str]:
        """已有人工核對紀錄、但依據結果因修改而過期的驗證列（需要重新人工核對）。

回傳：
            清單。"""
        out = []
        for row in self.verification:
            st = self.manual_status(row)
            if st.get("status") not in (None, "未核對") and (st.get("stale") or not self.row_valid(row)):
                out.append(f"{row.verification_id} {row.item}")
        return out

    def comparison(self) -> Comparison:
        """目前狀態與比較基準的差異（只讀已完成的結果，不重新計算、不呼叫 CoolProp）。

回傳：
            Comparison。"""
        base = self.active_baseline
        key = (base.baseline_id if base is not None else None, self.workspace_id, self.revision, self.result_version, self.manual_version)
        if self._comparison_memo is not None and self._comparison_memo[0] == key:
            return self._comparison_memo[1]
        from .runner import to_jsonable

        validity = {c: self.case_validity(c) for c in self.cases}
        metrics: dict[str, Any] = {}
        for c in self.cases:
            if validity[c] == VALID:
                metrics.update(self.cached(f"metrics:{c}", (c,), lambda snap, c=c: extract_metrics({c: to_jsonable(snap[c].results)})) or {})
        params = {p["parameter_id"]: p for p in self.all_parameters()}
        result = compare(base, current_params=params, current_metrics=metrics, validity=validity, model_version=self.model_version,
                         case_key=self.case_key, manual_recheck=self.manual_recheck_items())
        if self.baseline_notice and result.status == "no_baseline":
            result.message = f"{self.baseline_notice} {result.message}"
        self._comparison_memo = (key, result)
        return result

    def export_comparison(self) -> dict[str, str]:
        """匯出修改前後比較報告（Markdown＋PDF；不重新計算）。

回傳：
            寫出的檔案路徑。

引發：
            ValueError：未設定匯出或尚無比較基準時。"""
        if self.comparison_export_fn is None:
            raise ValueError("未設定比較報告匯出位置")
        cmp = self.comparison()
        if cmp.status == "no_baseline":
            raise ValueError(cmp.message)
        return self.comparison_export_fn(cmp)

    def _restore_baselines(self, payload: Any) -> None:
        """載入存檔中的比較基準；不相容時提示需重新建立。"""
        self.baseline_auto = self.baseline_manual = None
        self.baseline_notice = ""
        if not isinstance(payload, dict):
            return
        for kind, data in payload.items():
            try:
                b = Baseline.from_dict(data, self.workspace_id)
            except ValueError as exc:
                self.baseline_notice = f"存檔中的比較基準無法還原（{exc}），請重新建立。"
                continue
            if b.model_version != self.model_version or b.case_key != self.case_key:
                self.baseline_notice = "存檔中的比較基準與目前模型版本或案例不相容，請重新建立。"
                continue
            if kind == "manual":
                self.baseline_manual = b
            else:
                self.baseline_auto = b

    def _switch_workspace(self, params: dict[str, Any], cases: dict[str, Any]) -> None:
        """切換工作案例：清除結果與快取、使進行中的執行失效。"""
        with self._lock:
            self.params, self.cases = params, cases
            self.outcomes, self.verification = {}, []
            self.uncertainty, self.uncertainty_fp = None, ""
            self.run_state = "not_run"
            self.baseline_auto = self.baseline_manual = None
            self.baseline_notice = ""
            self._comparison_memo = None
            self.workspace_id = uuid.uuid4().hex
            self._token += 1
            if self._active is not None:  # 舊執行標為取消；保留到它回報（commit）為止，避免兩個模型計算同時進行
                self._active.cancelled = True
            self._cache.clear()
            self.manual_drafts = {}
            if self._aux is not None:
                self._aux.cancelled = True
            self.revision += 1
            self.result_version += 1


def _flatten(data: Any, prefix: str = "") -> dict[str, Any]:
    """結果 → {路徑: 純量}（重現比對用）。"""
    out: dict[str, Any] = {}
    if isinstance(data, dict):
        for k, v in data.items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(data, list):
        for i, v in enumerate(data):
            out.update(_flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = data
    return out


# 字串裡的數字：一般寫法、e 記號，或舊存檔裡顯示用的「3.2×10^-13」（見 domain.number_text；「≈0」以 0 比較）
_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+|×10\^[-+]?\d+)?")


def _number(text: str) -> float:
    return float(text.replace("×10^", "e"))


def _near_zero_as_number(text: str) -> str:
    """顯示文字裡的「≈ 0」（接近 0 的值，見 domain.number_text.equals）視為「= 0」，以數值容差比較。"""
    return text.replace("≈ 0", "= 0").replace("≈0", "0")


_ABS_TOL = 1e-9  # 殘差等接近 0 的量（例如 9e-13 W 與 0 W）以絕對容差比較


def _close(a: Any, b: Any, rel_tol: float) -> bool:
    """兩值在容差內相等（字串中的數字也以容差比較，其餘文字須完全相同）。"""
    import math

    numeric = (int, float)
    if isinstance(a, numeric) and isinstance(b, numeric) and not isinstance(a, bool) and not isinstance(b, bool):
        if math.isnan(a) and math.isnan(b):
            return True
        return math.isclose(a, b, rel_tol=rel_tol, abs_tol=_ABS_TOL)
    if isinstance(a, str) and isinstance(b, str) and a != b:
        a, b = _near_zero_as_number(a), _near_zero_as_number(b)
        if _NUMBER.sub("#", a) != _NUMBER.sub("#", b):
            return False
        return all(math.isclose(_number(x), _number(y), rel_tol=max(rel_tol, 1e-6), abs_tol=_ABS_TOL)
                   for x, y in zip(_NUMBER.findall(a), _NUMBER.findall(b)))
    return a == b


def _compare(saved: Mapping[str, Any], now: Mapping[str, Any], rel_tol: float) -> list[str]:
    """不一致的欄位路徑（數值用相對容差；文字中的數字以顯示精度容差，其餘完全相等）。"""
    diffs = [k for k in set(saved) ^ set(now)]
    diffs += [k for k in set(saved) & set(now) if not _close(saved[k], now[k], rel_tol)]
    return sorted(diffs)
