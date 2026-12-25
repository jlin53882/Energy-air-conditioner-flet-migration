"""管路設計應用層：工作階段新舊與取消、案例快照、顯示單位、手算與獨立驗算。"""

from __future__ import annotations

import pytest
from CoolProp.CoolProp import PropsSI

from application.engineering.piping_design import cases, manual_guide, presentation, verification
from application.engineering.piping_design.session import Freshness, JobState, PipingDesignSession
from domain.engineering.piping_design.common import PipingDesignInputError, StudyCancelled, Metering
from domain.engineering.piping_design.results import ValidCombination
from domain.thermodynamics.state_service import ThermodynamicStateService
from domain.units import engineering_units as eu
from domain.units.converter import CanonicalUnitConverter
from infrastructure.storage.json_document_store import JsonDocumentStore


@pytest.fixture(scope="module")
def provider():
    return ThermodynamicStateService(CanonicalUnitConverter())


@pytest.fixture(scope="module")
def solved(provider):
    session = PipingDesignSession(provider)
    session.set_conditions(manual_guide.LOCKED_CONDITIONS)
    session.run_blocking()
    return session


def test_freshness_follows_inputs_not_selection(solved):
    assert solved.freshness == Freshness.FRESH and solved.can_export
    solved.set_selection(type(solved.selection)("acr_3_8", "acr_5_8"))
    assert solved.freshness == Freshness.FRESH
    solved.set_selection(manual_guide.LOCKED_SELECTION)


def test_changed_input_makes_result_stale_and_blocks_export(provider):
    session = PipingDesignSession(provider)
    session.run_blocking()
    session.with_conditions(superheat_k=6.0)
    assert session.freshness == Freshness.STALE and not session.can_export


def test_background_result_uses_submit_time_snapshot(provider):
    session = PipingDesignSession(provider)
    generation, snapshot, work = session.start_work()
    session.with_conditions(total_length_m=20.0)  # 計算期間使用者改了輸入
    assert session.accept(generation, snapshot, work(), None)
    assert session.result.conditions.total_length_m == 15.0
    assert session.freshness == Freshness.STALE


def test_cancel_discards_result_and_keeps_previous(provider):
    session = PipingDesignSession(provider)
    session.run_blocking()
    previous = session.result
    generation, snapshot, work = session.start_work()
    session.cancel()
    assert session.job_state == JobState.CANCELLING
    with pytest.raises(StudyCancelled):
        work()
    assert not session.accept(generation, snapshot, None, StudyCancelled())
    assert session.job_state == JobState.IDLE and session.result is previous


def test_stale_generation_is_dropped_and_double_start_rejected(provider):
    session = PipingDesignSession(provider)
    first = session.start_work()
    with pytest.raises(PipingDesignInputError):
        session.start_work()
    assert not session.accept(first[0] - 1, first[1], None, None)


def test_invalid_conditions_do_not_start_a_job(provider):
    session = PipingDesignSession(provider)
    session.with_conditions(capacity_w=-1.0)
    with pytest.raises(PipingDesignInputError):
        session.start_work()
    assert session.job_state == JobState.IDLE


def test_case_round_trip_requires_recalculation(solved, tmp_path):
    store = cases.CaseStore(JsonDocumentStore(tmp_path))
    name = store.save(solved, "locked case")
    assert name.startswith("pipedesign_")
    fresh = PipingDesignSession(solved.provider)
    summary = store.load(name, fresh)
    assert fresh.conditions == solved.conditions and fresh.freshness == Freshness.NONE
    assert summary["cop"] == pytest.approx(solved.summary().cop)
    assert not cases.has_unsaved_changes(fresh)
    fresh.with_conditions(total_length_m=18.0)
    assert cases.has_unsaved_changes(fresh)


@pytest.mark.parametrize("document", [{"schema": "other"}, {"schema": cases.SCHEMA, "conditions": {}, "selection": {}}])
def test_bad_case_documents_rejected(document):
    with pytest.raises(cases.CaseFormatError):
        cases.parse(document)


def test_case_name_must_be_usable():
    with pytest.raises(cases.CaseFormatError):
        cases.document_name("案例")


def test_global_imperial_name_maps_to_ip():
    assert presentation.to_unit_system("Imperial") == presentation.UnitSystem.IP
    assert presentation.to_unit_system("SI") == presentation.UnitSystem.SI


def test_delta_temperature_is_not_offset():
    assert eu.delta_k_to_delta_f(5.0) == pytest.approx(9.0)
    assert eu.kelvin_to_fahrenheit(273.15) == pytest.approx(32.0)
    assert presentation.Fmt(presentation.UnitSystem.IP).delta_t(5.0).startswith("9.00")


def test_unit_system_is_display_only(solved):
    assert solved.freshness == Freshness.FRESH
    si = presentation.Fmt(presentation.UnitSystem.SI)
    ip = presentation.Fmt(presentation.UnitSystem.IP)
    assert si.absolute_pressure(100000.0) == "100.0 kPa(abs)" and ip.absolute_pressure(100000.0).startswith("14.504 psia")
    assert si.pressure_difference(100000.0) == "100.0 kPa" and ip.pressure_difference(100000.0).startswith("14.504 psi")
    assert si.pressure_difference(-1300.0).startswith("-1.3")
    kg = presentation.Fmt(pressure_unit="kgcm2")
    assert kg.absolute_pressure(98066.5).startswith("1.000 kg/cm²(abs)")
    assert presentation.Fmt().number(float("nan")) == presentation.DASH
    assert solved.freshness == Freshness.FRESH


def test_matrix_marks_stale_and_has_no_missing_cells(solved):
    live = presentation.matrix_cells(solved.result, "cop", presentation.Fmt())
    assert all(cell.status != "missing" for row in live for cell in row)  # 6 分已有標稱內徑
    assert live[0][0].text != presentation.DASH
    stale = presentation.matrix_cells(solved.result, "cop", presentation.Fmt(), stale=True)
    assert all(cell.status == "stale" for row in stale for cell in row)


def test_suction_comparison_never_recommends(solved):
    rows = presentation.suction_comparison_rows(solved.result, "acr_1_4", presentation.Fmt())
    assert len(rows) == 5
    assert not any("推薦" in cell for row in rows for cell in row)


def test_r32_manual_has_sixteen_steps_matching_study(solved):
    steps = manual_guide.r32_steps(solved.result, presentation.Fmt())
    assert [s.number for s in steps] == list(range(1, 17))
    combo = solved.result.combination("acr_1_4", "acr_1_2")
    assert f"COP = {combo.cycle.performance.cop:.4f}" in steps[14].result


def test_independent_verification_agrees_with_study(solved):
    combo = solved.result.combination("acr_1_4", "acr_1_2")
    assert isinstance(combo, ValidCombination)
    values = {
        "cop": combo.cycle.performance.cop, "liquid_dp_pa": combo.liquid.dp_total_pa,
        "suction_dp_pa": combo.suction.dp_total_pa, "liquid_friction_pa": combo.liquid.dp_friction_with_elbows_pa,
        "suction_friction_pa": combo.suction.dp_friction_with_elbows_pa,
        "mass_flow_kg_s": solved.result.boundary.mass_flow_study_kg_s,
        "baseline_cop": solved.result.baseline.cycle.performance.cop,
    }
    checks = verification.verify_study(PropsSI, solved.conditions.to_dict(), combo.liquid.tube.inner_diameter_m,
                                       combo.suction.tube.inner_diameter_m, values)
    assert all(check.passed for check in checks), [(c.name, c.error) for c in checks if not c.passed]


def test_historical_evidence_keeps_categories_separate():
    categories = {e.category for e in verification.HISTORICAL}
    assert categories == {"textbook", "self_derived", "model", "mixed"}
    printed = [e for e in verification.HISTORICAL if e.case == "ex19-4" and e.category == "textbook"]
    assert {e.value for e in printed} == {1.00, 11.0, 12.0, 7.0}




def test_convergence_request_is_frozen_and_keeps_each_n(provider, solved, tmp_path):
    from Flet_ui.engineering.piping_design_composition import build_piping_design

    _session, services = build_piping_design(JsonDocumentStore(tmp_path / "docs"), tmp_path / "out")
    _session.with_conditions(metering=Metering.INDOOR, heating=None)
    request = services.make_request(solved)
    assert request is not None
    rows = services.convergence(request)
    assert [r.n for r in rows] == [50, 100, 200, 400]
    assert all(r.status == "可計算" and r.cop for r in rows)
    solved.set_selection(type(solved.selection)("acr_3_8", "acr_5_8"))  # 目前選擇改變不影響已凍結請求
    assert services.convergence(request) is rows
    solved.set_selection(manual_guide.LOCKED_SELECTION)
    from application.engineering.piping_design.services import convergence_verdict

    verdict = convergence_verdict(rows)
    assert verdict and all(ok for *_x, ok in verdict)


def test_profile_png_cache_key_uses_curve_not_totals(solved, tmp_path):
    from Flet_ui.engineering.piping_design_composition import build_piping_design

    _session, services = build_piping_design(JsonDocumentStore(tmp_path / "docs"), tmp_path / "out")
    _session.with_conditions(metering=Metering.INDOOR, heating=None)
    line = solved.current_combination().liquid
    first = services.profile_png(line, "t")
    assert first and services.profile_png(line, "t") is first
    assert services.profile_png(line, "t", "IP") is not first


def test_same_name_save_requires_explicit_overwrite(solved, tmp_path):
    from application.engineering.piping_design.cases import CaseExistsError, CaseStore

    store = CaseStore(JsonDocumentStore(tmp_path / "cases"))
    store.save(solved, "base-case")
    with pytest.raises(CaseExistsError):
        store.save(solved, "base-case")
    assert store.save(solved, "base-case", overwrite=True)


def test_draft_blocks_save_and_export(provider, tmp_path):
    from application.engineering.piping_design.cases import CaseFormatError, CaseStore

    session = PipingDesignSession(provider)
    session.run_blocking()
    session.mark_draft(True)
    with pytest.raises(CaseFormatError):
        CaseStore(JsonDocumentStore(tmp_path / "c")).save(session, "x")
    assert session.freshness == Freshness.STALE and not session.can_export or session.draft_dirty


def test_oil_matrix_metrics_switch_reference_without_resolving(provider):
    from domain.engineering.piping_design.common import IndoorPosition
    from domain.engineering.piping_design.inputs import StudyConditions

    below = PipingDesignSession(provider)
    below.set_conditions(StudyConditions(indoor_position=IndoorPosition.BELOW))
    below.run_blocking()
    fmt = presentation.Fmt()
    ratios = {}
    for ref in (6.0, 7.62, 8.0):
        grid = presentation.matrix_cells(below.result, "oil_ratio", fmt, oil_ref=ref)
        ratios[ref] = [c for row in grid for c in row if c.status in ("oil_ok", "oil_below")]
    queries = below.result.state_queries
    assert ratios[7.62], "室內機在下方時應有上升段回油評估"
    assert below.result.state_queries == queries  # 切換參考值不重算
    for a, b in zip(ratios[6.0], ratios[8.0]):
        assert float(a.text[:-1]) <= float(b.text[:-1]) + 1e-9  # 參考值越高需求越高
    vmin = presentation.matrix_cells(below.result, "riser_vmin", fmt, oil_ref=6.0)
    vmin8 = presentation.matrix_cells(below.result, "riser_vmin", fmt, oil_ref=8.0)
    assert [c.text for r in vmin for c in r if c.status != "na"] == [c.text for r in vmin8 for c in r if c.status != "na"]


def test_oil_metrics_not_applicable_when_indoor_unit_above(solved):
    grid = presentation.matrix_cells(solved.result, "oil_ratio", presentation.Fmt())
    cells = [c for row in grid for c in row if c.status not in ("invalid", "flash", "saturation", "failure", "missing")]
    assert cells and all(c.status == "na" and c.text == "不適用" for c in cells)  # 不是 0%


def test_chart_specs_use_real_results_and_never_draw_missing_as_zero(solved):
    from application.engineering.piping_design import comparison

    fmt = presentation.Fmt()
    specs = comparison.suction_charts(solved.result, "acr_3_8", fmt, "abcd1234")
    assert [s.key for s in specs] == ["suction_cop", "suction_delta_cop", "suction_dp", "suction_velocity"]
    cop = specs[0].series[0].values
    assert cop[0] is None and specs[0].gaps[0] == "物理無效"  # 1/4 吸氣管無效 → 無值，不是 0
    assert all(v is not None and v > 0 for v in cop[1:])
    assert specs[0].ref_lines[0][1] == pytest.approx(solved.result.baseline.cycle.performance.cop)
    dp = specs[2].series
    for total, fric, elev in zip(dp[2].values[1:], dp[0].values[1:], dp[1].values[1:]):
        assert total == pytest.approx(fric + elev, abs=1e-6)  # 總壓差＝摩擦含彎頭＋靜壓（帶號）
    ip = comparison.suction_charts(solved.result, "acr_3_8", presentation.Fmt(presentation.UnitSystem.IP, "psi"), "x")
    assert ip[2].ylabel.endswith("psi）") and ip[3].ylabel.endswith("ft/min）")


def test_marginal_rows_name_the_actual_baseline_when_skipping_invalid(solved):
    from application.engineering.piping_design import comparison

    rows = comparison.marginal_rows(solved.result, "acr_3_8", presentation.Fmt())
    assert rows[0][1] == "物理無效" and "第一個有效" in rows[1][1]
    assert rows[2][1].startswith("相對 3 分") and rows[2][3].startswith("+")
    assert "最高 COP" in rows[-1][0]


def test_chart_renderer_produces_png(solved, tmp_path):
    from application.engineering.piping_design import comparison
    from infrastructure.engineering_reports import piping_charts

    fmt = presentation.Fmt()
    for spec in (*comparison.suction_charts(solved.result, "acr_3_8", fmt), comparison.liquid_chart(solved.result, fmt),
                 comparison.pressure_chart(solved.result, "liquid", fmt)):
        assert piping_charts.render_chart(spec)[:8] == b"\x89PNG\r\n\x1a\n"
    assert piping_charts.render_sections([("a", 6.35, 4.826), ("b", 9.525, None)])[:4] == b"\x89PNG"


def test_state_rows_have_entropy_quality_and_defined_margins_only(solved):
    combo = solved.current_combination()
    rows = presentation.state_rows(combo.cycle, presentation.Fmt(), solved.result.conditions, combo)
    by_key = {r[0]: r for r in rows}
    assert len(rows[0]) == 11 and all(r[5] != presentation.DASH for r in rows)  # 比熵
    assert by_key["6"][8] != "N/A" and 0 < float(by_key["6"][8]) < 1  # 兩相才有乾度
    assert by_key["6"][9].startswith("N/A")  # 兩相無過熱／過冷
    assert by_key["1"][8] == "N/A" and by_key["4"][8] == "N/A"
    assert by_key["4"][9].startswith("SC 5.00") and by_key["8"][9].startswith("SH 5.00")
    assert by_key["5"][9].startswith("SC") and by_key["1"][9].startswith("SH")
    # s2 = s1（ηis = 100%）、h6 = h5
    states = combo.cycle.states
    assert states["2"].entropy_j_kg_k == pytest.approx(states["1"].entropy_j_kg_k, rel=1e-7)
    assert states["6"].enthalpy_j_kg == pytest.approx(states["5"].enthalpy_j_kg, rel=1e-9)


def test_conditions_summary_describes_the_result_not_the_form(solved):
    text = presentation.conditions_summary(solved.result.conditions, "acr_3_8", "acr_1_2", presentation.Fmt())
    assert "L 15.00 m" in text and "3 分" in text and "4 分" in text


def test_manual_answer_check_rules(solved):
    from application.engineering.piping_design import manual_guide

    checks = manual_guide.r32_checks(solved.result)  # solved 即鎖定案例
    assert checks
    ref = checks[0]
    assert manual_guide.evaluate_answer(ref, "").status == "empty"
    assert manual_guide.evaluate_answer(ref, "abc").status == "invalid"
    assert manual_guide.evaluate_answer(ref, "nan").status == "invalid"
    assert manual_guide.evaluate_answer(ref, str(ref.reference)).status == "pass"
    assert manual_guide.evaluate_answer(ref, str(ref.reference * 1.05)).status == "fail"
    zero = manual_guide.ManualCheck(1, "x", "u", 0.0, 0.01, "s")
    result = manual_guide.evaluate_answer(zero, "0.0001")
    assert result.status == "fail" and result.relative_error is None  # 不除以零
    assert manual_guide.evaluate_answer(zero, "0").status == "pass"
    assert {c.step for c in manual_guide.textbook_checks("ex194")} == {1, 2, 3, 4}



def test_diagram_paths_follow_the_model_and_invalid_cycles_are_not_drawn(solved, tmp_path):
    from application.engineering.piping_design import diagrams
    from Flet_ui.engineering.piping_design_composition import build_piping_design

    _s, services = build_piping_design(JsonDocumentStore(tmp_path / "d"), tmp_path / "o")
    _s.with_conditions(metering=Metering.INDOOR, heating=None)
    result = solved.result
    from domain.engineering.piping_design.properties import FluidModel

    model = FluidModel(services.provider, "R32")
    combo = solved.current_combination()
    cycle = diagrams.build_cycle_diagram(model, combo.cycle, "t", combo, 1.0)
    by_name = {p.name: p for p in cycle.paths}
    comp = by_name["壓縮機 1→2（等熵線）"]
    assert all(pt.s == pytest.approx(comp.points[0].s, rel=1e-7) for pt in comp.points)  # 等熵
    valve = by_name["膨脹閥 5→6（等焓）"]
    assert all(pt.h == pytest.approx(valve.points[0].h, rel=1e-7) for pt in valve.points)  # 等焓
    assert by_name["冷凝器 3→4（定壓）"].points[0].p == pytest.approx(combo.cycle.condensing_pressure_pa)
    schematic = diagrams.build_cycle_diagram(model, combo.cycle, "t", combo, 0.8)
    assert any(p.kind == "schematic" for p in schematic.paths)  # η<1：壓縮只標示意
    png = services.diagram_png(result, "acr_1_4", "acr_1_2", "ph")
    assert png and services.diagram_png(result, "acr_1_4", "acr_1_2", "ph") is png  # 快取
    assert services.diagram_png(result, "acr_1_4", "acr_1_2", "ts")[:4] == b"\x89PNG"
    assert services.diagram_png(result, "acr_1_4", "acr_1_4", "ph") is None  # 無效組合不畫
    rows = diagrams.component_rows("compressor", result, combo, presentation.Fmt())
    assert any("壓縮比" in r[0] for r in rows)
    bad = diagrams.component_rows("valve", result, result.combination("acr_1_4", "acr_1_4"), presentation.Fmt())
    assert "無法完成循環" in bad[0][1]


def test_ab_slots_are_frozen_and_differences_follow_the_rules(provider):
    from application.engineering.piping_design import ab
    from domain.engineering.piping_design.common import IndoorPosition
    from domain.engineering.piping_design.inputs import PipeSelection, StudyConditions

    session = PipingDesignSession(provider)
    session.set_selection(PipeSelection("acr_3_8", "acr_1_2"))
    session.run_blocking()
    a = ab.make_slot(session, "A")
    session.set_conditions(StudyConditions(indoor_position=IndoorPosition.BELOW))
    with pytest.raises(ab.SlotError):  # 結果已過期，不能把舊結果存成 B
        ab.make_slot(session, "B")
    session.run_blocking()
    b = ab.make_slot(session, "B")
    session.set_conditions(StudyConditions(total_length_m=33.0))  # 之後改表單不影響 A/B
    assert a.conditions.total_length_m == 15.0 and b.conditions.indoor_position == IndoorPosition.BELOW
    fmt = presentation.Fmt()
    rows = {r[0]: r for r in ab.compare_rows(a, b, fmt)}
    assert rows["回油需求比例（差以 pp 表示）"][1] == "不適用"  # A 室內機在上：無上升段，不是 0
    assert rows["回油需求比例（差以 pp 表示）"][3] == presentation.DASH  # 不計算無意義的差
    assert rows["COP"][3].startswith(("+", "-")) and rows["COP"][4].endswith("%")
    assert ab.differing_conditions(a, b) == ["indoor_position"]
    assert "單變因" in ab.attribution_hint(a, b)
    both_below = ab.compare_rows(b, b, fmt)
    pp = [r for r in both_below if r[0].startswith("回油需求比例")][0]
    assert pp[3].endswith("pp") and float(pp[3].split()[0]) == 0.0
    session2 = PipingDesignSession(provider)
    session2.run_blocking()
    baseline = ab.make_slot(session2, "A", "baseline")
    assert "不能歸因於單一管徑" in ab.attribution_hint(baseline, ab.make_slot(session2, "B"))
    cop_row = {r[0]: r for r in ab.compare_rows(baseline, ab.make_slot(session2, "B"), fmt)}["COP"]
    assert cop_row[1] != presentation.DASH and cop_row[2] != presentation.DASH


def test_no_e_notation_and_near_zero_text():
    sci, near = presentation.sci, presentation.sci_or_zero
    assert near(-2.2e-4, 1e-3) == "≈ 0" and near(0.0, 1e-3) == "≈ 0"
    assert sci(1.5e-16, 2) == "1.5 × 10⁻¹⁶" and sci(2.3e7, 2) == "2.3 × 10⁷"
    assert sci(0.0123, 2) == "0.012" and presentation.DASH == sci(float("nan"))
    for value in (1e-16, 3.2e-9, 4.5e11, -7.7e-5):
        assert "e" not in sci(value) and "E" not in sci(value)


def test_dome_reaches_the_critical_point_without_a_gap(solved, provider):
    from application.engineering.piping_design import diagrams
    from domain.engineering.piping_design.properties import FluidModel

    dome = diagrams.build_dome(FluidModel(provider, "R32"), 233.15, 343.15)
    assert dome.critical is not None and dome.liquid[-1] == dome.vapor[-1] == dome.critical
    assert len(dome.liquid) > 150 and abs(dome.critical.t - 351.25) < 0.5
    assert 5.7e6 < dome.critical.p < 5.9e6


def test_component_detail_has_inlet_outlet_and_no_baseline_substitute(solved):
    from application.engineering.piping_design.component_detail import COMPONENT_IO, ORDER, component_detail

    fmt = presentation.Fmt()
    combo = solved.current_combination()
    for key in ORDER:
        detail = component_detail(key, solved.result, combo, fmt)
        assert detail.message == "" and detail.inlet.number == COMPONENT_IO[key][1] and len(detail.inlet.rows) == 4
        assert detail.outlet.rows[0][0] == "P" and detail.derived
    liquid = component_detail("liquid", solved.result, combo, fmt)
    assert [n for n, _v in liquid.pressure_bar] == ["直管摩擦", "彎頭", "靜壓"]
    assert abs(sum(v for _n, v in liquid.pressure_bar) - combo.liquid.dp_total_pa) < 1e-6
    valve = component_detail("valve", solved.result, combo, fmt)
    assert next(d for d in valve.derived if d.label.startswith("等焓")).value == "≈ 0"


def test_matrix_cells_carry_relative_shade_and_symbols(solved):
    fmt = presentation.Fmt()
    cop = presentation.matrix_cells(solved.result, "cop", fmt)
    valid = [c for row in cop for c in row if c.status == "valid"]
    assert valid and all(c.shade is not None and 0.0 <= c.shade <= 1.0 for c in valid)
    assert min(c.shade for c in valid) == 0.0 and max(c.shade for c in valid) == 1.0
    invalid = [c for row in cop for c in row if c.status == "invalid"]
    assert invalid and all(c.symbol == "×" and c.shade is None for c in invalid)
    stale = presentation.matrix_cells(solved.result, "cop", fmt, stale=True)
    assert all(c.shade is None for row in stale for c in row)
    oil = presentation.matrix_cells(solved.result, "oil_ratio", fmt)
    assert all(c.status in ("na", "invalid") for row in oil for c in row)  # 室內機在上：回油不適用


def test_pressure_waterfall_is_cumulative_and_total_matches(solved):
    fmt = presentation.Fmt()
    line = solved.current_combination().suction
    bars = presentation.pressure_waterfall(line, fmt)
    assert [b.kind for b in bars] == ["friction", "elbow", "static", "total"]
    assert all(0.0 <= b.start <= b.end <= 1.0 for b in bars)
    assert bars[1].start == bars[0].end  # 彎頭接在直管摩擦之後
    assert bars[3].value_text == fmt.pressure_difference(line.dp_total_pa, 2)


def test_manual_sections_cover_all_steps_and_textbook_diffs():
    from application.engineering.piping_design import manual_guide as guide

    covered = [n for _t, _s, numbers in guide.R32_SECTIONS for n in numbers]
    assert covered == list(range(1, 17))
    first = guide.EX192_ROWS[0]
    assert round(first.diff, 1) == -5.9
    low, high, point, out = guide.diff_marker(0.0)
    assert low < 0.5 < high and point == 0.5 and not out
    assert guide.diff_marker(25.0)[3] is True  # 超出 ±10% 容差
    assert all(abs(r.model_diff) < guide.TEXTBOOK_TOLERANCE_PERCENT for r in guide.EX194_ROWS)


def test_verify_view_log_scale_history_matrix_and_summary():
    from application.engineering.piping_design import verify_view as vv
    from application.engineering.piping_design.verification import HISTORICAL, Check

    tol_at, err_at, ok = vv.log_marker(1e-10, 1e-5)
    assert ok and err_at < tol_at and 0.0 <= err_at <= 1.0
    assert vv.log_marker(1e-3, 1e-5)[2] is False and vv.log_marker(0.0, 1e-5)[1] == 0.0
    checks = [Check("a", 1.0, 1.0 + 1e-12, 1e-9, "—"), Check("液管總壓降", 100.0, 100.0 + 1e-7, 2e-3, "Pa")]
    passed, total, worst, orders = vv.check_summary(checks)
    assert (passed, total) == (2, 2) and worst > 0 and orders >= 2
    assert [vv.check_group(c) for c in checks] == ["循環", "管路"]
    rows = vv.history_matrix()
    assert sum(1 for r in rows for c in r.cells if c is not None) + sum(len(r.extras) for r in rows) == len(HISTORICAL)
    total_row = next(r for r in rows if r.item == "總壓降")
    assert all(c is not None for c in total_row.cells)  # 教材／自行推算／純模型／混搭四欄齊全


def test_case_name_check_and_ab_view_data(solved):
    from application.engineering.piping_design import ab, cases

    assert cases.name_problem("base-case_1") == ""
    assert cases.name_problem("") and cases.name_problem("案例") and cases.name_problem("--") and cases.name_problem("a b")
    assert len(cases.EXPORT_FILES) == 6
    fmt = presentation.Fmt()
    slot_a = ab.make_slot(solved, "A", "baseline")
    slot_b = ab.make_slot(solved, "B")
    table = ab.compare_table(slot_a, slot_b, fmt)
    groups = [r.group for r in table]
    assert groups == sorted(groups, key=ab.GROUP_ORDER.index) and len(set(groups)) == len(ab.GROUP_ORDER)
    assert all(r.rel_share is None or -1.0 <= r.rel_share <= 1.0 for r in table)
    assert ab.differing_pipes(slot_a, slot_b) == (False, False)  # 基準不算管徑差異
    bars = {g.title: g for g in ab.compare_bars(slot_a, slot_b, fmt)}
    assert bars["COP"].entries and bars["回油需求比例"].empty and bars["總壓差（帶號）"].empty
    assert ab.compare_bars(None, slot_b, fmt) == []
