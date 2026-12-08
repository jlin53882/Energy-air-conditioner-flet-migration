"""第二階段動態研究工作區（DynamicSession）：草稿、不可變情境快照、比較基準、人工核對與單一計算槽。

與第一階段的 EngineeringSession 完全獨立：不共用案例、參數草稿、人工紀錄、比較基準或報告，
只「讀取」第一階段的參數快照（經 DynamicService 的合併參數）。

- 草稿（draft）是暫時試算用的情境文件；執行草稿不會改動任何已儲存的情境。
- 已儲存的情境是不可變快照：情境文件＋輸入指紋＋模型版本＋儲存時間＋執行摘要。要修改只能另存新名稱或覆寫。
- 載入舊快照時若模型版本或輸入指紋與目前不符，標示為「舊快照」，其摘要不代表目前模型的結果。
- 計算槽只有一個：背景工作一律經 :meth:`begin`／:meth:`end`，``end`` 放在 finally，取消後槽一定釋放。
"""

from __future__ import annotations

import copy
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol

from application.engineering.verification import ManualCheckBook, ManualCheckRecord, VerificationRow

from .build import DYNAMIC_MODEL_VERSION, ScenarioError, scenario_fingerprint
from .cases import CaseDef, find_variant, merge_doc
from .service import Comparison, DynamicService, ScenarioRun, compare
from .study import StudyOutcome, run_study

SESSION_SCHEMA_VERSION = "dynamic-session/1.0"
STORE_NAME = "engineering_dynamic_workspace"
_NAME = re.compile(r"[^\s/\\]{1,40}")
DEFAULT_VARIANT = "D02-BASE"


class DocumentStore(Protocol):
    """文件存取介面（與第一階段相同）。"""

    def read(self, name: str) -> dict[str, Any] | None: ...

    def write(self, name: str, document: Mapping[str, Any]) -> None: ...


class SessionBusy(RuntimeError):
    """已有計算在執行。"""


@dataclass(frozen=True)
class SavedScenario:
    """不可變的情境快照。"""

    name: str
    doc: dict[str, Any]
    fingerprint: str
    model_version: str
    saved_utc: str
    summary: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """序列化。"""
        return {"name": self.name, "doc": copy.deepcopy(self.doc), "fingerprint": self.fingerprint,
                "model_version": self.model_version, "saved_utc": self.saved_utc, "summary": copy.deepcopy(self.summary)}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _light(summary: Mapping[str, Any]) -> dict[str, Any]:
    """存檔用的精簡摘要（不含時間序列與參數表）。"""
    return {k: copy.deepcopy(v) for k, v in summary.items() if k != "parameters"}


class DynamicSession:
    """動態研究工作區。"""

    def __init__(self, service: DynamicService, cases: list[CaseDef], store: DocumentStore | None = None, *,
                 phase1_refs: Mapping[str, Mapping[str, Any]] | None = None) -> None:
        """
參數：
    service: 動態研究服務。
    cases: D01–D12 案例定義（範本來源）。
    store: 文件存取；None 時不存檔（測試或一次性使用）。
    phase1_refs: 第一階段穩態參考運轉點（D01 一致性與驗證矩陣用）。"""
        self.phase1_refs = phase1_refs
        self.study: StudyOutcome | None = None  # 最近一次案例研究（只在記憶體）
        self.verification: list[VerificationRow] | None = None  # 最近一次驗證矩陣
        self.progress: tuple[str, float, float] | None = None  # (工作說明, 已完成, 總量)；由計算執行緒寫、介面只讀
        self.service = service
        self.cases = cases
        self.store = store
        self.draft: dict[str, Any] = find_variant(cases, DEFAULT_VARIANT)
        self.draft_origin: str = DEFAULT_VARIANT
        self.saved: dict[str, SavedScenario] = {}
        self.baseline_name: str | None = None
        self.manual = ManualCheckBook()
        self.runs: dict[str, ScenarioRun] = {}  # 指紋 → 執行結果（只在記憶體）
        self.last_run: ScenarioRun | None = None
        self.load_error: str | None = None
        self._lock = threading.Lock()
        self._busy: str | None = None
        self._cancel = threading.Event()
        self._load()

    # ------------------------------------------------------------------ 計算槽
    @property
    def busy(self) -> str | None:
        """目前佔用計算槽的工作名稱（None＝空閒）。"""
        return self._busy

    def begin(self, kind: str) -> None:
        """取得計算槽。

引發：
    SessionBusy：已有工作在執行時。"""
        with self._lock:
            if self._busy is not None:
                raise SessionBusy(f"「{self._busy}」仍在執行，請等待完成或先取消。")
            self._busy = kind
            self._cancel.clear()

    def end(self) -> None:
        """釋放計算槽（一律放在 finally）。"""
        with self._lock:
            self._busy = None
            self.progress = None

    def _simulated(self, label: str, progress: Callable[[float, float], None] | None) -> Callable[[float, float], None]:
        def report(t: float, total: float) -> None:
            self.progress = (label, t, total)
            if progress is not None:
                progress(t, total)

        return report

    def cancel(self) -> None:
        """要求取消目前的工作（合作式：下一個時間步生效）。"""
        self._cancel.set()

    def hold(self, work: Callable[[], Any]) -> Any:
        """在已佔用的計算槽內執行不屬於本類別的工作（單步重算、匯出），結束時釋放。"""
        try:
            return work()
        finally:
            self.end()

    def cancelled(self) -> bool:
        """目前的工作是否被要求取消。"""
        return self._cancel.is_set()

    # ------------------------------------------------------------------ 草稿
    def template_ids(self) -> list[tuple[str, str]]:
        """可載入的範本 (情境 ID, 顯示名稱)。"""
        return [(vid, f"{vid}　{c.labels[vid]}") for c in self.cases for vid in c.variant_ids]

    def load_template(self, variant_id: str) -> None:
        """以案例變體作為草稿。"""
        self.draft = find_variant(self.cases, variant_id)
        self.draft_origin = variant_id

    def reset_draft(self) -> None:
        """重置：草稿回到它的來源（範本或已儲存的情境），並丟棄草稿的執行結果。已儲存的情境不受影響。"""
        if self.draft_origin in self.saved:
            self.load_saved(self.draft_origin)
        else:
            try:
                self.load_template(self.draft_origin)
            except (KeyError, ValueError, StopIteration):
                self.load_template(DEFAULT_VARIANT)
        self.runs.pop(self.draft_fingerprint(), None)
        self.last_run = None

    def load_saved(self, name: str) -> None:
        """以已儲存的情境作為草稿（快照本身不變）。"""
        self.draft = copy.deepcopy(self.saved[name].doc)
        self.draft_origin = name

    def update_draft(self, changes: Mapping[str, Any]) -> None:
        """修改草稿（``control``、``overrides``、``initial``、``manual`` 逐欄合併；值為 None 的頂層欄位會被移除）。"""
        merged = merge_doc(self.draft, {k: v for k, v in changes.items() if v is not None})
        for key, value in changes.items():
            if value is None:
                merged.pop(key, None)
        self.draft = merged

    def draft_fingerprint(self) -> str:
        """草稿的輸入指紋。"""
        return scenario_fingerprint(self.service.parameters, self.draft)

    def draft_run(self) -> ScenarioRun | None:
        """草稿目前內容對應的執行結果（草稿改過之後即為 None，不顯示舊結果）。"""
        return self.runs.get(self.draft_fingerprint())

    def validate_draft(self) -> str | None:
        """草稿能否建立情境；不能時回傳原因。"""
        try:
            self.service.build(self.draft)
        except (ScenarioError, KeyError, TypeError, ValueError) as exc:
            return str(exc)
        return None

    # ------------------------------------------------------------------ 執行
    def run_draft(self, progress: Callable[[float, float], None] | None = None, *, reserved: bool = False) -> ScenarioRun:
        """執行草稿（暫時試算：不寫入已儲存的情境）。

引發：
    SessionBusy：計算槽被佔用。
    ScenarioError：草稿不合法。

``reserved=True`` 表示呼叫端已先用 :meth:`begin` 佔好計算槽（頁面在送出背景工作前就佔用，這樣「剛按執行就按取消」
的取消要求不會在工作開始時被清掉）；槽仍由這裡在 finally 釋放。"""
        if not reserved:
            self.begin("動態模擬")
        try:
            run = self.service.run(self.draft, progress=self._simulated("模擬時間", progress), cancelled=self.cancelled)
            self.runs[run.fingerprint] = run
            self.last_run = run
            return run
        finally:
            self.end()

    def run_saved(self, name: str, progress: Callable[[float, float], None] | None = None, *, reserved: bool = False) -> ScenarioRun:
        """重新執行已儲存的情境（結果只放記憶體；快照的摘要不變）。"""
        if not reserved:
            self.begin("動態模擬")
        try:
            run = self.service.run(self.saved[name].doc, progress=self._simulated(f"模擬時間（{name}）", progress),
                                   cancelled=self.cancelled)
            self.runs[run.fingerprint] = run
            return run
        finally:
            self.end()

    def run_cases(self, select: list[str] | None = None, *, limit_duration_s: float | None = None,
                  skip_sweeps: bool = False, reserved: bool = False) -> StudyOutcome:
        """執行 D01–D12 中選定的案例（含比較、掃描與敏感度排序）。結果只放記憶體。

引發：
    SessionBusy：計算槽被佔用。"""
        if not reserved:
            self.begin("案例研究")
        try:
            def report(name: str, done: int, total: int) -> None:
                self.progress = (f"情境 {name}" if name else "整理結果", float(done), float(total))

            study = run_study(self.service, self.cases, select=select, phase1=self.phase1_refs,
                              limit_duration_s=limit_duration_s, skip_sweeps=skip_sweeps, progress=report, cancelled=self.cancelled)
            for run in study.runs.values():
                self.runs[run.fingerprint] = run
            if not study.cancelled or self.study is None:  # 被取消的研究不覆蓋先前完整的研究
                self.study = study
            return study
        finally:
            self.end()

    def run_verification(self, *, reserved: bool = False) -> list[VerificationRow]:
        """重算驗證矩陣 DV01–DV18（預期值獨立重算）。

引發：
    SessionBusy：計算槽被佔用。"""
        if not reserved:
            self.begin("驗證矩陣")
        try:
            from .verification import build_dynamic_verification  # 驗證模組會用到本模組（快照檢查），在這裡才匯入

            self.progress = ("驗證矩陣 DV01–DV18", 0.0, 1.0)
            self.verification = build_dynamic_verification(self.service, self.cases, self.phase1_refs)[0]
            return self.verification
        finally:
            self.end()

    # ------------------------------------------------------------------ 快照
    def save_as(self, name: str, *, overwrite: bool = False) -> SavedScenario:
        """把草稿存成不可變快照。

參數：
    name: 名稱（1–40 字元，不含空白與斜線）。
    overwrite: 同名時是否覆寫。

引發：
    ValueError：名稱不合法、同名且未指定覆寫，或草稿不合法時。"""
        name = name.strip()
        if not _NAME.fullmatch(name):
            raise ValueError("名稱需為 1–40 個字元，不可含空白或斜線。")
        if name in self.saved and not overwrite:
            raise ValueError(f"已有名為「{name}」的情境；要覆寫請明確指定。")
        problem = self.validate_draft()
        if problem is not None:
            raise ValueError(f"草稿無法建立情境：{problem}")
        doc = copy.deepcopy(self.draft)
        doc["scenario_id"] = name
        fp = scenario_fingerprint(self.service.parameters, doc)
        run = self.runs.get(fp)
        if run is None:
            # 草稿與快照只差名稱：沿用草稿的執行結果作摘要（數值相同），並註明來源
            draft = self.draft_run()
            summary = None if draft is None else {**_light(draft.summary()), "scenario_id": name, "input_fingerprint": fp,
                                                  "summary_from_draft": draft.fingerprint}
        else:
            summary = _light(run.summary())
        snap = SavedScenario(name, doc, fp, DYNAMIC_MODEL_VERSION, _now(), summary)
        self.saved[name] = snap
        self._persist()
        return snap

    def delete(self, name: str) -> None:
        """刪除已儲存的情境。"""
        self.saved.pop(name, None)
        if self.baseline_name == name:
            self.baseline_name = None
        self._persist()

    def set_baseline(self, name: str | None) -> None:
        """選定比較基準（None＝取消）。"""
        if name is not None and name not in self.saved:
            raise ValueError(f"找不到情境「{name}」")
        self.baseline_name = name
        self._persist()

    def is_stale(self, name: str) -> bool:
        """快照是否為舊快照（模型版本或輸入指紋與目前不符）。"""
        snap = self.saved[name]
        return snap.model_version != DYNAMIC_MODEL_VERSION or snap.fingerprint != scenario_fingerprint(self.service.parameters, snap.doc)

    def compare_with_baseline(self, run: ScenarioRun) -> Comparison | None:
        """與基準比較；基準尚未在本次工作階段執行過時回傳 None（不拿存檔摘要充當結果）。"""
        if self.baseline_name is None:
            return None
        base = self.runs.get(scenario_fingerprint(self.service.parameters, self.saved[self.baseline_name].doc))
        return None if base is None else compare(base, run)

    # ------------------------------------------------------------------ 人工核對
    def record_manual(self, row: VerificationRow, fingerprint: str, **fields: Any) -> ManualCheckRecord:
        """寫入人工核對紀錄（只由使用者操作；綁定輸入指紋與模型版本）。"""
        rec = ManualCheckRecord(verification_key=ManualCheckBook.key(row), input_fingerprint=fingerprint, case_id=row.case_id,
                                item=row.item, model_version=DYNAMIC_MODEL_VERSION, unit=row.unit, **fields)
        self.manual.records[rec.verification_key] = rec
        self._persist()
        return rec

    # ------------------------------------------------------------------ 存檔
    def to_document(self) -> dict[str, Any]:
        """整個工作區的存檔文件。"""
        return {"schema_version": SESSION_SCHEMA_VERSION, "model_version": DYNAMIC_MODEL_VERSION, "saved_utc": _now(),
                "draft": copy.deepcopy(self.draft), "draft_origin": self.draft_origin, "baseline": self.baseline_name,
                "scenarios": [s.to_dict() for s in self.saved.values()], "manual_checks": self.manual.to_dict()}

    def _persist(self) -> None:
        if self.store is not None:
            self.store.write(STORE_NAME, self.to_document())

    def save_draft(self) -> None:
        """把目前草稿寫入存檔（下次開啟時還原）。"""
        self._persist()

    def _load(self) -> None:
        if self.store is None:
            return
        try:
            doc = self.store.read(STORE_NAME)
            if not doc:
                return
            if doc.get("schema_version") != SESSION_SCHEMA_VERSION:
                raise ValueError(f"不支援的存檔格式：{doc.get('schema_version')!r}")
            saved = {s["name"]: SavedScenario(s["name"], s["doc"], s["fingerprint"], s["model_version"], s["saved_utc"],
                                              s.get("summary")) for s in doc.get("scenarios", [])}
            manual = ManualCheckBook.from_dict(doc.get("manual_checks"))
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
            # 存檔壞掉時不覆寫、不猜測：整份不採用，保留預設草稿並回報；這次工作階段不再寫入，原檔留給使用者處理
            self.load_error = f"動態研究存檔無法讀取，已改用預設情境；這次不會存檔，原檔未變更：{exc}"
            self.store = None
            return
        self.saved, self.manual = saved, manual
        self.baseline_name = doc.get("baseline") if doc.get("baseline") in saved else None
        if isinstance(doc.get("draft"), dict) and doc["draft"].get("scenario_id"):
            self.draft, self.draft_origin = doc["draft"], str(doc.get("draft_origin", ""))
