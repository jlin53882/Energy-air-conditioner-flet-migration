"""壓縮機類比效率擬合、UA 歷史反推、V01 物性表比較與 V11 條件式驗算。"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from application.engineering.compressor_study import CANDIDATES, operating_points_from_c05, predict, run_compressor_fit_study
from application.engineering.ua_study import condenser_backcalculation, run_ua_study, water_side_corrected_ua
from application.engineering.verification import (
    PROPERTY_TABLE,
    VERIFICATION_CLASSES,
    matrix_summary,
    property_table_rows,
    verification_class,
)
from domain.thermodynamics.state_service import ThermodynamicStateService
from domain.units.converter import CanonicalUnitConverter

ROOT = Path(__file__).resolve().parents[2]
LIT = ROOT / "examples" / "engineering_phase1" / "literature"


@pytest.fixture(scope="module")
def states():
    return ThermodynamicStateService(CanonicalUnitConverter())


@pytest.fixture(scope="module")
def fit_study(states):
    ds = {"fit": json.loads((LIT / "ornl_arep11_table_a1.json").read_text(encoding="utf-8")),
          "external": json.loads((LIT / "ornl_tm2013_414_table_a1.json").read_text(encoding="utf-8"))}
    ops = [{"label": "inside", "te_c": 4.36, "tc_c": 48.05, "pr": 3.2}, {"label": "outside", "te_c": 5.7, "tc_c": 60.5, "pr": 4.1}]
    return run_compressor_fit_study(ds, lambda f, k: states.calculate_state_si(f, k, "DEF"), ops,
                                    {"eta_is": 0.719, "eta_v": 0.91, "eta_em": 0.915})


def test_fit_keeps_raw_data_and_reproduces_reported_efficiency(fit_study):
    assert fit_study["status"] == "analog_only" and "非本機" in fit_study["status_label"]
    assert len(fit_study["points"]) == 66 and len(fit_study["external_points"]) == 66
    assert fit_study["reproduction_max_diff_eta_is"] < 0.01
    # 分布：Te、Tc 各有多個水準（可辨識二次式），壓縮比與 Te、Tc 相關 → 不能只用壓縮比
    d = fit_study["distribution"]
    assert len(d["te_levels"]) >= 5 and len(d["tc_levels"]) >= 5
    assert abs(fit_study["correlations"]["pr"]["te_c"]) > 0.3


def test_model_selection_uses_cross_validation_and_reports_external_check(fit_study):
    for key, t in fit_study["targets"].items():
        names = {c["name"] for c in t["candidates"]}
        assert names == set(CANDIDATES)
        sel = t["selected"]
        best = min(c["logo_rmse"] for c in t["candidates"])
        assert sel["logo_rmse"] == pytest.approx(best, abs=5e-5)
        # 交叉驗證誤差不可小於訓練誤差太多（未過擬合）且比固定效率好
        const = next(c for c in t["candidates"] if c["name"] == "const")
        assert sel["logo_rmse"] < const["logo_rmse"]
        assert sel["loo_rmse"] >= sel["rmse"] * 0.99
        assert len(sel["std_errors"]) == len(sel["coefficients"]) and sel["condition_number"] < 1e3
        assert t["physical_check"]["within_0_1"], key
        # 外部比對：偏差為同型號不同量測配置的系統差，扣除後的 RMSE 小於含偏差者
        assert sel["external_rmse_bias_removed"] <= sel["external_rmse"] + 1e-12


def test_extrapolation_is_flagged_and_not_silently_used(fit_study):
    ops = {o["label"]: o for o in fit_study["operating_points"]}
    assert ops["inside"]["inside_envelope"] and ops["inside"]["warning"] == ""
    assert not ops["outside"]["inside_envelope"] and "外推" in ops["outside"]["warning"]
    assert ops["inside"]["fixed"]["eta_is"] == 0.719  # 固定效率基準保留供比較
    assert any("變頻" in x or "轉速" in x for x in fit_study["limitations"])


def test_predict_matches_stored_predictions(fit_study):
    p = fit_study["points"][0]
    sel = fit_study["targets"]["eta_is"]["selected"]
    assert predict(sel, p["te_c"], p["tc_c"], p["pr"]) == pytest.approx(p["pred_eta_is"], abs=1e-6)


def test_power_relation_is_physically_sensible(fit_study):
    pw = fit_study["power_relation"]
    assert pw["r2"] > 0.99 and 1.0 < pw["b"] < 1.4  # 電功率 > 冷媒側功率


def test_operating_points_from_c05_skip_failed_variants():
    class R:
        def __init__(self, ok):
            self.success = ok
            self.values = {"Te_k": 278.15, "Tc_k": 323.15, "pressure_ratio": 3.0}
    pts = operating_points_from_c05({"A": {"result": R(True)}, "B": {"result": R(False)}, "demo": 1})
    assert [p["label"] for p in pts] == ["A"] and pts[0]["te_c"] == pytest.approx(5.0)
    assert operating_points_from_c05(None) == []


# ------------------------------------------------------------------ UA
DESIGN = {"values": {"heat_w": 13780.0, "water_flow_kg_s": 1.333, "water_inlet_c": 54.99, "condensing_c": 60.0, "lmtd_reported_k": 3.632}}


def test_condenser_backcalculation_is_consistent_with_transcribed_lmtd():
    b = condenser_backcalculation(DESIGN, 4186.0)
    assert b["consistent"] and b["lmtd_k"] == pytest.approx(3.632, rel=0.01)
    assert b["ua_w_k"] == pytest.approx(13780.0 / b["lmtd_k"])
    assert all(c["passed"] for c in b["checks"])


def test_inconsistent_history_is_reported_not_hidden():
    bad = {"values": {**DESIGN["values"], "lmtd_reported_k": 5.0}}
    b = condenser_backcalculation(bad, 4186.0)
    assert not b["consistent"]
    crossing = {"values": {**DESIGN["values"], "water_inlet_c": 59.5}}  # 出水溫度超過冷凝溫度
    c = condenser_backcalculation(crossing, 4186.0)
    assert not c["consistent"] and math.isnan(c["ua_w_k"])


def test_ua_study_does_not_mix_conditions_or_adopt_unsourced_correction():
    s = run_ua_study(DESIGN, 4186.0, {"condenser_ua_w_k": 3790.0, "condenser_flow_kg_s": 0.7608, "evaporator_ua_w_k": 1590.0,
                                      "evaporator_flow_kg_s": 0.62})
    assert "不是同一工況" in s["condenser"]["comparison"]
    assert s["evaporator"]["backcalculation"] is None and "不能" in s["evaporator"]["reason"]
    assert s["flow_correction"]["adopted"] is False and "未採用" in s["flow_correction"]["reason"]


def test_water_side_correction_formula_limits():
    assert water_side_corrected_ua(3790.0, 1.333, 1.333, 0.22, 0.66) == pytest.approx(3790.0)
    lower = water_side_corrected_ua(3790.0, 1.333, 0.76, 0.22, 0.66)
    assert lower < 3790.0
    assert water_side_corrected_ua(3790.0, 1.333, 0.76, 0.0, 0.66) == pytest.approx(3790.0)  # 無水側熱阻 → 不變
    with pytest.raises(ValueError):
        water_side_corrected_ua(3790.0, 1.333, 0.76, 1.5, 0.66)


# ------------------------------------------------------------------ V01／V11／驗證分類
def test_v01_property_table_rows_use_independent_table_values(states):
    table = json.loads((LIT / "arkema_r410a_saturation_si.json").read_text(encoding="utf-8"))
    rows = property_table_rows(states, "R410A", table)
    assert len(rows) >= 6 and all(r.independence == PROPERTY_TABLE for r in rows)
    assert all(r.status == "pass" for r in rows), [(r.check, r.rel_error) for r in rows]
    # 期望值取自表（不是 CoolProp）：5 °C 露點壓力 933.2 kPa
    p5 = next(r for r in rows if "5 °C 露點壓力" in r.check)
    assert p5.expected == pytest.approx(933200.0)
    assert all("Lemmon" in r.assumptions or "同一狀態方程式" in r.assumptions for r in rows)  # 揭露同一狀態方程式


def test_v01_without_table_or_other_fluid_stays_pending(states):
    assert all(r.status == "pending" for r in property_table_rows(states, "R410A", None))
    table = json.loads((LIT / "arkema_r410a_saturation_si.json").read_text(encoding="utf-8"))
    assert all(r.status == "pending" for r in property_table_rows(states, "R32", table))


def test_property_table_detects_wrong_value(states):
    table = json.loads((LIT / "arkema_r410a_saturation_si.json").read_text(encoding="utf-8"))
    table["rows"] = [dict(r) for r in table["rows"]]
    next(r for r in table["rows"] if r["T_C"] == 5.0)["P_dew_kPa"] = 950.0  # 竄改 1.8 %
    rows = property_table_rows(states, "R410A", table)
    assert any(r.status == "fail" for r in rows)


def test_verification_classes_and_v11_conditional_row(full_run):
    rows = full_run["rows"]  # 組合根注入物性表
    summary = matrix_summary(rows)
    assert set(summary["by_class"]) == set(VERIFICATION_CLASSES)
    assert summary["by_class"]["物性表比較"]["pass"] >= 6
    assert summary["by_class"]["人工核對"] == {"pass": 0, "fail": 0, "pending": 0}  # 不由系統代填
    v11 = [r for r in rows if r.verification_id == "V11"]
    cond = next(r for r in v11 if "條件式" in r.check)
    assert cond.status == "pending" and "VA ≠ 實功率 W" in cond.reason and verification_class(cond) == "實機性能驗證"
