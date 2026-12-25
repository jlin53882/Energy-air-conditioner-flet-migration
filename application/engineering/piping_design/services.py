"""應用服務：把研究工作階段與案例、匯出、驗算、手算鎖定案例組在一起（UI 只呼叫這裡）。

匯出與繪圖由組合根以可呼叫物件注入（application 不匯入 infrastructure）。
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from domain.engineering.piping_design.common import LIQUID_ROLE, SUCTION_ROLE
from domain.engineering.piping_design.cycle import solve_baseline, solve_boundary
from domain.engineering.piping_design.heating import HeatingCombination
from domain.engineering.piping_design.properties import FluidModel, PipingPropertyProvider
from domain.engineering.piping_design.results import LineSolution, ValidCombination
from domain.engineering.piping_design.study import StudyResult, combine, solve_line, solve_study
from domain.refrigeration.states import StateQueryError

from application.engineering.formula_image import FormulaImageService

from . import manual_guide, verification
from .cases import CaseStore
from domain.engineering.piping_design.catalog import SIZE_IDS, catalog_entry

from .inventory_view import charge_document
from .presentation import status_of, thin_name
from .session import Freshness, JobState, PipingDesignSession

CONVERGENCE_COUNTS = (50, 100, 200, 400)
PLOT_VERSION = 6
PNG_CACHE_SIZE = 24


@dataclass(frozen=True)
class Writers:
    """匯出函式（由 infrastructure 提供）。"""

    matrix_csv: Callable[[StudyResult, Path], Path]
    profile_csv: Callable[[Any, Path], Path]
    result_json: Callable[[StudyResult, str, str, Path, dict[str, Any] | None], Path]
    profile_png: Callable[..., Path]
    chart_png: Callable[[Any], bytes | None] | None = None
    sections_png: Callable[[list[tuple[str, float, float | None]]], bytes | None] | None = None
    sweep_csv: Callable[[Any, Path], Path] | None = None
    diagram_png: Callable[..., bytes | None] | None = None
    table_csv: Callable[[list[str], list[list[str]], Path], Path] | None = None


@dataclass(frozen=True)
class VerificationRequest:
    """不可變的驗證請求：提交當下的結果、管徑與指紋；背景工作完成後以它核對身分。"""

    result: StudyResult
    liquid_id: str
    suction_id: str
    fingerprint: str

    @property
    def key(self) -> tuple[str, str, str]:
        """快取鍵（工況指紋＋兩管管徑）。

回傳：
    元組。"""
        return (self.fingerprint, self.liquid_id, self.suction_id)


@dataclass(frozen=True)
class ConvergenceRow:
    """某個分段數 N 的結果；無效時只有 ``status`` 與 ``message``。"""

    n: int
    status: str
    message: str = ""
    cop: float | None = None
    dp_liquid_pa: float | None = None
    dp_suction_pa: float | None = None
    friction_liquid_pa: float | None = None
    elevation_liquid_pa: float | None = None
    friction_suction_pa: float | None = None
    elevation_suction_pa: float | None = None
    min_sc_k: float | None = None
    min_sc_position_m: float | None = None
    max_velocity_m_s: float | None = None
    oil_ratio: float | None = None
    """主門檻（7.62 m/s）的流量需求比例；吸氣管無上升段時為 None（不適用）。"""


def _convergence_row(n: int, combo, liquid, suction) -> ConvergenceRow:
    if not isinstance(combo, ValidCombination):
        from .presentation import Fmt, failure_message, STATUS_LABELS

        return ConvergenceRow(n, STATUS_LABELS[status_of(combo)], failure_message(combo, Fmt()))
    assert isinstance(combo.liquid, LineSolution)
    oil = combo.suction.oil_return
    ratio = None
    if oil is not None and oil.applicable:
        main = next((x for x in oil.thresholds if abs(x.threshold_m_s - 7.62) < 1e-9), oil.thresholds[0])
        ratio = main.demand_ratio
    return ConvergenceRow(
        n, "可計算", "", combo.cycle.performance.cop, combo.liquid.dp_total_pa, combo.suction.dp_total_pa,
        combo.liquid.dp_friction_with_elbows_pa, combo.liquid.dp_elevation_pa, combo.suction.dp_friction_with_elbows_pa,
        combo.suction.dp_elevation_pa, None if combo.liquid.two_phase else combo.liquid.min_margin_k,
        None if combo.liquid.two_phase else combo.liquid.min_margin_position_m,
        max(combo.liquid.max_velocity_m_s, combo.suction.max_velocity_m_s), ratio)


def convergence_verdict(rows: list[ConvergenceRow]) -> list[tuple[str, float, float, bool]]:
    """N = 200 對 N = 400 的收斂判定（門檻為共識提案，待確認）。

參數：
    rows: 收斂列。

回傳：
    (項目, 差值, 容許, 是否通過) 清單；任一側無效時為空清單。"""
    by_n = {row.n: row for row in rows}
    a, b = by_n.get(200), by_n.get(400)
    if a is None or b is None or a.cop is None or b.cop is None:
        return []

    def rel(x: float, y: float) -> float:
        return abs(x - y) / abs(y) if abs(y) > 1e-12 else abs(x - y)

    def pa(x: float, y: float) -> tuple[float, float]:
        return abs(x - y), max(1.0, 0.0005 * abs(y))

    items = []
    thin = "細管" if a.min_sc_k is None else "液管"
    for label, x, y in ((thin + "摩擦＋彎頭（Pa）", a.friction_liquid_pa, b.friction_liquid_pa),
                        (thin + "靜壓（Pa）", a.elevation_liquid_pa, b.elevation_liquid_pa),
                        ("吸氣管摩擦＋彎頭（Pa）", a.friction_suction_pa, b.friction_suction_pa),
                        ("吸氣管靜壓（Pa）", a.elevation_suction_pa, b.elevation_suction_pa)):
        diff, tol = pa(x, y)
        items.append((label, diff, tol, diff <= tol))
    if a.min_sc_k is None or b.min_sc_k is None:
        diff, tol = pa(a.dp_liquid_pa, b.dp_liquid_pa)
        items.append(("細管總壓降（Pa，含加速）", diff, tol, diff <= tol))
    else:
        items.append(("液管最低過冷度（K）", abs(a.min_sc_k - b.min_sc_k), 0.005, abs(a.min_sc_k - b.min_sc_k) <= 0.005))
    items.append(("COP（相對）", rel(a.cop, b.cop), 1e-4, rel(a.cop, b.cop) <= 1e-4))
    items.append(("最大流速（相對）", rel(a.max_velocity_m_s, b.max_velocity_m_s), 5e-4,
                  rel(a.max_velocity_m_s, b.max_velocity_m_s) <= 5e-4))
    if a.oil_ratio is not None and b.oil_ratio is not None:
        items.append(("回油需求比例（相對）", rel(a.oil_ratio, b.oil_ratio), 5e-4, rel(a.oil_ratio, b.oil_ratio) <= 5e-4))
    return items


class ExportBlockedError(RuntimeError):
    """結果過期、不存在或組合無效時，禁止匯出。"""


class PipingServices:
    """管路設計應用服務。"""

    def __init__(self, provider: PipingPropertyProvider, props: verification.Props, cases: CaseStore,
                 writers: Writers, output_root: Path, formulas: FormulaImageService | None = None) -> None:
        """建立。

參數：
    provider: 物性服務。
    props: 形式同 ``PropsSI`` 的物性函式（只供獨立驗算）。
    cases: 案例儲存。
    writers: 匯出函式。
    output_root: 匯出根目錄。
    formulas: 公式圖服務（None 時公式一律顯示文字）。

回傳：
    無。"""
        self.formulas = formulas or FormulaImageService(None)
        self.provider = provider
        self.props = props
        self.cases = cases
        self.writers = writers
        self.output_root = output_root
        self._locked: StudyResult | None = None
        self._png_cache: OrderedDict[tuple, bytes] = OrderedDict()
        self._cache: dict[tuple, Any] = {}

    # ----- 手算鎖定案例 -----
    def locked_study(self) -> StudyResult:
        """以鎖定條件計算（快取）；與目前輸入無關。

回傳：
    StudyResult。"""
        if self._locked is None:
            self._locked = solve_study(self.provider, manual_guide.LOCKED_CONDITIONS)
        return self._locked

    # ----- 驗算與收斂（只由明確啟動的背景工作呼叫；請求在提交時凍結）-----
    def make_request(self, session: PipingDesignSession) -> VerificationRequest | None:
        """以目前最新結果與管徑凍結一份驗證請求。

參數：
    session: 研究。

回傳：
    VerificationRequest；沒有最新結果時為 None。"""
        if session.result is None or session.freshness != Freshness.FRESH:
            return None
        return VerificationRequest(session.result, session.selection.liquid_size_id, session.selection.suction_size_id,
                                   session.result_fingerprint or "")

    def verification_checks(self, request: VerificationRequest) -> list[verification.Check]:
        """對請求凍結的管徑組合做獨立驗算（結果依請求指紋快取）。

參數：
    request: 驗證請求。

回傳：
    驗算清單；組合無效時為空清單。"""
        key = ("verify", request.key)
        if key in self._cache:
            return self._cache[key]
        combo = request.result.combination(request.liquid_id, request.suction_id)
        if not isinstance(combo, ValidCombination):
            return []
        values = {
            "cop": combo.cycle.performance.cop, "liquid_dp_pa": combo.liquid.dp_total_pa,
            "suction_dp_pa": combo.suction.dp_total_pa, "liquid_friction_pa": combo.liquid.dp_friction_with_elbows_pa,
            "suction_friction_pa": combo.suction.dp_friction_with_elbows_pa,
            "mass_flow_kg_s": request.result.boundary.mass_flow_study_kg_s,
            "baseline_cop": request.result.baseline.cycle.performance.cop,
        }
        checks = verification.verify_study(self.props, request.result.conditions.to_dict(),
                                           combo.liquid.tube.inner_diameter_m, combo.suction.tube.inner_diameter_m, values)
        self._cache[key] = checks
        return checks

    def convergence(self, request: VerificationRequest,
                    should_cancel: Callable[[], None] | None = None) -> list[ConvergenceRow]:
        """分段收斂：同一凍結組合在 N = 50／100／200／400 的結果；每個 N 各自保留狀態，不因某個 N 無效丟掉整表。

參數：
    request: 驗證請求（工況、管徑都來自請求，與目前選擇無關）。
    should_cancel: 選用取消檢查。

回傳：
    依 N 排序的 ConvergenceRow。"""
        key = ("convergence", request.key)
        if key in self._cache:
            return self._cache[key]
        base = request.result.conditions
        rows: list[ConvergenceRow] = []
        for n in CONVERGENCE_COUNTS:
            if should_cancel is not None:
                should_cancel()
            conditions = replace(base, segments=n)
            model = FluidModel(self.provider, conditions.fluid, conditions.reference_state)
            boundary = solve_boundary(model, conditions)
            liquid = solve_line(model, LIQUID_ROLE, request.liquid_id, conditions, boundary, should_cancel)
            suction = solve_line(model, SUCTION_ROLE, request.suction_id, conditions, boundary, should_cancel)
            combo = combine(model, conditions, boundary, solve_baseline(model, conditions), request.liquid_id,
                            request.suction_id, liquid, suction)
            rows.append(_convergence_row(n, combo, liquid, suction))
        self._cache[key] = rows
        return rows

    # ----- 匯出 -----
    def profile_png(self, line: Any, title: str, unit_label: str = "SI", metric: str = "") -> bytes | None:
        """沿程圖 PNG（快取；鍵含曲線資料本身、管別、內徑、標題、單位與繪圖版本，容量有限）。

參數：
    line: 管路結果。
    title: 圖標題。
    unit_label: 顯示單位標記（圖軸單位不同時不共用）。
    metric: 單一指標（空字串＝壓力與流速兩軸圖）。

回傳：
    PNG bytes；產生失敗時為 None（下次會重試）。"""
        key = (line.role, line.tube.size_id, line.tube.inner_diameter_m, hash(line.profile), title, unit_label,
               metric, PLOT_VERSION)
        cached = self._png_cache.get(key)
        if cached is not None:
            self._png_cache.move_to_end(key)
            return cached
        import tempfile

        try:
            with tempfile.TemporaryDirectory() as folder:
                path = self.writers.profile_png(line, Path(folder) / "p.png", title, metric)
                data = path.read_bytes()
        except Exception:  # noqa: BLE001 — 圖表失敗不應讓整頁無法使用；不快取失敗，之後可重試
            return None
        self._png_cache[key] = data
        while len(self._png_cache) > PNG_CACHE_SIZE:
            self._png_cache.popitem(last=False)
        return data

    def chart_png(self, spec: Any) -> bytes | None:
        """比較圖 PNG（依規格內容快取；規格已含單位、數值與結果指紋，容量有限）。

參數：
    spec: ChartSpec。

回傳：
    PNG bytes；沒有繪圖器或失敗時為 None。"""
        if self.writers.chart_png is None:
            return None
        key = ("chart", spec, PLOT_VERSION)
        cached = self._png_cache.get(key)
        if cached is not None:
            self._png_cache.move_to_end(key)
            return cached
        try:
            data = self.writers.chart_png(spec)
        except Exception:  # noqa: BLE001 — 圖表失敗不應讓整頁無法使用；不快取失敗
            return None
        if data is not None:
            self._png_cache[key] = data
            while len(self._png_cache) > PNG_CACHE_SIZE:
                self._png_cache.popitem(last=False)
        return data

    def sections_png(self) -> bytes | None:
        """2～6 分同比例銅管剖面（資料來自管規表，只畫一次）。

回傳：
    PNG bytes；沒有繪圖器時為 None。"""
        if self.writers.sections_png is None:
            return None
        if "sections" not in self._cache:
            entries = [(e.label, e.outer_diameter_in * 25.4, None if e.inner_diameter_in is None else e.inner_diameter_in * 25.4)
                       for e in (catalog_entry(s) for s in SIZE_IDS)]
            self._cache["sections"] = self.writers.sections_png(entries)
        return self._cache["sections"]

    def diagram_data(self, result: StudyResult, liquid_id: str, suction_id: str):
        """P-h／T-s 圖資料（飽和線、目前案例、無管路基準；與 PNG 共用快取）。

回傳：
    (Dome, CycleDiagram, CycleDiagram)；組合無效時為 None。"""
        from . import diagrams

        combo = result.combination(liquid_id, suction_id)
        if not isinstance(combo, ValidCombination):
            return None
        conditions = result.conditions
        data_key = ("diagram-data", conditions, liquid_id, suction_id)
        if data_key not in self._cache:
            model = FluidModel(self.provider, conditions.fluid, conditions.reference_state)
            eff = conditions.isentropic_efficiency
            self._cache[data_key] = (
                self._dome(model, conditions, conditions.evaporating_temperature_k),
                diagrams.build_cycle_diagram(model, combo.cycle, "目前案例（含管路）", combo, eff, conditions.metering),
                diagrams.build_cycle_diagram(model, result.baseline.cycle, "無管路基準", None, eff, conditions.metering),
            )
        return self._cache[data_key]

    def heating_diagram_data(self, result: StudyResult, liquid_id: str, gas_id: str):
        """暖房 P-h／T-s 圖資料（飽和線與冷房共用快取）；沒有暖房或組合無效時為 None。"""
        from . import diagrams

        study, conditions = result.heating, result.conditions
        combo = None if study is None else study.combinations[(liquid_id, gas_id)]
        if not isinstance(combo, HeatingCombination):
            return None
        key = ("heating-diagram", conditions, liquid_id, gas_id)
        if key not in self._cache:
            model = FluidModel(self.provider, conditions.fluid, conditions.reference_state)
            eff = conditions.isentropic_efficiency
            try:
                self._cache[key] = (self._dome(model, conditions, study.duty.evaporating_temperature_k),
                                    diagrams.build_heating_diagram(model, combo.cycle, "暖房（含管路）", combo, eff),
                                    diagrams.build_heating_diagram(model, study.baseline, "無管路基準", None, eff))
            except (StateQueryError, RuntimeError, ValueError):
                self._cache[key] = None  # 只有圖畫不出來；數值結果照常顯示
        return self._cache[key]

    def _dome(self, model: FluidModel, conditions, evaporating_k: float):
        from . import diagrams

        lower = diagrams.lowest_saturation(model, min(233.15, evaporating_k - 20), evaporating_k)
        key = ("dome", conditions.fluid, conditions.reference_state, lower)
        if key not in self._cache:
            self._cache[key] = diagrams.build_dome(model, lower, conditions.condensing_temperature_k)
        return self._cache[key]

    def diagram_png(self, result: StudyResult, liquid_id: str, suction_id: str, kind: str, *,
                    with_baseline: bool = True, selected: str = "", zoom: str = "",
                    p_axis: tuple[float, str] = (1.0, "kPa(abs)")) -> bytes | None:
        """P-h／T-s 圖（路徑資料與飽和線各快取一次；頁籤切換與換選取點不重算物性）。

參數：
    result: 研究結果（快照）。
    liquid_id: 液管管徑 ID。
    suction_id: 吸氣管管徑 ID。
    kind: ``ph`` 或 ``ts``。
    with_baseline: 是否疊上無管路基準。
    selected: 強調的狀態編號。
    zoom: 放大的元件鍵（空字串為整個循環）。
    p_axis: (kPa 換算倍率, 壓力單位文字)，只影響刻度文字。

回傳：
    PNG bytes；組合無效或沒有繪圖器時為 None（無效循環不封閉成正常循環）。"""
        if self.writers.diagram_png is None:
            return None
        data = self.diagram_data(result, liquid_id, suction_id)
        if data is None:
            return None
        conditions = result.conditions
        dome, current, baseline = data
        key = ("diagram", conditions, liquid_id, suction_id, kind, with_baseline, selected, zoom, p_axis, PLOT_VERSION)
        if key not in self._png_cache:
            data = self.writers.diagram_png(dome, [current, baseline] if with_baseline else [current], kind, selected,
                                               zoom, p_axis[0], p_axis[1])
            if data is None:
                return None
            self._png_cache[key] = data
            while len(self._png_cache) > PNG_CACHE_SIZE:
                self._png_cache.popitem(last=False)
        return self._png_cache[key]

    def export_table(self, header: list[str], rows: list[list[str]], label: str) -> Path:
        """匯出已整理的摘要表（A/B 比較）。

參數：
    header: 欄名。
    rows: 資料列。
    label: 檔名附註。

回傳：
    檔案路徑。

引發：
    ExportBlockedError：沒有寫出器或沒有資料時。"""
        if self.writers.table_csv is None or not rows:
            raise ExportBlockedError("沒有可匯出的比較表。")
        safe = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "_" for ch in label)[:40] or "table"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        return self.writers.table_csv(header, rows, self.output_root / f"{stamp}_{safe}" / f"{safe}.csv")

    def run_sweep(self, request: Any, should_cancel: Callable[[], None] | None = None,
                  on_progress: Callable[[int, int], None] | None = None) -> Any:
        """執行敏感度掃描（背景呼叫；結果依請求指紋快取，不污染目前研究）。

參數：
    request: SweepRequest（已凍結）。
    should_cancel: 取消檢查。
    on_progress: 進度回呼。

回傳：
    SweepResult。"""
        from .sweep import run_sweep

        key = ("sweep", request.fingerprint())
        if key in self._cache:
            return self._cache[key]
        result = run_sweep(self.provider, request, should_cancel, on_progress)
        self._cache[key] = result
        return result

    def export_sweep(self, result: Any, label: str = "sweep") -> Path:
        """匯出掃描 CSV（只匯出傳入的凍結結果，與目前表單無關）。

參數：
    result: SweepResult。
    label: 檔名附註。

回傳：
    檔案路徑。

引發：
    ExportBlockedError：沒有 CSV 寫出器或結果沒有任何點時。"""
        if self.writers.sweep_csv is None or not result.points:
            raise ExportBlockedError("沒有可匯出的掃描結果。")
        safe = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "_" for ch in label)[:40] or "sweep"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        return self.writers.sweep_csv(result, self.output_root / f"{stamp}_{safe}" / "sweep.csv")

    def _save_charts(self, charts, folder):
        images = {}
        for name, data in charts:
            if not data:
                raise ExportBlockedError(f"無法產生 {name}，請確認繪圖環境。")
            images[folder / (name + ".png")] = data
        folder.mkdir(parents=True, exist_ok=True)
        for path, data in images.items():
            path.write_bytes(data)
        return list(images)

    def export_scan_charts(self, result):
        from .comparison import sweep_charts
        from .presentation import Fmt

        if result is None or not result.points:
            raise ExportBlockedError("沒有可匯出的掃描結果。")
        specs = sweep_charts(result, Fmt())
        folder = self.output_root / datetime.now().strftime("%Y%m%d_%H%M%S_%f_scan")
        return self._save_charts(((s.key, self.chart_png(s)) for s in specs), folder)

    def export(self, session: PipingDesignSession, label: str = "", *, charts_only: bool = False) -> list[Path]:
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
        if charts_only:
            result = session.result
            from .comparison import friction_chart, profile_spec
            from .presentation import Fmt, line_name

            def charts():
                for kind in ("ph", "ts"):
                    yield kind, self.diagram_png(result, liquid_id, suction_id, kind)
                for line in (combo.liquid, combo.suction):
                    skipped = ("equivalent",) if line.two_phase else ()
                    spec = friction_chart(result, line.role, Fmt())
                    yield spec.key, self.chart_png(spec)
                    for metric in ("pressure", "velocity", "margin", "temperature", "cumulative",
                                   "equivalent", "density", "reynolds", "darcy"):
                        if metric in skipped:
                            continue
                        spec = profile_spec(line, metric, line.role, Fmt())
                        name = line_name(line)
                        spec = replace(spec, title=f"{result.conditions.fluid} · {name} · {spec.title}")
                        yield spec.key, self.chart_png(spec)
            return self._save_charts(charts(), folder)
        warm = None if session.result.heating is None else session.result.heating.combinations[(liquid_id, suction_id)]
        heating = [(warm.liquid, "heating_liquid_profile.csv"), (warm.gas, "heating_gas_profile.csv")] if isinstance(
            warm, HeatingCombination) else []
        if session.charge.errors():
            raise ExportBlockedError("「冷媒存量」分頁有無效的輸入：請先更正，再匯出。")
        charge = charge_document(session.charge, session.result, liquid_id, suction_id)
        return [
            self.writers.matrix_csv(session.result, folder / "matrix.csv"),
            self.writers.profile_csv(combo.liquid, folder / "liquid_profile.csv"),
            self.writers.profile_csv(combo.suction, folder / "suction_profile.csv"),
            self.writers.result_json(session.result, liquid_id, suction_id, folder / "result.json", charge),
            self.writers.profile_png(combo.liquid, folder / "liquid_profile.png",
                                     thin_name(session.result.conditions) + "沿程壓力與流速"),
            self.writers.profile_png(combo.suction, folder / "suction_profile.png", "吸氣管沿程壓力與流速"),
            *(self.writers.profile_csv(line, folder / name) for line, name in heating),
        ]
