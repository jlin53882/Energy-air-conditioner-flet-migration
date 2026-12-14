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

# 第一個時間點就無解：冰水桶更冷、直接以冷房排熱運轉
FIRST_POINT = {**NO_SOLUTION, "initial": {"cold_tank_k": 278.15, "hot_tank_k": 303.15}, "manual": {"mode": "cool_air", "frequency_hz": 60}}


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
    run = dyn.run(doc(**FIRST_POINT))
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
    assert any("啟動不成立" in text and "水泵仍耗電" in text for text in cmp.disclosures)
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


@pytest.mark.parametrize("change", [FIRST_POINT, {"control": {"cold_pump_hz": 15.0}}])  # 求解失敗、建立時拒絕
def test_first_point_failure_can_be_shown_and_recovered_from(make_view, change):  # noqa: F811
    view = make_view()
    view.session.update_draft({**change, "control": {**view.session.draft.get("control", {}), **change.get("control", {})}})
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
    on = [bool(x) for x in run.result.columns["compressor_on"]][:-1]  # 最後一列是期末取樣，不計入整段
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

# ---- 外部審查（Codex）第 1 輪：PR #19 ----
ROOM_ONLY = {"manual": {"compressor_on": False, "fcu_on": False, "cold_pump_hz": 0, "hot_pump_hz": 0}, "duration_s": 600}


@pytest.mark.parametrize("dt", [30, 10])
def test_step_schedule_does_not_leak_into_the_step_before_the_switch(dyn, dt):
    """負載在 300 s 才加上：300 s 那個時間點的室溫要和完全沒有負載時相同（與步長無關）。"""
    stepped = dyn.run(doc(**ROOM_ONLY, dt_s=dt, internal_sensible_w={"kind": "step", "points": [[0, 0], [300, 6000]]}))
    none = dyn.run(doc(**ROOM_ONLY, dt_s=dt, internal_sensible_w=0))
    i = stepped.result.columns["time_s"].index(300.0)
    assert stepped.result.columns["room_k"][i] == none.result.columns["room_k"][i]
    assert stepped.result.columns["room_k"][-1] > none.result.columns["room_k"][-1]  # 切換後負載確實有作用


def test_step_schedule_energy_does_not_depend_on_the_time_step(dyn):
    """階梯負載造成的室溫上升只來自切換後的時間：兩種步長的結果差異遠小於修正前的一階誤差（dt 30 時約 0.03 K）。"""
    def rise(dt):
        on = dyn.run(doc(**ROOM_ONLY, dt_s=dt, internal_sensible_w={"kind": "step", "points": [[0, 0], [300, 6000]]}))
        off = dyn.run(doc(**ROOM_ONLY, dt_s=dt, internal_sensible_w=0))
        return on.result.columns["room_k"][-1] - off.result.columns["room_k"][-1]
    assert abs(rise(30) - rise(5)) < 1e-3


def test_linear_schedule_is_unchanged_by_the_left_limit(dyn):
    from domain.engineering.dynamic.simulate import Schedule
    linear, step = Schedule(((0.0, 0.0), (300.0, 6000.0)), "linear"), Schedule(((0.0, 0.0), (300.0, 6000.0)), "step")
    assert linear.at(300.0, left=True) == linear.at(300.0) == 6000.0 and linear.at(150.0, left=True) == 3000.0
    assert (step.at(300.0), step.at(300.0, left=True), step.at(299.0, left=True), step.at(301.0, left=True)) == (6000.0, 0.0, 0.0, 6000.0)
    assert step.at(0.1 * 3000, left=True) == 0.0 and step.at(0.1 * 3000) == 6000.0  # 0.1 × 3000 的浮點誤差不影響切換點比對


def test_step_switch_inside_a_time_step_is_rejected(dyn):
    with pytest.raises(ScenarioError, match="不是步長"):
        dyn.run(doc(**ROOM_ONLY, internal_sensible_w={"kind": "step", "points": [[0, 0], [310, 6000]]}))
    # 模擬時間之外的切換點、以及值沒有改變的點不受限制
    dyn.run(doc(**ROOM_ONLY, internal_sensible_w={"kind": "step", "points": [[0, 0], [310, 0], [905, 6000]]}))


def test_replay_uses_the_same_left_limit_as_the_simulation(dyn):
    from domain.engineering.dynamic.simulate import replay_step
    from domain.engineering.trace import CalculationTrace
    run = dyn.run(doc(**ROOM_ONLY, internal_sensible_w={"kind": "step", "points": [[0, 0], [300, 6000]]}))
    i = run.result.columns["time_s"].index(270.0)  # 步末剛好是切換點的那一步
    out = replay_step(run.scenario, run.result, i, dyn.properties, CalculationTrace("t"))
    assert out["next_state"].room_k == pytest.approx(run.result.columns["room_k"][i + 1], rel=1e-12)


def test_start_at_the_end_point_is_not_counted(dyn):
    """模擬剛好停在一次啟動的時刻：那次啟動之後沒有運轉時間，不計入啟動次數，事件另列。"""
    long = dyn.run(doc(duration_s=5400))
    t = next(e.time_s for e in long.result.events if e.code == "start" and e.time_s > 0)
    run = dyn.run(doc(duration_s=t))
    assert run.result.starts == run.metrics.starts == 1 == _rising_edges(run)
    assert [(e.time_s, e.code) for e in run.result.end_events] == [(t, "start")]
    assert all(e.time_s < t for e in run.result.events) and run.result.columns["compressor_on"][-1]
    assert any("期末取樣" in row[2] for row in display.event_rows(run))
    assert run.summary()["end_events"][0]["code"] == "start"


def test_cancelled_sweep_is_not_ranked(dyn):
    from application.engineering.dynamic.study import SweepOutcome
    base = doc(room=False, control={"room_thermostat": False})
    values = (303.15, 309.15)
    points = dyn.sweep(base, "outdoor_k", values[:1])  # 取消後只跑完第一個端點
    assert len(points) == 1
    for done in (points, []):
        sweep = SweepOutcome("outdoor_k", "室外溫度", "K", "測試", None, list(done), values)
        row = sensitivity_ranking(dyn.run(base), [sweep])[0]
        assert not sweep.complete and row["rank"] is None and "掃描未完成" in row["failures"][0]
        assert all(span["span"] is None for span in row["spans"].values())


def test_case_with_a_missing_or_short_sweep_is_partial(dyn, cases):
    from application.engineering.dynamic.study import CaseOutcome, SweepOutcome
    case = next(c for c in cases if c.sweeps)
    runs = {v: dyn.run({**find_variant(cases, v), "duration_s": 60}) for v in case.variant_ids}
    assert CaseOutcome(case, runs).status == "partial"  # 預定的掃描一個都不在
    full = [SweepOutcome(s.target, s.target, "", "", None, [], (1.0,)) for s in case.sweeps]
    assert CaseOutcome(case, runs, sweeps=full).status == "partial"  # 掃描在，但預定的點沒跑


def test_both_runs_missing_the_setpoint_are_not_comparable(dyn):
    hot = {"duration_s": 600, "internal_sensible_w": 9000, "initial": {"cold_tank_k": 293.15, "hot_tank_k": 303.15, "room_k": 308.15}}
    from dataclasses import replace

    from domain.engineering.dynamic.energy import comparable
    a = dyn.run(doc(**hot))
    over = a.metrics.service["over_band_k_h"]
    assert a.metrics.service["unmet_k_h"] is None and over > 0
    worse = replace(a.metrics, service={**a.metrics.service, "over_band_k_h": over * 1.2})
    ok, reasons = comparable(a.metrics, worse)
    assert not ok and any("兩方都未達室溫設定" in r for r in reasons)
    assert comparable(a.metrics, replace(a.metrics, service={**a.metrics.service, "over_band_k_h": over * 1.01}))[0]
    # 輸入相同的兩次執行：仍可比較，但要說明兩方都沒達標
    same = compare(a, dyn.run(doc(**hot)))
    assert same.comparable and any("兩方都未達室溫設定" in d for d in same.disclosures)


def test_unknown_fan_heat_is_flagged_next_to_the_service_metrics(dyn, cases):
    base = dyn.run({**find_variant(cases, "D02-BASE"), "duration_s": 600})
    assert base.metrics.service["fan_heat_zero_s"] > 0
    assert any("風機熱為 0" in row[1] for row in display.service_rows(base))
    fan = dyn.run({**find_variant(cases, "D06-FAN125"), "duration_s": 600})
    assert "fan_heat_zero_s" not in fan.metrics.service and fan.result.columns["room_k"][-1] > base.result.columns["room_k"][-1]
    cmp = compare(base, fan)
    assert any("風機熱為 0" in d for d in cmp.disclosures) and any("FCU 風機熱的處理不同" in r for r in cmp.reasons)


@pytest.mark.parametrize("bad", [-1, 0, "x", True, float("inf")])
@pytest.mark.parametrize("name", ["limit_condensing_k", "limit_discharge_k", "limit_freeze_k"])
def test_limit_values_must_be_positive_numbers_or_null(dyn, name, bad):
    with pytest.raises(ScenarioError, match=name):
        dyn.run(doc(duration_s=30, control={name: bad}))
    assert getattr(dyn.run(doc(duration_s=30, control={name: None})).scenario.control, name) is None


# ---- 外部審查（Codex）第 2 輪：PR #20 ----
def _dual_supervisor(t0=0.0):
    from domain.engineering.dynamic.control import ControlConfig, Measurements, Supervisor
    sup = Supervisor(ControlConfig(service="dual", limit_lift_k=60.0, limit_freeze_k=277.15, limit_condensing_k=340.0))
    u = sup.update(t0, Measurements(288.15, 303.15), True, True)
    assert u.compressor_on and u.mode.value == "dual" and sup.starts == 1
    return sup


BOTH = {"Tc_k": 335.0, "Te_k": 270.0, "T_evap_water_out_k": 276.0, "T_discharge_k": 370.0}  # 溫差 65 K ≥ 60、出水低於防凍
LIFT_ONLY = {"Tc_k": 335.0, "Te_k": 270.0, "T_evap_water_out_k": None, "T_discharge_k": 370.0}
FINE = {"Tc_k": 320.0, "Te_k": 275.0, "T_evap_water_out_k": None, "T_discharge_k": 350.0}


def test_freeze_with_another_limit_still_tries_the_other_flow_path_while_running():
    from domain.engineering.dynamic.control import Measurements
    sup = _dual_supervisor()
    sup.update(30.0, Measurements(288.15, 303.15), True, True)
    u = sup.enforce_limits(30.0, BOTH, 288.15)
    assert u.compressor_on and u.mode.value == "heat_air" and sup.events[-1].code == "mode"
    assert "冷凝與蒸發溫度差" in sup.events[-1].message and "防凍" in sup.events[-1].message  # 兩個原因都留下
    assert sup.enforce_limits(30.0, FINE, 288.15) is None and sup.on  # 替代流路可行：繼續運轉
    # 替代流路仍超限：同一個時間點第二次只可能停機
    again = _dual_supervisor()
    again.update(30.0, Measurements(288.15, 303.15), True, True)
    again.enforce_limits(30.0, BOTH, 288.15)
    u = again.enforce_limits(30.0, LIFT_ONLY, 288.15)
    assert not u.compressor_on and again.events[-1].code == "limit_stop" and again.starts == 1


def test_freeze_with_another_limit_at_start_tries_the_other_flow_path_then_withdraws():
    sup = _dual_supervisor()
    u = sup.enforce_limits(0.0, BOTH, 288.15)
    assert u.compressor_on and u.mode.value == "heat_air" and sup.starts == 1
    u = sup.enforce_limits(0.0, LIFT_ONLY, 288.15)  # 替代流路仍超限：這次啟動不成立，不留下任何狀態
    assert not u.compressor_on and sup.starts == 0 and sup.plate_evap_ok and sup.evap_return_k is None
    assert [e.code for e in sup.events] == ["limit_blocked"]
    # 替代流路可行：啟動成立，流路為室外取熱
    ok = _dual_supervisor()
    ok.enforce_limits(0.0, BOTH, 288.15)
    assert ok.enforce_limits(0.0, FINE, 288.15) is None and ok.on and ok.starts == 1 and ok.mode.value == "heat_air"
    # 啟動當下替代流路無解：一樣撤回
    bad = _dual_supervisor()
    bad.enforce_limits(0.0, BOTH, 288.15)
    u = bad.block_unsolvable_start(0.0, "無解")
    assert not u.compressor_on and bad.starts == 0 and bad.plate_evap_ok and [e.code for e in bad.events] == ["limit_blocked"]


def test_envelope_edges_are_flagged_but_do_not_stop_the_compressor(dyn):
    from domain.engineering.dynamic.control import ENVELOPE_NOTES, ControlConfig, envelope_notes
    cfg = ControlConfig(envelope_te_min_k=249.817, envelope_te_max_k=285.928, envelope_tc_min_k=299.817)
    assert envelope_notes(cfg, {"Te_k": 290.0, "Tc_k": 295.0}) == (ENVELOPE_NOTES["te_max"], ENVELOPE_NOTES["tc_min"])
    assert envelope_notes(cfg, {"Te_k": 240.0, "Tc_k": 320.0}) == (ENVELOPE_NOTES["te_min"],)
    assert envelope_notes(cfg, {"Te_k": 275.0, "Tc_k": 320.0}) == () == envelope_notes(cfg, {"Te_k": None, "Tc_k": None})
    base = dyn.run(doc(room=False, control={"room_thermostat": False}))
    c = base.scenario.control
    assert (c.envelope_te_min_k, c.envelope_te_max_k, c.envelope_tc_min_k) == (249.817, 285.928, 299.817)
    te = [x for x in base.result.columns["Te_k"] if x]
    tight = dyn.run(doc(room=False, control={"room_thermostat": False, "envelope_te_max_k": min(te) - 1.0}))
    assert tight.result.columns["Te_k"] == base.result.columns["Te_k"]  # 只標示：運轉結果不變
    assert tight.metrics.limit_events == base.metrics.limit_events
    assert tight.result.notes[ENVELOPE_NOTES["te_max"]] == tight.metrics.run_fraction * tight.result.valid_duration_s
    assert ENVELOPE_NOTES["te_max"] not in base.result.notes


@pytest.mark.parametrize("bad", [-1, 0, "x", True, float("nan")])
@pytest.mark.parametrize("name", ["limit_lift_k", "envelope_te_min_k", "envelope_te_max_k", "envelope_tc_min_k"])
def test_lift_and_envelope_values_must_be_positive_numbers_or_null(dyn, name, bad):
    with pytest.raises(ScenarioError, match=name):
        dyn.run(doc(duration_s=30, control={name: bad}))
    assert getattr(dyn.run(doc(duration_s=30, control={name: None})).scenario.control, name) is None


def _vf(cold, freq, **over):
    n = len(cold)
    return {"on": [True] * n, "cold": cold, "frequency": freq, "vfd_min": 30.0, "vfd_max": 60.0, "kp": 10.0, "ti": 1000.0, "dt": 1.0,
            "rate": 100.0, "target": 280.0, "deadband": 0.0, **over}


def test_anti_windup_replay_tells_the_two_controllers_apart():
    from application.engineering.dynamic.verification import _replay_pi

    def record(cold, anti=True, **over):
        vf = _vf(cold, [30.0] * len(cold), **over)
        f, integral, out = 30.0, 0.0, [30.0]
        for k in range(1, len(cold)):
            e = cold[k] - vf["target"]
            raw = 30.0 + vf["kp"] * e + integral
            if not (anti and ((raw >= 60 and e > 0) or (raw <= 30 and e < 0))):
                integral += vf["kp"] * e * vf["dt"] / vf["ti"]
                raw = 30.0 + vf["kp"] * e + integral
            f = min(60.0, max(30.0, raw))
            out.append(f)
        return {**vf, "frequency": out}

    # 弱積分（Kp 10、Ti 1000）：飽和 20 個取樣後誤差變小。對照控制器也離開了上限 → 分辨不出來
    weak = record([280.0] + [284.0] * 20 + [282.0])
    r = _replay_pi(weak, 1, 21)
    assert r["mismatch"] == 0.0 and r["exit_error"] > 0 and r["windup_hz"] < 60.0
    # 強積分（Ti 5）：對照控制器的積分項累積到遠超過輸出範圍，還卡在上限 → 分辨得出來
    strong = record([280.0] + [284.0] * 20 + [282.0], ti=5.0)
    r = _replay_pi(strong, 1, 21)
    assert r["mismatch"] == 0.0 and strong["frequency"][21] < 60.0 and r["windup_hz"] == 60.0 and r["windup_integral"] > 30.0
    # 紀錄其實來自沒有抗飽和的控制器：重放對不上紀錄
    broken = record([280.0] + [284.0] * 20 + [282.0], anti=False, ti=5.0)
    assert _replay_pi(broken, 1, 21)["mismatch"] > 1.0
    # 找不到這段運轉的啟動點（紀錄不是由最低頻率起步）
    assert _replay_pi({**strong, "frequency": [45.0, *strong["frequency"][1:]]}, 1, 21) is None

# ---- 外部審查（Codex）第 4 輪：複核 ----
def test_service_metrics_use_the_configured_room_band(dyn):
    narrow = dyn.run(doc(duration_s=600, control={"room_thermostat": True, "room_band_k": 0.5}))
    wide = dyn.run(doc(duration_s=600, control={"room_thermostat": True, "room_band_k": 3.0}))
    temps, sp = wide.result.columns["room_k"], wide.metrics.service["setpoint_k"]
    expected = sum(max(0.0, t - (sp + 3.0)) * 30 for t in temps[:-1]) / 3600
    assert wide.metrics.service["over_band_k_h"] == pytest.approx(expected, rel=1e-12)
    assert wide.metrics.service["over_band_k_h"] < narrow.metrics.service["over_band_k_h"]
    _, traced = dyn.metrics_trace(wide)
    assert traced.service == wide.metrics.service


def test_end_sample_is_not_in_period_peak_or_frequency_range(dyn):
    run = dyn.run(doc(), cancelled=lambda: True)  # 第一個時間點之後立刻取消：只有期末取樣
    assert run.result.valid_duration_s == 0 and run.result.columns["compressor_on"][-1]
    assert run.metrics.starts == 0 and run.metrics.peak_known_power_w is None
    rows = {r[0]: r[1] for r in display.control_rows(run)}
    assert rows["運轉頻率範圍"] == "未運轉"
    # 匯出：最後一列有 end_sample 標記，JSON 帶期末事件
    lines = timeseries_csv(run).splitlines()
    keys = lines[0].split(",")
    assert lines[-1].split(",")[keys.index("end_sample")] == "1"
    from application.engineering.dynamic.service import timeseries_document
    document = timeseries_document(run)
    assert document["end_events"][0]["code"] == "start" and document["data"]["end_sample"] == [1]


def test_adjacent_time_steps_are_not_merged_by_the_switch_tolerance(dyn):
    from domain.engineering.dynamic.simulate import MAX_STEPS, MIN_DT_S, Schedule
    # 步數與步長的範圍內：容差最多是步長的千分之一，切換後的下一步一定讀到新值
    for dt, t1 in ((MIN_DT_S, 3 * MIN_DT_S), (1.0, 999_999.0), (30.0, 10800.0)):
        s = Schedule(((0.0, 0.0), (t1, 1.0)), "step")
        assert s.at(t1, left=True) == 0.0 and s.at(t1 + dt, left=True) == 1.0 and s.at(t1 - dt) == 0.0 and s.at(t1) == 1.0
    with pytest.raises(ScenarioError, match="時間步數"):
        dyn.run(doc(duration_s=1.0, dt_s=MIN_DT_S / 10))
    with pytest.raises(ScenarioError, match="時間步數"):
        dyn.run(doc(duration_s=(MAX_STEPS + 1) * 1.0, dt_s=1.0))


def test_envelope_notes_reach_the_comparison(dyn):
    from domain.engineering.dynamic.control import ENVELOPE_NOTES
    base = dyn.run(doc(room=False, duration_s=300, control={"room_thermostat": False}))
    tight = dyn.run(doc(room=False, duration_s=300, control={"room_thermostat": False, "envelope_te_max_k": 270.0}))
    assert ENVELOPE_NOTES["te_max"] in tight.result.notes
    cmp = compare(base, tight)
    assert any("類比壓縮機運轉範圍圖" in d and "方案" in d for d in cmp.disclosures)
    assert not any("類比壓縮機運轉範圍圖" in d for d in compare(base, base).disclosures)


def test_anti_windup_replay_reports_earlier_divergence_of_the_control_case():
    from application.engineering.dynamic.verification import _replay_pi
    cold = [280.0, 284.0, 284.0, 280.6, 284.0, 284.0, 284.0, 281.0]
    vf = _vf(cold, [30.0, 60.0, 60.0, 54.0, 60.0, 60.0, 60.0, 58.0], kp=40.0, ti=5.0)
    # 用模型的 PI 產生紀錄，讓重放對得上
    integral, out = 0.0, [30.0]
    for k in range(1, len(cold)):
        e = cold[k] - 280.0
        raw = 30.0 + 40.0 * e + integral
        if not ((raw >= 60 and e > 0) or (raw <= 30 and e < 0)):
            integral += 40.0 * e / 5.0
            raw = 30.0 + 40.0 * e + integral
        out.append(min(60.0, max(30.0, raw)))
    vf["frequency"] = out
    assert out[3] < 60.0 and out[4] == 60.0  # 第一段飽和後離開，再進入第二段
    r = _replay_pi(vf, 4, 7)
    assert r["mismatch"] == 0.0 and r["windup_hz"] == 60.0
    assert r["earlier_divergence_hz"] > 1.0  # 對照在第二段之前（第 3 個取樣）就已經和紀錄不同
    assert _replay_pi(vf, 1, 3)["earlier_divergence_hz"] == 0.0

# ---- 顯示：不使用程式的科學記號 ----
@pytest.mark.parametrize("value, digits, text", [
    (1e-6, 6, "0.000001"), (13198, 4, "13198"), (1234567.891, 4, "1234568"), (0.000243, 2, "0.00024"), (3.2e-13, 2, "≈0"),
    (1.5e15, 3, "1500000000000000"), (-2.7e-11, 4, "≈0"), (8.15462722598e-07, 4, "0.0000008155"), (0.1 + 0.2, 6, "0.3"), (-2.4e-4, 4, "-0.00024"), (60.0, 6, "60"), (0.0, 4, "0"), (9.999, 3, "10"),
    (299.15, 4, "299.1"), (5e-7, 3, "0.0000005"), (1e-9, 3, "0.000000001")])
def test_plain_number_text_has_no_exponent_notation(value, digits, text):
    from domain.number_text import plain
    assert plain(value, digits) == text == display.fmt(value, digits)


@pytest.mark.parametrize("value", [0.5, 12.25, 1013.25, 0.012345678, 99999.4, 123456.0, 1e-4, 7.5e-5])
def test_plain_matches_general_format_where_that_has_no_exponent(value):
    from domain.number_text import plain, signed
    for digits in (3, 4, 6):
        general = f"{value:.{digits}g}"
        if "e" not in general:
            assert plain(value, digits) == general and signed(value, digits) == "+" + general
        assert "e" not in plain(value, digits)
    assert signed(-1.5, 3) == "-1.5" and signed(0.0) == "+0" and signed(3e-12) == "≈0"


@pytest.mark.parametrize("value, text", [(1e-9, "十億分之一"), (1e-12, "兆分之一"), (5e-3, "千分之五"), (1e-6, "百萬分之一"),
                                         (0.1, "十分之一"), (2.5e-3, "0.0025"), (0.05, "百分之五"), (1e-7, "千萬分之一")])
def test_ratio_is_written_as_a_chinese_fraction(value, text):
    from domain.number_text import ratio
    assert ratio(value) == text
