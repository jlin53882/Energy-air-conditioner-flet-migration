"""工程建模與驗證頁：無頭（headless）效能量測。

量測對象為真實 session（CoolProp）與真實 Flet 控制項建立（不含瀏覽器繪製）：頁面初始化、各分頁第一次／第二次
切換、完整計算、增量重算、大型 Trace 分頁顯示、圖表第一次產生與快取命中、公式變形。瀏覽器端（網頁模式）量測見
`scripts/ui_walkthrough/`。

用法：
    uv run python scripts/measure_engineering_ui.py [--output outputs/engineering_phase1/ui_performance_headless.json]
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class _SyncRunner:
    """同步執行器：量測用（立即執行並回呼）。"""

    def submit(self, work: Any, on_done: Any) -> None:
        from Flet_ui.ui.calculation_runner import run_work

        on_done(run_work(work))


def _timed(fn: Any) -> float:
    started = time.perf_counter()
    fn()
    return round(time.perf_counter() - started, 4)


def _measure_mode_switch(session: Any, view: Any, tab_keys: Any) -> dict[str, Any]:
    """切換「基礎解讀／完整工程」的耗時，並確認沒有重算、沒有物性查詢、沒有重產圖表。

參數：
        session: 工程案例。
        view: 主頁面。
        tab_keys: 分頁鍵。

回傳：
        dict。"""
    from domain.thermodynamics import state_service as ss

    calls = {"coolprop": 0}
    original = ss.ThermodynamicStateService.calculate_state_si

    def counting(self: Any, *a: Any, **k: Any) -> Any:
        calls["coolprop"] += 1
        return original(self, *a, **k)

    ss.ThermodynamicStateService.calculate_state_si = counting  # type: ignore[method-assign]
    try:
        before = {"result_version": session.result_version, "revision": session.revision, "misses": session.cache_stats["misses"]}
        per_tab: dict[str, Any] = {}
        for k in tab_keys:
            view.select(k, update=False)
            per_tab[k] = {"to_full_s": _timed(lambda: view.set_mode("full")), "to_basic_s": _timed(lambda: view.set_mode("basic"))}
        after = {"result_version": session.result_version, "revision": session.revision, "misses": session.cache_stats["misses"]}
    finally:
        ss.ThermodynamicStateService.calculate_state_si = original  # type: ignore[method-assign]
    return {"per_tab": per_tab, "recomputed": before["result_version"] != after["result_version"],
            "revision_changed": before["revision"] != after["revision"], "coolprop_calls": calls["coolprop"],
            "new_cache_misses": after["misses"] - before["misses"]}


def _measure_view_only(session: Any, view: Any) -> dict[str, Any]:
    """比較、術語說明、人工驗算指南與模式切換：只讀已完成結果，計數額外 CoolProp 呼叫與模型執行。

參數：
        session: 工程案例（已有比較基準與重算後結果）。
        view: 主頁面。

回傳：
        dict。"""
    from application.engineering.glossary import CORE_TERM_IDS
    from domain.thermodynamics import state_service as ss
    from Flet_ui.ui.views.engineering.explain import open_term_dialog, term_content

    calls = {"coolprop": 0}
    original = ss.ThermodynamicStateService.calculate_state_si

    def counting(self: Any, *a: Any, **k: Any) -> Any:
        calls["coolprop"] += 1
        return original(self, *a, **k)

    ss.ThermodynamicStateService.calculate_state_si = counting  # type: ignore[method-assign]
    runs_before = session.result_version
    try:
        session._comparison_memo = None
        cmp_first = _timed(lambda: session.comparison())
        cmp_cached = _timed(lambda: session.comparison())
        view.select("analysis", update=False)
        tab = view.tabs["analysis"]
        tab.section = "compare"
        compare_tab = _timed(lambda: tab.touch())
        dialogs = [_timed(lambda t=t: open_term_dialog(None, t, session.assumption_book, full=True)) for t in CORE_TERM_IDS]
        contents = [_timed(lambda t=t: term_content(t, session.assumption_book, full=True)) for t in CORE_TERM_IDS]
        guide_first = _timed(lambda: session.manual_guide())
        guide_cached = _timed(lambda: session.manual_guide())
        view.select("verification", update=False)
        vt = view.tabs["verification"]
        guide_tab = _timed(lambda: vt.touch())
        vt.guide.topic_id = "G10"
        guide_expand = _timed(lambda: vt.touch())
        completeness = _timed(lambda: session.glossary_completeness())
        mode = {"to_full_s": _timed(lambda: view.set_mode("full")), "to_basic_s": _timed(lambda: view.set_mode("basic"))}
    finally:
        ss.ThermodynamicStateService.calculate_state_si = original  # type: ignore[method-assign]
    cmp = session.comparison()
    return {"comparison_first_s": cmp_first, "comparison_cached_s": cmp_cached, "comparison_status": cmp.status,
            "comparison_rows": len(cmp.results), "analysis_compare_render_s": compare_tab,
            "term_dialog_max_s": max(dialogs), "term_dialog_mean_s": round(sum(dialogs) / len(dialogs), 5),
            "term_content_max_s": max(contents), "guide_first_s": guide_first, "guide_cached_s": guide_cached,
            "guide_tab_render_s": guide_tab, "guide_topic_expand_s": guide_expand, "glossary_completeness_s": completeness,
            "mode_switch_on_verification_s": mode, "extra_coolprop_calls": calls["coolprop"],
            "extra_model_runs": session.result_version - runs_before}


def measure() -> dict[str, Any]:
    """執行量測。

回傳：
    結果字典（秒）。"""
    from application.engineering.catalog import formula_variants
    from domain.engineering.trace import StepKind
    from Flet_ui.engineering.composition import build_session
    from Flet_ui.ui.views.engineering import TAB_KEYS, EngineeringWorkspaceView
    from Flet_ui.ui.views.engineering.trace_viewer import TraceViewer, step_card
    from infrastructure.storage.json_document_store import JsonDocumentStore

    out: dict[str, Any] = {"python": platform.python_version(), "machine": platform.machine()}
    with tempfile.TemporaryDirectory() as tmp:
        started = time.perf_counter()
        session = build_session(JsonDocumentStore(Path(tmp)), output_root=Path(tmp) / "out")
        out["build_session_s"] = round(time.perf_counter() - started, 4)
        view: Any = None

        def init() -> None:
            nonlocal view
            view = EngineeringWorkspaceView(session, runner=_SyncRunner())

        out["view_init_s"] = _timed(init)
        out["select_before_run_s"] = {k: _timed(lambda k=k: view.select(k, update=False)) for k in TAB_KEYS}
        view.select("overview", update=False)  # 回到總覽再計算（避免完成後目前分頁先行產生圖表）
        out["full_run_s"] = _timed(lambda: view.request_run(None))
        out["case_elapsed_s"] = {c: round(o.elapsed_s, 4) for c, o in session.outcomes.items()}
        # 圖表在分頁選取前量測（同步執行器下分頁會即時產生圖表並填入快取）
        figures: dict[str, Any] = {}
        for name in session.figure_deps:
            first = _timed(lambda name=name: session.figure(name))
            figures[name] = {"first_s": first, "cached_s": _timed(lambda name=name: session.figure(name))}
        out["figures"] = figures

        out["select_after_run_first_s"] = {k: _timed(lambda k=k: view.select(k, update=False)) for k in TAB_KEYS}
        out["select_after_run_second_s"] = {k: _timed(lambda k=k: view.select(k, update=False)) for k in TAB_KEYS}

        # 顯示模式切換：只重建畫面；不重算案例、不查物性、不重產圖表（以計數驗證）
        out["mode_switch"] = _measure_mode_switch(session, view, TAB_KEYS)

        biggest = max(session.outcomes, key=lambda c: len(session.outcomes[c].trace.steps))
        steps = [s for s in session.outcomes[biggest].trace.steps if s.kind is not StepKind.GROUP]
        tv = TraceViewer(view.ctx, biggest)
        tv.group_id = "__all__"
        out["trace"] = {"case": biggest, "steps": len(steps),
                        "page_30_steps_s": _timed(lambda: tv.refresh(update=False)), "built_steps": tv.built_steps,
                        "all_steps_cards_s": _timed(lambda: [step_card(s) for s in steps])}

        formula_id = "CYC.QE_SPECIFIC"
        out["formula_variants_first_s"] = _timed(lambda: formula_variants(formula_id))
        out["formula_variants_cached_s"] = _timed(lambda: formula_variants(formula_id))

        c03_param = session.cases["C03"]["parameters"][0]["parameter_id"]
        affected = session.set_parameter(c03_param, 2.0, "效能量測：管長情境")
        run_calls: list[Any] = []
        out["incremental_c03_param"] = {"parameter": c03_param, "stale": affected,
                                        "run_s": _timed(lambda: run_calls.append(view.request_run(None))),
                                        "message": view.message.value}
        affected = session.set_parameter("P.EVAP.UA", 1700.0, "效能量測：蒸發器 UA 情境")
        out["incremental_evap_ua"] = {"parameter": "P.EVAP.UA", "stale": affected,
                                      "run_s": _timed(lambda: view.request_run(None)), "message": view.message.value}
        out["select_after_incremental_s"] = {k: _timed(lambda k=k: view.select(k, update=False)) for k in TAB_KEYS}
        out["view_only_features"] = _measure_view_only(session, view)
        out["cache_stats"] = dict(session.cache_stats)
    return out


def main(argv: list[str] | None = None) -> int:
    """命令列入口。

參數：
    argv: 命令列參數。

回傳：
    退出碼。"""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=None, help="結果 JSON 路徑（省略則只輸出到標準輸出）")
    args = parser.parse_args(argv)
    result = measure()
    text = json.dumps(result, ensure_ascii=False, indent=1)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
