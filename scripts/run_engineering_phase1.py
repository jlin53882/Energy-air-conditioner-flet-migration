"""第一階段工程模型：可重現的完整執行入口（C01–C08、驗證矩陣、不確定參數敏感度、圖表、五份報告）。

用法：
    uv run python scripts/run_engineering_phase1.py [--run-id ID] [--output-root outputs/engineering_phase1] [--no-pdf] [--skip-uncertainty]
                                                    [--reference-copy docs/engineering_phase1/reference_run]

輸出 ``<output-root>/<run-id>/``：input_snapshot.json、results.json、calculation_trace.json、verification_results.json、
sensitivity.csv、tank_response.csv、uncertainty_study.json（--skip-uncertainty 時不產生）、literature_assumptions.json、figures/、reports/（MD + PDF）。退出碼：0 全部案例成功或部分結果；1 有案例失敗。
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from Flet_ui.engineering.composition import (  # noqa: E402
    REPO_ROOT,
    cycle_diagram,
    default_run_id,
    load_inputs,
    run_engineering_studies,
    run_metadata,
    run_phase1,
)
from application.engineering.cases import LITERATURE_KEY  # noqa: E402
from application.engineering.uncertainty import run_uncertainty_study  # noqa: E402
from infrastructure.engineering_reports.writer import write_run  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    """執行。

參數：
    argv: 命令列參數。

回傳：
    退出碼。"""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-id", default=default_run_id())
    parser.add_argument("--output-root", type=Path, default=REPO_ROOT / "outputs" / "engineering_phase1")
    parser.add_argument("--no-pdf", action="store_true")
    parser.add_argument("--skip-uncertainty", action="store_true", help="不執行不確定參數敏感度（約 30–60 秒）")
    parser.add_argument("--reference-copy", type=Path, default=None, help="另複製一份成果到此目錄（參考執行入庫用）")
    args = parser.parse_args(argv)
    start = time.perf_counter()
    params, cases = load_inputs()
    command = "uv run python scripts/run_engineering_phase1.py " + " ".join(argv if argv is not None else sys.argv[1:])
    service, outcomes, rows, registry = run_phase1(params, cases, progress=lambda c: print(f"[案例] {c}", flush=True))
    metadata = run_metadata(args.run_id, params, cases, command.strip(), service)
    study = None
    if not args.skip_uncertainty:
        study = run_uncertainty_study(service.run_cases, params, cases, progress=lambda m: print(f"[不確定參數] {m}", flush=True))
    studies = run_engineering_studies(service, params, outcomes["C05"].results if "C05" in outcomes else None)
    written = write_run(output_root=args.output_root, run_id=args.run_id, metadata=metadata,
                        input_snapshot={"parameters": params, "cases": cases}, outcomes=outcomes, verification=rows,
                        registry=registry, cycle_diagram=cycle_diagram, make_pdf=not args.no_pdf,
                        progress=lambda m: print(f"[輸出] {m}", flush=True), literature=params.get(LITERATURE_KEY), uncertainty=study,
                        studies=studies)
    for cid, o in outcomes.items():
        print(f"{cid} {o.status:8s} 步驟 {len(o.trace.steps):5d} 警示 {len(o.warnings):3d} {o.error or ''}")
    passed = sum(1 for r in rows if r.status == "pass")
    failed = sum(1 for r in rows if r.status == "fail")
    pending = sum(1 for r in rows if r.status == "pending")
    print(f"驗證矩陣：{len(rows)} 列，通過 {passed}、未通過 {failed}、待驗證 {pending}")
    for w in written["warnings"]:
        print(f"警示：{w}")
    print(f"輸出目錄：{written['run_dir']}（{time.perf_counter() - start:.1f} s）")
    if args.reference_copy is not None:
        dest = args.reference_copy.resolve()
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(written["run_dir"], dest, ignore=shutil.ignore_patterns(".formula_cache", "*.tmp"))
        print(f"參考執行已複製到：{dest}")
    return 1 if any(o.status == "failed" for o in outcomes.values()) or failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
