"""COP 邊界（未知與零功率、雙效物理條件）與穩態求解器健全性（試探點範圍、候選解驗收、多初值）回歸測試。"""

from __future__ import annotations

import math

import numpy as np
import pytest

from domain.engineering import system as S
from domain.engineering.cop import PowerTerm, compute_cop, dual_effect_cop
from domain.engineering.trace import CalculationTrace


# ------------------------------------------------------------------ COP：未知、零、不合理功率
@pytest.mark.parametrize("bad", [-1.0, math.nan, math.inf, -math.inf])
def test_power_term_rejects_negative_and_non_finite(bad):
    with pytest.raises(ValueError, match="不合理"):
        PowerTerm("P", bad, "x")


def test_unknown_power_is_missing_and_zero_power_is_disclosed():
    partial = compute_cop("系統", numerator_label="Q", numerator_w=1000.0,
                          terms=[PowerTerm("P_comp", 400.0, "x"), PowerTerm("P_fan", None, "未知")], trace=None)
    assert partial.status == "partial" and partial.missing == ("P_fan",) and partial.value == pytest.approx(2.5)
    zero = compute_cop("系統", numerator_label="Q", numerator_w=1000.0,
                       terms=[PowerTerm("P_comp", 400.0, "x"), PowerTerm("P_fan", 0.0, "明確設定為 0")], trace=None)
    assert zero.status == "complete" and zero.missing == () and "P_fan" in zero.included
    assert "以 0 W 計入" in zero.statement and "不代表各功率已實測" in zero.statement


@pytest.mark.parametrize("q", [0.0, -5.0, math.nan, math.inf])
def test_cop_numerator_must_be_finite_positive(q):
    res = compute_cop("主機", numerator_label="Q", numerator_w=q, terms=[PowerTerm("P", 100.0, "x")], trace=None)
    assert res.status == "undefined" and res.value is None


def test_system_cop_lists_unknown_other_power(full_run):
    entry = full_run["outcomes"]["C05"].raw["C05-WQ"]
    spec, values = entry["spec"], dict(entry["result"].values)
    known = {c.boundary: c for c in S._cops(S.with_spec(spec, other_power_w=0.0), values, CalculationTrace("t"))}
    unknown = {c.boundary: c for c in S._cops(S.with_spec(spec, other_power_w=None), values, CalculationTrace("t"))}
    assert "P_other 其他用電" in known["系統"].included
    assert "P_other 其他用電" in unknown["系統"].missing and unknown["系統"].status == "partial"
    assert unknown["系統"].value == pytest.approx(known["系統"].value)  # 未知項不以 0 以外的值填補，但必須列為缺失
    assert "僅 FCU 乾盤管顯熱" in known["系統"].numerator_label


@pytest.mark.parametrize("cool, heat", [(None, 5000.0), (5000.0, None), (0.0, 5000.0), (5000.0, 0.0), (-1.0, 5000.0),
                                        (5000.0, -1.0), (math.nan, 5000.0), (5000.0, math.inf)])
def test_dual_effect_cop_requires_positive_finite_useful_heat(cool, heat):
    res = dual_effect_cop(cooling_useful_w=cool, heating_useful_w=heat, terms=[PowerTerm("P", 1000.0, "x")], trace=None)
    assert res.status == "undefined" and res.value is None and "不適用" in res.statement


def test_dual_effect_cop_normal_partial_and_zero_power():
    ok = dual_effect_cop(cooling_useful_w=4000.0, heating_useful_w=5000.0, terms=[PowerTerm("P", 1500.0, "x")], trace=None)
    assert ok.status == "complete" and ok.value == pytest.approx(6.0)
    part = dual_effect_cop(cooling_useful_w=4000.0, heating_useful_w=5000.0,
                           terms=[PowerTerm("P", 1500.0, "x"), PowerTerm("P_pump", None, "未知")], trace=None)
    assert part.status == "partial" and part.missing == ("P_pump",)
    none = dual_effect_cop(cooling_useful_w=4000.0, heating_useful_w=5000.0, terms=[PowerTerm("P", 0.0, "x")], trace=None)
    assert none.status == "undefined"


# ------------------------------------------------------------------ 求解器：試探點範圍
@pytest.mark.parametrize("u", [{"z_evap": 1000.0, "z_cond": 1.0}, {"z_evap": 1.0, "z_cond": math.nan},
                               {"z_evap": -50.0, "z_cond": 1.0}, {"z_evap": 1.0, "z_cond": 1.0, "T_cold": 400.0}])
def test_trial_point_outside_physical_range_is_rejected_without_overflow(u):
    with pytest.raises(S.TrialPointRejected):
        S._check_trial_point(u)


def test_evaluate_with_overflowing_unknown_raises_explicit_rejection(full_run, props):
    spec = full_run["outcomes"]["C05"].raw["C05-WQ"]["spec"]
    provider, trace = props
    with pytest.raises(S.TrialPointRejected):
        S._evaluate(spec, np.array([5000.0, 1.0]), provider, trace)  # exp(5000) 會溢位；應在 exp 前被拒絕


def _solve(spec, props, **settings):
    provider, trace = props
    return S.solve_operating_point(spec, provider, trace, S.SolverSettings(**settings))


def test_partial_candidate_failure_keeps_valid_solution_and_does_not_claim_consistency(full_run, props):
    spec = full_run["outcomes"]["C05"].raw["C05-WQ"]["spec"]
    res = _solve(spec, props, starts=((5.0, 5.0, 10.0, 40.0), (1e6, 1e6, 10.0, 40.0)))
    starts = res.solver["starts"]
    assert res.success and [s["accepted"] for s in starts] == [True, False] and starts[1]["reject_reason"]
    assert "多初值解一致" not in [c[0] for c in res.checks]
    assert any("無法以多初值確認" in w for w in res.warnings)


def test_all_candidates_failing_returns_explicit_failure(full_run, props):
    spec = full_run["outcomes"]["C05"].raw["C05-WQ"]["spec"]
    res = _solve(spec, props, starts=((1e6, 1e6, 10.0, 40.0), (1e-9, 1e-9, 10.0, 40.0)))
    assert not res.success and "沒有候選解通過物理驗收" in res.message and not res.values and not res.cops


def test_solver_success_with_unacceptable_residual_is_rejected(full_run, props):
    spec = full_run["outcomes"]["C05"].raw["C05-WQ"]["spec"]
    res = _solve(spec, props, absolute_tolerance_w=1e-30, relative_tolerance=0.0)
    assert not res.success
    assert all(s["success"] and not s["accepted"] and "W >" in s["reject_reason"] for s in res.solver["starts"])


def test_property_lookup_failure_rejects_only_that_candidate(full_run, props):
    spec = full_run["outcomes"]["C05"].raw["C05-WQ"]["spec"]

    class Failing:
        def with_trace(self, _t):
            return self

        def __getattr__(self, name):
            raise RuntimeError(f"物性查詢失敗：{name}")

    s = {"start": [5, 5, 10, 40], "success": True, "message": "", "x": [math.log(5.0), math.log(5.0)]}
    out = S._screen_candidate(spec, s, Failing(), CalculationTrace("t"), S.SolverSettings())
    assert not out["accepted"] and "代回計算失敗" in out["reject_reason"] and "物性查詢失敗" in out["reject_reason"]


def test_inconsistent_valid_solutions_are_flagged_as_possible_multiple_solutions(full_run, props, monkeypatch):
    spec = full_run["outcomes"]["C05"].raw["C05-WQ"]["spec"]
    monkeypatch.setattr(S, "_solution_spread", lambda good: {"max_abs_K": 0.5, "count": len(good)})
    res = _solve(spec, props)
    check = next(c for c in res.checks if c[0] == "多初值解一致")
    assert not check[1] and "可能存在多解" in check[2] and not res.success


def test_solution_spread_of_single_solution_is_not_a_consistency_claim():
    from domain.engineering.system import _solution_spread

    assert _solution_spread([{"temps": [280.0, 320.0, 285.0, 318.0]}]) == {"max_abs_K": 0.0, "count": 1}
    two = _solution_spread([{"temps": [280.0, 320.0, 285.0, 318.0]}, {"temps": [281.0, 320.0, 285.0, 318.0]}])
    assert two == {"max_abs_K": pytest.approx(1.0), "count": 2}


# ------------------------------------------------------------------ 乾盤管適用範圍
def test_dry_coil_outside_range_is_exploratory_not_engineering_valid(full_run):
    res = full_run["outcomes"]["C05"].raw["C05-WQ"]["result"]
    assert res.success and res.applicability == "outside" and not res.engineering_valid
    assert "探索情境" in res.message and "未經實機驗證" in res.message
    system = next(c for c in res.cops if c.boundary == "系統")
    assert "非總冷房能力" in system.numerator_label and system.proxy_numerator


# ------------------------------------------------------------------ 演算說明由實際參數產生（不得殘留過時固定文字）
def test_verification_and_report_text_follow_actual_parameters(full_run):
    from infrastructure.engineering_reports.markdown import ReportContext, results_analysis

    rows = [r for r in full_run["rows"] if r.verification_id in ("V04", "V05")]
    text = " ".join(r.assumptions for r in rows)
    k_rev = next(p["si_value"] for p in full_run["outcomes"]["C02"].parameters_used if p["binding"] == "k_rev")
    assert "k_rev = 1 為示範" not in text and f"{k_rev:g}" in text and "η_em 為示範值" not in text
    c01 = full_run["outcomes"]["C01"].results["C01-D"]["label"]
    assert "η_is 0.719" in c01 and "Te 5.00" in c01
    ctx = ReportContext(full_run["outcomes"], full_run["rows"], {}, full_run["registry"], {}, {}, [])
    md = results_analysis(ctx)
    assert "三效率皆示範值" not in md and "UA 1590 W/K" not in md and "文獻推估" in md
    assert "工程適用性" in md and "乾盤管適用範圍外" in md


# ------------------------------------------------------------------ 整台系統冷媒清冊
def test_simplified_loop_is_not_reported_as_whole_system(full_run):
    si = full_run["outcomes"]["C04"].raw["system_inventory"]
    simplified = full_run["outcomes"]["C04"].raw["inventory_complete_demo"]
    assert simplified.status == "complete" and si.simplified_loop_kg == pytest.approx(simplified.known_subtotal_kg)
    assert not si.total_confirmable and si.bounded_range_kg is None
    assert "室外換熱器（約 13.2 kW、56.4 CMM）" in si.uncounted and "冷凍油中的溶解冷媒" in si.uncounted
    assert "不是整台充填量" in si.statement and any("是否存在未確認" in g for g in si.data_gaps)


def test_register_rules_and_confirmable_total():
    from domain.engineering.charge import InventoryLine, InventoryResult, RegisterComponent, system_inventory

    with pytest.raises(ValueError):
        RegisterComponent("X", "x", "maybe", "", "", "demo")
    with pytest.raises(ValueError):
        RegisterComponent("X", "x", "absent", "", "", "unknown", item_ids=("A",))
    sim = InventoryResult((InventoryLine("A", "a", "single_phase", 1e-3, 1000.0, 1.0, True, ""),), 1.0, "complete", (), None, "")
    reg = [RegisterComponent("A", "a", "present", "原廠", "是", "confirmed", ("A",)),
           RegisterComponent("R", "儲液器", "absent", "現場確認", "—", "unknown")]
    ok = system_inventory(reg, sim)
    assert ok.total_confirmable and ok.known_subtotal_kg == pytest.approx(1.0) and ok.bounded_range_kg == (1.0, 1.0)
    unsure = system_inventory([reg[0], RegisterComponent("R", "儲液器", "unconfirmed", "", "", "unknown")], sim, {"R": (0.0, 2.0)})
    assert not unsure.total_confirmable and unsure.bounded_range_kg == (1.0, 3.0) and unsure.uncounted == ("儲液器",)
