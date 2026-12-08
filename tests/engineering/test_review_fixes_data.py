"""第 2 輪審查回歸：掃描保留部分 COP 標示、背景匯出使用快照、清除自動基準列為未儲存變更。"""

from __future__ import annotations

import copy

from application.engineering import exploration
from Flet_ui.ui.views.engineering import EngineeringWorkspaceView
from Flet_ui.ui.views.engineering.report_view import start_export

from .conftest import ImmediateRunner

ETA = "P.CMP.ETA_IS_DEMO"


class HeldRunner:
    """先收下工作，呼叫 ``finish`` 才執行。"""

    def __init__(self):
        self.jobs = []

    def submit(self, work, on_done):
        self.jobs.append((work, on_done))

    def finish(self):
        from Flet_ui.ui.calculation_runner import run_work

        work, on_done = self.jobs.pop(0)
        on_done(run_work(work))


def _scan(session, values):
    plan = exploration.prepare(session, ETA, values, "scan")
    out = exploration.execute_scan(session, plan)
    assert session.release_aux(plan.job)
    return out


def test_scan_carries_cop_boundary_to_table_chart_and_csv(make_session):
    s = make_session(real=True, reuse_c07=True)
    s.run()
    out = _scan(s, (0.65, 0.75))
    variant = "C05-WQ"
    partial = [key for key, _l, _u in exploration.SCAN_METRICS if key.startswith("cop:")
               and any(x is not None and x[0] != "complete" for x in exploration.scan_scopes(out, variant, key))]
    assert partial, "示範案例應至少有一個部分邊界 COP"
    scope = exploration.scan_scopes(out, variant, partial[0])[0]
    assert scope[2] and exploration.scope_label(scope).startswith("部分（未含：")
    text = exploration.scan_csv(out)
    assert "系統 COP 邊界" in text and exploration.scope_label(scope) in text
    assert exploration.scan_scopes(out, variant, "Q_e_cycle_w") == [None, None]


def test_scan_chart_breaks_the_line_when_the_boundary_changes(monkeypatch):
    from infrastructure.engineering_reports import figures

    seen = {}

    def capture(fig):
        ax = fig.axes[0]
        seen["line"] = [float(v) for v in ax.lines[0].get_ydata()]
        seen["legend"] = [t.get_text() for t in ax.get_legend().get_texts()]
        figures.plt.close(fig)
        return b"png"

    monkeypatch.setattr(figures, "_png", capture)
    scopes = [("complete", ("a",), ()), ("partial", ("a",), ("b",))]
    figures.scan_png([1.0, 2.0], [3.0, 4.0], [False, False], "t", "x", "y", partial=[False, True], scopes=scopes)
    assert len(seen["line"]) == 3 and seen["line"][1] != seen["line"][1]  # 中間插入缺口
    assert "部分邊界 COP（分母不完整）" in seen["legend"]


def test_export_uses_the_snapshot_taken_when_it_started(make_session):
    got = {}

    def export_fn(params, cases, outcomes, rows, manual, progress, row_fingerprint, uncertainty=None):
        got.update(params=params, manual=manual, prints=[row_fingerprint(r) for r in rows])
        return {"run_dir": "x", "reports": {}, "figures": {}, "warnings": []}

    s = make_session(export_fn=export_fn)
    s.run()
    before = copy.deepcopy(s.params)
    prints = [s.row_fingerprint(r) for r in s.verification]
    work = s.prepare_export()
    s.set_parameter(ETA, 0.8, "匯出中修改")
    s.set_manual_check(next(r for r in s.verification if s.row_valid(r)), "已核對無誤", "甲", "2026-12-08", "手算", "ok")
    work()
    assert got["params"] == before and got["prints"] == prints and not got["manual"].records


def test_export_finishing_after_a_case_switch_is_not_attached_to_the_new_case(make_session):
    s = make_session()
    view = EngineeringWorkspaceView(s, runner=ImmediateRunner())
    view.request_run(None)
    view.select("analysis")
    tab = view.tabs["analysis"]
    held = HeldRunner()
    view.ctx.runner = held
    start_export(tab)
    s.new_case("switched", "切換用案例")
    held.finish()
    assert tab.export_result is None and "不屬於目前案例" in view.message.value


def test_clearing_an_auto_baseline_is_an_unsaved_change_and_survives_reload(make_session):
    s = make_session()
    s.run()
    s.set_parameter(ETA, 0.8, "產生自動基準")
    assert s.baseline_auto is not None
    name = s.case_key
    s.save()
    assert not s.dirty
    s.clear_baseline("all")
    assert s.dirty
    s.save()
    assert not s.dirty and s.load(name) and s.active_baseline is None
