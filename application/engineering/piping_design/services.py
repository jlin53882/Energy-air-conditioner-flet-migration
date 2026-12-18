"""應用服務：把研究工作階段與案例、匯出、驗算、手算鎖定案例組在一起（UI 只呼叫這裡）。

匯出與繪圖由組合根以可呼叫物件注入（application 不匯入 infrastructure）。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from domain.engineering.piping_design.common import LIQUID_ROLE, SUCTION_ROLE
from domain.engineering.piping_design.cycle import solve_baseline, solve_boundary
from domain.engineering.piping_design.properties import FluidModel, PipingPropertyProvider
from domain.engineering.piping_design.results import ValidCombination
from domain.engineering.piping_design.study import StudyResult, combine, solve_line, solve_study

from . import manual_guide, verification
from .cases import CaseStore
from .session import Freshness, JobState, PipingDesignSession

CONVERGENCE_COUNTS = (50, 100, 200, 400)


@dataclass(frozen=True)
class Writers:
    """匯出函式（由 infrastructure 提供）。"""

    matrix_csv: Callable[[StudyResult, Path], Path]
    profile_csv: Callable[[Any, Path], Path]
    result_json: Callable[[StudyResult, str, str, Path], Path]
    profile_png: Callable[[Any, Path, str], Path]


class ExportBlockedError(RuntimeError):
    """結果過期、不存在或組合無效時，禁止匯出。"""


class PipingServices:
    """管路設計應用服務。"""

    def __init__(self, provider: PipingPropertyProvider, props: verification.Props, cases: CaseStore,
                 writers: Writers, output_root: Path) -> None:
        """建立。

參數：
    provider: 物性服務。
    props: 形式同 ``PropsSI`` 的物性函式（只供獨立驗算）。
    cases: 案例儲存。
    writers: 匯出函式。
    output_root: 匯出根目錄。

回傳：
    無。"""
        self.provider = provider
        self.props = props
        self.cases = cases
        self.writers = writers
        self.output_root = output_root
        self._locked: StudyResult | None = None
        self._png_cache: dict[tuple[str, str, str], bytes] = {}

    # ----- 手算鎖定案例 -----
    def locked_study(self) -> StudyResult:
        """以鎖定條件計算（快取）；與目前輸入無關。

回傳：
    StudyResult。"""
        if self._locked is None:
            self._locked = solve_study(self.provider, manual_guide.LOCKED_CONDITIONS)
        return self._locked

    # ----- 驗算 -----
    def verification_checks(self, session: PipingDesignSession) -> list[verification.Check]:
        """對目前管徑組合做獨立驗算。

參數：
    session: 研究（需有最新結果且目前組合有效）。

回傳：
    驗算清單；沒有有效結果時為空清單。"""
        combo = session.current_combination()
        if session.result is None or not isinstance(combo, ValidCombination):
            return []
        values = {
            "cop": combo.cycle.performance.cop, "liquid_dp_pa": combo.liquid.dp_total_pa,
            "suction_dp_pa": combo.suction.dp_total_pa, "liquid_friction_pa": combo.liquid.dp_friction_with_elbows_pa,
            "suction_friction_pa": combo.suction.dp_friction_with_elbows_pa,
            "mass_flow_kg_s": session.result.boundary.mass_flow_study_kg_s,
            "baseline_cop": session.result.baseline.cycle.performance.cop,
        }
        return verification.verify_study(self.props, session.result.conditions.to_dict(), combo.liquid.tube.inner_diameter_m,
                                         combo.suction.tube.inner_diameter_m, values)

    def convergence(self, session: PipingDesignSession) -> list[tuple[int, float, float, float]]:
        """分段收斂：同一組合在 N = 50／100／200／400 的 COP 與壓降。

參數：
    session: 研究。

回傳：
    (N, COP, 液管壓降 Pa, 吸氣管壓降 Pa) 清單；組合無效時為空清單。"""
        base = session.result.conditions if session.result is not None else session.conditions
        rows = []
        for n in CONVERGENCE_COUNTS:
            conditions = replace(base, segments=n)
            model = FluidModel(self.provider, conditions.fluid, conditions.reference_state)
            boundary = solve_boundary(model, conditions)
            liquid = solve_line(model, LIQUID_ROLE, session.selection.liquid_size_id, conditions, boundary)
            suction = solve_line(model, SUCTION_ROLE, session.selection.suction_size_id, conditions, boundary)
            combo = combine(model, conditions, boundary, solve_baseline(model, conditions), session.selection.liquid_size_id,
                            session.selection.suction_size_id, liquid, suction)
            if not isinstance(combo, ValidCombination):
                return []
            rows.append((n, combo.cycle.performance.cop, combo.liquid.dp_total_pa, combo.suction.dp_total_pa))
        return rows

    # ----- 匯出 -----
    def profile_png(self, line: Any, title: str) -> bytes | None:
        """沿程圖 PNG（快取）。

參數：
    line: 管路結果。
    title: 圖標題。

回傳：
    PNG bytes；產生失敗時為 None。"""
        key = (line.role, line.tube.size_id, f"{line.dp_total_pa:.3f}|{title}")
        if key not in self._png_cache:
            import tempfile

            try:
                with tempfile.TemporaryDirectory() as folder:
                    path = self.writers.profile_png(line, Path(folder) / "p.png", title)
                    self._png_cache[key] = path.read_bytes()
            except Exception:  # noqa: BLE001 — 圖表失敗不應讓整頁無法使用
                return None
        return self._png_cache[key]

    def export(self, session: PipingDesignSession, label: str = "") -> list[Path]:
        """匯出目前結果（矩陣 CSV、兩管剖面 CSV、結果 JSON、兩張 PNG）。

參數：
    session: 研究。
    label: 資料夾名稱附註。

回傳：
    已寫出的檔案。

引發：
    ExportBlockedError：結果過期、尚無結果或目前組合無效時。"""
        if session.job_state != JobState.IDLE:
            raise ExportBlockedError("背景計算進行中：完成後再匯出。")
        if session.draft_dirty:
            raise ExportBlockedError("表單有尚未提交的輸入變更：請先按「計算」，再匯出。")
        if session.freshness != Freshness.FRESH or session.result is None:
            raise ExportBlockedError("結果已過期或尚未計算：請先重新計算，再匯出。")
        combo = session.current_combination()
        if not isinstance(combo, ValidCombination):
            raise ExportBlockedError("目前管徑組合無法計算，沒有可匯出的循環結果；矩陣仍可在選用其他管徑後匯出。")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        safe = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "_" for ch in label)[:40]
        folder = self.output_root / f"{stamp}_{safe}".rstrip("_")
        liquid_id, suction_id = session.selection.liquid_size_id, session.selection.suction_size_id
        return [
            self.writers.matrix_csv(session.result, folder / "matrix.csv"),
            self.writers.profile_csv(combo.liquid, folder / "liquid_profile.csv"),
            self.writers.profile_csv(combo.suction, folder / "suction_profile.csv"),
            self.writers.result_json(session.result, liquid_id, suction_id, folder / "result.json"),
            self.writers.profile_png(combo.liquid, folder / "liquid_profile.png", "液管沿程壓力與流速"),
            self.writers.profile_png(combo.suction, folder / "suction_profile.png", "吸氣管沿程壓力與流速"),
        ]
