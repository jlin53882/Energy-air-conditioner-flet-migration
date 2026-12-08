"""公式目錄、量綱檢查、公式定義域與 Calculation Trace（期望值以獨立算式或分析解產生）。"""

from __future__ import annotations

import json
import math

import pytest

from domain.engineering import formulas as F
from domain.engineering.dimensions import DimensionError
from domain.engineering.trace import CalculationTrace, DetailLevel, StepKind


def test_every_catalog_formula_passes_dimension_check_and_has_unique_id():
    ids = [f.formula_id for f in F.CATALOG]
    assert len(ids) == len(set(ids))
    for f in F.CATALOG:
        assert "一致" in f.dimension_check(), f.formula_id
        assert f.reference, f.formula_id


def test_water_heat_and_two_phase_endpoints_against_hand_values():
    assert F.HX_WATER.compute(m_w=0.62, cp=4186.0, T_in=290.0, T_out=285.0) == pytest.approx(0.62 * 4186 * 5, rel=1e-12)
    assert F.TP_ALPHA.compute(x=0.2, rho_l=1000.0, rho_g=30.0) == pytest.approx(25 / 28, rel=1e-12)
    assert F.TP_ALPHA.compute(x=0.0, rho_l=1000.0, rho_g=30.0) == 0.0
    assert F.TP_ALPHA.compute(x=1.0, rho_l=1000.0, rho_g=30.0) == 1.0


def test_lmtd_equal_temperature_difference_limit_and_effectiveness_limits():
    assert F.HX_LMTD.compute(dT1=5.0, dT2=5.0) == pytest.approx(5.0, rel=1e-12)
    assert F.HX_LMTD.compute(dT1=5.01, dT2=2.5) == pytest.approx((5.01 - 2.5) / math.log(5.01 / 2.5), rel=1e-12)
    assert F.HX_EPS_PHASE.compute(NTU=0.0) == 0.0
    assert F.HX_EPS_PHASE.compute(NTU=50.0) == pytest.approx(1.0, abs=1e-15)


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_non_finite_input_is_rejected_not_clipped(bad):
    with pytest.raises(F.FormulaDomainError):
        F.HX_WATER.compute(m_w=bad, cp=4186.0, T_in=290.0, T_out=285.0)


def test_missing_input_is_rejected():
    with pytest.raises(F.FormulaDomainError):
        F.HX_WATER.compute(m_w=1.0, cp=4186.0, T_in=290.0)


def test_cop_zero_denominator_is_domain_error():
    with pytest.raises(F.FormulaDomainError):
        F.COP_DEF.compute(Q=1000.0, P=0.0)


def test_symbolic_rearrangement_matches_forward_formula():
    solved = F.HX_WATER.solve_for("T_out")
    assert solved["unique"] and "T_{in}" in solved["solutions"][0]
    assert any("m_w" in c for c in solved["conditions"])


def test_dimension_error_detected_for_inconsistent_formula():
    import sympy as sp

    bad = F.Formula("X.BAD", "1", "錯誤示範", F.Variable("Q", "Q", "W", "熱量"), (F.Variable("m", "m", "kg/s", "流量"),),
                    sp.Symbol("m", real=True), "", "測試")
    with pytest.raises(DimensionError):
        bad.dimension_check()


def test_trace_records_substitution_and_round_trips_through_json():
    trace = CalculationTrace("X", "測試")
    with trace.group("群組", "說明"):
        q = F.HX_WATER.evaluate(trace, m_w=0.5, cp=4186.0, T_in=290.0, T_out=286.0, sources={"m_w": "示範"})
    step = trace.find(formula_id=F.HX_WATER.formula_id)[0]
    assert step.kind is StepKind.FORMULA and step.output(F.HX_WATER.result.name) == q
    assert "0.5" in step.substitution_text and step.parent_id is not None
    restored = CalculationTrace.from_dict(json.loads(json.dumps(trace.to_dict())))
    assert [s.to_dict() for s in restored.steps] == [s.to_dict() for s in trace.steps]


def test_summary_mode_keeps_checks_but_suppresses_routine_steps_without_changing_values():
    full, summary = CalculationTrace("A"), CalculationTrace("B", detail=DetailLevel.SUMMARY)
    values = []
    for t in (full, summary):
        with t.suppressed():
            values.append(F.HX_WATER.evaluate(t, m_w=1.0, cp=4186.0, T_in=290.0, T_out=289.0))
        t.check("檢查", True, "ok")
    assert values[0] == values[1]
    assert len(summary.steps) < len(full.steps) and summary.find(title="檢查")


def test_colebrook_matches_independent_fixed_point_iteration():
    trace = CalculationTrace("C")
    re_, rr = 5.0e4, 1e-4
    f_model = F.colebrook_friction(re_, rr, trace)
    f = 0.02
    for _ in range(200):
        f = (-2.0 * math.log10(rr / 3.7 + 2.51 / (re_ * math.sqrt(f)))) ** -2
    assert f_model == pytest.approx(f, rel=1e-9)
