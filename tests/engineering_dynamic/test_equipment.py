"""WP2：設備模型——泵、濕盤管（乾工況、能量一致、極限、露點連續）、頻率適用域。"""

from __future__ import annotations

import math

import pytest

from domain.engineering.dynamic import moist_air as psy
from domain.engineering.dynamic.plant import OutOfDataRange, PumpSpec
from domain.engineering.dynamic.wet_coil import (
    WATER_CP_J_KG_K,
    CoilParameters,
    coil_performance,
    counterflow_effectiveness,
    invariant_violations,
    water_side_ua,
)

from .conftest import doc

COIL = CoilParameters("B", 0.22, 292.0, 5538.0, 0.62, 0.8)
PUMP = PumpSpec(((40.0, 0.43), (50.0, 0.56), (60.0, 0.62)), ((40.0, 241.4), (50.0, 320.7), (60.0, 391.9)), 0.85, 20.0)


def test_pump_interpolates_inside_data_and_refuses_extrapolation():
    assert PUMP.flow_kg_s(60.0) == 0.62
    assert PUMP.flow_kg_s(45.0) == pytest.approx(0.495)
    for hz in (39.0, 61.0):
        with pytest.raises(OutOfDataRange):
            PUMP.flow_kg_s(hz)


def test_pump_real_power_needs_power_factor_and_never_assumes_one():
    assert PUMP.real_power_w(60.0) == pytest.approx(391.9 * 0.85)
    unknown = PumpSpec(PUMP.flow_by_hz, PUMP.apparent_va_by_hz, None, 20.0)
    assert unknown.real_power_w(60.0) is None  # PF 未知 → 實功率未知，不是 VA 也不是 0
    assert PumpSpec(PUMP.flow_by_hz, (), 0.85).real_power_w(60.0) is None


def test_pump_heat_is_hydraulic_power_not_electric_power():
    q = PUMP.heat_to_water_w(60.0)
    assert q == pytest.approx(9.80665 * 0.62 * 20.0)
    assert q < PUMP.real_power_w(60.0)  # 水力功率小於電功率；兩者不可混用
    assert PumpSpec(PUMP.flow_by_hz).heat_to_water_w(60.0) == 0.0  # 揚程未知 → 不捏造泵熱


def test_wet_coil_dry_condition_equals_dry_effectiveness_model():
    # 進風露點低於盤管表面溫度 → 全乾：等於逆流 ε-NTU（風側與水側熱阻串聯）
    air_k, w = 300.15, psy.humidity_ratio(300.15, 0.20)
    water_k, flow = 289.15, 0.62
    r = coil_performance(COIL, air_k, w, water_k, flow)
    assert r.wet_fraction == 0.0 and r.latent_w == 0.0 and r.condensate_kg_s == 0.0
    assert r.air_out_humidity_ratio == w
    c_air = COIL.air_flow_kg_s * psy.moist_air_cp(w)
    c_w = flow * WATER_CP_J_KG_K
    ua = 1.0 / (1.0 / COIL.air_side_ua_w_k + 1.0 / water_side_ua(COIL, flow))
    c_min, c_max = min(c_air, c_w), max(c_air, c_w)
    expected = counterflow_effectiveness(ua / c_min, c_min / c_max) * c_min * (air_k - water_k)
    assert r.total_w == pytest.approx(expected, rel=1e-9)
    assert r.sensible_w == pytest.approx(r.total_w, rel=1e-12)


@pytest.mark.parametrize("rh,water_c", [(0.5, 7.0), (0.65, 7.0), (0.8, 5.0), (0.65, 12.0), (0.95, 9.0)])
def test_wet_coil_air_and_water_side_energy_agree(rh, water_c):
    air_k, water_k, flow = 300.15, water_c + 273.15, 0.62
    w = psy.humidity_ratio(air_k, rh)
    r = coil_performance(COIL, air_k, w, water_k, flow)
    assert not invariant_violations(COIL, air_k, w, water_k, flow, r)
    # 空氣側：全熱 = 乾空氣流率 × 焓降 − 凝結水帶走的焓（由模型不變量檢查）；水側：ṁ·cp·ΔT
    assert r.total_w == pytest.approx(flow * WATER_CP_J_KG_K * (r.water_out_k - water_k), rel=1e-6)
    assert r.total_w == pytest.approx(r.sensible_w + r.latent_w, rel=1e-9)
    assert r.condensate_kg_s == pytest.approx(COIL.air_flow_kg_s * (w - r.air_out_humidity_ratio), rel=1e-9, abs=1e-12)
    assert 0.0 <= r.air_out_humidity_ratio <= w
    assert r.air_out_humidity_ratio <= psy.saturation_humidity_ratio(r.air_out_k) * (1 + 1e-6)
    assert r.condensate_kg_s >= 0.0 and r.latent_w >= 0.0


def test_wet_coil_zero_air_or_zero_water_gives_no_heat():
    w = psy.humidity_ratio(300.15, 0.65)
    r = coil_performance(COIL, 300.15, w, 280.15, 0.0)
    assert (r.total_w, r.condensate_kg_s, r.water_out_k, r.air_out_k) == (0.0, 0.0, 280.15, 300.15)
    still = CoilParameters("X", 0.0, 292.0, 5538.0, 0.62)
    assert coil_performance(still, 300.15, w, 280.15, 0.62).total_w == 0.0


def test_wet_coil_is_continuous_across_the_dew_point():
    # 進水溫度掃過「開始結露」的位置：全熱與濕區比例不可跳變；剛開始結露時潛熱由 0 連續增加
    air_k = 300.15
    w = psy.humidity_ratio(air_k, 0.55)
    temps = [278.15 + 0.05 * i for i in range(400)]  # 5–25 °C
    results = [coil_performance(COIL, air_k, w, t, 0.62) for t in temps]
    assert results[0].wet_fraction > 0 and results[-1].wet_fraction == 0.0
    jumps = [abs(b.total_w - a.total_w) for a, b in zip(results, results[1:])]
    assert max(jumps) < 0.02 * max(r.total_w for r in results)  # 0.05 K 一步，全熱變化 < 2 %
    assert max(abs(b.wet_fraction - a.wet_fraction) for a, b in zip(results, results[1:])) < 0.1
    first_dry = next(i for i, r in enumerate(results) if r.wet_fraction == 0.0)
    assert results[first_dry - 1].latent_w < 0.03 * results[first_dry - 1].total_w
    # 進水低於露點但表面仍高於露點的區間確實存在：低於露點不等於整個盤管都濕
    dew = psy.dew_point_k(w)
    assert any(t < dew and r.wet_fraction == 0.0 for t, r in zip(temps, results))
    assert any(0.0 < r.wet_fraction < 1.0 for r in results)


def test_dry_fcu_outside_its_validity_is_flagged_as_proxy(dyn):
    run = dyn.run(doc(fcu_model="dry", duration_s=300))
    assert any("乾盤管適用範圍外" in note for note in run.result.notes)
    cop = run.metrics.cop["系統冷房"]
    assert cop.proxy_numerator and "代理" in cop.statement
    assert all(v == 0.0 for v in run.result.columns["Q_fcu_latent_w"])


def test_two_coils_share_water_by_rated_flow_and_sum_their_heat(dyn):
    both = dyn.run(doc(duration_s=30)).result.columns
    only_b = dyn.run(doc(duration_s=30, fcu_units=["B"])).result.columns
    assert both["Q_fcu_total_w"][0] > only_b["Q_fcu_total_w"][0] > 0
    # 水側能量：FCU 出水溫升 = 全熱 ÷ (ṁ·cp)
    q, m = both["Q_fcu_total_w"][0], both["m_cw_kg_s"][0]
    assert both["T_fcu_water_out_k"][0] - both["T_cw_after_pump_k"][0] == pytest.approx(q / (m * 4186.0), rel=1e-3)


def test_frequency_outside_confirmed_range_is_marked_exploratory(dyn):
    inside = dyn.run(doc(duration_s=30, room=False, manual={"frequency_hz": 55}))
    outside = dyn.run(doc(duration_s=30, room=False, manual={"frequency_hz": 30}))
    assert not any("不在已確認範圍" in n for n in inside.result.notes)
    assert any("不在已確認範圍 50–60 Hz" in n for n in outside.result.notes)
    a, b = inside.result.columns, outside.result.columns
    assert b["m_r_kg_s"][0] < a["m_r_kg_s"][0] and b["P_comp_el_w"][0] < a["P_comp_el_w"][0]
    # 5 HP 不是固定耗電：電功率隨工況改變
    assert not math.isclose(a["P_comp_el_w"][0], 5 * 745.7, rel_tol=0.05)


def test_pump_frequency_without_data_stops_the_run_instead_of_extrapolating(dyn):
    run = dyn.run(doc(duration_s=60, control={"cold_pump_hz": 15.0}))
    assert run.result.termination == "solver_failed"
    assert "不外插" in run.result.message and run.result.valid_duration_s == 0.0


def test_unknown_power_factor_makes_pump_energy_unknown_not_zero(dyn):
    run = dyn.run(doc(duration_s=60, pump_pf="measured"))
    m = run.metrics
    assert m.energies_j["P_cold_pump_w"] is None and "P_cold_pump_w" in m.unknown_power_s
    assert all(v is None for v in run.result.columns["P_cold_pump_w"])
    cop = m.cop["系統冷房"]
    assert cop.status == "partial" and "冰水泵" in cop.missing and "冰水泵" not in cop.included
