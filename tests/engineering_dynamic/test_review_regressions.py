"""三輪審查發現的回歸測試：模型限制、失敗時的能量帳、比較公平性、輸入驗證、動畫欄位對應與介面防呆。"""

from __future__ import annotations

import copy

import pytest

from application.engineering.dynamic import animation, display
from application.engineering.dynamic.build import ScenarioError
from application.engineering.dynamic.cases import find_variant
from application.engineering.dynamic.service import compare, timeseries_csv
from application.engineering.dynamic.session import DynamicSession
from application.engineering.dynamic.study import _limit, run_study, sensitivity_ranking
from Flet_ui.ui.calculation_runner import run_work

from .conftest import BASE, doc
from .test_dynamic_ui import DeferredRunner, _texts, make_view  # noqa: F401 - fixture

C = 273.15
# 室外 40 °C、不做熱回收：冷凝溫度超過 60 °C 的模型限制，但冷媒側仍有解
HOT_OUTDOOR = {"room": False, "duration_s": 600, "outdoor_k": 313.15, "control": {"room_thermostat": False, "heat_recovery": False}}
# 室外 76.85 °C 且關閉模型限制：冷媒側在第 3 個時間點無解（中途求解失敗）
NO_SOLUTION = {**HOT_OUTDOOR, "outdoor_k": 350.0, "limits": False, "initial": {"cold_tank_k": 280.2, "hot_tank_k": 303.15}}


# ---------------------------------------------------------------------- 模型限制
def test_no_accepted_step_exceeds_a_model_limit(dyn, cases):
    """超限的運轉點不被接受：時間序列中不會出現冷凝溫度 ≥ 限制、或出水 ≤ 防凍限制的運轉點。"""
    for vid in ("D10-OUT36", "D03-HW"):
        run = dyn.run({**find_variant(cases, vid), "duration_s": 3600})
        cols, ctl = run.result.columns, run.scenario.control
        assert all(tc < ctl.limit_condensing_k for tc in cols["Tc_k"] if tc is not None), vid
        assert all(w > ctl.limit_freeze_k for w, te, mode in zip(cols["T_evap_water_out_k"], cols["Te_k"], cols["mode"])
                   if te is not None and mode != "heat_air"), vid


def test_limit_blocked_start_is_not_counted_and_does_not_run(dyn):
    """啟動當下就超限：不啟動、不計入啟動次數，事件為 limit_blocked；限制成因未解除就一直不運轉。"""
    run = dyn.run(doc(**HOT_OUTDOOR))
    codes = [e.code for e in run.result.events]
    assert run.result.termination == "completed"
    assert "limit_blocked" in codes and "start" not in codes and run.metrics.starts == 0
    assert not any(run.result.columns["compressor_on"]) and run.metrics.energies_j["P_comp_el_w"] == 0.0
    assert run.metrics.limit_events == codes.count("limit_blocked") and run.metrics.limit_hold_fraction == pytest.approx(1.0)


def test_limited_scenario_does_not_depend_on_the_time_step(dyn, cases):
    """反覆碰到限制的情境：壓縮機電能不再與步長成正比。"""
    base = {**find_variant(cases, "D10-OUT36"), "duration_s": 3600}
    coarse, fine = dyn.run({**base, "dt_s": 30}), dyn.run({**base, "dt_s": 10})
    a, b = coarse.metrics.energies_j["P_comp_el_w"], fine.metrics.energies_j["P_comp_el_w"]
    assert abs(a - b) <= 0.05 * max(a, b)
    assert coarse.metrics.starts == fine.metrics.starts


def test_freeze_limit_in_heating_service_switches_to_outdoor_source(dyn, cases):
    """供熱服務碰到防凍限制：改走室外取熱而不是反覆停機重啟。"""
    run = dyn.run({**find_variant(cases, "D03-HW"), "duration_s": 3600})
    codes = [e.code for e in run.result.events]
    assert "limit_stop" not in codes and "limit_blocked" not in codes
    assert "heat_air" in run.result.columns["mode"]
    assert any("防凍" in e.message and e.code == "mode" for e in run.result.events)


# ---------------------------------------------------------------------- 失敗時的能量帳
def test_midway_failure_keeps_energy_and_valid_time_consistent(dyn):
    run = dyn.run(doc(**NO_SOLUTION))
    r = run.result
    assert r.termination == "solver_failed" and r.valid_duration_s == r.columns["time_s"][-1] > 0
    for key, value in r.energies_j.items():
        if value is not None:
            assert value == r.columns["E_" + key[:-2] + "_j"][-1], key
    assert all(abs(v) <= 1e-6 for v in run.metrics.balance_residual_j.values())


def test_failure_at_the_first_point_has_no_rows_and_no_cop(dyn):
    run = dyn.run(doc(control={"cold_pump_hz": 15.0}))
    assert run.result.termination == "solver_failed" and run.result.valid_duration_s == 0.0 and run.result.steps == 0
    assert all(c.status == "undefined" and c.value is None for c in run.metrics.cops)
    # 顯示與匯出都要能處理沒有任何時間點的結果
    assert animation.frame_count(run) == 0
    assert display.control_rows(run) is not None and display.charts(run) is not None
    assert display.kpis(run) is not None and display.event_rows(run) is not None
    assert timeseries_csv(run).count("\n") == 2  # 只有欄位列與單位列
    run.summary()


def test_other_power_is_unknown_not_zero(base_run):
    cop = base_run.metrics.cop["系統冷房"]
    assert base_run.metrics.energies_j["P_other_w"] is None and "其他用電" in cop.missing and cop.status == "partial"


# ---------------------------------------------------------------------- 比較公平性
@pytest.mark.parametrize("change,word", [
    ({"room": False, "air_in_k": 305.15}, "FCU 進風溫度"),
    ({"overrides": {"P2.ROOM.UA": 240.0}}, "P2.ROOM.UA"),
    ({"control": {"room_setpoint_k": 301.15}}, "室溫設定"),
    ({"tank_mass_factor": 2.0}, "水桶水量"),
])
def test_boundary_and_service_target_differences_are_not_comparable(dyn, change, word):
    base = doc(**({"room": False} if change.get("room") is False else {}))
    cmp = compare(dyn.run(base), dyn.run(doc(**change)))
    assert not cmp.comparable and any(word in reason for reason in cmp.reasons)


def test_limit_hold_difference_makes_runs_not_comparable(dyn):
    cmp = compare(dyn.run(doc(room=False, control={"room_thermostat": False})), dyn.run(doc(**HOT_OUTDOOR)))
    assert not cmp.comparable and any("模型限制" in reason for reason in cmp.reasons)
    assert any("模型限制事件" in text for text in cmp.disclosures)
    assert all(row[5] == "—（不可比）" for row in display.comparison_rows(cmp))


def test_exploratory_frequency_is_disclosed_in_the_comparison(dyn):
    low = doc(control={"strategy": "vfd", "vfd_min_hz": 30.0})
    run = dyn.run(low)
    cmp = compare(dyn.run(BASE), run)
    assert any("探索" in text for text in cmp.disclosures)
    # 同一種適用性說明合併計時，不因頻率數值不同而各成一項
    assert sum(1 for key in run.result.notes if "不在已確認範圍" in key) == 1


# ---------------------------------------------------------------------- 輸入驗證
@pytest.mark.parametrize("change,word", [
    ({"dt": 5}, "dt"), ({"fcu_modle": "dry"}, "fcu_modle"), ({"initial": {"cold_tank": 280.0}}, "initial"),
    ({"manual": {"freq": 60}}, "manual"), ({"pump_pf": "scenaro"}, "pump_pf"), ({"room": "false"}, "room"), ({"limits": "no"}, "limits"),
    ({"outdoor_k": {"points": [[0, 300.0]], "kind": "foo"}}, "outdoor_k"), ({"outdoor_k": {"points": []}}, "outdoor_k"),
    ({"outdoor_k": {"points": [[10, 300.0], [5, 301.0]]}}, "outdoor_k"), ({"fcu_air_flow_factor": -1}, "fcu_air_flow_factor"),
    ({"tank_mass_factor": 0}, "tank_mass_factor"), ({"fcu_units": []}, "fcu_units"), ({"initial": {"cold_tank_k": -5}}, "cold_tank_k"),
    ({"duration_s": float("inf")}, "有限"), ({"control": {"min_off_s": -100}}, "min_off_s"),
    ({"control": {"cold_on_k": 279.0, "cold_off_k": 280.0}}, "cold_on_k"), ({"sensor_invalid": [[200, 100]]}, "sensor_invalid"),
    ({"control": {"fixed_frequency_hz": -30}}, "fixed_frequency_hz"),
])
def test_invalid_scenario_documents_are_rejected_with_the_field_name(dyn, change, word):
    with pytest.raises(ScenarioError, match=word):
        dyn.build(doc(**change))


def test_all_case_variants_still_build(dyn, cases):
    for case in cases:
        for vid in case.variant_ids:
            dyn.build(find_variant(cases, vid))


def test_sweep_keeps_going_when_a_point_cannot_be_computed(dyn):
    points = dyn.sweep(doc(duration_s=60), "tank_mass_factor", [1.0, 0.0])
    assert points[0].run is not None and points[1].run is None and "tank_mass_factor" in points[1].error


def test_limit_duration_never_exceeds_the_limit():
    for limit, expected in ((45, 30), (75, 60), (90, 90), (10, 30)):
        assert _limit({"duration_s": 600, "dt_s": 30}, limit)["duration_s"] == expected


def test_sensitivity_excludes_endpoints_that_fall_into_limit_hold(dyn):
    base = doc(room=False, duration_s=900, control={"room_thermostat": False, "heat_recovery": False})
    study_points = dyn.sweep(base, "outdoor_k", [305.0, 313.15])
    from application.engineering.dynamic.study import SweepOutcome
    ranking = sensitivity_ranking(dyn.run(base), [SweepOutcome("outdoor_k", "室外溫度", "K", "測試", None, study_points)])
    assert ranking[0]["rank"] is None and any("模型限制" in text for text in ranking[0]["failures"])
    assert display.sensitivity_rows(ranking)[0][0] == "—"


# ---------------------------------------------------------------------- 動畫欄位對應
def test_animation_record_matches_the_dynamic_model(dyn, cases):
    heat = dyn.run({**find_variant(cases, "D03-HW"), "duration_s": 300})
    assert animation.record_at(heat, 1).operation.value == "cooling"  # FCU 一律在冰水迴路
    one = dyn.run({**find_variant(cases, "D06-B"), "duration_s": 300})
    assert animation.record_at(one, 1).fans_running == frozenset({"B"}) == animation.record_at(one, 1).fans
    drop = dyn.run({**find_variant(cases, "D11-DP2"), "duration_s": 300})
    rec = animation.record_at(drop, 1)
    assert rec.suction_temperature_k == pytest.approx(drop.result.columns["Te_k"][1] + drop.scenario.plant.superheat_k)


# ---------------------------------------------------------------------- 工作區與介面
def test_corrupt_manual_checks_do_not_crash_the_session(dyn, cases, tmp_path):
    from infrastructure.storage.json_document_store import JsonDocumentStore

    store = JsonDocumentStore(tmp_path / "s")
    session = DynamicSession(dyn, cases, store)
    session.save_draft()
    name = next(p for p in (tmp_path / "s").iterdir()).stem
    document = store.read(name)
    document["manual_checks"] = [1, 2]
    store.write(name, document)
    before = store.read(name)
    again = DynamicSession(dyn, cases, store)
    assert again.load_error and store.read(name) == before


def test_cancelled_study_is_marked_and_does_not_replace_a_complete_one(dyn, cases):
    session = DynamicSession(dyn, cases)
    complete = session.run_cases(["D01"])
    assert not complete.cancelled
    session.cancel = lambda: None  # 這裡直接用 run_study 模擬取消
    calls = {"n": 0}

    def cancelled() -> bool:
        calls["n"] += 1
        return calls["n"] > 1

    study = run_study(dyn, cases, select=["D07"], limit_duration_s=60, skip_sweeps=True, cancelled=cancelled)
    assert study.cancelled and len(study.runs) < len(study.case("D07").case.variant_ids) + 1
    assert all(o.status != "completed" for o in study.cases)


def test_improvement_area_renders_after_a_case_study(make_view):  # noqa: F811
    view = make_view()
    view.select_area("improvement")
    view.run_cases(["D01"])
    shown = _texts(view)
    assert "D01-WQ" in shown and "無法顯示" not in shown and "{'" not in shown
    assert view.session.busy is None and not view.running


def test_render_failure_never_leaks_the_calculation_slot(make_view):  # noqa: F811
    view = make_view()

    def broken() -> list:
        raise RuntimeError("boom")

    view.area("simulation").render = broken
    view.perform_calculation()
    assert view.session.busy is None and not view.running
    assert "無法顯示" in _texts(view)
    view.perform_calculation()  # 再按一次仍可執行，不會被舊的佔用擋住
    assert view.session.busy is None and not view.running


def test_first_point_failure_can_be_shown_and_recovered_from(make_view):  # noqa: F811
    view = make_view()
    view.session.update_draft({"control": {**view.session.draft.get("control", {}), "cold_pump_hz": 15.0}})
    view.perform_calculation()
    for key in ("system", "simulation", "control", "improvement", "report"):
        view.select_area(key)
        assert "無法顯示" not in _texts(view), key
    assert view.session.busy is None and not view.running
    view.reset()
    view.perform_calculation()
    assert view.session.draft_run() is not None and view.session.draft_run().result.complete


def test_late_callback_cannot_overlap_a_new_job(make_view):  # noqa: F811
    class LateRunner:
        """工作立刻執行，完成回呼延後。"""

        def __init__(self):
            self.callbacks = []

        def submit(self, work, on_done):
            outcome = run_work(work)
            self.callbacks.append(lambda: on_done(outcome))

    runner = LateRunner()
    view = make_view(runner)
    view.perform_calculation()
    assert view.running and view.session.busy is None  # 背景工作已釋放計算槽，回呼還沒回來
    view.perform_calculation()  # 這段空檔內的第二次送出不被接受
    assert len(runner.callbacks) == 1
    runner.callbacks.pop()()
    assert not view.running


def test_cancel_button_only_for_cancellable_jobs(make_view):  # noqa: F811
    runner = DeferredRunner()
    view = make_view(runner)
    view.perform_calculation()
    assert view.cancel_button.visible
    runner.finish()
    view.run_verification()
    assert view.running and not view.cancel_button.visible
    view.cancel()
    assert "不能中途取消" in view.message.value and not view.session.cancelled()
    runner.finish()
    assert view.session.verification is not None


def test_step_trace_is_hidden_after_the_draft_is_rerun_with_new_inputs(make_view):  # noqa: F811
    view = make_view()
    view.perform_calculation()
    view.replay_step("4")
    view.select_area("report")
    assert "第 4 步" in _texts(view)
    view.session.update_draft({"internal_sensible_w": 9000})
    view.perform_calculation()
    view.select_area("report")
    assert "第 4 步" not in _texts(view)


def test_snapshot_actions_are_ignored_while_running(make_view):  # noqa: F811
    runner = DeferredRunner()
    view = make_view(runner)
    view.save_as("keep", overwrite=False)
    draft = copy.deepcopy(view.session.draft)
    view.session.update_draft({"internal_sensible_w": 3333})
    view.perform_calculation()
    view.load_saved("keep")
    view.delete_saved("keep")
    assert view.session.draft["internal_sensible_w"] == 3333 and "keep" in view.session.saved
    runner.finish()
    assert draft["internal_sensible_w"] != 3333


# ---------------------------------------------------------------------- 複核後補上的回歸
def _rising_edges(run) -> int:
    on = [bool(x) for x in run.result.columns["compressor_on"]]
    return sum(1 for a, b in zip([False, *on], on) if b and not a)


@pytest.mark.parametrize("service,hot_k", [("heating", 313.15), ("dual", 312.15)])
def test_blocked_start_after_freeze_fallback_leaves_no_phantom_start(dyn, service, hot_k):
    """啟動當下先因防凍改走室外取熱、再遇冷凝限制：整個啟動撤回，事件與啟動次數一致。"""
    run = dyn.run(doc(room=False, fcu_on=0, hot_load_on=1, initial={"cold_tank_k": 280.65, "hot_tank_k": hot_k},
                      control={"service": service, "room_thermostat": False, "limit_condensing_k": 316.15}))
    events = run.result.events
    starts = [e.time_s for e in events if e.code == "start"]
    blocked = {e.time_s for e in events if e.code == "limit_blocked"}
    assert len(starts) == run.result.starts == _rising_edges(run)
    assert not blocked & set(starts)


def test_events_and_starts_stop_at_the_valid_time_after_a_failure(dyn):
    run = dyn.run(doc(**NO_SOLUTION))
    assert run.result.termination == "solver_failed"
    assert all(e.time_s <= run.result.valid_duration_s for e in run.result.events)
    assert run.result.starts == _rising_edges(run) == sum(1 for e in run.result.events if e.code == "start")


def test_equivalent_schedules_are_the_same_boundary(dyn):
    a = dyn.run(doc(duration_s=300))
    b = dyn.run(doc(duration_s=300, internal_sensible_w={"points": [[0, 2000]], "kind": "step"}))
    assert compare(a, b).comparable
    c = dyn.run(doc(duration_s=300, overrides={"P2.OUT.T": 309.15}))
    assert any("室外溫度" in reason for reason in compare(a, c).reasons)


def test_field_edit_that_breaks_a_paired_setting_is_rejected_and_fields_stay(make_view):  # noqa: F811
    view = make_view()
    view.select_area("control")
    fields = {f.path: f for f in display.CONTROL_FIELDS}
    before = copy.deepcopy(view.session.draft)
    view.edit_field(fields["control.cold_off_k"], "11")  # 停機溫度高於啟動溫度 8 °C：不寫入草稿
    assert view.session.draft == before and "沒有修改" in view.alert_text.value
    assert "無法顯示" not in _texts(view) and view.session.validate_draft() is None
    view.edit_field(fields["control.cold_on_k"], "12")  # 先改不違反關係的那一個
    view.edit_field(fields["control.cold_off_k"], "11")
    control = view.session.draft["control"]
    assert control["cold_on_k"] == pytest.approx(12 + C) and control["cold_off_k"] == pytest.approx(11 + C)
    assert view.session.validate_draft() is None


# ---- 第 3 輪複核 ----

def test_unsolvable_start_is_a_blocked_start_when_limits_are_on(dyn):
    """有設定模型限制時，啟動當下冷媒側無解視同啟動不成立：模擬照常跑完，不計啟動、不計運轉。"""
    run = dyn.run(doc(**{**NO_SOLUTION, "limits": True}))
    assert run.result.termination == "completed"
    m = run.metrics
    assert m.starts == 0 and m.run_fraction == 0.0 and m.limit_events > 0
    assert any(e.code == "limit_blocked" and "無解" in e.message for e in run.result.events)
    assert not any(e.code == "start" for e in run.result.events)


def test_undefined_cop_and_unreached_setpoint_are_shown_in_words(dyn):
    cmp = compare(dyn.run(doc(room=False, control={"room_thermostat": False})), dyn.run(doc(**{**NO_SOLUTION, "limits": True})))
    cop = next(r for r in cmp.rows if "COP" in r["label"])
    assert cop["other"] is None and cop["other_text"] == "未定義"
    assert "undefined" not in cop["note"] and "partial" not in cop["note"]
    shown = next(row for row in display.comparison_rows(cmp) if "COP" in row[0])
    assert "未定義" in shown


# ---- 以類比機種運轉範圍取代歷史限制 ----

def test_lift_limit_blocks_points_outside_the_envelope(dyn):
    """冷凝溫度還在上限內，但冷凝與蒸發溫度差超過運轉範圍斜邊時，啟動不成立。"""
    free = dyn.run(doc(room=False, control={"room_thermostat": False}))
    lift = max(tc - te for tc, te in zip(free.result.columns["Tc_k"], free.result.columns["Te_k"]) if tc and te)
    assert free.metrics.limit_events == 0 and free.scenario.control.limit_lift_k > lift
    run = dyn.run(doc(room=False, control={"room_thermostat": False, "limit_lift_k": lift - 5.0}))
    assert run.result.termination == "completed" and run.metrics.limit_events > 0
    assert any("冷凝與蒸發溫度差" in e.message for e in run.result.events)
    accepted = [tc - te for tc, te in zip(run.result.columns["Tc_k"], run.result.columns["Te_k"]) if tc and te]
    assert all(x < lift - 5.0 for x in accepted)


def test_limits_off_also_disables_the_lift_limit(dyn):
    run = dyn.run(doc(room=False, limits=False, control={"room_thermostat": False}))
    assert run.scenario.control.limit_lift_k is None and run.scenario.control.limit_condensing_k is None


def test_historical_limit_variant_reproduces_the_old_setting(dyn, cases):
    control = dyn.run({**find_variant(cases, "D10-TC60"), "duration_s": 60}).scenario.control
    assert (control.limit_condensing_k, control.limit_lift_k, control.limit_discharge_k) == (333.15, None, 383.15)
