"""第二階段動態研究的組合根：參數合併、案例檔、服務與第一階段參考運轉點。

``scripts/run_engineering_phase2.py`` 與 Flet 動態研究頁共用，確保兩個入口的計算完全相同。
第一階段的輸入檔只讀取、不修改（顯式匯入的參數快照）。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from application.engineering.cases import CaseDocument, load_registry
from application.engineering.dynamic.build import merge_parameters
from application.engineering.dynamic.cases import CaseDef, load_cases
from application.engineering.dynamic.service import DynamicService
from application.engineering.runner import EngineeringPhase1Service
from domain.engineering.trace import CalculationTrace

from .composition import REPO_ROOT, build_service, load_inputs

PHASE2_DIR = REPO_ROOT / "examples" / "engineering_phase2"


def load_phase2_inputs(directory: Path = PHASE2_DIR) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """讀取輸入。

回傳：
    (合併後的參數文件, 案例檔, 第一階段案例文件)。合併後的參數 = 第一階段參數快照＋第二階段新增參數。"""
    phase1_params, phase1_cases = load_inputs()
    phase2 = json.loads((directory / "parameters.json").read_text(encoding="utf-8"))
    cases = json.loads((directory / "scenarios.json").read_text(encoding="utf-8"))
    return merge_parameters(phase1_params, phase2), cases, phase1_cases


def build_dynamic_service(parameters: dict[str, Any], phase1: EngineeringPhase1Service | None = None) -> tuple[DynamicService, EngineeringPhase1Service]:
    """建立動態研究服務（與第一階段共用同一個熱力狀態服務）。"""
    phase1 = phase1 or build_service()
    return DynamicService(phase1.state_service, parameters), phase1


def phase1_reference_points(phase1: EngineeringPhase1Service, phase1_cases: dict[str, Any], variant_ids: set[str]) -> dict[str, dict[str, Any]]:
    """以第一階段模型實際求出參考運轉點（C05 的變體），供 D01 一致性比對。

回傳：
    變體 ID → 第一階段運轉點數值（SI）。"""
    params, _cases = load_inputs()
    case = CaseDocument.from_dict(copy.deepcopy(phase1_cases["C05"]))
    registry = load_registry(params, case)
    out: dict[str, dict[str, Any]] = {}
    for variant in case.payload["variants"]:
        if variant["variant_id"] in variant_ids:
            result = phase1.operating_point(phase1.system_spec(case, registry, variant, CalculationTrace("REF")))
            out[variant["variant_id"]] = dict(result.values)
    return out


def load_case_definitions(document: dict[str, Any]) -> list[CaseDef]:
    """展開案例檔。"""
    return load_cases(document)


def phase2_metadata(run_id: str, parameters: dict[str, Any], case_document: dict[str, Any], command: str,
                    phase1: EngineeringPhase1Service, **extra: Any) -> dict[str, Any]:
    """第二階段執行中繼資料（命令列與頁面匯出共用）：模型版本、輸入指紋、git commit、相依版本與重現命令。"""
    from application.engineering.cases import fingerprint
    from application.engineering.dynamic.build import DYNAMIC_MODEL_VERSION

    from .composition import run_metadata

    base = run_metadata(run_id, parameters, {"cases": case_document}, command, phase1)
    base.pop("case_fingerprints", None)
    return {**base, "phase1_model_version": base["model_version"], "model_version": DYNAMIC_MODEL_VERSION,
            "input_fingerprint": fingerprint(DYNAMIC_MODEL_VERSION, parameters, case_document), **extra}


class DynamicExporter:
    """頁面的匯出動作（寫檔都在這裡；頁面只負責觸發與顯示路徑）。"""

    def __init__(self, root: Path, parameters: dict[str, Any], case_document: dict[str, Any], cases: list[CaseDef],
                 phase1: EngineeringPhase1Service) -> None:
        self.root, self.parameters, self.case_document, self.cases, self.phase1 = root, parameters, case_document, cases, phase1
        from application.engineering.cases import fingerprint
        from application.engineering.dynamic.build import DYNAMIC_MODEL_VERSION

        # 驗證矩陣與人工核對紀錄綁定的輸入指紋（模型版本＋參數＋案例檔），與命令列入口的算法相同
        self.input_fingerprint = fingerprint(DYNAMIC_MODEL_VERSION, parameters, case_document)

    def export_run(self, run: Any, comparison: Any = None) -> dict[str, str]:
        """匯出單一情境：摘要（含輸入指紋、模型版本）、完整精度時間序列（CSV＋JSON）與時間序列圖。"""
        from application.engineering.dynamic.columns import derive
        from application.engineering.dynamic.service import timeseries_csv, timeseries_document
        from application.engineering.runner import to_jsonable
        from infrastructure.engineering_reports.dynamic_figures import save_png, timeseries_png
        from infrastructure.engineering_reports.writer import atomic_write, dump_json

        from .composition import default_run_id, git_commit

        folder = self.root / "runs" / f"{default_run_id()}_{run.fingerprint[:12]}"
        folder.mkdir(parents=True, exist_ok=True)
        summary = {"schema_version": "dynamic-run-export/1.0", "git_commit": git_commit(), "scenario": run.doc, "summary": run.summary()}
        if comparison is not None:
            summary["comparison"] = {"base_id": comparison.base_id, "other_id": comparison.other_id, "comparable": comparison.comparable,
                                     "reasons": list(comparison.reasons), "rows": list(comparison.rows),
                                     "disclosures": list(comparison.disclosures)}
        atomic_write(folder / "summary.json", dump_json(to_jsonable(summary)))
        atomic_write(folder / "timeseries.csv", timeseries_csv(run))
        atomic_write(folder / "timeseries.json", dump_json(to_jsonable(timeseries_document(run))))
        out = {"folder": str(folder), "summary": str(folder / "summary.json"), "csv": str(folder / "timeseries.csv")}
        if run.result.steps >= 2:
            out["figure"] = str(save_png(timeseries_png(derive(run.result.columns), f"{run.run_id} {run.doc.get('title', '')}"),
                                         folder / "timeseries.png"))
        return out

    def export_study(self, study: Any, rows: list[Any], manual: Any, service: DynamicService,
                     progress: Any = None) -> dict[str, Any]:
        """匯出案例研究：與命令列入口相同的成果（結果、時間序列、圖表、五份報告 MD＋PDF、產物清冊）。"""
        from application.engineering.dynamic.verification import STEP_INDEX
        from infrastructure.engineering_reports.dynamic_writer import write_dynamic_run

        from .composition import default_run_id

        run_id = "ui_" + default_run_id()
        meta = phase2_metadata(run_id, self.parameters, self.case_document, "Flet 動態模擬與性能改善頁匯出（輸入見 input_snapshot.json）",
                               self.phase1, limited_duration_s=study.limited_duration_s,
                               selected_cases=[o.case.case_id for o in study.cases])
        rep = study.runs.get("D02-BASE") or next(iter(study.runs.values()), None)
        step_trace = period_trace = None
        info: dict[str, Any] = {}
        if rep is not None and rep.result.steps > STEP_INDEX:
            step_trace, _out = service.replay(rep, STEP_INDEX)
            period_trace, _m = service.metrics_trace(rep)
            info = {"scenario_id": rep.run_id, "index": STEP_INDEX, "time_s": rep.result.columns["time_s"][STEP_INDEX],
                    "dt_s": rep.result.dt_s, "method": rep.result.method, "fingerprint": rep.fingerprint}
        return write_dynamic_run(output_root=self.root, run_id=run_id, metadata=meta, parameters=self.parameters,
                                 case_document=self.case_document, cases=self.cases, study=study, rows=rows, step_trace=step_trace,
                                 step_info=info, period_trace=period_trace, manual_checks=manual, progress=progress)


def build_dynamic_session(store: Any = None, output_root: Path | None = None) -> tuple[Any, DynamicExporter]:
    """建立「動態模擬與性能改善」頁的工作區與匯出器（計算、驗證、匯出與命令列入口相同）。

回傳：
    (DynamicSession, DynamicExporter)。"""
    from application.engineering.dynamic.session import DynamicSession

    parameters, case_document, phase1_cases = load_phase2_inputs()
    service, phase1 = build_dynamic_service(parameters)
    cases = load_case_definitions(case_document)
    refs = phase1_reference_points(phase1, phase1_cases, {r for c in cases for r in c.phase1_reference.values()})
    session = DynamicSession(service, cases, store, phase1_refs=refs)
    return session, DynamicExporter(output_root or REPO_ROOT / "outputs" / "engineering_phase2", parameters, case_document, cases, phase1)
