"""寫出第二階段一次執行的全部成果：輸入快照、結果、驗證矩陣、時間序列、圖表、五份報告與產物清冊。

輸出目錄（預設 ``outputs/engineering_phase2/<run-id>/``，不進版控）：

    input_snapshot.json       合併後的參數、案例檔與執行中繼資料
    results.json              每個情境的摘要（完整精度）、比較、掃描與敏感度排序
    verification_results.json 驗證矩陣 DV01–DV18（含人工核對狀態）
    step_trace.json           代表時間步與整段指標的完整演算紀錄
    timeseries/<情境>.csv|json 完整精度時間序列（單位列、缺值語意、指紋）
    figures/                  圖表
    reports/                  五份文件（Markdown＋PDF）
    manifest.json             產物清冊（路徑、大小、SHA-256）與輸入指紋
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from application.engineering.dynamic.cases import CaseDef
from application.engineering.dynamic.columns import derive
from application.engineering.dynamic.service import timeseries_csv, timeseries_document
from application.engineering.dynamic.study import StudyOutcome, run_metric, sensitivity_ranking
from application.engineering.runner import to_jsonable
from application.engineering.verification import ManualCheckBook, matrix_summary
from domain.engineering.trace import CalculationTrace

from .dynamic_figures import comparison_png, save_png, sensitivity_png, timeseries_png
from .dynamic_reports import DOCUMENTS, DynamicReportContext
from .pdf import markdown_to_pdf
from .writer import atomic_write, dump_json, normalize_text, run_directory

RESULT_SCHEMA_VERSION = "engineering-dynamic-results/1.0"
VERIFICATION_SCHEMA_VERSION = "engineering-dynamic-verification/1.0"
MANIFEST_SCHEMA_VERSION = "engineering-dynamic-manifest/1.0"
TIMESERIES_FIGURES = ("D02-BASE", "D03-HW", "D04-DUAL", "D08-VFD5060", "D08-VFD3060")


def _comparison_dict(cmp: Any) -> dict[str, Any]:
    return {"base_id": cmp.base_id, "other_id": cmp.other_id, "comparable": cmp.comparable, "reasons": list(cmp.reasons),
            "rows": list(cmp.rows), "disclosures": list(cmp.disclosures)}


def study_document(study: StudyOutcome, metadata: Mapping[str, Any]) -> dict[str, Any]:
    """整個研究的結果文件（JSON；完整精度）。"""
    cases = {}
    for o in study.cases:
        base = study.runs.get(o.case.baseline) if o.case.baseline else None
        cases[o.case.case_id] = {
            "title": o.case.title, "purpose": o.case.purpose, "kind": o.case.kind, "status": o.status, "baseline": o.case.baseline,
            "variants": list(o.case.variant_ids), "exploratory": sorted(o.case.exploratory), "errors": dict(o.errors),
            "not_applicable": list(o.case.not_applicable), "consistency": list(o.consistency),
            "comparisons": [_comparison_dict(c) for c in o.comparisons],
            "sweeps": [{"target": s.target, "name": s.name, "unit": s.unit, "basis": s.basis, "base_value": s.base_value,
                        "points": [{"value": p.value, "error": p.error, "summary": None if p.run is None else p.run.summary()}
                                   for p in s.points]} for s in o.sweeps],
            "sensitivity_ranking": sensitivity_ranking(base, o.sweeps) if (base is not None and o.sweeps) else [],
        }
    return {"schema_version": RESULT_SCHEMA_VERSION, "metadata": dict(metadata), "limited_duration_s": study.limited_duration_s,
            "cancelled": study.cancelled, "cases": cases, "runs": {vid: run.summary() for vid, run in study.runs.items()}}


def write_dynamic_run(*, output_root: Path, run_id: str, metadata: Mapping[str, Any], parameters: Mapping[str, Any],
                      case_document: Mapping[str, Any], cases: Sequence[CaseDef], study: StudyOutcome, rows: Sequence[Any],
                      step_trace: CalculationTrace | None = None, step_info: Mapping[str, Any] | None = None,
                      period_trace: CalculationTrace | None = None, performance: Mapping[str, Any] | None = None,
                      phase1_summary: Mapping[str, Any] | None = None, manual_checks: ManualCheckBook | None = None,
                      make_pdf: bool = True, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """寫出成果。

參數：
    output_root: 輸出根目錄。
    run_id: 執行 ID（英數、底線、連字號）。
    metadata: 執行中繼資料（含輸入指紋、模型版本、重現命令）。
    parameters、case_document: 輸入快照。
    cases、study: 案例定義與執行結果。
    rows: 驗證列。
    step_trace、step_info、period_trace: 代表時間步與整段指標的完整演算。
    performance: 效能量測（每情境耗時、每步成本等）。
    phase1_summary: 第一階段回歸結果摘要（有執行時）。
    manual_checks: 人工核對紀錄（None＝全部未核對）。
    make_pdf: 是否產生 PDF。
    progress: 進度回呼。

回傳：
    寫出摘要（路徑、PDF 統計、警示）。"""
    say = progress or (lambda _m: None)
    run_dir = run_directory(output_root, run_id)
    fig_dir, rep_dir, ts_dir = run_dir / "figures", run_dir / "reports", run_dir / "timeseries"
    for d in (fig_dir, rep_dir, ts_dir):
        d.mkdir(exist_ok=True)
    rows = list(rows)
    summary = matrix_summary(rows)
    book = manual_checks or ManualCheckBook()
    fp = str(metadata.get("input_fingerprint", ""))
    warnings: list[str] = []
    say("寫出 JSON／CSV")
    atomic_write(run_dir / "input_snapshot.json", dump_json({"metadata": metadata, "parameters": parameters, "cases": case_document}))
    atomic_write(run_dir / "results.json", dump_json(to_jsonable(study_document(study, metadata))))
    atomic_write(run_dir / "verification_results.json", dump_json({
        "schema_version": VERIFICATION_SCHEMA_VERSION, "metadata": metadata, "summary": summary,
        "rows": [{**to_jsonable(r), "manual_check": book.status_for(r, fp)} for r in rows]}))
    atomic_write(run_dir / "step_trace.json", dump_json({
        "step_info": dict(step_info or {}), "step": None if step_trace is None else step_trace.to_dict(),
        "period": None if period_trace is None else period_trace.to_dict()}))
    if performance:
        atomic_write(run_dir / "performance.json", dump_json(to_jsonable(dict(performance))))
    for vid, run in study.runs.items():
        atomic_write(ts_dir / f"{vid}.csv", timeseries_csv(run))
        atomic_write(ts_dir / f"{vid}.json", dump_json(to_jsonable(timeseries_document(run))))
    say("產生圖表")
    figs: dict[str, Path] = {}

    def draw(key: str, make: Callable[[], bytes | None]) -> None:
        try:
            png = make()
        except Exception as exc:  # noqa: BLE001 - 圖表失敗不可中斷報告，但必須揭露
            warnings.append(f"圖 {key} 產生失敗：{type(exc).__name__}: {exc}")
            return
        if png is not None:
            figs[key] = save_png(png, fig_dir / f"{key}.png")

    for vid in TIMESERIES_FIGURES:
        run = study.runs.get(vid)
        if run is not None and run.result.steps >= 2:
            draw(f"ts_{vid}", lambda run=run, vid=vid: timeseries_png(derive(run.result.columns), f"{vid} {run.doc.get('title', '')}"))
    for o in study.cases:
        base = study.runs.get(o.case.baseline) if o.case.baseline else None
        if base is not None and o.comparisons:
            ids = [o.case.baseline, *[c.other_id for c in o.comparisons]]
            members = [study.runs[i] for i in ids]
            draw(f"cmp_{o.case.case_id}", lambda o=o, ids=ids, members=members: comparison_png(
                f"{o.case.case_id} {o.case.title}", ids, [run_metric(r, "known_electric_kwh") for r in members],
                [run_metric(r, "cooling_kwh") for r in members], [run_metric(r, "cop_system_cooling") for r in members],
                [False, *[not c.comparable for c in o.comparisons]]))
        if base is not None and o.sweeps:
            draw("sensitivity", lambda o=o, base=base: sensitivity_png(sensitivity_ranking(base, o.sweeps)))
    ctx = DynamicReportContext(metadata, study, cases, rows, summary, parameters, step_trace, dict(step_info or {}), period_trace,
                               {k: os.path.relpath(p, rep_dir).replace(os.sep, "/") for k, p in figs.items()}, dict(performance or {}),
                               lambda r: book.status_for(r, fp), phase1_summary)
    written: dict[str, Any] = {"run_dir": str(run_dir), "figures": {k: str(p) for k, p in figs.items()}, "reports": {},
                               "warnings": warnings, "pdf_stats": {}}
    for stem, (title, builder) in DOCUMENTS.items():
        say(f"報告：{title}")
        md = normalize_text(builder(ctx))
        md_path = rep_dir / f"{stem}.md"
        atomic_write(md_path, md)
        written["reports"][stem] = {"markdown": str(md_path)}
        if make_pdf:
            pdf_path = rep_dir / f"{stem}.pdf"
            tmp = pdf_path.with_name(pdf_path.name + ".tmp")
            stats = markdown_to_pdf(md, tmp, base_dir=rep_dir, title=f"{title}（第二階段）", work_dir=run_dir / ".formula_cache",
                                    landscape_mode=stem[:2] in ("03", "04", "05"))
            os.replace(tmp, pdf_path)
            written["reports"][stem]["pdf"] = str(pdf_path)
            written["pdf_stats"][stem] = stats
            if stats.get("unrenderable_chars"):
                warnings.append(f"{stem}.pdf 有 {stats['unrenderable_chars']} 個字元在 PDF 字型中沒有字形（已以替代符號顯示）")
    say("產物清冊")
    files = []
    for path in sorted(p for p in run_dir.rglob("*") if p.is_file() and ".formula_cache" not in p.parts and p.name != "manifest.json"):
        files.append({"path": path.relative_to(run_dir).as_posix(), "bytes": path.stat().st_size,
                      "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    atomic_write(run_dir / "manifest.json", dump_json({
        "schema_version": MANIFEST_SCHEMA_VERSION, "metadata": metadata, "verification_summary": summary,
        "scenario_fingerprints": {vid: run.fingerprint for vid, run in study.runs.items()},
        "case_status": {o.case.case_id: o.status for o in study.cases}, "warnings": warnings, "pdf_stats": written["pdf_stats"],
        "files": files}))
    written["manifest"] = str(run_dir / "manifest.json")
    return written
