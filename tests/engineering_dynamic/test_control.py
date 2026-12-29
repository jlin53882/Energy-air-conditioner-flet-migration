"""WP4：控制策略——遲滯、最短啟停時間、限制優先、流路切換、需求衝突、感測器無效、變頻 PI。"""

from __future__ import annotations

import math

import pytest

from domain.engineering.dynamic.control import ControlConfig, Measurements, Supervisor
from domain.engineering.dynamic.plant import RefMode

from .conftest import doc

C = 273.15


def _m(cold_c, hot_c=30.0, **kw):
    return Measurements(cold_c + C, hot_c + C, **kw)


def _run(sup, series, dt=10.0, **kw):
    """series：每個取樣的 (冰水桶 °C, 熱水桶 °C)。"""
    return [sup.update(i * dt, _m(c, h, **kw), True, False) for i, (c, h) in enumerate(series)]


def test_hysteresis_starts_above_on_and_stops_below_off():
    sup = Supervisor(ControlConfig(min_off_s=0.0))
    out = _run(sup, [(7.5, 30), (8.0, 30), (7.5, 30), (7.01, 30), (7.0, 30), (7.5, 30), (8.0, 30)])
    assert [u.compressor_on for u in out] == [False, True, True, True, False, False, True]
    assert sup.starts == 2 and [e.code for e in sup.events] == ["start", "stop", "start"]
    assert [e.time_s for e in sup.events] == [10.0, 40.0, 60.0]  # 事件時間 = 生效的取樣時間


def test_minimum_off_time_blocks_restart_until_elapsed():
    sup = Supervisor(ControlConfig(min_off_s=180.0))
    series = [(9, 30), (6.9, 30)] + [(9, 30)] * 25
    out = _run(sup, series)
    on = [u.compressor_on for u in out]
    assert on[0] and not on[1]
    restart = next(i for i in range(2, len(on)) if on[i])
    assert restart * 10.0 - 10.0 == 180.0  # 停機於 t = 10 s，恰好 180 s 後才允許再啟動
    assert not any(on[1:restart])


def test_minimum_on_time_holds_compressor_but_limit_stop_overrides_it():
    sup = Supervisor(ControlConfig(min_off_s=0.0, min_on_s=120.0))
    out = _run(sup, [(9, 30)] + [(6, 30)] * 14)
    on = [u.compressor_on for u in out]
    assert all(on[:12]) and not on[12]  # 120 s 內即使已低於停機溫度仍維持運轉
    limited = Supervisor(ControlConfig(min_off_s=0.0, min_on_s=600.0, limit_condensing_k=60 + C))
    limited.update(0.0, _m(9), True, False)
    u = limited.update(10.0, _m(9, condensing_k=61 + C), True, False)
    assert not u.compressor_on and limited.events[-1].code == "limit_stop"  # 限制優先於最短運轉時間
    assert "非設備保護規格" in limited.events[-1].message


@pytest.mark.parametrize("kw,text", [({"discharge_k": 111 + C}, "排氣溫度"), ({"condensing_k": 60 + C}, "冷凝溫度"),
                                     ({"evaporator_water_out_k": 3.9 + C}, "防凍")])
def test_each_model_limit_stops_the_compressor(kw, text):
    sup = Supervisor(ControlConfig(min_off_s=0.0, limit_discharge_k=110 + C, limit_condensing_k=60 + C, limit_freeze_k=4 + C))
    sup.update(0.0, _m(9), True, False)
    assert not sup.update(10.0, _m(9, **kw), True, False).compressor_on
    assert text in sup.events[-1].message


def test_limits_disabled_when_none():
    sup = Supervisor(ControlConfig(min_off_s=0.0))
    sup.update(0.0, _m(9), True, False)
    assert sup.update(10.0, _m(9, discharge_k=500.0, condensing_k=400.0), True, False).compressor_on


def test_hot_tank_limit_switches_to_outdoor_rejection_and_returns_after_dwell():
    sup = Supervisor(ControlConfig(min_off_s=0.0, mode_dwell_s=60.0))
    series = [(12, 35), (12, 40), (12, 40.5)] + [(12, 37.9)] * 8
    out = _run(sup, series)
    modes = [u.mode for u in out]
    assert modes[0] is RefMode.DUAL and modes[1] is RefMode.COOL_AIR
    back = next(i for i in range(2, len(modes)) if modes[i] is RefMode.DUAL)
    assert back * 10.0 - 10.0 >= 60.0  # 切換後至少停留 60 s
    assert [e.code for e in sup.events].count("mode") == 2
    assert sup.starts == 1  # 流路切換不算啟停


def test_no_heat_recovery_always_rejects_outdoors():
    sup = Supervisor(ControlConfig(min_off_s=0.0, heat_recovery=False))
    assert sup.update(0.0, _m(12, 25), True, False).mode is RefMode.COOL_AIR


def test_heating_service_follows_hot_tank_and_uses_outdoor_source_when_cold_tank_is_low():
    sup = Supervisor(ControlConfig(service="heating", min_off_s=0.0, hot_on_k=42 + C, hot_off_k=45 + C, mode_dwell_s=0.0))
    out = _run(sup, [(12, 41), (12, 44), (4.9, 44), (4.9, 45.1), (4.9, 43), (4.9, 41.9)])
    assert [u.compressor_on for u in out] == [True, True, True, False, False, True]
    assert out[0].mode is RefMode.DUAL and out[2].mode is RefMode.HEAT_AIR
    assert out[1].mode is RefMode.DUAL  # 供熱時熱水桶超過冷房用的上限不會改走室外排熱


def test_conflict_cold_tank_low_and_hot_tank_full_stops_with_reason():
    # 熱水桶 43 °C 時供熱需求已解除（45 °C 解除、42 °C 才再叫），只剩冷房需求，且冰水側因防凍停用：兩個板式換熱器都不能用
    sup = Supervisor(ControlConfig(service="dual", min_off_s=0.0, hot_on_k=42 + C, hot_off_k=45 + C))
    assert sup.update(0.0, _m(9, 45), True, True).mode is RefMode.COOL_AIR
    sup.plate_evap_ok, sup.evap_return_k = False, 14 + C
    u = sup.update(10.0, _m(9, 43), True, True)
    assert not u.compressor_on and sup.events[-1].code == "no_valid_mode" and "需求衝突" in sup.events[-1].message
    assert not sup.update(20.0, _m(9, 43), True, True).compressor_on  # 沒有可用流路時不會重新啟動


def test_invalid_sensor_stops_and_recovers():
    sup = Supervisor(ControlConfig(min_off_s=0.0))
    sup.update(0.0, _m(9), True, False)
    for bad in (None, math.nan, math.inf):
        u = sup.update(10.0, Measurements(bad, 30 + C), True, False)
        assert not u.compressor_on
    codes = [e.code for e in sup.events]
    assert codes.count("sensor_invalid") == 1  # 持續無效不重複發事件
    assert sup.update(40.0, _m(9), True, False).compressor_on
    assert [e.code for e in sup.events][-2:] == ["sensor_restored", "start"]


def test_no_load_never_starts():
    sup = Supervisor(ControlConfig())
    assert not any(u.compressor_on for u in _run(sup, [(6.0, 30)] * 50))
    assert sup.starts == 0 and not sup.events


def test_vfd_output_is_clamped_rate_limited_and_starts_bumpless():
    cfg = ControlConfig(strategy="vfd", min_off_s=0.0, vfd_min_hz=50.0, vfd_max_hz=60.0, vfd_rate_hz_per_s=0.5, vfd_kp_hz_per_k=10.0,
                        vfd_ti_s=300.0, vfd_target_k=7.5 + C)
    sup = Supervisor(cfg)
    out = _run(sup, [(20, 30)] * 40)
    f = [u.frequency_hz for u in out]
    assert f[0] == 50.0  # 由最低頻率起步
    assert all(50.0 <= x <= 60.0 for x in f) and max(f) == 60.0
    assert max(b - a for a, b in zip(f, f[1:])) <= 0.5 * 10.0 + 1e-9  # 變化率限制
    assert f[1] == 55.0 and f[2] == 60.0


def test_vfd_anti_windup_stops_integrating_while_saturated():
    cfg = ControlConfig(strategy="vfd", min_off_s=0.0, vfd_rate_hz_per_s=100.0, cold_off_k=0.0)
    sup = Supervisor(cfg)
    _run(sup, [(20, 30)] * 200)  # 長時間飽和在上限
    assert sup.integral_hz == 0.0  # 飽和期間沒有累積積分
    # 誤差反號後立刻離開上限，而不是等積分項放掉
    u = sup.update(2000.0, _m(7.0), True, False)
    assert u.frequency_hz < 60.0


def test_vfd_deadband_holds_output():
    cfg = ControlConfig(strategy="vfd", min_off_s=0.0, vfd_rate_hz_per_s=100.0, vfd_target_k=7.5 + C, vfd_deadband_k=0.1, cold_off_k=0.0)
    sup = Supervisor(cfg)
    sup.update(0.0, _m(9.0), True, False)
    a = sup.update(10.0, _m(7.55), True, False).frequency_hz
    b = sup.update(20.0, _m(7.45), True, False).frequency_hz
    assert a == b == 50.0 + sup.integral_hz


def test_sample_period_holds_outputs_between_samples():
    sup = Supervisor(ControlConfig(min_off_s=0.0, sample_s=60.0))
    out = _run(sup, [(9, 30)] + [(6, 30)] * 8)
    on = [u.compressor_on for u in out]
    assert all(on[:6]) and not on[6]  # 60 s 取樣一次：t = 10–50 s 維持上一次的輸出


def test_room_thermostat_switches_fcu_with_band():
    sup = Supervisor(ControlConfig(room_thermostat=True, room_setpoint_k=26 + C, room_band_k=0.5))
    seq = [27.0, 26.2, 25.5, 25.4, 26.2, 26.5]
    out = [sup.update(i * 10.0, _m(9, room_k=t + C), True, False).fcu_on for i, t in enumerate(seq)]
    assert out == [True, True, False, False, False, True]
    assert [e.code for e in sup.events if e.code.startswith("fcu")] == ["fcu_off", "fcu_on"]


def test_supervisor_is_deterministic():
    series = [(8 + 2 * math.sin(i / 5), 30 + i * 0.2) for i in range(200)]
    a, b = Supervisor(ControlConfig()), Supervisor(ControlConfig())
    assert _run(a, series) == _run(b, series) and a.events == b.events


def test_controller_is_called_once_per_accepted_step_not_per_stage(dyn):
    # Heun 每步評估兩次設備模型，但控制器只取樣一次：事件時間都是時間步的整數倍，啟動次數與事件一致
    run = dyn.run(doc(duration_s=3600))
    r = run.result
    assert all(e.time_s % r.dt_s == 0 for e in r.events)
    assert r.starts == sum(e.code == "start" for e in r.events)
    on = r.columns["compressor_on"][:-1]  # 最後一列是期末取樣：終點的啟動不計入整段
    assert sum(1 for a, b in zip([False, *on], on) if b and not a) == r.starts
    # 這個情境剛好在終點（3600 s）啟動：事件另列於 end_events，最後一列顯示運轉
    assert [(e.time_s, e.code) for e in r.end_events] == [(3600.0, "start")] and r.columns["compressor_on"][-1]
    for e in r.events:
        if e.code in ("stop", "limit_stop", "no_valid_mode"):
            i = int(e.time_s / r.dt_s)
            assert not on[i] and on[i - 1]


def test_minimum_off_time_holds_in_closed_loop(dyn):
    run = dyn.run(doc(duration_s=5400))
    events = [(e.time_s, e.code) for e in run.result.events if e.code in ("start", "stop", "limit_stop", "no_valid_mode")]
    stops = [t for t, code in events if code != "start"]
    for stop in stops:
        following = [t for t, code in events if code == "start" and t > stop]
        if following:
            assert following[0] - stop >= 180.0
    assert len(stops) >= 1
