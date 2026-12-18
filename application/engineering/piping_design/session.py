"""管路設計研究工作階段（不繼承 EngineeringSession）。

三個彼此獨立的維度：
- ``JobState``：背景工作（閒置／計算中／取消中／失敗）。
- ``Freshness``：目前結果相對於「目前輸入」是否過期（尚無結果／最新／過期）。
- ``CaseResult``：由 :class:`~domain.engineering.piping_design.study.StudyResult` 決定的科學結果。

過期結果仍可檢視，但所有匯出、套用與比較在過期時必須被禁用或明確標示。
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum

from domain.engineering.piping_design import MODEL_VERSION
from domain.engineering.piping_design.catalog import CATALOG_VERSION, SIZE_IDS
from domain.engineering.piping_design.common import PipingDesignInputError, StudyCancelled
from domain.engineering.piping_design.inputs import PipeSelection, StudyConditions
from domain.engineering.piping_design.properties import PipingPropertyProvider
from domain.engineering.piping_design.results import LineSolution, LiquidFlash, ValidCombination
from domain.engineering.piping_design.study import StudyResult, solve_study


class JobState(StrEnum):
    """背景工作狀態。"""

    IDLE = "idle"
    RUNNING = "running"
    CANCELLING = "cancelling"
    FAILED = "failed"


class Freshness(StrEnum):
    """結果新舊。"""

    NONE = "none"
    FRESH = "fresh"
    STALE = "stale"


def fingerprint(conditions: StudyConditions) -> str:
    """物理條件、模型版本與管規版本的指紋；改變任一項，結果就失效。

參數：
    conditions: 研究條件。

回傳：
    16 位十六進位指紋。"""
    payload = json.dumps(
        {"c": conditions.to_dict(), "model": MODEL_VERSION, "catalog": CATALOG_VERSION},
        sort_keys=True, ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class SelectionSummary:
    """目前管徑組合的摘要（供案例比較與匯出）。"""

    liquid_size_id: str
    suction_size_id: str
    valid: bool
    cop: float | None
    delta_cop_percent: float | None
    liquid_dp_pa: float | None
    suction_dp_pa: float | None
    liquid_min_subcooling_k: float | None
    reason: str


@dataclass(frozen=True)
class AutoLiquid:
    """每次計算後液管自動選為「最小不閃蒸尺寸」的紀錄（James 決定：一律用最小不閃蒸，不論原本選什麼）。

    ``chosen_id`` 為 None 表示 2～6 分液管都會閃蒸（沒有可選尺寸）；此時沿用原選擇、顯示物理無效。
    ``previous_event`` 是原選擇的液管若會閃蒸時的失敗事件（含位置），不閃蒸則為 None。
    """

    chosen_id: str | None
    previous_id: str
    previous_event: object | None
    all_flash: bool = False
    """沒有可選尺寸時，是否五條都是真正的閃蒸（否則是別的求解失敗，如飽和邊界、物性、數值）。"""
    first_failure: object | None = None

    @property
    def changed(self) -> bool:
        """是否和計算前的選擇不同。"""
        return self.chosen_id is not None and self.chosen_id != self.previous_id


def smallest_non_flashing(result: StudyResult) -> str | None:
    """2～6 分中最小、沿程不閃蒸的液管尺寸（沿用液管沿程最低 SC 的判定，與 25 組矩陣一致）。"""
    return next((size_id for size_id in SIZE_IDS if isinstance(result.liquid_lines[size_id], LineSolution)), None)


class PipingDesignSession:
    """單一研究：目前輸入、管徑選擇、最近一次完成的結果與背景工作。"""

    def __init__(self, provider: PipingPropertyProvider) -> None:
        """建立。

參數：
    provider: 物性服務（由組合根注入）。

回傳：
    無。"""
        self.provider = provider
        self.conditions = StudyConditions()
        self.selection = PipeSelection()
        self.auto_liquid: AutoLiquid | None = None
        """最近一次計算的液管自動選定紀錄；尚無結果時為 None。"""
        self.result: StudyResult | None = None
        self.result_fingerprint: str | None = None
        self.job_state = JobState.IDLE
        self.last_error: str | None = None
        self.saved_snapshot: str | None = None
        self.draft_dirty = False
        """表單有尚未提交的編輯（草稿）；此時任何既有結果都視為過期。"""
        self._generation = 0
        self._cancel = threading.Event()
        self._lock = threading.Lock()

    # ----- 新舊與指紋 -----
    @property
    def current_fingerprint(self) -> str:
        """目前輸入的指紋。

回傳：
    指紋字串。"""
        return fingerprint(self.conditions)

    @property
    def freshness(self) -> Freshness:
        """結果相對於目前輸入的新舊。

回傳：
    Freshness。"""
        if self.result is None:
            return Freshness.NONE
        if self.draft_dirty:
            return Freshness.STALE
        return Freshness.FRESH if self.result_fingerprint == self.current_fingerprint else Freshness.STALE

    @property
    def can_export(self) -> bool:
        """是否可匯出（只有最新結果可以）。

回傳：
    布林。"""
        return self.freshness == Freshness.FRESH and self.job_state == JobState.IDLE

    def set_conditions(self, conditions: StudyConditions) -> None:
        """提交目前輸入（草稿成為已提交條件；不驗證，驗證在開始計算時）。

參數：
    conditions: 新條件。

回傳：
    無。"""
        self.conditions = conditions
        self.draft_dirty = False

    def mark_draft(self, dirty: bool) -> None:
        """標記表單草稿是否有未提交的編輯。

參數：
    dirty: 是否有未提交的編輯。

回傳：
    無。"""
        self.draft_dirty = dirty

    def set_selection(self, selection: PipeSelection) -> None:
        """切換目前管徑（只影響顯示與案例摘要，不使結果過期）。

參數：
    selection: 兩管管徑。

回傳：
    無。"""
        self.selection = selection

    # ----- 背景計算 -----
    def start_work(self) -> tuple[int, StudyConditions, Callable[[], StudyResult]]:
        """開始一次計算：在提交當下複製條件，回傳世代、條件快照與背景工作函式。

背景完成時以 :meth:`accept` 帶回世代；世代不符（已取消或已有新計算）的結果會被丟棄。

回傳：
    (世代, 條件快照, 工作函式)。

引發：
    PipingDesignInputError：輸入不合理或已有計算進行中時。"""
        with self._lock:
            if self.job_state in (JobState.RUNNING, JobState.CANCELLING):
                raise PipingDesignInputError("已有計算進行中")
            snapshot = self.conditions
            snapshot.validate()
            self._generation += 1
            generation = self._generation
            self._cancel = threading.Event()
            cancel = self._cancel
            self.job_state = JobState.RUNNING
            self.last_error = None

        def check_cancel() -> None:
            if cancel.is_set():
                raise StudyCancelled

        def work() -> StudyResult:
            return solve_study(self.provider, snapshot, check_cancel)

        return generation, snapshot, work

    def invalidate_work(self) -> None:
        """作廢進行中的背景計算（例如載入案例時）：之後完成的舊工作不會被採用，也不會改寫載入的管徑。"""
        with self._lock:
            self._generation += 1
            self._cancel.set()
            self.job_state = JobState.IDLE

    def is_current(self, generation: int) -> bool:
        """此世代的工作是否仍是最新一次（被新計算或載入案例取代後為 False）。"""
        with self._lock:
            return generation == self._generation

    def cancel(self) -> None:
        """要求取消；已完成的結果保留，進行中的結果不會被採用。

回傳：
    無。"""
        with self._lock:
            if self.job_state == JobState.RUNNING:
                self.job_state = JobState.CANCELLING
                self._cancel.set()

    def accept(self, generation: int, snapshot: StudyConditions, result: StudyResult | None,
               error: Exception | None) -> bool:
        """接收背景計算結果；世代過期、被取消或失敗時不覆蓋既有結果。

參數：
    generation: :meth:`start_work` 回傳的世代。
    snapshot: 提交當下的條件快照。
    result: 成功時的結果。
    error: 失敗時的例外。

回傳：
    結果是否被採用。"""
        with self._lock:
            if generation != self._generation:
                return False
            cancelled = self.job_state == JobState.CANCELLING or isinstance(error, StudyCancelled)
            if cancelled:
                self.job_state = JobState.IDLE
                return False
            if error is not None or result is None:
                self.job_state = JobState.FAILED
                self.last_error = str(error) if error is not None else "計算沒有回傳結果"
                return False
            self.result = result
            self.result_fingerprint = fingerprint(snapshot)
            self._choose_liquid(result)
            self.job_state = JobState.IDLE
            return True

    def _choose_liquid(self, result: StudyResult) -> None:
        """液管一律設為最小不閃蒸尺寸（吸氣管不動）；全部都閃蒸時維持原選擇。"""
        previous = self.selection.liquid_size_id
        chosen = smallest_non_flashing(result)
        event = result.liquid_lines.get(previous)
        lines = [result.liquid_lines[size_id] for size_id in SIZE_IDS]
        self.auto_liquid = AutoLiquid(chosen, previous, None if isinstance(event, LineSolution) else event,
                                      chosen is None and all(isinstance(line, LiquidFlash) for line in lines),
                                      next((line for line in lines if not isinstance(line, (LineSolution, LiquidFlash))),
                                           next((line for line in lines if not isinstance(line, LineSolution)), None)))
        if chosen is not None:
            self.selection = PipeSelection(chosen, self.selection.suction_size_id)

    @property
    def liquid_is_manual(self) -> bool:
        """目前液管是使用者在計算後手動改選的（不是自動選定的最小不閃蒸）。"""
        auto = self.auto_liquid
        return auto is not None and auto.chosen_id is not None and self.selection.liquid_size_id != auto.chosen_id

    def run_blocking(self) -> StudyResult:
        """同步計算（測試與命令列使用）。

回傳：
    StudyResult。"""
        generation, snapshot, work = self.start_work()
        try:
            result = work()
        except Exception as error:  # noqa: BLE001
            self.accept(generation, snapshot, None, error)
            raise
        self.accept(generation, snapshot, result, None)
        return result

    # ----- 目前組合 -----
    def current_combination(self):
        """目前管徑對應的組合結果。

回傳：
    ValidCombination、InvalidCombination 或 None（無結果）。"""
        if self.result is None:
            return None
        return self.result.combinations.get((self.selection.liquid_size_id, self.selection.suction_size_id))

    def summary(self) -> SelectionSummary | None:
        """目前組合的摘要。

回傳：
    SelectionSummary 或 None。"""
        combo = self.current_combination()
        if combo is None:
            return None
        key = combo.key
        if isinstance(combo, ValidCombination):
            return SelectionSummary(
                key.liquid_size_id, key.suction_size_id, True, combo.cycle.performance.cop, combo.delta_cop_percent,
                combo.liquid.dp_total_pa, combo.suction.dp_total_pa, combo.liquid.min_margin_k, "")
        cause = combo.cause
        return SelectionSummary(key.liquid_size_id, key.suction_size_id, False, None, None, None, None, None,
                                getattr(cause, "message", None) or getattr(cause, "reason", "無效"))

    def with_conditions(self, **changes) -> None:
        """以欄位更新目前條件。

參數：
    **changes: 要改的欄位。

回傳：
    無。"""
        self.conditions = replace(self.conditions, **changes)
