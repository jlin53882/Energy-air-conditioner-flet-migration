"""外部工程審查（PR #19／#20）的回歸測試：需求與流路、未知電能、限制時段、服務比較、輸入檢查、單位與字型。

每一項都先重現過舊行為；這裡固定的是修正後的規則，不是某一次執行的數字。
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import replace

import pytest

from application.engineering.dynamic import display
from application.engineering.dynamic.build import ScenarioError, build_scenario
from application.engineering.dynamic.cases import find_variant
from application.engineering.dynamic.service import compare, limit_text, timeseries_csv, timeseries_document
from domain.engineering.dynamic.control import ControlConfig, Measurements, Supervisor
from domain.engineering.dynamic.energy import comparable
from domain.engineering.dynamic.plant import RefMode

from .conftest import doc

C = 273.15
DUAL_KW = {"service": "dual", "min_off_s": 0.0, "hot_on_k": 42 + C, "hot_off_k": 45 + C}


def _m(cold_c, hot_c, **kw):
    return Measurements(cold_c + C, hot_c + C, room_k=26 + C, **kw)


def _dual(**kw):
    return Supervisor(ControlConfig(**{**DUAL_KW, **kw}))


# ====================================================================== A 需求與流路
@pytest.mark.parametrize("hot_load", [False, True])
def test_heat_call_alone_never_starts_outdoor_rejection(dyn, cases, hot_load):
    """審查的最小案例：冰水桶 6.8 °C、熱水桶 41 °C，只有供熱呼叫。舊版以 60 Hz 啟動只向室外排熱的流路。"""
    sup = Supervisor(dyn.build(find_variant(cases, "D04-DUAL"))[0].control)
    for t, cold in ((0, 6.8), (30, 6.4), (60, 6.1)):
        u = sup.update(t, _m(cold, 41), True, hot_load)
        assert (sup.cool_demand, sup.heat_demand) == (False, True)
        assert u.compressor_on and u.mode is RefMode.DUAL and u.hot_load_on is hot_load
    assert sup.unmet() == (False, False, "")


@pytest.mark.parametrize("cold,hot,demand,mode", [
    (7.5, 43.5, (False, False), None),  # 兩個都在遲滯帶內、沒有前態：沒有需求
    (8.0, 45.0, (True, False), RefMode.COOL_AIR),  # 恰等於冷房啟動、供熱解除
    (7.99, 45.0, (False, False), None), (8.0, 39.99, (True, True), RefMode.DUAL),
    (7.0, 42.0, (False, True), RefMode.DUAL),  # 恰等於供熱啟動
    (7.0, 42.01, (False, False), None), (9.0, 41.0, (True, True), RefMode.DUAL),  # 冷熱並存：餘熱回收的 40 °C 上限不擋供熱
    (5.0, 41.0, (False, True), RefMode.HEAT_AIR), (5.01, 41.0, (False, True), RefMode.DUAL),  # 冰水桶下限兩側
])
def test_path_matches_the_demand_at_and_around_thresholds(cold, hot, demand, mode):
    sup = _dual()
    u = sup.update(0.0, _m(cold, hot), True, False)
    assert (sup.cool_demand, sup.heat_demand) == demand and u.compressor_on is (mode is not None)
    if mode is not None:
        assert u.mode is mode


def test_same_temperature_inside_the_band_depends_on_the_previous_call():
    calling, idle = _dual(), _dual()
    calling.update(0.0, _m(6.5, 42), True, False)
    idle.update(0.0, _m(6.5, 45), True, False)
    a, b = calling.update(30.0, _m(6.5, 43.5), True, False), idle.update(30.0, _m(6.5, 43.5), True, False)
    assert a.compressor_on and a.mode is RefMode.DUAL and not b.compressor_on


def test_surplus_recovery_limit_still_applies_without_a_heat_call():
    """40／38 °C 沒有放寬：只有冷房需求時，熱水桶到 40 °C 仍改排室外，≤ 38 °C 且停留夠久才回復。"""
    sup = Supervisor(ControlConfig(min_off_s=0.0, mode_dwell_s=60.0))
    modes = [sup.update(t, _m(12, hot), True, False).mode
             for t, hot in ((0, 39.9), (30, 40.0), (60, 38.1), (90, 38.0), (120, 38.0))]
    assert modes == [RefMode.DUAL, RefMode.COOL_AIR, RefMode.COOL_AIR, RefMode.DUAL, RefMode.DUAL]


def test_demand_change_while_running_switches_or_stops():
    sup = _dual(mode_dwell_s=300.0)
    assert sup.update(0.0, _m(9, 46), True, False).mode is RefMode.COOL_AIR
    # 冷房還在叫、熱水桶降到 42 °C：現在的流路仍有用，停留時間未到不切換；供熱記為未滿足
    u = sup.update(30.0, _m(9, 42), True, True)
    assert u.mode is RefMode.COOL_AIR and sup.unmet() == (False, True, "目前流路只能滿足另一項需求")
    # 冷房達標、只剩供熱：原流路已沒有用，不必等停留時間
    u = sup.update(60.0, _m(7, 41.9), True, True)
    assert u.compressor_on and u.mode is RefMode.DUAL and sup.starts == 1
    # 供熱解除、冷房再叫：改排室外，壓縮機不停
    assert sup.update(90.0, _m(8, 45), True, False).mode is RefMode.COOL_AIR and sup.starts == 1


def test_cooling_call_never_runs_on_the_heat_only_path():
    sup = _dual(mode_dwell_s=0.0)
    assert sup.update(0.0, _m(4.9, 41), True, False).mode is RefMode.HEAT_AIR
    # 供熱解除；冷房在叫但冰水側仍因防凍停用：停機並說明，不留在只供熱的流路
    sup.evap_return_k = 14 + C
    u = sup.update(30.0, _m(9, 45), True, False)
    assert not u.compressor_on and sup.events[-1].code == "no_valid_mode"
    assert sup.unmet()[:2] == (True, False) and "板式蒸發器" in sup.unmet()[2]
    sup.update(60.0, _m(9, 44), True, False)
    assert sum(e.code in ("no_valid_mode", "no_path") for e in sup.events) == 1  # 原因沒變就不重複發事件
    assert sup.update(90.0, _m(14, 44), True, False).mode is RefMode.COOL_AIR  # 冰水側恢復可用


def test_unreachable_heating_waits_with_a_reason():
    """設定不允許熱回收時，供熱沒有可用流路：等待並說明，不啟動別的流路充數。"""
    sup = _dual(heat_recovery=False)
    u = sup.update(0.0, _m(6.5, 41), True, True)
    assert not u.compressor_on and [e.code for e in sup.events] == ["no_path"] and "供熱" in sup.events[0].message
    assert sup.unmet()[:2] == (False, True) and "板式冷凝器" in sup.unmet()[2]
    u = sup.update(30.0, _m(8, 41), True, True)
    assert u.mode is RefMode.COOL_AIR and sup.unmet() == (False, True, "目前流路只能滿足另一項需求")


def test_minimum_on_time_holds_a_useful_then_useless_path_but_not_forever():
    sup = _dual(heat_recovery=False, min_on_s=120.0)
    sup.update(0.0, _m(8, 41), True, False)
    on = [sup.update(t, _m(7, 41), True, False).compressor_on for t in (30.0, 60.0, 90.0, 120.0)]
    assert on == [True, True, True, False] and sup.events[-1].code == "no_valid_mode"


def test_minimum_off_time_is_reported_as_the_waiting_reason():
    sup = _dual(min_off_s=180.0)
    sup.update(0.0, _m(8, 44), True, False)
    sup.update(30.0, _m(7, 45), True, False)
    assert not sup.on
    sup.update(60.0, _m(8, 44), True, False)
    assert sup.unmet() == (True, False, "最短停機時間")
    assert not sup.update(209.9, _m(8, 44), True, False).compressor_on
    assert sup.update(210.0, _m(8, 44), True, False).compressor_on


def test_freeze_limit_with_only_a_cooling_call_stops_instead_of_heating():
    cold = {"Te_k": 270.0, "Tc_k": 310.0, "T_discharge_k": 340.0, "T_evap_water_out_k": 3 + C}
    cooling, heating = _dual(limit_freeze_k=4 + C), _dual(limit_freeze_k=4 + C)
    cooling.update(0.0, _m(8, 39), True, False)
    cooling.heat_demand = False
    u = cooling.enforce_limits(0.0, cold, 8 + C)
    assert not u.compressor_on and cooling.starts == 0 and [e.code for e in cooling.events] == ["limit_blocked"]
    assert cooling.unmet() == (True, False, "模型限制")
    heating.update(0.0, _m(6.5, 41), True, False)
    u = heating.enforce_limits(0.0, cold, 6.5 + C)
    assert u.compressor_on and u.mode is RefMode.HEAT_AIR


def test_sensor_fault_is_the_unmet_reason_and_recovers():
    sup = _dual()
    sup.update(0.0, _m(6.5, 41), True, False)
    assert not sup.update(30.0, Measurements(None, None, room_k=299.15), True, False).compressor_on
    assert sup.unmet() == (False, True, "感測器無效")
    assert sup.update(60.0, _m(6.5, 41), True, False).mode is RefMode.DUAL and sup.unmet()[2] == ""


def test_d04_serves_the_heat_call_in_closed_loop(dyn, cases):
    run = dyn.run({**find_variant(cases, "D04-DUAL"), "duration_s": 5400})
    cols, n = run.result.columns, run.result.steps
    for i in range(n):
        if cols["compressor_on"][i]:
            assert (cols["cool_call"][i] and cols["mode"][i] != "heat_air") or (cols["heat_call"][i] and cols["mode"][i] != "cool_air")
        assert bool(cols["unmet_reason"][i]) is bool(cols["cool_unmet"][i] or cols["heat_unmet"][i])
    d = run.metrics.demand_s
    assert d["heat_call_s"] > 0 and 0 <= d["heat_unmet_s"] <= d["heat_call_s"]
    assert max(cols["hot_tank_k"]) > 40 + C  # 舊版供熱時到 40 °C 就改排室外


# ====================================================================== B 未知電能
def _with_fan(dyn, series, **changes):
    """讓 FCU 風機功率依「第幾次評估」給值，檢查累計的缺值傳遞（Heun 每步兩次評估）。"""
    import domain.engineering.dynamic.simulate as sim
    scn, _ = dyn.build(doc(duration_s=30 * (len(series) // 2), **changes))
    real, calls = sim.evaluate, iter([*series, series[-1]])

    def fake(spec, *args, **kw):
        ev = real(spec, *args, **kw)
        ev.values["P_fcu_fan_w"] = next(calls)
        return ev

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sim, "evaluate", fake)
        return sim.simulate(scn, dyn.properties)


def test_unknown_power_stays_unknown_in_the_running_total(dyn):
    known = _with_fan(dyn, [100.0] * 6)
    assert known.columns["E_P_fcu_fan_j"] == [0.0, 3000.0, 6000.0, 9000.0] and "P_fcu_fan_w" not in known.known_subtotal_j
    mixed = _with_fan(dyn, [100.0, 100.0, 100.0, None, 100.0, 100.0])  # 第二步只有預測點未知
    assert mixed.columns["E_P_fcu_fan_j"] == [0.0, 3000.0, None, None]
    assert mixed.energies_j["P_fcu_fan_w"] is None and mixed.unknown_power_s["P_fcu_fan_w"] == 30.0
    assert mixed.known_subtotal_j["P_fcu_fan_w"] == 6000.0
    none = _with_fan(dyn, [None] * 6)
    assert none.columns["E_P_fcu_fan_j"] == [0.0, None, None, None] and none.known_subtotal_j["P_fcu_fan_w"] == 0.0
    zero = _with_fan(dyn, [0.0] * 6)
    assert zero.columns["E_P_fcu_fan_j"] == [0.0] * 4 and zero.energies_j["P_fcu_fan_w"] == 0.0


def test_known_zero_while_the_fan_is_off_is_not_unknown(dyn):
    run = dyn.run(doc(duration_s=120, fcu_on={"kind": "step", "points": [[0, 0], [60, 1]]}, control={"room_thermostat": False}))
    assert run.result.columns["E_P_fcu_fan_j"] == [0.0, 0.0, 0.0, None, None]  # 確定停用：真零；開啟後才是未知
    text = {r[0]: r for r in display.energy_rows(run)}["FCU 風機電能"]
    assert text[1] == "未知" and "已知時段小計" in text[3] and "1 分鐘" in text[3]


def test_unknown_energy_is_blank_or_null_in_every_export(base_run):
    rows = list(csv.DictReader(io.StringIO(timeseries_csv(base_run))))[1:]
    data = json.loads(json.dumps(timeseries_document(base_run)))["data"]
    for key in ("E_P_fcu_fan_j", "E_P_outdoor_fan_j", "E_P_other_j"):
        column = base_run.result.columns[key]
        assert [r[key] for r in rows] == ["" if v is None else repr(v) for v in column] and data[key] == column
        assert column[0] == 0.0
    assert rows[-1]["E_P_other_j"] == "" and data["E_P_other_j"][-1] is None
    s = base_run.summary()["metrics"]
    assert s["energies_j"]["P_other_w"] is None and s["energies_kwh"]["P_other_w"] is None and s["unknown_power_s"]["P_other_w"] == 600


def test_cop_rows_list_numerator_denominator_and_missing(base_run):
    row = {r[0]: r for r in display.cop_rows(base_run)}["系統冷房"]
    assert "kWh" in row[3] and "kWh" in row[4] and "其他用電" in row[5] and row[2] == "部分邊界"
    idle = {r[0]: r for r in display.cop_rows(base_run)}["系統供熱"]
    assert idle[1] == "未定義"  # 沒有有效熱量：未定義，不是 0


# ====================================================================== C 限制時段
def test_limit_windows_use_differences_of_the_running_totals(dyn):
    run = dyn.run(doc(duration_s=1200, outdoor_k=313.15, control={"heat_recovery": False, "limit_condensing_k": 333.15,
                                                                  "limit_discharge_k": 383.15, "limit_lift_k": None}
                      if "limit_lift_k" in ControlConfig.__dataclass_fields__ else {"heat_recovery": False}))
    m, cols = run.metrics, run.result.columns
    codes = [e.code for e in run.result.events]
    assert (m.limit_stops, m.limit_blocked) == (codes.count("limit_stop"), codes.count("limit_blocked")) and m.limit_blocked > 1
    assert len(m.limit_windows) < m.limit_events and m.limit_hold_s == sum(w["duration_s"] for w in m.limit_windows)
    w = m.limit_windows[0]
    i, j = int(w["start_s"] / 30), int(w["end_s"] / 30)
    for key in ("P_cold_pump_w", "Q_cool_useful_w", "P_comp_el_w"):
        col = cols["E_" + key[:-2] + "_j"]
        assert w["energies_j"][key] == col[j] - col[i]
    assert w["energies_j"]["P_comp_el_w"] == 0.0 and w["energies_j"]["P_cold_pump_w"] > 0 and w["energies_j"]["Q_cool_useful_w"] > 0
    assert w["energies_j"]["P_fcu_fan_w"] is None  # 風機功率未知
    text = limit_text(m)
    assert f"啟動不成立 {m.limit_blocked} 次" in text and "水泵仍耗電" in text and "不耗電也不供冷" not in text


# ====================================================================== D 比較
def test_evaluation_target_must_equal_the_control_target(dyn):
    assert dyn.run(doc(duration_s=30, setpoint_k=299.15)).metrics.service["setpoint_k"] == 299.15
    with pytest.raises(ScenarioError, match="control.room_setpoint_k"):
        dyn.run(doc(duration_s=30, setpoint_k=299.25))
    a = dyn.run(doc(duration_s=30))
    b = dyn.run(doc(duration_s=30, control={"room_setpoint_k": 299.25}))
    assert b.metrics.service["setpoint_k"] == 299.25 and not compare(a, b).comparable


def _service(m, **kw):
    return replace(m, service={**m.service, **kw})


@pytest.mark.parametrize("a,b,ok", [
    ((2.80, 0.0), (2.80 * 1.05, 0.0), True), ((2.80, 0.0), (2.80 * 1.06, 0.0), False),  # 都進帶：整段超帶仍要相近
    ((2.809, 0.0), (3.132, 0.0), False), ((2.8, None), (2.8, 0.0), False), ((2.8, None), (2.9, None), True), ((2.8, None), (3.0, None), False),
    ((0.0, 0.0), (0.0, 0.0), True), ((0.0, 0.0), (0.009, 0.0), True), ((0.0, 0.0), (0.02, 0.0), False),  # 起始已達、基準為零
    ((2.8, 0.0), (2.8, 0.26), False), ((2.8, 0.0), (2.8, 0.25), True),
])
def test_service_equivalence_checks_the_whole_period(base_run, a, b, ok):
    ma, mb = (_service(base_run.metrics, over_band_k_h=x[0], unmet_k_h=x[1]) for x in (a, b))
    got, reasons = comparable(ma, mb)
    assert got is ok and bool(reasons) is not ok
    assert comparable(mb, ma)[0] is ok  # 與誰當基準無關


def test_band_entry_and_centre_are_reported_separately(dyn):
    inside = dyn.run(doc(duration_s=60, initial={"cold_tank_k": 285.15, "hot_tank_k": 303.15, "room_k": 299.3}, internal_sensible_w=0))
    s = inside.metrics.service
    assert s["time_to_setpoint_s"] == 0.0 and s["time_to_center_s"] is None and s["over_band_k_h"] == 0.0
    rows = {r[0]: r[1] for r in display.service_rows(inside)}
    assert rows["首次進入設定帶的時間"] == "0" and rows["首次到設定值的時間"] == "未到達"


def test_different_heat_delivery_is_not_an_equal_service(dyn):
    kw = {"duration_s": 600, "control": {"service": "dual"}}
    a, b = dyn.run(doc(hot_load_on=1, **kw)), dyn.run(doc(hot_load_on=1, overrides={"P.HOT.LOAD_UA_DEMO": 400}, **kw))
    cmp = compare(a, b)
    assert any("有效熱量交付不同" in r for r in cmp.reasons) and any("42 °C 是熱水桶的啟動溫度" in d for d in cmp.disclosures)


# ====================================================================== E 輸入檢查
@pytest.mark.parametrize("change,words", [
    ({"overrides": {"P.PUMP.PF_SCENARIO": 1.2}}, ("P.PUMP.PF_SCENARIO", "1.2", "不超過 1")),
    ({"overrides": {"P.PUMP.PF_SCENARIO": 0}}, ("大於 0",)), ({"overrides": {"P.PUMP.PF_SCENARIO": -0.1}}, ("大於 0",)),
    ({"overrides": {"P.PUMP.PF_SCENARIO": float("nan")}}, ("有限",)), ({"overrides": {"P.EVAP.UA": float("inf")}}, ("有限", "W/K")),
    ({"overrides": {"P.EVAP.UA": 0}}, ("P.EVAP.UA", "大於 0 W/K")), ({"overrides": {"P.EVAP.UA": "1"}}, ("有限",)),
    ({"overrides": {"P.CMP.ETA_V_DEMO": 1.01}}, ("不超過 1",)), ({"overrides": {"P2.ROOM.RH0": 65}}, ("0–1", "百分比")),
    ({"overrides": {"P.NOPE": 1}}, ("P.NOPE",)), ({"overrides": {"P.EVAP.UA": None}}, ("P.EVAP.UA",)),
    ({"initial": {"room_rh": 1.1}}, ("initial.room_rh", "1.1", "0–1", "百分比")), ({"initial": {"room_rh": -0.01}}, ("initial.room_rh",)),
    ({"initial": {"room_rh": float("nan")}}, ("room_rh", "有限")),
    ({"outdoor_rh": {"kind": "linear", "points": [[0, 0.5], [60, 1.5]]}}, ("outdoor_rh", "60 s", "1.5")), ({"air_in_rh": 50}, ("air_in_rh",)),
    ({"outdoor_k": 30}, ("outdoor_k", "K")), ({"fcu_on": 2}, ("fcu_on",)),
    ({"control": {"hot_pump_hz": 40}}, ("control.hot_pump_hz", "40 Hz", "60 Hz", "不外插")),
    ({"control": {"cold_pump_hz": 0}}, ("control.cold_pump_hz", "通水", "20–60 Hz")),
    ({"control": {"cold_pump_hz": 19.9}}, ("20–60 Hz",)), ({"control": {"cold_pump_hz": 60.1}}, ("20–60 Hz",)),
    ({"control": {"cold_on_k": float("nan")}}, ("cold_on_k", "有限")), ({"control": {"room_setpoint_k": None}}, ("room_setpoint_k",)),
    ({"manual": {"mode": "dual", "hot_pump_hz": 0}}, ("manual.hot_pump_hz", "通水")),
])
def test_bad_inputs_are_rejected_before_solving(dyn, change, words):
    with pytest.raises(ScenarioError) as exc:
        dyn.run(doc(duration_s=30, **change))
    assert all(w in str(exc.value) for w in words), str(exc.value)


@pytest.mark.parametrize("change", [
    {"overrides": {"P.PUMP.PF_SCENARIO": 1.0}}, {"initial": {"room_rh": 0.0}}, {"initial": {"room_rh": 1.0}}, {"control": {"cold_pump_hz": 20}},
    {"outdoor_rh": 1.0}, {"manual": {"mode": "cool_air", "hot_pump_hz": 0}},
    {"manual": {"compressor_on": False, "fcu_on": False, "cold_pump_hz": 0, "hot_pump_hz": 0}},
    {"control": {"heat_recovery": False, "hot_pump_hz": 0}},
])
def test_legal_endpoints_and_stopped_pumps_are_accepted(dyn, change):
    dyn.build(doc(duration_s=30, **change))


def test_override_outside_the_registered_range_is_marked_not_hidden(dyn):
    target = "P2.FCU.B.UA_AIR"
    run = dyn.run(doc(duration_s=30, overrides={target: 350.4}))
    assert run.result.termination == "completed" and len(run.extrapolations) == 1
    assert all(w in run.extrapolations[0] for w in (target, "350.4 W/K", "233.6–329 W/K", "研究外推"))
    assert run.summary()["extrapolations"] == list(run.extrapolations) and any("研究外推" in r[0] for r in display.applicability_rows(run))
    assert any("研究外推" in d for d in compare(dyn.run(doc(duration_s=30)), run).disclosures)
    for value in (233.6, 329.0):  # 端點在範圍內：不標示，原上下界保留
        p = dyn.build(doc(duration_s=30, overrides={target: value}))[1].parameters[target]
        assert (p.lower, p.upper) == (233.6, 329.0) and "研究外推" not in p.notes
    original = dyn.build(doc(duration_s=30))[1].parameters[target]
    assert (original.si_value, original.lower, original.upper) == (292.0, 233.6, 329.0)


def test_direct_override_and_sweep_paths_agree_and_errors_stay_local(dyn):
    base = doc(duration_s=30)
    points = dyn.sweep(base, "param:P.PUMP.PF_SCENARIO", [0.85, 1.2, 0.9])
    with pytest.raises(ScenarioError) as direct:
        dyn.run(doc(duration_s=30, overrides={"P.PUMP.PF_SCENARIO": 1.2}))
    assert points[1].run is None and points[1].error == str(direct.value)
    assert points[0].run.result.columns == dyn.run(base).result.columns and points[2].run.result.complete


def test_one_bad_variant_does_not_affect_the_other_cases(dyn, cases):
    from application.engineering.dynamic.study import run_study
    picked = [c for c in cases if c.case_id in ("D02", "D09")]
    ids = picked[1].variant_ids
    bad = tuple({**v, "control": {**v.get("control", {}), "cold_pump_hz": 10}} if v["scenario_id"] == ids[0] else v for v in picked[1].variants)
    out = run_study(dyn, [picked[0], replace(picked[1], variants=bad)], limit_duration_s=60, skip_sweeps=True)
    assert list(out.case("D09").errors) == [ids[0]] and out.case("D09").status == "partial"
    assert out.case("D02").status == "completed" and all(v in out.runs for v in ids[1:])


# ====================================================================== F 單位與字型
def test_pi_parameter_units_match_the_controller(inputs):
    from domain.engineering.dimensions import unit_dimension
    reg = build_scenario(inputs[0], doc(duration_s=30, control={"strategy": "vfd"}))[1].parameters
    units = {pid: (reg[pid].si_value, reg[pid].si_unit) for pid in ("P2.VFD.KP", "P2.VFD.TI", "P2.VFD.RATE")}
    assert units == {"P2.VFD.KP": (10.0, "Hz/K"), "P2.VFD.TI": (300.0, "s"), "P2.VFD.RATE": (0.5, "Hz/s")}
    hz, k, s = unit_dimension("1/s"), unit_dimension("K"), unit_dimension("s")
    assert unit_dimension("Hz/K") == tuple(a - b for a, b in zip(hz, k)) and unit_dimension("Hz/s") == tuple(a - b for a, b in zip(hz, s))


def test_pi_output_follows_kp_ti_and_the_rate_limit():
    cfg = ControlConfig(strategy="vfd", min_off_s=0.0, vfd_target_k=7.5 + C, cold_off_k=0.0, vfd_rate_hz_per_s=100.0)
    sup = Supervisor(cfg)
    sup.update(0.0, _m(8.0, 30), True, False)
    # f = 50 + Kp·e + Kp·e·Δt/Ti = 50 + 10×0.5 + 10×0.5×30/300
    assert sup.update(30.0, _m(8.0, 30), True, False).frequency_hz == pytest.approx(55.5)
    slow = Supervisor(replace(cfg, vfd_rate_hz_per_s=0.5))
    slow.update(0.0, _m(12.0, 30), True, False)
    assert slow.update(10.0, _m(12.0, 30), True, False).frequency_hz == 55.0  # 0.5 Hz/s × 10 s


@pytest.fixture
def fonts(monkeypatch):
    """可重新註冊字型的環境（結束後還原）。"""
    from reportlab.pdfbase import pdfmetrics

    from infrastructure.engineering_reports import pdf
    try:
        pdf.register_font()
    except pdf.PdfFontError:
        pytest.skip("系統沒有可載入的 CJK 字型")
    monkeypatch.setattr(pdf, "FONT_NAME", "ReportCJKTest")
    monkeypatch.setattr(pdf, "_FALLBACKS", [])
    yield pdf
    for name in [n for n in pdfmetrics._fonts if n == "ReportCJKTest"]:
        del pdfmetrics._fonts[name]


def test_unloadable_font_file_falls_back_to_the_next_candidate(fonts, tmp_path, monkeypatch):
    broken = tmp_path / "NotoSansCJK-Regular.ttc"
    broken.write_bytes(b"not a font")
    monkeypatch.setattr(fonts, "FONT_CANDIDATES", ((str(broken), 0), *fonts.FONT_CANDIDATES))
    assert fonts.register_font() != str(broken)
    assert {ord(x) for x in "冷凍空調繁體中文"} <= fonts._GLYPHS["ReportCJKTest"]
    stats = fonts.markdown_to_pdf("# 冷凍空調\n\n有效冷量 19.97 kWh\n", tmp_path / "x.pdf", base_dir=tmp_path, title="t", work_dir=tmp_path / "f")
    assert (tmp_path / "x.pdf").stat().st_size > 1000 and stats["unrenderable_chars"] == 0


def test_postscript_outline_collection_is_skipped(fonts, monkeypatch):
    """ReportLab 對 PostScript 輪廓的 TTC 拋 TTFError：要試下一個候選，不是整份 PDF 失敗。"""
    real, seen = fonts.TTFont, []

    def load(name, path, **kw):
        seen.append(path)
        if len(seen) == 1:
            raise fonts.TTFError("TTC file: postscript outlines are not supported")
        return real(name, path, **kw)

    good = next(x for x in fonts.FONT_CANDIDATES if fonts.Path(x[0]).is_file())
    monkeypatch.setattr(fonts, "TTFont", load)
    monkeypatch.setattr(fonts, "FONT_CANDIDATES", (good, good))
    assert fonts.register_font() == good[0] and len(seen) >= 2


def test_no_usable_font_is_reported_with_reasons(fonts, tmp_path, monkeypatch):
    broken = tmp_path / "bad.ttc"
    broken.write_bytes(b"x")
    monkeypatch.setattr(fonts, "FONT_CANDIDATES", ((str(broken), 0),))
    with pytest.raises(fonts.PdfFontError, match="bad.ttc"):
        fonts.register_font()
    monkeypatch.setattr(fonts, "FONT_CANDIDATES", ((str(tmp_path / "none.ttc"), 0),))
    with pytest.raises(fonts.PdfFontError, match="未安裝"):
        fonts.register_font()
