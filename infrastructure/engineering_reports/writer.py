"""第一階段執行結果寫出：輸入快照、結果、Trace、驗證、CSV、圖表與五份報告（MD + PDF）。

所有檔案寫在 ``<output_root>/<run_id>/`` 之內；run_id 只允許英數、底線與連字號，並檢查解析後路徑
仍位於輸出根目錄（避免路徑穿越）。寫入採「暫存檔 → 置換」以免中斷時留下半份檔案。
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from application.engineering.runner import to_jsonable
from application.engineering.verification import VERIFICATION_SCHEMA_VERSION, ManualCheckBook, matrix_summary

from .figures import CycleDiagram, build_figures, compressor_fit_png, uncertainty_png
from .literature_report import literature_report
from .markdown import DOCUMENTS as BASE_DOCUMENTS
from .markdown import ReportContext
from .pdf import markdown_to_pdf

RESULT_SCHEMA_VERSION = "engineering-results/1.0"
_RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
DOCUMENTS = {**BASE_DOCUMENTS, "05_文獻依據與工程假設": ("文獻依據與工程假設", literature_report)}


class OutputPathError(ValueError):
    """輸出路徑不安全。"""


def run_directory(output_root: Path, run_id: str) -> Path:
    """建立並回傳安全的執行輸出目錄。

參數：
    output_root: 輸出根目錄。
    run_id: 執行 ID。

回傳：
    目錄。

引發：
    OutputPathError：run_id 不合法或路徑逃出根目錄時。"""
    if not _RUN_ID.match(run_id):
        raise OutputPathError(f"run_id 只允許英數、底線、連字號：{run_id!r}")
    root = output_root.resolve()
    path = (root / run_id).resolve()
    if root not in path.parents:
        raise OutputPathError("輸出路徑逃出輸出根目錄")
    path.mkdir(parents=True, exist_ok=True)
    return path


def atomic_write(path: Path, data: str | bytes) -> None:
    """原子寫入。

參數：
    path: 目標。
    data: 內容。

回傳：
    無。"""
    tmp = path.with_name(path.name + ".tmp")
    if isinstance(data, str):
        tmp.write_text(data, encoding="utf-8")
    else:
        tmp.write_bytes(data)
    os.replace(tmp, path)


def dump_json(payload: Any) -> str:
    """JSON（NaN 已轉 None；拒絕非有限值）。

參數：
    payload: 資料。

回傳：
    字串。"""
    return json.dumps(to_jsonable(payload), ensure_ascii=False, indent=1, allow_nan=False)


def normalize_text(text: str) -> str:
    """去除行尾空白並以單一換行結尾（入庫的參考執行須通過 ``git diff --check``）。

參數：
    text: 文字。

回傳：
    正規化後的文字。"""
    return "\n".join(line.rstrip() for line in text.splitlines()).rstrip("\n") + "\n"


def sensitivity_csv(outcomes: Mapping[str, Any]) -> str:
    """敏感度點 CSV。"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["mode", "variable", "value", "success", "reason", "metric", "metric_value"])
    c07 = outcomes.get("C07")
    for key in ("operating_point", "design_point"):
        res = c07.raw.get(key) if c07 is not None else None
        if res is None:
            continue
        w.writerows([res.mode, "base", "", True, "", m, v] for m, v in res.base_metrics.items())
        for p in res.points:
            if not p.metrics:
                w.writerow([res.mode, p.variable, p.value, p.success, p.reason, "", ""])
            for m, v in p.metrics.items():
                w.writerow([res.mode, p.variable, p.value, p.success, p.reason, m, v])
    return buf.getvalue()


def tank_csv(outcomes: Mapping[str, Any]) -> str:
    """水桶時間序列 CSV。"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["series", "time_s", "temperature_c", "analytic_c"])
    c06 = outcomes.get("C06")
    for key in ("demo", "from_operating_point"):
        resp = c06.raw.get(key) if c06 is not None else None
        if resp is None:
            continue
        w.writerows([key, s.time_s, s.temperature_k - 273.15, s.analytic_k - 273.15] for s in resp.series)
    return buf.getvalue()


def write_run(*, output_root: Path, run_id: str, metadata: Mapping[str, Any], input_snapshot: Mapping[str, Any],
              outcomes: Mapping[str, Any], verification: list[Any], registry: Any, cycle_diagram: CycleDiagram | None,
              make_pdf: bool = True, progress: Callable[[str], None] | None = None,
              manual_checks: ManualCheckBook | None = None,
              row_fingerprint: Callable[[Any], str] | None = None,
              literature: Mapping[str, Any] | None = None, uncertainty: Mapping[str, Any] | None = None,
              studies: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """寫出一次執行的全部成果。

參數：
    output_root: 輸出根目錄。
    run_id: 執行 ID。
    metadata: 執行中繼資料。
    input_snapshot: 全部輸入（全域參數＋案例文件）。
    outcomes: 案例結果。
    verification: 驗證列。
    registry: 全域參數 registry（報告參數表）。
    cycle_diagram: 注入的熱力圖函式。
    make_pdf: 是否產生 PDF。
    progress: 進度回呼。
    manual_checks: 人工核對紀錄。
    row_fingerprint: 驗證列 → 人工核對綁定的指紋（UI 工作階段提供；None 時用整體輸入指紋）。
    literature: 文獻與工程假設文件（None 時第五份報告註明無資料）。
    uncertainty: 不確定參數敏感度結果（None 時第五份報告註明未執行）。
    studies: 研究輔助結果（壓縮機類比效率擬合、UA 反推；None 時第五份報告註明未執行）。

回傳：
    寫出摘要（路徑、PDF 統計、警示）。"""
    say = progress or (lambda _m: None)
    run_dir = run_directory(output_root, run_id)
    fig_dir = run_dir / "figures"
    rep_dir = run_dir / "reports"
    fig_dir.mkdir(exist_ok=True)
    rep_dir.mkdir(exist_ok=True)
    summary = matrix_summary(verification)
    say("寫出 JSON／CSV")
    atomic_write(run_dir / "input_snapshot.json", dump_json({"metadata": metadata, "inputs": input_snapshot}))
    atomic_write(run_dir / "results.json", dump_json({
        "schema_version": RESULT_SCHEMA_VERSION, "metadata": metadata,
        "cases": {k: o.summary() for k, o in outcomes.items()}}))
    atomic_write(run_dir / "calculation_trace.json", dump_json({k: o.trace.to_dict() for k, o in outcomes.items()}))
    book = manual_checks or ManualCheckBook()
    fp = metadata.get("input_fingerprint", "")
    row_fp = row_fingerprint or (lambda _r: fp)
    atomic_write(run_dir / "verification_results.json", dump_json({
        "schema_version": VERIFICATION_SCHEMA_VERSION, "metadata": metadata, "summary": summary,
        "rows": [{**to_jsonable(r), "manual_check": book.status_for(r, row_fp(r))} for r in verification]}))
    atomic_write(run_dir / "sensitivity.csv", sensitivity_csv(outcomes))
    atomic_write(run_dir / "tank_response.csv", tank_csv(outcomes))
    say("產生圖表")
    figs, fig_warnings = build_figures(outcomes, fig_dir, cycle_diagram)
    if uncertainty:
        atomic_write(run_dir / "uncertainty_study.json", dump_json(uncertainty))
        try:
            png = uncertainty_png(uncertainty)
        except Exception as exc:  # noqa: BLE001 - 圖表失敗不可中斷報告，但必須揭露
            fig_warnings.append(f"不確定參數敏感度圖產生失敗：{type(exc).__name__}: {exc}")
            png = None
        if png is not None:
            tmp = fig_dir / "uncertainty.png.tmp"
            tmp.write_bytes(png)
            os.replace(tmp, fig_dir / "uncertainty.png")
            figs["uncertainty"] = fig_dir / "uncertainty.png"
    if studies:
        atomic_write(run_dir / "engineering_studies.json", dump_json(studies))
        if studies.get("compressor_fit"):
            try:
                png = compressor_fit_png(studies["compressor_fit"])
            except Exception as exc:  # noqa: BLE001 - 圖表失敗不可中斷報告，但必須揭露
                fig_warnings.append(f"壓縮機擬合圖產生失敗：{type(exc).__name__}: {exc}")
                png = None
            if png is not None:
                (fig_dir / "compressor_fit.png.tmp").write_bytes(png)
                os.replace(fig_dir / "compressor_fit.png.tmp", fig_dir / "compressor_fit.png")
                figs["compressor_fit"] = fig_dir / "compressor_fit.png"
    if literature:
        atomic_write(run_dir / "literature_assumptions.json", dump_json(literature))
    ctx = ReportContext(outcomes, verification, summary, registry, metadata,
                        {k: os.path.relpath(p, rep_dir) for k, p in figs.items()}, fig_warnings, literature, uncertainty,
                        input_snapshot.get("cases"), studies, lambda r: book.status_for(r, row_fp(r)))
    written: dict[str, Any] = {"run_dir": str(run_dir), "figures": {k: str(p) for k, p in figs.items()}, "reports": {},
                               "warnings": list(fig_warnings), "pdf_stats": {}}
    for stem, (title, builder) in DOCUMENTS.items():
        say(f"報告：{title}")
        md = normalize_text(builder(ctx))
        md_path = rep_dir / f"{stem}.md"
        atomic_write(md_path, md)
        written["reports"][stem] = {"markdown": str(md_path)}
        if make_pdf:
            pdf_path = rep_dir / f"{stem}.pdf"
            tmp = pdf_path.with_name(pdf_path.name + ".tmp")
            stats = markdown_to_pdf(md, tmp, base_dir=rep_dir, title=title, work_dir=run_dir / ".formula_cache",
                                    landscape_mode=stem.startswith("03"))
            os.replace(tmp, pdf_path)
            written["reports"][stem]["pdf"] = str(pdf_path)
            written["pdf_stats"][stem] = stats
    atomic_write(run_dir / "run_summary.json", dump_json(written))
    return written
