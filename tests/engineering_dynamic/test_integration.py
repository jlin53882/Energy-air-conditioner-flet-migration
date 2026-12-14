"""WP3：時間積分——解析解、收斂階數、能量平衡、零負載／停機、終止原因與部分結果。"""

from __future__ import annotations

import copy
import math

import pytest

from domain.engineering.dynamic.simulate import CANCELLED, COMPLETED, OUT_OF_RANGE, SOLVER_FAILED

from .conftest import TANK_ONLY, doc


def _tank(dyn, **changes):
    return dyn.run({**copy.deepcopy(TANK_ONLY), **changes})


def test_tank_relaxation_matches_analytic_solution(dyn):
    # 只有環境熱交換：C·dT/dt = UA·(T_amb − T) → T(t) = T_amb + (T0 − T_amb)·exp(−UA·t/C)
    run = _tank(dyn, duration_s=36000, dt_s=600)
    c = run.result.columns
    ua, cap = run.scenario.plant.cold_tank_ua_w_k, c["C_cold_j_k"][0]
    amb = run.scenario.ambient_k.at(0.0)
    for name, t0 in (("cold_tank_k", 278.15), ("hot_tank_k", 333.15)):
        exact = amb + (t0 - amb) * math.exp(-ua * 36000 / cap)
        assert c[name][-1] == pytest.approx(exact, abs=1e-6)
    assert c["cold_tank_k"][-1] > 278.15 and c["hot_tank_k"][-1] < 333.15


def test_heun_is_second_order_and_euler_first_order(dyn):
    def error(method, dt):
        run = _tank(dyn, duration_s=36000, dt_s=dt, method=method, overrides={"P.TANK.UA": 40.0})
        c = run.result.columns
        amb = run.scenario.ambient_k.at(0.0)
        exact = amb + (333.15 - amb) * math.exp(-40.0 * 36000 / c["C_hot_j_k"][0])
        return abs(c["hot_tank_k"][-1] - exact)

    assert error("heun", 1800) / error("heun", 900) == pytest.approx(4.0, rel=0.15)
    assert error("euler", 1800) / error("euler", 900) == pytest.approx(2.0, rel=0.15)
    assert error("heun", 900) < error("euler", 900) / 20


def test_constant_pump_heat_gives_exact_linear_rise(dyn):
    # 定功率：零環境熱導、只有泵熱 → dT/dt = Q/C 為常數，Heun 與 Euler 都是精確解
    run = _tank(dyn, duration_s=3600, overrides={"P.TANK.UA": 0.0},
                manual={"compressor_on": False, "fcu_on": False, "cold_pump_hz": 60, "hot_pump_hz": 60})
    c = run.result.columns
    q, cap = c["Q_cold_pump_heat_w"][0], c["C_cold_j_k"][0]
    assert q > 0
    assert c["cold_tank_k"][-1] - 278.15 == pytest.approx(q * 3600 / cap, rel=1e-10)


def test_zero_heat_transfer_and_stopped_plant_keeps_state(dyn):
    run = _tank(dyn, overrides={"P.TANK.UA": 0.0})
    c = run.result.columns
    assert c["cold_tank_k"][-1] == 278.15 and c["hot_tank_k"][-1] == 333.15
    assert run.result.energies_j["P_comp_el_w"] == 0.0
    assert run.metrics.cop["循環"].value is None and run.metrics.cop["循環"].status == "undefined"


def test_energy_balance_closes_for_tanks_and_room(base_run):
    m = base_run.metrics
    for key in ("cold_tank", "hot_tank", "room"):
        assert abs(m.balance_residual_j[key]) <= 1e-9 * max(abs(m.storage_change_j[key]), 1.0), key
    # 冰水桶：儲能變化 = FCU 得熱 + 泵熱 + 環境得熱 − 蒸發器取熱
    e = m.energies_j
    net = e["Q_cool_useful_w"] + e["Q_cold_pump_heat_w"] + e["Q_cold_tank_ambient_w"] - e["Q_e_water_w"]
    assert m.storage_change_j["cold_tank"] == pytest.approx(net, rel=1e-9)
    # 冷媒側：Q_c = Q_e + W_r（整段積分後仍成立）
    assert e["Q_c_cycle_w"] == pytest.approx(e["Q_e_cycle_w"] + e["W_r_w"], rel=1e-9)
    # 冷凝熱只會去熱水或室外，不會重複計
    assert e["Q_c_cycle_w"] == pytest.approx(e["Q_c_water_w"] + e["Q_outdoor_reject_w"], rel=1e-9)


def test_room_moisture_is_conserved(base_run):
    c, dt, n = base_run.result.columns, base_run.result.dt_s, base_run.result.steps
    room = base_run.scenario.plant.room
    m_da = room.air_volume_m3 * room.air_density_kg_m3 * room.moisture_buffer_factor
    # 以步初變化率做同權重積分需要預測點；這裡用獨立的梯形估計，容許截斷誤差
    integral = sum(0.5 * (c["m_w_room_net_kg_s"][i] + c["m_w_room_net_kg_s"][i + 1]) * dt for i in range(n))
    assert m_da * (c["room_w"][n] - c["room_w"][0]) == pytest.approx(integral, rel=2e-2)
    assert all(0.0 < rh < 1.0 for rh in c["room_rh"])


def test_halving_the_time_step_converges(dyn):
    # 時間步長收斂：同一段連續運轉（不含啟停事件），30 s 與 15 s 的結果差距遠小於 60 s 與 30 s 的差距
    def final(dt):
        r = dyn.run(doc(duration_s=600, dt_s=dt, manual={"mode": "dual", "frequency_hz": 60}))
        assert r.result.termination == COMPLETED
        return r.result.columns["cold_tank_k"][-1], r.result.energies_j["P_comp_el_w"]

    (t60, _e60), (t30, e30), (t15, e15) = final(60), final(30), final(15)
    assert abs(t30 - t15) < 0.5 * abs(t60 - t30)
    assert abs(t30 - t15) < 5e-3  # K
    assert abs(e30 - e15) / e15 < 1e-4


def test_time_axis_is_monotonic_and_starts_at_zero(base_run):
    t = base_run.result.columns["time_s"]
    assert t[0] == 0.0 and all(b - a == base_run.result.dt_s for a, b in zip(t, t[1:]))
    assert base_run.result.valid_duration_s == t[-1] == 600.0
    lengths = {len(v) for v in base_run.result.columns.values()}
    assert lengths == {len(t)}


def test_solver_failure_stops_and_reports_valid_range_without_filling(dyn):
    # 冰水泵被要求以沒有資料的頻率運轉 → 第一步就失敗：沒有任何時間點、有效時間為 0，不以其他值填補
    scn, _ = dyn.build(doc(duration_s=600))
    from dataclasses import replace

    from domain.engineering.dynamic.plant import Controls, RefMode
    from domain.engineering.dynamic.simulate import simulate

    bad = replace(scn, manual=None)
    result = simulate(replace(bad, manual=Controls(True, 60.0, RefMode.COOL_AIR, 15.0, 60.0, True)), dyn.properties)
    assert result.termination == SOLVER_FAILED and result.steps == 0 and result.valid_duration_s == 0.0
    assert result.columns == {} or len(result.columns.get("time_s", [])) == 0


def test_out_of_range_state_ends_run_with_consistent_energy(dyn):
    # 無負載、強制連續運轉：冰水桶降到模型下限即終止；能量只累積到最後一個被接受的時間步
    run = dyn.run(doc(duration_s=7200, room=False, fcu_on=0, manual={"mode": "cool_air", "frequency_hz": 60, "fcu_on": False},
                      initial={"cold_tank_k": 283.15, "hot_tank_k": 303.15}))
    r = run.result
    assert r.termination == OUT_OF_RANGE and 0 < r.valid_duration_s < 7200
    assert "超出" in r.message
    assert run.metrics.coverage == pytest.approx(r.valid_duration_s / 7200)
    c = r.columns
    assert r.energies_j["P_comp_el_w"] == pytest.approx(c["E_P_comp_el_j"][-1])
    assert c["cold_tank_k"][-1] >= 273.65
    assert abs(run.metrics.balance_residual_j["cold_tank"]) < 1e-6 * abs(run.metrics.storage_change_j["cold_tank"])


def test_cancel_returns_partial_result_with_reason(dyn):
    calls = {"n": 0}

    def cancelled():
        calls["n"] += 1
        return calls["n"] > 5

    run = dyn.run(doc(duration_s=600), cancelled=cancelled)
    assert run.result.termination == CANCELLED and run.result.valid_duration_s == 150.0
    assert run.metrics.coverage == pytest.approx(0.25)
    assert "取消" in run.result.message


def test_progress_reports_simulated_time(dyn):
    seen = []
    dyn.run(doc(duration_s=1200), progress=lambda done, total: seen.append((done, total)))
    assert seen[-1] == (1200.0, 1200.0) and all(total == 1200.0 for _, total in seen)
    assert [d for d, _ in seen] == sorted(d for d, _ in seen)


def test_invalid_step_or_method_is_rejected(dyn):
    from application.engineering.dynamic.build import ScenarioError

    for bad in ({"dt_s": 0}, {"duration_s": 100, "dt_s": 30}, {"method": "rk45"}):
        with pytest.raises((ValueError, ScenarioError)):
            dyn.run(doc(**bad))
