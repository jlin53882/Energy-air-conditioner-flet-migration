"""第一階段工程模型組合根：建立服務並注入既有 P-h／T-s 繪圖函式。

由 ``scripts/run_engineering_phase1.py`` 與 Flet 工程頁共用，確保兩個入口的計算完全相同。
"""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any

from application.engineering.cases import CASE_IDS, LITERATURE_KEY, fingerprint
from application.engineering.compressor_study import operating_points_from_c05, run_compressor_fit_study
from application.engineering.runner import MODEL_VERSION, CaseOutcome, EngineeringPhase1Service
from application.engineering.ua_study import run_ua_study
from application.engineering.uncertainty import run_uncertainty_study
from application.engineering.verification import build_verification, reference_state_rows
from domain.engineering.parameters import ParameterRegistry
from domain.engineering.properties import TracedPropertyProvider
from domain.psychrometrics.service import PsychrometricService
from domain.thermodynamics.state_service import ThermodynamicStateService
from domain.units.converter import CanonicalUnitConverter
from infrastructure.psychrometrics.legacy_model_adapter import LegacyPsychrometricModelAdapter

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = REPO_ROOT / "examples" / "engineering_phase1"
DEPENDENCIES = ("CoolProp", "numpy", "scipy", "sympy", "matplotlib", "reportlab", "flet")


def build_service() -> EngineeringPhase1Service:
    """建立 application service。

回傳：
    EngineeringPhase1Service。"""
    return EngineeringPhase1Service(ThermodynamicStateService(CanonicalUnitConverter()),
                                    PsychrometricService(LegacyPsychrometricModelAdapter()))


def cycle_diagram(fluid: str, diagram: str, points: list[dict[str, Any]], reference_state: str) -> Any:
    """以專案既有的熱力圖函式繪製循環（回傳 matplotlib Figure）。

參數：
    fluid: 流體。
    diagram: "P-h" 或 "T-s"。
    points: 狀態點（input_type P-h）。
    reference_state: 參考基準。

回傳：
    Figure。"""
    from Flet_ui.ui_components.unit.thermo_draw.coolprop_utils import generate_thermo_diagram
    from Flet_ui.ui_components.unit.UnitConverter import UnitConverter
    from infrastructure.engineering_reports.figures import configure_fonts

    configure_fonts()  # coolprop_utils 匯入時會把字型清單設成不含 Linux CJK 字型的清單
    return generate_thermo_diagram(fluid=fluid, diagram=diagram, state_points_si=points, unit_converter=UnitConverter(),
                                   connect_points=True, input_mode="Cycle", ref_state=reference_state, target_P_unit="MPa")


def load_inputs(directory: Path = EXAMPLES_DIR) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """讀取全域參數與案例文件。

參數：
    directory: 案例目錄。

回傳：
    (全域參數, 案例 ID → 案例文件)。"""
    params = json.loads((directory / "parameters.json").read_text(encoding="utf-8"))
    literature = directory / "literature" / "assumptions.json"
    if literature.is_file():  # 文獻與工程假設：與參數同一份文件，存檔、匯出、報告共用
        params[LITERATURE_KEY] = json.loads(literature.read_text(encoding="utf-8"))
    cases = {}
    for cid in CASE_IDS:
        path = directory / f"{cid}.json"
        if path.is_file():
            cases[cid] = json.loads(path.read_text(encoding="utf-8"))
    return params, cases


LITERATURE_DIR = EXAMPLES_DIR / "literature"
STUDY_FILES = {"fit": LITERATURE_DIR / "ornl_arep11_table_a1.json", "external": LITERATURE_DIR / "ornl_tm2013_414_table_a1.json",
               "property_table": LITERATURE_DIR / "arkema_r410a_saturation_si.json",
               "condenser_design": EXAMPLES_DIR / "historical" / "condenser_design_point.json"}


def load_study_inputs() -> dict[str, Any]:
    """讀取研究輔助資料（文獻轉錄表、物性表、歷史設計點）；缺檔的項目為 None。

回傳：
    dict。"""
    return {k: json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None for k, p in STUDY_FILES.items()}


def run_engineering_studies(service: EngineeringPhase1Service, params: dict[str, Any], c05_results: Any,
                            inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    """壓縮機類比效率擬合與 UA 研究（不改變任何案例結果）。

參數：
    service: 服務（物性查詢）。
    params: 全域參數。
    c05_results: C05 結果（評估擬合式於各共同運轉點；None 時只做擬合）。
    inputs: ``load_study_inputs`` 結果（None 時讀檔）。

回傳：
    {"compressor_fit": ..., "ua": ...}；資料缺檔的研究為 None。"""
    inputs = inputs if inputs is not None else load_study_inputs()
    reg = ParameterRegistry.from_dict(params)
    state = service.state_service
    out: dict[str, Any] = {"compressor_fit": None, "ua": None}
    if inputs.get("fit") and inputs.get("external"):
        fixed = {k: reg.optional(pid) for k, pid in (("eta_is", "P.CMP.ETA_IS_DEMO"), ("eta_v", "P.CMP.ETA_V_DEMO"),
                                                     ("eta_em", "P.CMP.ETA_EM_DEMO"))}
        out["compressor_fit"] = run_compressor_fit_study({"fit": inputs["fit"], "external": inputs["external"]},
                                                         lambda f, k: state.calculate_state_si(f, k, "DEF"),
                                                         operating_points_from_c05(c05_results), fixed)
    design = inputs.get("condenser_design")
    if design:
        cp = reg.value("P.W.CP")  # 與案例相同的水比熱參數（IAPWS-95 範圍見假設紀錄）
        out["ua"] = run_ua_study(design, cp, {"condenser_ua_w_k": reg.value("P.COND.UA"), "condenser_flow_kg_s": reg.value("P.HW.FLOW_RATED"),
                                              "evaporator_ua_w_k": reg.value("P.EVAP.UA"), "evaporator_flow_kg_s": reg.value("P.CW.FLOW_60HZ")})
    return out


def git_commit() -> str:
    """目前 commit（工作樹有未提交變更時加註 dirty）。

回傳：
    字串。"""
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "domain", "application", "infrastructure", "examples", "Flet_ui", "scripts"],
                               cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()
        return head + ("（工作樹有未提交變更）" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "未知（非 git 工作樹）"


def run_metadata(run_id: str, params: dict[str, Any], cases: dict[str, Any], command: str, service: EngineeringPhase1Service) -> dict[str, Any]:
    """執行中繼資料。

參數：
    run_id: 執行 ID。
    params: 全域參數。
    cases: 案例。
    command: 重現命令。
    service: 服務。

回傳：
    dict。"""
    versions = {}
    for dist in DEPENDENCIES:
        try:
            versions[dist] = importlib_metadata.version(dist)
        except importlib_metadata.PackageNotFoundError:
            versions[dist] = "未安裝"
    return {
        "run_id": run_id, "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "git_commit": git_commit(),
        "model_version": MODEL_VERSION, "python": sys.version.split()[0], "platform": platform.platform(),
        "dependencies": versions, "property_engine": TracedPropertyProvider(service.state_service).engine,
        "input_fingerprint": fingerprint(params, {k: cases[k] for k in sorted(cases)}),
        "case_fingerprints": {k: fingerprint(params, v) for k, v in cases.items()}, "command": command,
    }


def run_phase1(params: dict[str, Any], cases: dict[str, Any], *, service: EngineeringPhase1Service | None = None,
               progress: Callable[[str], None] | None = None, cancelled: Callable[[], bool] | None = None
               ) -> tuple[EngineeringPhase1Service, dict[str, CaseOutcome], list[Any], ParameterRegistry]:
    """執行全部案例與驗證矩陣。

參數：
    params: 全域參數。
    cases: 案例。
    service: 服務（None 時建立）。
    progress: 進度。
    cancelled: 取消查詢。

回傳：
    (服務, 案例結果, 驗證列, 全域 registry)。"""
    service = service or build_service()
    outcomes = service.run_all(params, cases, progress=progress, cancelled=cancelled)
    fluid = next((c["settings"]["fluid"] for c in cases.values()), "R410A")
    rows = build_verification(outcomes, reference_state_rows(service.state_service, fluid, load_study_inputs().get("property_table")))
    return service, outcomes, rows, ParameterRegistry.from_dict(params)


def default_run_id() -> str:
    """時間戳 run_id。

回傳：
    字串。"""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")



def build_session(store: Any = None, output_root: Path | None = None) -> Any:
    """建立工程建模與驗證頁的共用工程案例（執行、驗證、圖表與匯出皆與命令列入口相同）。

參數：
    store: JSON 文件存取（存檔／載入用）。
    output_root: 匯出根目錄（預設 outputs/engineering_phase1）。

回傳：
    EngineeringSession。"""
    from application.engineering.exploration import scan_csv
    from application.engineering.session import EngineeringSession
    from infrastructure.engineering_reports.figures import FIGURES, render_figure, scan_png
    from .formula_service import formula_service
    from application.engineering.formula_image import DEFAULT_STYLE
    from infrastructure.engineering_reports.comparison_report import write_comparison
    from infrastructure.engineering_reports.writer import write_run

    service = build_service()
    root = output_root or REPO_ROOT / "outputs" / "engineering_phase1"
    params, cases = load_inputs()
    reference_rows: dict[str, list[Any]] = {}
    study_inputs = load_study_inputs()

    def run(p, c, case_ids, previous, progress, cancelled):
        return service.run_cases(p, c, case_ids, previous, progress=progress, cancelled=cancelled)

    def verify(outcomes, current_cases):
        # V01 只依冷媒：每種冷媒計算一次（載入其他冷媒的案例時重新計算，不沿用舊冷媒的列）
        fluid = next((c["settings"]["fluid"] for c in current_cases.values()), "R410A")
        if fluid not in reference_rows:
            reference_rows[fluid] = reference_state_rows(service.state_service, fluid, study_inputs.get("property_table"))
        return build_verification(outcomes, list(reference_rows[fluid]))

    def export(p, c, outcomes, rows, manual, progress, row_fingerprint, uncertainty=None):
        run_id = "ui_" + default_run_id()
        meta = run_metadata(run_id, p, c, "Flet 工程頁匯出（輸入見 input_snapshot.json）", service)
        return write_run(output_root=root, run_id=run_id, metadata=meta, input_snapshot={"parameters": p, "cases": c},
                         outcomes=outcomes, verification=rows, registry=ParameterRegistry.from_dict(p),
                         cycle_diagram=cycle_diagram, progress=progress, manual_checks=manual, row_fingerprint=row_fingerprint,
                         literature=p.get(LITERATURE_KEY), uncertainty=uncertainty,
                         studies=run_engineering_studies(service, p, outcomes["C05"].results if "C05" in outcomes else None, study_inputs))

    def studies(p, c05_results):
        return run_engineering_studies(service, p, c05_results, study_inputs)

    def uncertainty(p, c, progress, cancelled):
        return run_uncertainty_study(service.run_cases, p, c, progress=progress, cancelled=cancelled)

    def figure(name, outcomes):
        return render_figure(name, outcomes, cycle_diagram)

    session = EngineeringSession(params, cases, run, verify, export, store, figure_fn=figure, uncertainty_fn=uncertainty,
                                 figure_deps={k: v[1] for k, v in FIGURES.items()}, formula_image_fn=lambda latex: formula_service().image(latex, DEFAULT_STYLE),
                                 studies_fn=studies)
    session.model_version = MODEL_VERSION  # 比較基準相容性檢查用
    session.comparison_export_fn = lambda cmp: write_comparison(cmp, root)
    def export_scan(scan):
        folder = root / "scans"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"scan_{scan['parameter_id']}_{default_run_id()}.csv"
        path.write_text(scan_csv(scan), encoding="utf-8-sig")  # BOM：Excel 直接開啟中文不亂碼
        return {"csv": str(path)}

    session.scan_export_fn = export_scan
    session.scan_figure_fn = scan_png
    session.load_preferences()  # 顯示模式偏好（基礎解讀／完整工程）
    return session
