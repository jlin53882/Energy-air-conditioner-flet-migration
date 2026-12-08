"""存檔狀態與防覆寫、撤銷／恢復、人工草稿、單一計算槽、輸入範圍、參數搜尋、暫時試算與單參數掃描。"""

from __future__ import annotations

import copy
import math

import pytest

from application.engineering import exploration
from application.engineering.param_tools import (
    check_new_value,
    filter_parameters,
    parameter_rows_for_search,
)
from application.engineering.session import STALE, VALID
from application.engineering.session_state import CaseExistsError

ETA = "P.CMP.ETA_IS_DEMO"
PIPE = "C03.SUC.D"


def _value(session, pid):
    return session.parameter_index()[pid]["si_value"]


# ------------------------------------------------------------------ 存檔狀態與防覆寫
def test_dirty_tracks_user_content_but_not_computation(make_session):
    s = make_session()
    assert not s.dirty and s.saved_at is None
    s.run()
    assert not s.dirty  # 計算結果是衍生資料
    s.set_parameter(ETA, 0.75, "測試")
    assert s.dirty
    s.save("a1")
    assert not s.dirty and s.saved_at


def test_failed_write_keeps_dirty_and_does_not_report_saved(make_session):
    s = make_session()
    s.set_parameter(ETA, 0.75, "測試")

    def broken(*_a, **_k):
        raise OSError("磁碟已滿")

    s.store.write = broken
    with pytest.raises(OSError):
        s.save("a1")
    assert s.dirty and s.saved_at is None and s.case_key == "default"


def test_save_refuses_to_overwrite_a_case_this_session_never_opened(make_session):
    s = make_session()
    s.set_parameter(ETA, 0.75, "第一份")
    s.save("shared")
    original = copy.deepcopy(s.store.docs["engcase_shared"])
    s.new_case("shared", "同代號的新案例")
    with pytest.raises(CaseExistsError):
        s.save()
    assert s.store.docs["engcase_shared"] == original
    s.save(overwrite=True)
    assert s.store.docs["engcase_shared"]["case_title"] == "同代號的新案例"
    s.save()  # 已屬於本工作階段，之後直接覆寫


def test_load_restores_saved_time_drafts_and_old_format(make_session):
    s = make_session()
    s.run()
    row = next(r for r in s.verification if s.row_valid(r))
    s.set_manual_draft(row, manual_result="1.5", reviewer="甲")
    assert s.dirty
    s.save("d1")
    s.new_case("other", "其他")
    assert s.manual_drafts == {}
    assert s.load("d1")
    assert not s.dirty and s.saved_at
    assert list(s.manual_drafts.values())[0]["manual_result"] == "1.5"
    old = s.store.docs["engcase_d1"]
    del old["manual_drafts"], old["saved_at"]
    assert s.load("d1") and s.manual_drafts == {} and "舊格式" in s.saved_at


# ------------------------------------------------------------------ 草稿
def test_manual_draft_is_not_a_check_and_goes_stale(make_session):
    s = make_session()
    s.run()
    row = next(r for r in s.verification if r.case_id.startswith("C05"))
    s.set_manual_draft(row, manual_result="3.1", status="已核對無誤", reviewer="甲")
    assert s.manual_status(row)["status"] == "未核對"  # 草稿不算人工核對
    assert s.manual_draft(row)["stale"] is False
    s.set_parameter(ETA, 0.75, "測試")
    assert s.manual_draft(row)["stale"] is True
    s.set_manual_draft(row, manual_result="", status="未核對")
    assert s.manual_draft(row) is None


# ------------------------------------------------------------------ 撤銷與恢復
def test_undo_restores_value_and_source_without_reviving_manual_check(make_session):
    s = make_session()
    s.run()
    row = next(r for r in s.verification if r.case_id.startswith("C05") and s.row_valid(r))
    s.set_manual_check(row, "已核對無誤", "甲", "2026-12-08", "手算", "")
    before = copy.deepcopy(s.parameter_index()[ETA])
    s.set_parameter(ETA, 0.75, "測試")
    s.undo_last_edit()
    after = s.parameter_index()[ETA]
    assert after["si_value"] == before["si_value"] and after["source_type"] == before["source_type"]
    assert "撤銷" in after["source_locator"]
    s.run()
    assert s.manual_status(row)["stale"]  # 撤銷後需重新核對
    with pytest.raises(ValueError):
        s.undo_last_edit()


def test_restore_original_needs_reason_and_a_difference(make_session):
    s = make_session()
    with pytest.raises(ValueError):
        s.restore_original(ETA, "沒有變更")
    s.set_parameter(ETA, 0.75, "測試")
    with pytest.raises(ValueError):
        s.restore_original(ETA, " ")
    s.restore_original(ETA, "回到原值")
    assert _value(s, ETA) == pytest.approx(0.719)


# ------------------------------------------------------------------ 輸入範圍
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_values_are_rejected_everywhere(make_session, bad):
    s = make_session()
    with pytest.raises(ValueError):
        s.set_parameter(ETA, bad, "測試")
    with pytest.raises(ValueError):
        exploration.prepare(s, ETA, (bad,), "trial")
    assert s.busy_kind == "" and _value(s, ETA) == pytest.approx(0.719)


def test_physical_limit_rejects_but_research_range_only_warns(make_session):
    s = make_session()
    with pytest.raises(ValueError, match="物理限制"):
        s.set_parameter("P.PUMP.PF_SCENARIO", 1.2, "測試")
    warnings = check_new_value(s, ETA, 0.95)
    assert warnings and "不是安全界線" in warnings[0]
    s.set_parameter(ETA, 0.95, "外推")
    assert check_new_value(s, ETA, 0.95)  # 修改後仍以專案預設的範圍提醒


# ------------------------------------------------------------------ 搜尋
def test_search_by_id_name_symbol_and_term(make_session):
    rows = parameter_rows_for_search(make_session())
    assert len({r.parameter_id for r in rows}) == len(rows)

    def ids(**kw):
        return {r.parameter_id for r in filter_parameters(rows, **kw)}

    assert ETA in ids(query="eta_is")
    assert ETA in ids(query="等熵")
    assert ETA in ids(query="isentropic")
    assert ids(query="不存在的詞xyz") == set()
    assert all(r.unknown for r in filter_parameters(rows, unknown_only=True))
    assert filter_parameters(rows, unknown_only=True)
    assert {r.data["source_type"] for r in filter_parameters(rows, source="E")} == {"E"}


# ------------------------------------------------------------------ 計算槽
def test_only_one_model_computation_at_a_time(make_session):
    s = make_session()
    s.run()
    plan = exploration.prepare(s, ETA, (0.75,), "trial")
    assert s.busy_kind == "trial" and s.calc_status()[0] == "exploring"
    with pytest.raises(RuntimeError):
        s.begin_run(None, force=True)
    with pytest.raises(RuntimeError):
        exploration.prepare(s, ETA, (0.76,), "scan")
    assert s.release_aux(plan.job) and s.busy_kind == ""


def test_switching_case_discards_exploration(make_session):
    s = make_session()
    s.run()
    plan = exploration.prepare(s, ETA, (0.75,), "trial")
    s.new_case("x1", "x")
    assert plan.job.cancelled and not s.release_aux(plan.job)


# ------------------------------------------------------------------ 暫時試算
def test_trial_leaves_formal_state_untouched(make_session):
    s = make_session(real=True, reuse_c07=True)
    s.run()
    snapshot = (copy.deepcopy(s.params), copy.deepcopy(s.cases), dict(s.outcomes), list(s.edits), s.revision, s.result_version,
                s.baseline_auto, s.dirty, copy.deepcopy(s.manual.to_dict()))
    plan = exploration.prepare(s, ETA, (0.78,), "trial")
    assert "C05" in plan.targets and set(plan.skipped) <= {"C06", "C07", "C08"}
    result = exploration.execute_trial(s, plan)
    assert s.release_aux(plan.job)
    assert (s.params, s.cases, dict(s.outcomes), s.edits, s.revision, s.result_version, s.baseline_auto, s.dirty,
            s.manual.to_dict()) == snapshot
    power = next(r for r in result.comparison.results if r["key"] == "C05-WQ:P_comp_el_w")
    assert power["rel_pct"] == pytest.approx(-8.09, abs=0.05)
    assert exploration.trial_is_current(s, result)
    s.set_parameter(ETA, 0.74, "正式修改")
    assert not exploration.trial_is_current(s, result)


def test_trial_matches_formal_apply(make_session):
    s = make_session(real=True, reuse_c07=True)
    s.run()
    plan = exploration.prepare(s, ETA, (0.78,), "trial")
    result = exploration.execute_trial(s, plan)
    s.release_aux(plan.job)
    s.set_parameter(ETA, 0.78, "同一值")
    s.run(case_ids=("C05",))
    formal = {r["key"]: r for r in s.comparison().results}
    for row in result.comparison.summary_rows("C05-WQ"):
        if isinstance(row["after"], float):
            assert row["after"] == pytest.approx(formal[row["key"]]["after"], rel=1e-6), row["key"]


def test_pipe_trial_does_not_recompute_c05(make_session):
    s = make_session()
    s.run()
    plan = exploration.prepare(s, PIPE, (_value(s, PIPE) * 1.25,), "trial")
    assert "C03" in plan.targets and "C05" not in plan.targets
    s.release_aux(plan.job)


def test_formal_recompute_scope_comes_from_the_planner(make_session):
    for pid in (ETA, "P.EVAP.UA", PIPE):
        s = make_session()  # 假執行函式回傳原始輸入的結果，所以每個參數用新的工作階段
        s.run()
        expected = s.affected_by(pid, presence_change=False)
        s.set_parameter(pid, _value(s, pid) * 0.99, "範圍測試")
        assert list(s.plan()) == expected, pid
        assert all(s.case_validity(c) == (STALE if c in expected else VALID) for c in s.cases)


# ------------------------------------------------------------------ 掃描
def test_scan_values_limits():
    assert exploration.scan_values(0.6, 0.8, 5) == pytest.approx((0.6, 0.65, 0.7, 0.75, 0.8))
    for args in ((0.8, 0.6, 5), (0.6, 0.8, 1), (0.6, 0.8, exploration.MAX_SCAN_POINTS + 1), (float("nan"), 1.0, 3)):
        with pytest.raises(ValueError):
            exploration.scan_values(*args)


def test_scan_points_are_independent_and_formal_case_unchanged(make_session):
    s = make_session(real=True, reuse_c07=True)
    s.run()
    before = (copy.deepcopy(s.params), s.revision, s.result_version, s.dirty)

    def run_scan(values):
        plan = exploration.prepare(s, ETA, values, "scan")
        out = exploration.execute_scan(s, plan)
        assert s.release_aux(plan.job)
        return exploration.scan_series(out, "C05-WQ", "cop:主機")[1]

    forward = run_scan((0.65, 0.75))
    backward = run_scan((0.75, 0.65))
    assert forward == pytest.approx(list(reversed(backward)), rel=1e-6)
    assert forward[1] > forward[0]
    assert (s.params, s.revision, s.result_version, s.dirty) == before


def test_scan_keeps_gaps_and_partial_results_on_failure_and_cancel(make_session):
    s = make_session()
    s.run()
    real_run = s.run_fn
    calls = {"n": 0}

    def flaky(p, c, ids, previous, progress, cancelled):
        calls["n"] += 1
        if calls["n"] == 2:
            raise ValueError("求解失敗")
        if calls["n"] == 3:
            plan.job.cancelled = True
        return real_run(p, c, ids, previous, progress, cancelled)

    s.run_fn = flaky
    plan = exploration.prepare(s, ETA, (0.6, 0.65, 0.7, 0.75), "scan")
    out = exploration.execute_scan(s, plan)
    assert out["cancelled"] and out["completed_points"] == 2
    ys = exploration.scan_series(out, "C05-WQ", "cop:主機")[1]
    assert ys[0] is not None and ys[1] is None  # 失敗點是缺口，不插值
    assert "求解失敗" in out["points"][1]["error"]
    text = exploration.scan_csv(out)
    assert out["input_fingerprint"] in text and "非實機驗證" in text and not any(math.isnan(0 if y is None else y) for y in ys)
