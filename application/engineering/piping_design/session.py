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
from domain.engineering.piping_design.common import Metering, PipingDesignInputError, StudyCancelled
from domain.engineering.piping_design.heating import HeatingCombination
from domain.engineering.piping_design.inputs import PipeSelection, StudyConditions
from domain.engineering.piping_design.properties import PipingPropertyProvider
from domain.engineering.piping_design.results import MIN_SC_K, LineSolution, LiquidFlash, ValidCombination, design_issues
from domain.engineering.piping_design.study import StudyResult, solve_study

from .heating_view import heating_accepts
from .inventory_view import ChargeInputs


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
    thin_dp_share: float | None = None
    """室外節流細管占可用壓差的比例；室內節流為 None。"""
    heating_cop: float | None = None
    """暖房 COP；冷專或暖房無解時為 None。"""


@dataclass(frozen=True)
class AutoSizing:
    """符合雙管設計條件的組合，或未達標時的比較組合與原因。"""

    selection: PipeSelection
    previous: PipeSelection
    reason: str = ""

    @property
    def changed(self) -> bool:
        return self.selection != self.previous


def choose_pipes(result: StudyResult, previous: PipeSelection) -> AutoSizing:
    """依液管、吸氣管由小到大檢查有效循環。未達標時優先保留可計算的原組合。"""
    liquid, suction = result.liquid_lines, result.suction_lines
    valid = [PipeSelection(i, j) for i in SIZE_IDS for j in SIZE_IDS
             if isinstance(result.combination(i, j), ValidCombination)]
    fallback = previous if previous in valid or not valid else valid[0]
    liquids = [line for line in liquid.values() if isinstance(line, LineSolution)]
    if not liquids:
        reason = "全部閃蒸" if all(isinstance(x, LiquidFlash) for x in liquid.values()) else (
            "細管無解" if result.conditions.metering == Metering.OUTDOOR else "液管無解")
    elif result.suction_limit_pa is None:
        reason = "無法換算吸氣管摩擦上限"
    else:
        eligible = {i for i, line in liquid.items() if isinstance(line, LineSolution)
                    and not design_issues(line, None)}
        eligible_suction = {i for i, line in suction.items() if isinstance(line, LineSolution)
                            and not design_issues(line, result.suction_limit_pa)}
        cooling = [p for p in valid if p.liquid_size_id in eligible and p.suction_size_id in eligible_suction]
        for pair in cooling:
            if result.heating is None or heating_accepts(result.heating, pair.liquid_size_id, pair.suction_size_id):
                return AutoSizing(pair, previous)
        if cooling:  # 冷房有合格管徑但暖房都不合格：保留冷房的選擇並說明，不隱藏衝突
            return AutoSizing(cooling[0], previous, "冷房合格的管徑在暖房都不合格")
        if liquids[0].two_phase and not eligible:
            reason = "細管壓降超限"
        elif not liquids[0].two_phase and max(line.min_margin_k for line in liquids) <= MIN_SC_K:
            reason = "液管過冷裕量不足"
        elif not eligible_suction:
            reason = "無可計算且摩擦壓降達標的吸氣管"
        else:
            reason = "達標管徑無法組成有效循環"
    return AutoSizing(fallback, previous, reason)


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
        self.charge = ChargeInputs()
        self.auto_sizing: AutoSizing | None = None
        """最近一次計算的雙管選型紀錄；尚無結果時為 None。"""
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
            self.auto_sizing = choose_pipes(result, self.selection)
            self.selection = self.auto_sizing.selection
            self.job_state = JobState.IDLE
            return True

    @property
    def selection_is_manual(self) -> bool:
        """計算後是否手動改選任一管徑。"""
        return self.auto_sizing is not None and self.selection != self.auto_sizing.selection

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

    def current_heating(self):
        """目前管徑的暖房組合：HeatingCombination、InvalidCombination，或 None（冷專或無結果）。"""
        if self.result is None or self.result.heating is None:
            return None
        return self.result.heating.combinations[(self.selection.liquid_size_id, self.selection.suction_size_id)]

    def summary(self) -> SelectionSummary | None:
        """目前組合的摘要。

回傳：
    SelectionSummary 或 None。"""
        combo = self.current_combination()
        if combo is None:
            return None
        key = combo.key
        warm = self.current_heating()
        heating_cop = warm.cycle.performance.cop if isinstance(warm, HeatingCombination) else None
        if isinstance(combo, ValidCombination):
            return SelectionSummary(
                key.liquid_size_id, key.suction_size_id, True, combo.cycle.performance.cop, combo.delta_cop_percent,
                combo.liquid.dp_total_pa, combo.suction.dp_total_pa,
                None if combo.liquid.two_phase else combo.liquid.min_margin_k, "", combo.liquid.dp_share, heating_cop)
        cause = combo.cause
        return SelectionSummary(key.liquid_size_id, key.suction_size_id, False, None, None, None, None, None,
                                getattr(cause, "message", None) or getattr(cause, "reason", "無效"), heating_cop=heating_cop)

    def with_conditions(self, **changes) -> None:
        """以欄位更新目前條件。

參數：
    **changes: 要改的欄位。

回傳：
    無。"""
        self.conditions = replace(self.conditions, **changes)
