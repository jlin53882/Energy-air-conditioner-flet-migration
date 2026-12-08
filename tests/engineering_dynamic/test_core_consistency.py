"""WP1 閘門：動態模型與第一階段共用同一個冷媒側核心；快速模式與完整演算數值一致。"""

from __future__ import annotations

import copy
import math

import pytest

from application.engineering.dynamic.build import ScenarioError
from application.engineering.dynamic.cases import find_variant
from application.engineering.dynamic.study import D01_RELATIVE_TOLERANCE, run_study
from domain.engineering.dynamic import plant
from domain.engineering.system import refrigerant_side

from .conftest import TANK_ONLY, doc


def test_d01_single_step_matches_phase1_operating_point(dyn, cases, phase1_refs):
    out = run_study(dyn, cases, select=["D01"], phase1=phase1_refs)
    rows = out.case("D01").consistency
    assert {r["variant_id"] for r in rows} == {"D01-WQ", "D01-AQ"}
    assert len(rows) == 16
    for r in rows:
        assert r["passed"], r
        assert r["relative_difference"] <= D01_RELATIVE_TOLERANCE


def test_dynamic_plant_calls_the_phase1_refrigerant_side():
    # 第二階段沒有自己的壓縮機／循環／換熱器實作：唯一的呼叫就是第一階段的 refrigerant_side
    assert plant.refrigerant_side is refrigerant_side
    source = open(plant.__file__, encoding="utf-8").read()
    for forbidden in ("compressor_operating_point(", "solve_vapor_compression_cycle(", "phase_change_hx("):
        assert forbidden not in source


def test_fast_mode_and_full_trace_give_identical_numbers(dyn, base_run):
    cols = base_run.result.columns
    for index in (0, 7, base_run.result.steps - 1):
        trace, out = dyn.replay(base_run, index)
        assert len(trace.steps) > 50  # 真的有逐步演算
        for key, value in out["stage1"].values.items():
            assert cols[key][index] == value, key
        nxt = out["next_state"]
        assert nxt.cold_tank_k == cols["cold_tank_k"][index + 1]
        assert nxt.hot_tank_k == cols["hot_tank_k"][index + 1]
        assert nxt.room_k == cols["room_k"][index + 1]
        assert nxt.room_w == cols["room_w"][index + 1]


def test_replay_of_last_point_has_no_step(dyn, base_run):
    _trace, out = dyn.replay(base_run, base_run.result.steps)
    assert out["has_step"] is False and out["next_state"] is None


def test_trace_failed_checks_are_empty_in_replay(dyn, base_run):
    trace, _ = dyn.replay(base_run, 3)
    assert [s for s in trace.steps if "passed" in s.data] and not [s for s in trace.steps if s.data.get("passed") is False]


def test_zero_pipe_penalty_is_bit_identical_to_baseline(dyn, cases):
    base = find_variant(cases, "D01-WQ")
    a = dyn.run(base).result.columns
    b = dyn.run({**copy.deepcopy(base), "suction_penalty_k": 0.0, "discharge_penalty_k": 0.0}).result.columns
    for key in ("Te_k", "Tc_k", "Q_e_cycle_w", "Q_c_cycle_w", "P_comp_el_w", "m_r_kg_s"):
        assert a[key][0] == b[key][0]


@pytest.mark.parametrize("suction,discharge", [(1.0, 0.0), (0.0, 1.0), (2.0, 2.0)])
def test_pipe_penalty_conserves_cycle_energy_and_costs_capacity(dyn, cases, suction, discharge):
    base = find_variant(cases, "D01-WQ")
    a = dyn.run(base).result.columns
    b = dyn.run({**copy.deepcopy(base), "suction_penalty_k": suction, "discharge_penalty_k": discharge}).result.columns
    # 耦合後循環能量仍守恆：Q_c = Q_e + W_r
    assert abs(b["Q_c_cycle_w"][0] - b["Q_e_cycle_w"][0] - b["W_r_w"][0]) < 1e-6
    # 換熱器殘差仍在第一階段的驗收範圍內
    assert abs(b["R_evap_w"][0]) < 1e-3 * b["Q_e_cycle_w"][0] and abs(b["R_cond_w"][0]) < 1e-3 * b["Q_c_cycle_w"][0]
    # 壓降使循環 COP 變差
    assert b["Q_e_cycle_w"][0] / b["W_r_w"][0] < a["Q_e_cycle_w"][0] / a["W_r_w"][0]
    if suction > 0:
        assert b["m_r_kg_s"][0] < a["m_r_kg_s"][0]  # 吸氣密度下降


def test_negative_pipe_penalty_is_rejected(dyn, cases):
    with pytest.raises(ScenarioError, match="suction_penalty_k"):
        dyn.run({**find_variant(cases, "D01-WQ"), "suction_penalty_k": -1.0})


def test_compressor_off_plant_has_no_refrigerant_values(dyn):
    run = dyn.run(TANK_ONLY)
    c = run.result.columns
    assert all(v is None for v in c["Te_k"]) and all(v == 0.0 for v in c["P_comp_el_w"])
    assert all(math.isfinite(v) for v in c["cold_tank_k"])


def test_fingerprint_changes_with_inputs_and_is_stable(dyn):
    a, b = dyn.run(doc(duration_s=60)), dyn.run(doc(duration_s=60))
    assert a.fingerprint == b.fingerprint
    assert a.result.columns["cold_tank_k"] == b.result.columns["cold_tank_k"]  # 可重現
    assert dyn.run(doc(duration_s=60, internal_sensible_w=2001)).fingerprint != a.fingerprint
    assert dyn.run(doc(duration_s=60, overrides={"P.EVAP.UA": 1600.0})).fingerprint != a.fingerprint
