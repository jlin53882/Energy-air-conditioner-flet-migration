"""WP5：能源帳、整段 COP 邊界、比較公平性、單參數掃描、案例檔與時間序列匯出。"""

from __future__ import annotations

import copy
import csv
import io
import json

import pytest

from application.engineering.dynamic.build import ScenarioError, build_scenario, merge_parameters
from application.engineering.dynamic.cases import CASE_IDS, find_variant, load_cases, merge_doc
from application.engineering.dynamic.columns import COLUMNS, MISSING_SEMANTICS
from application.engineering.dynamic.service import compare, timeseries_csv, timeseries_document
from application.engineering.dynamic.study import run_study, sensitivity_ranking
from domain.engineering.dynamic.simulate import POWER_TERMS
from domain.engineering.parameters import SourceType

from .conftest import doc


def test_period_cop_is_energy_ratio_not_mean_of_instantaneous_cop(dyn):
    run = dyn.run(doc(duration_s=3600))
    m, c = run.metrics, run.result.columns
    assert m.starts >= 2 and 0 < m.run_fraction < 1  # 含停機時段
    cycle = m.cop["循環"]
    assert cycle.value == pytest.approx(m.energies_j["Q_e_cycle_w"] / m.energies_j["W_r_w"], rel=1e-12)
    system = m.cop["系統冷房"]
    known = sum(m.energies_j[k] for k in POWER_TERMS if m.energies_j[k] is not None)
    assert system.value == pytest.approx(m.energies_j["Q_cool_useful_w"] / known, rel=1e-12)
    # 把停機 COP 當 0 做時間平均會得到不同（錯誤）的數字
    inst = [(c["Q_e_cycle_w"][i] / c["W_r_w"][i]) if c["compressor_on"][i] else 0.0 for i in range(run.result.steps)]
    assert abs(sum(inst) / len(inst) - cycle.value) > 0.05
    # 停機時段的泵耗電仍在分母
    off_pump = sum(c["P_cold_pump_w"][i] for i in range(run.result.steps) if not c["compressor_on"][i])
    assert off_pump > 0


def test_unknown_fan_power_makes_system_cop_partial_and_names_the_gap(base_run):
    cop = base_run.metrics.cop["系統冷房"]
    assert cop.status == "partial" and "FCU 風機" in cop.missing and "室外風機" in cop.missing
    assert "部分邊界" in cop.statement
    assert base_run.metrics.energies_j["P_fcu_fan_w"] is None  # 未知，不是 0
    assert base_run.metrics.unknown_power_s["P_fcu_fan_w"] > 0


def test_fan_power_override_closes_the_boundary_and_adds_room_heat(dyn):
    run = dyn.run(doc(duration_s=300, overrides={"P2.FCU.B.FAN": 125.0, "P.OUT.FAN_POWER": 300.0}))
    cop = run.metrics.cop["系統冷房"]
    assert cop.status == "partial" and cop.missing == ("其他用電",)  # 風機補上後只剩沒有資料的其他用電（不以 0 代入）
    assert "假設值" in cop.statement
    assert run.result.columns["P_fcu_fan_w"][0] == pytest.approx(125.0 * (1 + 2 / 3))
    p = run.registry.parameters["P2.FCU.B.FAN"]
    assert p.source_type is SourceType.ASSUMPTION  # 覆寫值標為研究假設，不會被當成已知值


def test_heat_rejected_outdoors_is_not_useful_heat(dyn):
    run = dyn.run(doc(duration_s=900, control={"heat_recovery": False, "limit_condensing_k": None}))
    m = run.metrics
    assert m.energies_j["Q_outdoor_reject_w"] > 0 and m.energies_j["Q_heat_useful_w"] == 0.0
    assert m.cop["系統供熱"].status == "undefined" and m.cop["雙效"].status == "undefined"
    assert "排到室外的熱不計" in m.cop["雙效"].statement
    assert m.simultaneous_s == 0.0


def test_dual_cop_counts_only_delivered_cooling_and_load_heat(dyn):
    run = dyn.run(doc(duration_s=900, hot_load_on=1, control={"service": "dual"}))
    m = run.metrics
    dual = m.cop["雙效"]
    known = sum(m.energies_j[k] for k in POWER_TERMS if m.energies_j[k] is not None)
    assert dual.value == pytest.approx((m.energies_j["Q_cool_useful_w"] + m.energies_j["Q_heat_useful_w"]) / known, rel=1e-12)
    assert m.simultaneous_s > 0
    # 熱水桶儲能變化不算有效熱：有效熱只有負載取走的部分
    assert m.energies_j["Q_heat_useful_w"] == pytest.approx(m.energies_j["Q_hot_load_w"])
    assert m.energies_j["Q_c_water_w"] != pytest.approx(m.energies_j["Q_heat_useful_w"], rel=1e-3)


def test_compare_discloses_storage_and_refuses_unfair_ranking(dyn, base_run):
    same = compare(base_run, dyn.run(doc()))
    assert same.comparable and not same.reasons and all(r["delta"] in (0.0, None) for r in same.rows)
    other_load = compare(base_run, dyn.run(doc(internal_sensible_w=4000)))
    assert not other_load.comparable and "室內顯熱負載不同" in other_load.reasons
    shorter = compare(base_run, dyn.run(doc(duration_s=300)))
    assert not shorter.comparable and "模擬時間不同" in shorter.reasons
    proxy = compare(base_run, dyn.run(doc(fcu_model="dry")))
    assert not proxy.comparable and any("代理" in r for r in proxy.reasons)
    unknown = compare(base_run, dyn.run(doc(pump_pf="measured")))
    assert not unknown.comparable and any("未知功率項不同" in r for r in unknown.reasons)
    tighter = compare(base_run, dyn.run(doc(control={"cold_on_k": 293.0, "cold_off_k": 291.0})))
    assert any("冰水桶期末儲能不同" in d for d in tighter.disclosures)
    assert not tighter.comparable and any("儲能差超過" in r for r in tighter.reasons)


def test_partial_run_is_not_comparable(dyn, base_run):
    calls = {"n": 0}

    def cancelled():
        calls["n"] += 1
        return calls["n"] > 3

    partial = dyn.run(doc(), cancelled=cancelled)
    result = compare(base_run, partial)
    assert not result.comparable and any("未跑完" in r for r in result.reasons)
    assert any("有效時間範圍" in d for d in result.disclosures)


def test_sweep_changes_one_input_and_keeps_failures(dyn):
    points = dyn.sweep(doc(duration_s=120), "control:cold_pump_hz", [60.0, 50.0, 15.0])
    assert [p.value for p in points] == [60.0, 50.0, 15.0]
    assert points[0].run.result.termination == "completed"
    assert points[2].run is None and "15 Hz" in points[2].error  # 沒有流量資料的點在建立時拒絕：保留原因，不略過
    a, b = points[0].run.doc, points[1].run.doc
    assert {k for k in a if a[k] != b[k]} == {"scenario_id", "control"}
    by_param = dyn.sweep(doc(duration_s=120), "param:P.EVAP.UA", [1000.0, 2500.0])
    te = [p.run.result.columns["Te_k"][0] for p in by_param]
    assert te[1] > te[0]  # UA 大 → approach 小 → 蒸發溫度高
    bad = dyn.sweep(doc(duration_s=120), "param:P.NOT.THERE", [1.0])
    assert bad[0].run is None and bad[0].error


def test_case_file_defines_all_twelve_cases(cases, inputs):
    assert tuple(c.case_id for c in cases) == CASE_IDS
    ids = [v for c in cases for v in c.variant_ids]
    assert len(ids) == len(set(ids)) and "D02-BASE" in ids
    for c in cases:
        assert c.title and c.purpose and (c.variants or c.not_applicable)
    d11 = next(c for c in cases if c.case_id == "D11")
    items = " ".join(n["item"] + n["reason"] for n in d11.not_applicable)
    assert "冷媒存量" in items and "不與運轉點耦合" in items  # 不可辨識的耦合明確標示未耦合
    assert all(n["reason"] and n["needs"] for c in cases for n in c.not_applicable)
    assert {"D08-VFD3060", "D11-DP1"} <= set().union(*(c.exploratory for c in cases))
    with pytest.raises(ScenarioError):
        load_cases({**inputs[1], "schema_version": "x"})


def test_merge_doc_layers_control_and_replaces_scalars():
    out = merge_doc({"a": 1, "control": {"x": 1, "y": 2}}, {"a": 2, "control": {"y": 3}})
    assert out == {"a": 2, "control": {"x": 1, "y": 3}}


def test_every_case_variant_builds_and_runs_briefly(dyn, cases, phase1_refs):
    out = run_study(dyn, cases, phase1=phase1_refs, limit_duration_s=120.0, skip_sweeps=True)
    assert out.limited_duration_s == 120.0
    for c in out.cases:
        assert not c.errors, (c.case.case_id, c.errors)
        assert c.status == "completed", c.case.case_id
        for run in c.runs.values():
            assert run.result.steps >= 1 and len(run.fingerprint) == 64
    assert out.case("D06").comparisons and out.case("D01").consistency


def test_sensitivity_ranking_orders_by_cop_span_and_keeps_failures(dyn, cases):
    d12 = next(c for c in cases if c.case_id == "D12")
    short = copy.deepcopy(d12)
    object.__setattr__(short, "sweeps", d12.sweeps[:3])
    object.__setattr__(short, "variants", ())
    out = run_study(dyn, [next(c for c in cases if c.case_id == "D02"), short], limit_duration_s=300.0)
    rows = sensitivity_ranking(out.runs["D02-BASE"], out.case("D12").sweeps)
    assert [r["rank"] for r in rows] == [1, 2, 3]
    spans = [r["spans"]["cop_system_cooling"]["relative"] for r in rows]
    assert spans == sorted(spans, reverse=True) and all(s >= 0 for s in spans)
    assert all(len(r["values"]) == 2 and r["basis"] for r in rows)


def test_parameter_merge_rejects_duplicate_ids_and_keeps_phase1_values(inputs):
    merged = inputs[0]
    ids = [p["parameter_id"] for p in merged["parameters"]]
    assert len(ids) == len(set(ids))
    phase2 = {"parameters": [copy.deepcopy(next(p for p in merged["parameters"] if p["parameter_id"] == "P.EVAP.UA"))]}
    with pytest.raises(ScenarioError, match="P.EVAP.UA"):
        merge_parameters(merged, phase2)


def test_unknown_control_field_and_schema_are_rejected(inputs):
    with pytest.raises(ScenarioError):
        build_scenario(inputs[0], doc(control={"no_such_field": 1}))
    with pytest.raises(ScenarioError):
        build_scenario(inputs[0], {**doc(), "schema_version": "dynamic-scenario/0.1"})
    with pytest.raises(ScenarioError):
        build_scenario(inputs[0], doc(fcu_model="magic"))


def test_unknown_parameters_stay_unknown(inputs):
    by_id = {p["parameter_id"]: p for p in inputs[0]["parameters"]}
    for pid in ("P2.FCU.B.FAN", "P2.PIPE.SUCTION_DP", "P.PUMP.PF", "P.OUT.FAN_POWER"):
        assert by_id[pid]["si_value"] is None and by_id[pid]["source_type"] == "F"
    # 冷凝、排氣與溫差限制取自類比機種的原廠技術通報（文獻推估），仍未對本機驗證
    for pid in ("P2.LIMIT.TC", "P2.LIMIT.TD", "P2.LIMIT.LIFT"):
        assert by_id[pid]["source_type"] == "L" and by_id[pid]["status"] == "unverified" and "AE4-1331" in by_id[pid]["source_locator"]
    assert by_id["P2.LIMIT.TC"]["lower"] == 333.15  # 原歷史設定 60 °C 保留為下限
    assert by_id["P2.LIMIT.TC"]["source_type"] == "L" and by_id["P2.CTRL.MIN_OFF"]["status"] == "unverified"


def test_timeseries_export_has_units_time_basis_and_missing_semantics(dyn):
    run = dyn.run(doc(duration_s=1800))
    document = timeseries_document(run)
    assert document["input_fingerprint"] == run.fingerprint and document["missing_semantics"] == MISSING_SEMANTICS
    assert "模擬時間" in document["time_basis"] and document["termination"] == "completed"
    keys = [c["key"] for c in document["columns"]]
    assert keys == list(document["data"]) and all(len(v) == run.result.steps + 1 for v in document["data"].values())
    unlabelled = [k for k in keys if k not in COLUMNS]
    assert not unlabelled, unlabelled  # 每一欄都有名稱與單位
    json.dumps(document)  # 可序列化
    rows = list(csv.reader(io.StringIO(timeseries_csv(run))))
    assert rows[0] == keys and rows[1][rows[0].index("cold_tank_k")] == "K" and len(rows) == run.result.steps + 3
    i = rows[0].index("P_fcu_fan_w")
    assert all(r[i] == "" for r in rows[2:])  # 未知功率是空欄，不是 0
    j = rows[0].index("cold_tank_k")
    assert float(rows[2][j]) == run.result.columns["cold_tank_k"][0]  # 完整精度


def test_summary_is_serialisable_and_lists_parameter_sources(base_run):
    s = base_run.summary()
    json.dumps(s)
    assert s["model_version"] == "DYN2.QS/2.2.3" and s["input_fingerprint"] == base_run.fingerprint
    sources = {p["parameter_id"]: p["source_type"] for p in s["parameters"]}
    assert sources["P.EVAP.UA"] == "D" and sources["P2.ROOM.C"] == "E" and "P2.FCU.B.UA_AIR" in sources
    assert find_variant  # 匯入檢查
