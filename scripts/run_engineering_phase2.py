"""第二階段動態模擬與性能改善研究：可重現的完整執行入口。

用法：
    uv run python scripts/run_engineering_phase2.py [--run-id ID] [--output-root outputs/engineering_phase2]
                                                    [--cases D02,D07] [--limit-duration 秒] [--skip-sweeps] [--skip-phase1] [--no-pdf]

預設執行 D01–D12 全部情境、單參數掃描、驗證矩陣 DV01–DV18，並重跑第一階段 C01–C08 作回歸（--skip-phase1 可略過）。
輸出 ``<output-root>/<run-id>/``：input_snapshot.json、results.json、verification_results.json、step_trace.json、performance.json、
timeseries/、figures/、reports/（五份文件 MD＋PDF）、manifest.json。輸出目錄不進版控。

``--limit-duration`` 把每個情境縮短（煙霧測試用）：結果與報告會標示不是完整情境。
退出碼：0＝所有被選案例都跑完且驗證矩陣沒有未通過；1＝有案例沒跑完或驗證未通過；2＝命令列參數不合法（沒有產生任何輸出）。
"""

from __future__ import annotations

import argparse
import platform
import re
import shlex
import sys
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from Flet_ui.engineering.composition import REPO_ROOT, default_run_id, run_phase1  # noqa: E402
from Flet_ui.engineering.composition import load_inputs as load_phase1_inputs  # noqa: E402
from Flet_ui.engineering.dynamic_composition import (  # noqa: E402
    build_dynamic_service,
    load_case_definitions,
    load_phase2_inputs,
    phase1_reference_points,
    phase2_metadata,
)
from application.engineering.dynamic.study import run_study  # noqa: E402
from application.engineering.dynamic.verification import STEP_INDEX, build_dynamic_verification  # noqa: E402
from domain.engineering.dynamic.simulate import replay_step  # noqa: E402
from domain.engineering.trace import NullTrace  # noqa: E402
from infrastructure.engineering_reports.dynamic_writer import write_dynamic_run  # noqa: E402

REPRESENTATIVE = "D02-BASE"


def main(argv: list[str] | None = None) -> int:
    """執行。

參數：
    argv: 命令列參數。

回傳：
    退出碼。"""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-id", default=default_run_id())
    parser.add_argument("--output-root", type=Path, default=REPO_ROOT / "outputs" / "engineering_phase2")
    parser.add_argument("--cases", default="", help="只執行這些案例（逗號分隔，例如 D02,D07）；預設全部")
    parser.add_argument("--limit-duration", type=float, default=None, help="每個情境的模擬時間上限（秒）；煙霧測試用")
    parser.add_argument("--skip-sweeps", action="store_true", help="不執行 D12 單參數掃描")
    parser.add_argument("--skip-phase1", action="store_true", help="不重跑第一階段 C01–C08 回歸")
    parser.add_argument("--no-pdf", action="store_true")
    args = parser.parse_args(argv)
    started = time.perf_counter()
    if args.limit_duration is not None and not args.limit_duration > 0:
        parser.error("--limit-duration 必須大於 0")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", args.run_id):
        parser.error(f"--run-id 只允許英數、底線、連字號（最多 80 字）：{args.run_id!r}")
    if args.cases.strip() and not [c for c in args.cases.split(",") if c.strip()]:
        parser.error("--cases 有給但沒有任何案例 ID")
    target = args.output_root / args.run_id
    if target.exists() and any(target.iterdir()):
        # 舊檔留在目錄裡會被列入新的產物清冊：不覆寫、不混用，請換 run-id 或先移走舊目錄
        parser.error(f"輸出目錄已存在且不是空的：{target}（請換 --run-id）")
    # 重現命令不記錄輸出位置（不影響結果，且絕對路徑可能含使用者名稱）
    recorded = ["--run-id", args.run_id] + (["--cases", args.cases] if args.cases else []) + (
        ["--limit-duration", repr(args.limit_duration)] if args.limit_duration is not None else []) + [
        flag for flag, on in (("--skip-sweeps", args.skip_sweeps), ("--skip-phase1", args.skip_phase1), ("--no-pdf", args.no_pdf)) if on]
    command = "uv run python scripts/run_engineering_phase2.py " + shlex.join(recorded)
    parameters, case_document, phase1_cases = load_phase2_inputs()
    cases = load_case_definitions(case_document)
    select = [c.strip() for c in args.cases.split(",") if c.strip()] or None
    unknown = sorted(set(select or ()) - {c.case_id for c in cases})
    if unknown:
        parser.error(f"沒有這些案例：{', '.join(unknown)}（可用：{', '.join(c.case_id for c in cases)}）")
    service, phase1 = build_dynamic_service(parameters)
    refs = phase1_reference_points(phase1, phase1_cases, {r for c in cases for r in c.phase1_reference.values()})

    def progress(name: str, done: int, total: int) -> None:
        if name:
            print(f"[情境 {done + 1}/{total}] {name}", flush=True)

    tracemalloc.start()
    t0 = time.perf_counter()
    study = run_study(service, cases, select=select, phase1=refs, limit_duration_s=args.limit_duration,
                      skip_sweeps=args.skip_sweeps, progress=progress)
    study_s = time.perf_counter() - t0
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print("[驗證] DV01–DV18", flush=True)
    t0 = time.perf_counter()
    rows, _data = build_dynamic_verification(service, cases, refs)
    verification_s = time.perf_counter() - t0
    step_trace = period_trace = None
    step_info: dict = {}
    rep = study.runs.get(REPRESENTATIVE) or next(iter(study.runs.values()), None)
    trace_s = fast_step_s = None
    if rep is not None and rep.result.steps > STEP_INDEX:
        t0 = time.perf_counter()
        step_trace, _out = service.replay(rep, STEP_INDEX)
        trace_s = time.perf_counter() - t0
        # 同一個時間步、物性快取已暖的情況下各重算一次：兩者相比才是完整演算紀錄的額外成本
        t0 = time.perf_counter()
        replay_step(rep.scenario, rep.result, STEP_INDEX, service.properties, NullTrace())
        fast_step_s = time.perf_counter() - t0
        period_trace, _m = service.metrics_trace(rep)
        step_info = {"scenario_id": rep.run_id, "index": STEP_INDEX, "time_s": rep.result.columns["time_s"][STEP_INDEX],
                     "dt_s": rep.result.dt_s, "method": rep.result.method, "fingerprint": rep.fingerprint}
    phase1_summary = None
    phase1_failed = False
    if not args.skip_phase1:
        print("[第一階段回歸] C01–C08", flush=True)
        p1_params, p1_cases = load_phase1_inputs()
        t0 = time.perf_counter()
        _svc, outcomes, p1_rows, _reg = run_phase1(p1_params, p1_cases, service=phase1)
        counts = {s: sum(1 for r in p1_rows if r.status == s) for s in ("pass", "fail", "pending")}
        phase1_failed = bool(counts["fail"]) or any(o.status == "failed" for o in outcomes.values())
        phase1_summary = {"cases": {k: o.status for k, o in outcomes.items()}, "wall_time_s": time.perf_counter() - t0,
                          "verification": f"{len(p1_rows)} 列，通過 {counts['pass']}、未通過 {counts['fail']}、待驗證 {counts['pending']}"}
    metadata = phase2_metadata(args.run_id, parameters, case_document, command, phase1, limited_duration_s=args.limit_duration,
                               selected_cases=select)
    runs = list(study.runs.values())
    steps = sum(r.result.steps for r in runs)
    sim_s = sum(r.result.wall_time_s for r in runs)
    performance = {
        "hardware": {"platform": platform.platform(), "processor": platform.processor(), "python": sys.version.split()[0]},
        "study_wall_time_s": study_s, "verification_wall_time_s": verification_s, "scenarios": len(runs), "time_steps": steps,
        "simulation_wall_time_s": sim_s, "seconds_per_time_step": sim_s / steps if steps else None,
        "solver_evaluations": sum(r.result.solver_evaluations for r in runs),
        "solver_evaluations_per_step": sum(r.result.solver_evaluations for r in runs) / steps if steps else None,
        "peak_traced_memory_bytes": peak, "replay_step_full_trace_s": trace_s, "replay_step_fast_s": fast_step_s,
        "per_scenario": {r.run_id: {"steps": r.result.steps, "wall_time_s": r.result.wall_time_s,
                                    "simulated_s": r.result.valid_duration_s} for r in runs},
        "note": "耗時為這台機器上的單次量測；模擬時間與真實計算時間是兩回事。",
    }
    written = write_dynamic_run(output_root=args.output_root, run_id=args.run_id, metadata=metadata, parameters=parameters,
                                case_document=case_document, cases=cases, study=study, rows=rows, step_trace=step_trace,
                                step_info=step_info, period_trace=period_trace, performance=performance, phase1_summary=phase1_summary,
                                make_pdf=not args.no_pdf, progress=lambda m: print(f"[輸出] {m}", flush=True))
    for o in study.cases:
        print(f"{o.case.case_id} {o.status:10s} 變體 {len(o.runs):2d} 掃描點 {sum(len(s.points) for s in o.sweeps):2d} "
              f"{'；'.join(f'{k}: {v}' for k, v in o.errors.items())}")
    counts = {s: sum(1 for r in rows if r.status == s) for s in ("pass", "fail", "pending")}
    print(f"驗證矩陣：{len(rows)} 列，通過 {counts['pass']}、未通過 {counts['fail']}、待驗證 {counts['pending']}")
    if phase1_summary is not None:
        print(f"第一階段回歸：{phase1_summary['verification']}")
    for w in written["warnings"]:
        print(f"警示：{w}")
    print(f"輸出目錄：{written['run_dir']}（{time.perf_counter() - started:.1f} s；{steps} 個時間步，每步 {1000 * sim_s / max(steps, 1):.1f} ms）")
    bad = counts["fail"] or phase1_failed or any(o.status != "completed" for o in study.cases)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
