"""設備、管路、存量、COP 邊界、水桶的極限值與失敗處理（期望值為獨立算式）。"""

from __future__ import annotations

import math

import pytest

from domain.engineering.charge import InventoryItem, compute_inventory, mean_hem_density_linear_quality
from domain.engineering.cop import PowerTerm, compute_cop
from domain.engineering.cycle import run_design_point_cycle
from domain.engineering.equipment import isenthalpic_expansion, phase_change_hx, pump_model
from domain.engineering.piping import PipeSegment, max_allowable_length, single_phase_segment, two_phase_homogeneous_segment
from domain.engineering.tank import simulate_tank
from domain.engineering.trace import CalculationTrace
from domain.refrigeration.vapor_compression import VaporCompressionInputs


def _t():
    return CalculationTrace("T")


def test_design_point_cycle_trace_matches_hand_balance(props):
    p, trace = props
    run = run_design_point_cycle(p, VaporCompressionInputs("R410A", 278.15, 333.15, 5.0, 5.0, 0.7, mass_flow_kg_s=0.072,
                                                           reference_state="ASHRAE"), trace)
    st = run.cycle.states
    h1, h2, h3 = st["1"].enthalpy_j_kg, st["2"].enthalpy_j_kg, st["3"].enthalpy_j_kg
    assert run.cycle.cop_cooling == pytest.approx((h1 - h3) / (h2 - h1), rel=1e-12)
    assert abs(run.energy_residual_w) <= 1e-6 * run.cycle.heat_rejection_w
    assert all(ok for _t_, ok, _d in run.checks)


def test_enthalpy_differences_independent_of_reference_state(service):
    from domain.engineering.properties import TracedPropertyProvider

    results = {}
    for ref in ("ASHRAE", "IIR"):
        t = CalculationTrace(ref)
        run = run_design_point_cycle(TracedPropertyProvider(service.state_service, t),
                                     VaporCompressionInputs("R410A", 278.15, 333.15, 5.0, 5.0, 0.7, reference_state=ref), t)
        results[ref] = run.cycle
    a, b = results["ASHRAE"], results["IIR"]
    assert a.states["1"].enthalpy_j_kg != pytest.approx(b.states["1"].enthalpy_j_kg)
    assert a.compressor_work_j_kg == pytest.approx(b.compressor_work_j_kg, rel=1e-8)
    assert a.cop_cooling == pytest.approx(b.cop_cooling, rel=1e-8)


def test_invalid_cycle_input_rejected(props):
    p, trace = props
    with pytest.raises(ValueError):
        run_design_point_cycle(p, VaporCompressionInputs("R410A", 333.15, 278.15, 5.0, 5.0, 0.7, reference_state="ASHRAE"), trace)


def test_phase_change_hx_zero_ua_gives_zero_heat_and_large_ua_approaches_capacity():
    zero = phase_change_hx(role="evaporator", ua_w_k=0.0, mass_flow_kg_s=0.62, cp_j_kgk=4186.0, secondary_inlet_k=285.15,
                           refrigerant_temperature_k=278.15, trace=_t())
    assert zero.heat_w == 0.0 and zero.secondary_outlet_k == 285.15
    big = phase_change_hx(role="evaporator", ua_w_k=1e7, mass_flow_kg_s=0.62, cp_j_kgk=4186.0, secondary_inlet_k=285.15,
                          refrigerant_temperature_k=278.15, trace=_t())
    assert big.heat_w == pytest.approx(0.62 * 4186.0 * 7.0, rel=1e-9)


def test_evaporator_refrigerant_above_water_inlet_is_rejected():
    with pytest.raises(ValueError):
        phase_change_hx(role="evaporator", ua_w_k=1000.0, mass_flow_kg_s=0.62, cp_j_kgk=4186.0, secondary_inlet_k=280.0,
                        refrigerant_temperature_k=285.0, trace=_t())


def test_pump_apparent_power_is_not_real_power_without_pf():
    r = pump_model(volume_flow_m3_s=0.00062, density_kg_m3=1000.0, trace=_t(), head_m=13.65, line_voltage_v=209.5, line_current_a=1.08)
    assert r.apparent_power_va == pytest.approx(math.sqrt(3) * 209.5 * 1.08, rel=1e-12)
    assert r.real_power_w is None
    assert r.hydraulic_power_w == pytest.approx(1000 * 9.80665 * 0.00062 * 13.65, rel=1e-12)


def test_expansion_quality_matches_lever_rule(props):
    p, trace = props
    run = run_design_point_cycle(p, VaporCompressionInputs("R410A", 278.15, 333.15, 5.0, 5.0, 0.7, reference_state="ASHRAE"), trace)
    ex = isenthalpic_expansion(p, fluid="R410A", reference_state="ASHRAE", inlet_enthalpy_j_kg=run.cycle.states["3"].enthalpy_j_kg,
                               outlet_pressure_pa=run.cycle.evaporating_pressure_pa, trace=trace)
    assert 0.0 < ex.outlet_quality < 1.0
    assert ex.outlet_quality == pytest.approx(ex.lever_rule_quality, abs=1e-6)


def _seg(**kw):
    base = dict(segment_id="S", from_node="a", to_node="b", circuit="refrigerant", phase="vapor", length_m=5.0,
                inner_diameter_m=0.018, roughness_m=1.5e-6, elevation_change_m=0.0, k_total=2.0)
    base.update(kw)
    return PipeSegment(**base)


def test_zero_flow_pipe_has_only_static_head():
    r = single_phase_segment(_seg(elevation_change_m=2.0, phase="liquid"), mass_flow_kg_s=0.0, density_kg_m3=1000.0,
                             viscosity_pa_s=1e-3, trace=_t())
    assert r.velocity_m_s == 0.0 and r.dp_friction_pa == 0.0 and r.dp_minor_pa == 0.0
    assert r.dp_elevation_pa == pytest.approx(1000 * 9.80665 * 2.0, rel=1e-12)


def test_laminar_friction_is_64_over_re():
    r = single_phase_segment(_seg(phase="liquid"), mass_flow_kg_s=0.001, density_kg_m3=1000.0, viscosity_pa_s=1e-3, trace=_t())
    assert r.regime == "層流" and r.friction_factor == pytest.approx(64.0 / r.reynolds, rel=1e-12)


def test_single_phase_solver_rejects_two_phase_segment():
    with pytest.raises(ValueError):
        single_phase_segment(_seg(phase="two_phase"), mass_flow_kg_s=0.07, density_kg_m3=30.0, viscosity_pa_s=1.3e-5, trace=_t())


def test_spec_suction_example_matches_hand_calculation():
    r = single_phase_segment(_seg(roughness_m=0.0), mass_flow_kg_s=0.072, density_kg_m3=30.0, viscosity_pa_s=1.3e-5, trace=_t(),
                             friction_override=0.02)
    v = 0.072 / (30.0 * math.pi * 0.018 ** 2 / 4)
    assert r.velocity_m_s == pytest.approx(v, rel=1e-12)
    assert r.dp_total_pa == pytest.approx((0.02 * 5 / 0.018 + 2) * 30 * v * v / 2, rel=1e-12)


def test_max_allowable_length_inverts_pressure_drop():
    seg = _seg(k_total=0.0)
    length = max_allowable_length(seg, mass_flow_kg_s=0.072, density_kg_m3=30.0, viscosity_pa_s=1.3e-5, max_dp_pa=20000.0, trace=_t())
    from dataclasses import replace
    r = single_phase_segment(replace(seg, length_m=length), mass_flow_kg_s=0.072, density_kg_m3=30.0, viscosity_pa_s=1.3e-5, trace=_t())
    assert r.dp_total_pa == pytest.approx(20000.0, rel=1e-6)


def test_two_phase_line_is_reliable_only_inside_dome(props):
    p, trace = props
    run = run_design_point_cycle(p, VaporCompressionInputs("R410A", 278.15, 333.15, 5.0, 5.0, 0.7, mass_flow_kg_s=0.072,
                                                           reference_state="ASHRAE"), trace)
    st = run.cycle.states["4"]
    r = two_phase_homogeneous_segment(p, _seg(phase="two_phase", length_m=1.0, inner_diameter_m=0.0111, k_total=0.0), fluid="R410A",
                                      reference_state="ASHRAE", inlet_pressure_pa=st.pressure_pa, enthalpy_j_kg=st.enthalpy_j_kg,
                                      mass_flow_kg_s=0.072, trace=trace)
    assert r.reliable and r.dp_total_pa > 0 and 0 < r.outlet_quality < 1


def test_hem_mean_density_endpoints_and_simpson_against_analytic():
    rl, rg = 1100.0, 35.0
    assert mean_hem_density_linear_quality(0.0, 0.0, rl, rg) == pytest.approx(rl)
    analytic = rl * rg / (rl - rg) * math.log(rl / rg)  # ∫0^1 1/(x/ρg + (1−x)/ρl) dx
    assert mean_hem_density_linear_quality(0.0, 1.0, rl, rg, n=2000) == pytest.approx(analytic, rel=1e-6)
    for step in range(1, 1000):  # 端點為 1 時，任何起點都不可因捨入誤差超出 0–1
        assert rg < mean_hem_density_linear_quality(step / 1000, 1.0, rl, rg, n=20) < rl


def test_inventory_unknown_component_gives_partial_subtotal_not_zero_fill():
    items = [InventoryItem("A", "液管", "pipe:A", "single_phase", 1e-3, "示範", 1000.0),
             InventoryItem("B", "殼體", "shell", "unknown", None, "未知", None)]
    r = compute_inventory(items, _t())
    assert r.status == "partial" and r.known_subtotal_kg == pytest.approx(1.0) and r.uncounted


def test_inventory_rejects_duplicate_boundary():
    items = [InventoryItem("A", "液管", "pipe:A", "single_phase", 1e-3, "示範", 1000.0),
             InventoryItem("A2", "液管", "pipe:A", "single_phase", 1e-3, "示範", 1000.0)]
    with pytest.raises(ValueError):
        compute_inventory(items, _t())


def test_inventory_zone_volume_closure_violation_raises():
    items = [InventoryItem("Z1", "蒸發器", "hx:z1", "single_phase", 0.6e-3, "示範", 30.0),
             InventoryItem("Z2", "蒸發器", "hx:z2", "single_phase", 0.6e-3, "示範", 30.0)]
    with pytest.raises(ValueError):
        compute_inventory(items, _t(), zone_groups={"蒸發器": 1e-3})


def test_cop_with_unknown_term_is_partial_and_zero_denominator_undefined():
    partial = compute_cop("系統", numerator_label="Q", numerator_w=1000.0,
                          terms=[PowerTerm("P1", 500.0, "x"), PowerTerm("P2", None, "未知")], trace=_t())
    assert partial.status == "partial" and partial.value == pytest.approx(2.0) and partial.missing
    undefined = compute_cop("系統", numerator_label="Q", numerator_w=1000.0, terms=[PowerTerm("P", None, "未知")], trace=_t())
    assert undefined.status == "undefined" and undefined.value is None


def test_tank_single_step_matches_spec_example_and_analytic():
    r = simulate_tank(mass_kg=160.0, cp_j_kgk=4186.0, initial_k=280.15, q_in_w=9000.0, q_out_w=12000.0, dt_s=5.0,
                      duration_s=600.0, trace=_t())
    assert r.series[1].temperature_k - 273.15 == pytest.approx(7.0 - 3000 * 5 / (160 * 4186), abs=1e-12)
    assert r.series[1].temperature_k - 273.15 == pytest.approx(6.977604, abs=1e-6)
    assert r.max_abs_error_k < 1e-9


def test_tank_stops_outside_model_range():
    r = simulate_tank(mass_kg=160.0, cp_j_kgk=4186.0, initial_k=276.15, q_in_w=0.0, q_out_w=12000.0, dt_s=5.0,
                      duration_s=3600.0, trace=_t(), min_k=274.15)
    assert r.stopped and r.series[-1].temperature_k < 274.15 and r.series[-1].time_s < 3600.0
