"""管路設計應用層：工作階段新舊與取消、案例快照、顯示單位、手算與獨立驗算。"""

from __future__ import annotations

import pytest
from CoolProp.CoolProp import PropsSI

from application.engineering.piping_design import cases, manual_guide, presentation, verification
from application.engineering.piping_design.session import Freshness, JobState, PipingDesignSession
from domain.engineering.piping_design.common import PipingDesignInputError, StudyCancelled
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
