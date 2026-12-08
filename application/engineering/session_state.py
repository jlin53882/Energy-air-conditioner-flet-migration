"""工程案例的工作狀態（``EngineeringSession`` 的一部分）：存檔狀態、撤銷、人工驗算草稿、單一計算槽與狀態分類。

- 「已記錄在工作階段」與「已寫入檔案」分開：:meth:`dirty` 比對目前內容與最後一次成功讀寫的內容指紋；
  結果摘要與自動比較基準屬於衍生資料，不算未儲存變更。
- 模型計算一次只允許一個：正式計算、暫時試算、單參數掃描與不確定參數敏感度共用同一個槽。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from domain.engineering.parameters import SourceType

from .cases import fingerprint
from .verification import ManualCheckBook, VerificationRow

DRAFT_FIELDS = ("manual_result", "status", "reviewer", "method", "data_source", "comment", "notes")
CALC_LABELS = {"running": "計算中", "exploring": "探索計算中", "not_run": "尚未計算", "pending": "待更新", "failed": "計算失敗",
               "cancelled": "已取消", "partial": "已最新（含部分結果）", "latest": "已最新"}


class CaseExistsError(ValueError):
    """要寫入的案例代號已有存檔，且不是本工作階段載入或儲存過的案例。"""


@dataclass
class AuxJob:
    """不寫回正式結果的背景計算（試算、掃描、敏感度）。"""

    kind: str
    workspace_id: str
    cancelled: bool = False


class SessionStateMixin:
    """``EngineeringSession`` 的存檔狀態、撤銷、草稿與計算槽。"""

    baseline_clears = 0  # 使用者清除自動比較基準的次數（計算自動產生的基準不算變更）

    # ------------------------------------------------------------ 存檔狀態
    def content_digest(self) -> str:
        """會寫進案例檔、且由使用者決定的內容指紋。

回傳：
            字串。"""
        manual_base = self.baseline_manual.baseline_id if self.baseline_manual is not None else None
        return fingerprint(self.case_title, self.params, self.cases, self.edits, self.manual.to_dict(), self.manual_drafts,
                           manual_base, self.baseline_clears)

    def mark_clean(self, saved_at: str | None) -> None:
        """記下目前內容為「與檔案一致」（或新建案例的起點）。

參數：
            saved_at: 上次成功寫入時間；None 表示尚未存檔。

回傳：
            無。"""
        self._clean_digest = self.content_digest()
        self.saved_at = saved_at

    @property
    def dirty(self) -> bool:
        """是否有未寫入檔案的變更（含人工驗算草稿）。

回傳：
            布林。"""
        return self.content_digest() != self._clean_digest

    def save_status_text(self) -> str:
        """存檔狀態文字。

回傳：
            字串。"""
        when = f"（上次儲存 {self.saved_at}）" if self.saved_at else ""
        if self.dirty:
            return f"有未儲存變更{when}"
        return f"已儲存{when}" if self.saved_at else "尚未存檔（沒有變更）"

    def case_exists(self, case_key: str) -> bool:
        """案例代號是否已有存檔（檔案損壞也算存在，避免覆蓋）。

參數：
            case_key: 案例代號。

回傳：
            布林。"""
        if self.store is None:
            return False
        try:
            return self.store.read(self.store_name(case_key)) is not None
        except ValueError:
            self.store_name(case_key)  # 代號不合法時照常引發
            return True

    @staticmethod
    def timestamp() -> str:
        """本機時間（顯示用）。

回傳：
            字串。"""
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # ------------------------------------------------------------ 撤銷與還原
    def undoable_edit(self) -> dict[str, Any] | None:
        """最近一筆可撤銷的正式參數修改（之後該參數沒有再被改動）。

回傳：
            修改紀錄或 None。"""
        for edit in reversed(self.edits):
            if edit.get("undo") or edit.get("undone") or "before" not in edit:
                continue
            current = self.parameter_index().get(edit["parameter_id"])
            return edit if current is not None and current.get("si_value") == edit.get("to") else None
        return None

    def undo_last_edit(self) -> list[str]:
        """撤銷最近一筆正式修改：數值與來源類別回到修改前，並在出處註記撤銷。

出處註記讓依賴指紋與修改前不同，所以舊的人工核對紀錄不會因撤銷而自動恢復有效。

回傳：
            因此失效的案例。

引發：
            ValueError：沒有可撤銷的修改時。"""
        edit = self.undoable_edit()
        if edit is None:
            raise ValueError("沒有可撤銷的參數修改。")
        failed = self._restore_payload(edit["parameter_id"], edit["before"], f"撤銷第 {len(self.edits)} 筆修改紀錄後還原",
                                       {"undo": True, "reason": f"撤銷：{edit.get('reason', '')}"})
        edit["undone"] = True
        return failed

    def original_parameter(self, parameter_id: str) -> dict[str, Any] | None:
        """專案預設（尚未修改前）的參數內容。

參數：
            parameter_id: 參數 ID。

回傳：
            dict 或 None。"""
        if self._defaults is None:
            return None
        params, cases = self._defaults
        for doc in (params, *cases.values()):
            for item in doc.get("parameters", []):
                if item["parameter_id"] == parameter_id:
                    return copy.deepcopy(item)
        return None

    def restore_original(self, parameter_id: str, reason: str) -> list[str]:
        """把參數恢復為專案預設的正式原值。

參數：
            parameter_id: 參數 ID。
            reason: 理由（必填）。

回傳：
            因此失效的案例。

引發：
            ValueError：理由空白、沒有預設值或已是原值時。"""
        if not reason.strip():
            raise ValueError("恢復原值必須填寫理由。")
        original = self.original_parameter(parameter_id)
        current = self.parameter_index().get(parameter_id)
        if original is None or current is None:
            raise ValueError(f"參數 {parameter_id} 沒有專案預設值可恢復。")
        if current.get("si_value") == original.get("si_value") and current.get("source_type") == original.get("source_type"):
            raise ValueError("目前已是專案預設的原值。")
        return self._restore_payload(parameter_id, original, f"恢復專案預設值（第 {len(self.edits) + 1} 筆紀錄）",
                                     {"reason": reason.strip(), "restore": True})

    def _restore_payload(self, parameter_id: str, payload: dict[str, Any], note: str, extra: dict[str, Any]) -> list[str]:
        """寫回完整參數內容並留下紀錄。"""
        valid_before = [c for c in self.cases if self.case_validity(c) == "valid"]
        container = self._locate(parameter_id)
        before = copy.deepcopy(container[parameter_id])
        self._capture_auto_baseline()
        restored = copy.deepcopy(payload)
        if SourceType(restored["source_type"]) is not SourceType.UNKNOWN:
            restored["source_locator"] = f"{restored.get('source_locator', '')}｜{note}"
        else:
            restored["notes"] = f"{restored.get('notes', '')}｜{note}"
        self._write_back(parameter_id, restored)
        self.edits.append({"parameter_id": parameter_id, "from": before.get("si_value"), "to": restored.get("si_value"),
                           "before": before, **extra})
        self.revision += 1
        return [c for c in valid_before if self.case_validity(c) != "valid"]

    # ------------------------------------------------------------ 人工驗算草稿
    def manual_draft(self, row: VerificationRow) -> dict[str, Any] | None:
        """某驗證列尚未記錄的草稿（含 ``stale``：草稿建立後結果已改變，或這一列另外記錄過核對）。

參數：
            row: 驗證列。

回傳：
            dict 或 None。"""
        draft = self.manual_drafts.get(ManualCheckBook.key(row))
        if draft is None:
            return None
        return {**draft, "stale": bool(draft.get("superseded")) or draft.get("fingerprint") != self.row_fingerprint(row)}

    def set_manual_draft(self, row: VerificationRow, **fields: str) -> None:
        """保存草稿（原始輸入文字；不是人工核對紀錄）。全部欄位空白時移除草稿。

參數：
            row: 驗證列。
            fields: ``DRAFT_FIELDS`` 中的欄位。

回傳：
            無。"""
        key = ManualCheckBook.key(row)
        values = {k: str(v) for k, v in fields.items() if k in DRAFT_FIELDS and str(v or "").strip()}
        if set(values) <= {"status"} and values.get("status") in (None, "未核對"):
            self.manual_drafts.pop(key, None)
            return
        current = self.row_fingerprint(row)
        old = self.manual_drafts.get(key, {})
        previous = old.get("fingerprint")
        # 草稿依舊結果填寫時，改任何欄位都不能讓它變成「目前結果的草稿」；要經 confirm_manual_draft
        self.manual_drafts[key] = {**values, "fingerprint": previous if previous not in (None, current) else current,
                                   "tracked": "1"}
        if old.get("superseded"):
            self.manual_drafts[key]["superseded"] = old["superseded"]

    def confirm_manual_draft(self, row: VerificationRow) -> None:
        """使用者確認已依目前結果重新核對：草稿改綁目前結果。

參數：
            row: 驗證列。

回傳：
            無。"""
        draft = self.manual_drafts.get(ManualCheckBook.key(row))
        if draft is not None:
            draft["fingerprint"] = self.row_fingerprint(row)
            draft.pop("superseded", None)
            draft["tracked"] = "1"

    def clear_manual_draft(self, row: VerificationRow) -> None:
        """移除草稿。

參數：
            row: 驗證列。

回傳：
            無。"""
        self.manual_drafts.pop(ManualCheckBook.key(row), None)

    # ------------------------------------------------------------ 單一計算槽
    @property
    def busy_kind(self) -> str:
        """目前佔用計算槽的工作。

回傳：
            "run"、"trial"、"scan"、"uncertainty" 或空字串。"""
        if self._active is not None:
            return "run"
        return self._aux.kind if self._aux is not None else ""

    def acquire_aux(self, kind: str) -> AuxJob:
        """佔用計算槽。

參數：
            kind: 工作種類。

回傳：
            AuxJob。

引發：
            RuntimeError：已有計算在執行中。"""
        with self._lock:
            if self._active is not None or self._aux is not None:
                raise RuntimeError("目前有其他模型計算在執行中，請等它完成或取消後再試。")
            self._aux = AuxJob(kind, self.workspace_id)
            return self._aux

    def release_aux(self, job: AuxJob) -> bool:
        """釋放計算槽。

參數：
            job: 工作。

回傳：
            結果是否仍可使用（同一工作案例且未取消）。"""
        with self._lock:
            if self._aux is job:
                self._aux = None
            return job.workspace_id == self.workspace_id and not job.cancelled

    # ------------------------------------------------------------ 狀態分類
    def calc_status(self) -> tuple[str, tuple[str, ...]]:
        """整體計算狀態與待更新案例（有效性、執行與模型狀態分開判定）。

回傳：
            (``CALC_LABELS`` 的鍵, 待更新案例)。"""
        if self._active is not None:
            return "running", self._active.targets
        pending = self.plan()
        if self._aux is not None:
            return "exploring", pending
        if pending and self.run_state in ("failed", "cancelled"):
            return self.run_state, pending
        if not self.outcomes:
            return "not_run", pending
        if pending:
            return "pending", pending
        states = {o.status for o in self.outcomes.values()}
        if "failed" in states:
            return "failed", ()
        return ("partial" if "partial" in states else "latest"), ()
