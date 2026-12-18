"""管路設計領域核心：管規、幾何、單點推進、循環與 25 組研究。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from domain.engineering.piping_design.catalog import SIZE_IDS, resolve_size
from domain.engineering.piping_design.common import DataMissing, FailureCode, IndoorPosition, PipingDesignInputError
from domain.engineering.piping_design.cycle import solve_baseline, solve_boundary
from domain.engineering.piping_design.geometry import build_subsegments
from domain.engineering.piping_design.inputs import StudyConditions
from domain.engineering.piping_design.properties import FluidModel
from domain.engineering.piping_design.results import LineSolution, ValidCombination
from domain.engineering.piping_design.study import solve_line, solve_study
from domain.thermodynamics.state_service import ThermodynamicStateService
from domain.units.converter import CanonicalUnitConverter


@pytest.fixture(scope="module")
def service() -> ThermodynamicStateService:
    return ThermodynamicStateService(CanonicalUnitConverter())


@pytest.fixture(scope="module")
def study(service):
    return solve_study(service, StudyConditions())


def test_six_fen_uses_nominal_b280_soft_coil_dimensions():
    tube = resolve_size("acr_3_4")
    assert not isinstance(tube, DataMissing)
    assert tube.inner_diameter_m == pytest.approx(0.017272, abs=1e-9)  # 0.750−2×0.035 in
    assert tube.inner_diameter_m == pytest.approx(tube.outer_diameter_m - 2 * 0.035 * 0.0254, abs=1e-9)
    from domain.engineering.piping_design.catalog import catalog_entry

    assert catalog_entry("acr_3_4").flow_area_m2 * 1e6 == pytest.approx(234.30, abs=0.01)  # mm²
    for size_id in SIZE_IDS:
        assert not isinstance(resolve_size(size_id), DataMissing)


def test_generic_missing_data_path_still_works():
    from dataclasses import replace as dc_replace

    from domain.engineering.piping_design.catalog import catalog_entry, resolve_tube

    broken = dc_replace(catalog_entry("acr_3_4"), inner_diameter_in=None, verification_status="pending")
    result = resolve_tube(broken)
    assert isinstance(result, DataMissing) and result.missing_fields == ("inner_diameter",)
    assert broken.flow_area_m2 is None


def test_b280_inner_diameters_match_table():
    expected = {"acr_1_4": 0.190, "acr_3_8": 0.311, "acr_1_2": 0.436, "acr_5_8": 0.555}
    for size_id, inches in expected.items():
        assert resolve_size(size_id).inner_diameter_in == pytest.approx(inches)


@pytest.mark.parametrize("position", list(IndoorPosition))
def test_geometry_conserves_length_elbows_and_height(position):
    conditions = StudyConditions(indoor_position=position)
    for role in ("liquid", "suction"):
        segments = build_subsegments(role, conditions)
        assert len(segments) == conditions.segments
        assert sum(s.length_m for s in segments) == pytest.approx(conditions.total_length_m)
        assert sum(s.elbows for s in segments) == pytest.approx(4.0)
        assert sum(s.dz_m for s in segments) == pytest.approx(
            conditions.net_height_m if role == "liquid" else -conditions.net_height_m)


def test_liquid_horizontal_first_suction_vertical_first():
    conditions = StudyConditions()
    assert build_subsegments("liquid", conditions)[0].section == "horizontal"
    assert build_subsegments("suction", conditions)[0].section == "vertical"


@pytest.mark.parametrize("bad", [
    {"capacity_w": 0.0}, {"evaporating_temperature_k": 320.0}, {"subcooling_k": -1.0},
    {"total_length_m": 0.0}, {"vertical_length_m": 20.0}, {"isentropic_efficiency": 1.2},
])
def test_invalid_conditions_rejected(bad):
    with pytest.raises(PipingDesignInputError):
        replace(StudyConditions(), **bad).validate()


def test_baseline_matches_independent_coolprop_values(service):
    import CoolProp.CoolProp as CP

    conditions = StudyConditions()
    baseline = solve_baseline(FluidModel(service, "R32"), conditions)
    p_e = CP.PropsSI("P", "T", conditions.evaporating_temperature_k, "Q", 1, "R32")
    p_c = CP.PropsSI("P", "T", conditions.condensing_temperature_k, "Q", 0, "R32")
    h4 = CP.PropsSI("H", "P", p_c, "T", conditions.condensing_temperature_k - 5, "R32")
    h8 = CP.PropsSI("H", "P", p_e, "T", conditions.evaporating_temperature_k + 5, "R32")
    s8 = CP.PropsSI("S", "P", p_e, "T", conditions.evaporating_temperature_k + 5, "R32")
    h2 = CP.PropsSI("H", "P", p_c, "S", s8, "R32")
    assert baseline.cycle.performance.cop == pytest.approx((h8 - h4) / (h2 - h8), rel=1e-9)
    assert baseline.cycle.performance.cop == pytest.approx(5.9106, abs=2e-4)
    assert baseline.cycle.performance.energy_balance_residual_w == pytest.approx(0.0, abs=1e-6)


def test_energy_balance_closes_for_every_valid_combination(study):
    valid = [c for c in study.combinations.values() if isinstance(c, ValidCombination)]
    assert valid
    for combo in valid:
        assert abs(combo.cycle.performance.energy_balance_residual_w) < 1e-6
        assert combo.cycle.performance.capacity_w == pytest.approx(5000.0, rel=1e-9)


def test_study_has_25_combinations_and_only_ten_marches(study):
    assert len(study.combinations) == 25
    assert len(study.liquid_lines) == len(study.suction_lines) == 5


def test_all_25_combinations_are_evaluated_without_missing_data(study):
    assert not [k for k, c in study.combinations.items()
                if not isinstance(c, ValidCombination) and isinstance(c.cause, DataMissing)]
    valid = [c for c in study.combinations.values() if isinstance(c, ValidCombination)]
    assert 0 < len(valid) < 25  # 有效性由物理決定，不保證全有效


def test_missing_size_in_study_marks_its_nine_cells_data_missing(monkeypatch, service):
    from dataclasses import replace as dc_replace

    from domain.engineering.piping_design import catalog

    broken = tuple(dc_replace(e, inner_diameter_in=None, verification_status="pending") if e.size_id == "acr_3_4" else e
                   for e in catalog.TUBE_CATALOG)
    monkeypatch.setattr(catalog, "TUBE_CATALOG", broken)
    monkeypatch.setattr(catalog, "_BY_ID", {e.size_id: e for e in broken})
    result = solve_study(service, StudyConditions())
    missing = [k for k, c in result.combinations.items()
               if not isinstance(c, ValidCombination) and isinstance(c.cause, DataMissing)]
    assert len(missing) == 9 and all("acr_3_4" in key for key in missing)


def test_invalid_combination_has_no_cop(study):
    invalid = [c for c in study.combinations.values() if not isinstance(c, ValidCombination)]
    assert invalid
    assert all(not hasattr(c, "cycle") for c in invalid)


def test_liquid_line_pressure_budget_is_consistent(study):
    line = study.liquid_lines["acr_3_8"]
    assert isinstance(line, LineSolution)
    drop = line.inlet_pressure_pa - line.outlet_pressure_pa
    assert drop == pytest.approx(line.dp_total_pa, rel=1e-9)
    assert line.dp_elevation_pa > 0 and line.dp_friction_pa > 0 and line.dp_elbows_pa > 0
    assert line.min_margin_k <= line.outlet_margin_k + 1e-9


def test_riser_below_makes_oil_return_applicable_and_horizontal_only_not(service):
    base = StudyConditions(indoor_position=IndoorPosition.BELOW)
    model = FluidModel(service, "R32")
    boundary = solve_boundary(model, base)
    line = solve_line(model, "suction", "acr_1_2", base, boundary)
    assert isinstance(line, LineSolution) and line.oil_return.applicable
    assert [t.threshold_m_s for t in line.oil_return.thresholds] == [6.0, 7.62, 8.0]
    flat = replace(base, vertical_length_m=0.0)
    flat_line = solve_line(FluidModel(service, "R32"), "suction", "acr_1_2", flat,
                           solve_boundary(FluidModel(service, "R32"), flat))
    assert isinstance(flat_line, LineSolution) and not flat_line.oil_return.applicable


def test_liquid_flash_reports_position_and_no_cycle(service):
    conditions = StudyConditions(subcooling_k=0.5, total_length_m=40.0, vertical_length_m=20.0)
    model = FluidModel(service, "R32")
    boundary = solve_boundary(model, conditions)
    line = solve_line(model, "liquid", "acr_1_4", conditions, boundary)
    assert not isinstance(line, LineSolution)
    assert line.code in (FailureCode.LIQUID_FLASH, FailureCode.SATURATION_LIMIT)
    assert line.position_m >= 0.0


def test_zero_subcooling_is_saturation_limit(service):
    conditions = StudyConditions(subcooling_k=0.0)
    model = FluidModel(service, "R32")
    line = solve_line(model, "liquid", "acr_1_2", conditions, solve_boundary(model, conditions))
    assert line.code == FailureCode.SATURATION_LIMIT


@pytest.mark.parametrize(("reynolds", "rel_roughness", "expected"), [
    (1e5, 0.0, 0.0179897731), (1e5, 1e-4, 0.0185138661), (1e5, 1e-3, 0.0221745359), (4000.0, 1e-4, 0.0400084312),
])
def test_darcy_friction_known_points(reynolds, rel_roughness, expected):
    from domain.engineering.piping import darcy_friction

    value, _regime = darcy_friction(reynolds, rel_roughness, None)
    assert value == pytest.approx(expected, rel=2e-6)


def test_segment_count_convergence(service):
    results = []
    for count in (50, 200):
        conditions = replace(StudyConditions(), segments=count)
        model = FluidModel(service, "R32")
        boundary = solve_boundary(model, conditions)
        line = solve_line(model, "suction", "acr_1_2", conditions, boundary)
        results.append(line.dp_total_pa)
    assert results[0] == pytest.approx(results[1], rel=1e-6)


def test_zero_height_gives_zero_elevation_drop(service):
    conditions = replace(StudyConditions(), vertical_length_m=0.0)
    model = FluidModel(service, "R32")
    boundary = solve_boundary(model, conditions)
    line = solve_line(model, "liquid", "acr_1_2", conditions, boundary)
    assert line.dp_elevation_pa == pytest.approx(0.0, abs=1e-9)
    assert boundary.h5_j_kg == pytest.approx(boundary.state4.enthalpy_j_kg)


def _assert_profile_consistent(line_or_event, role, p_in, h_in, tolerance_pa=1e-3):
    from domain.engineering.piping_design.common import GRAVITY

    profile = line_or_event.profile if isinstance(line_or_event, LineSolution) else line_or_event.partial_profile
    z0 = profile[0].elevation_m
    for sample in profile:
        drops = sample.dp_straight_cum_pa + sample.dp_elbows_cum_pa + sample.dp_elevation_cum_pa
        assert p_in - sample.pressure_pa == pytest.approx(drops, abs=tolerance_pa), (role, sample.position_m)
        assert sample.enthalpy_j_kg == pytest.approx(h_in - GRAVITY * (sample.elevation_m - z0), abs=1e-6)


def test_valid_profile_pressure_and_energy_are_consistent(service):
    conditions = StudyConditions()
    model = FluidModel(service, "R32")
    boundary = solve_boundary(model, conditions)
    for role, size, p, h in (("liquid", "acr_3_8", boundary.condensing_pressure_pa, boundary.state4.enthalpy_j_kg),
                             ("suction", "acr_1_2", boundary.evaporating_pressure_pa, boundary.state8.enthalpy_j_kg)):
        _assert_profile_consistent(solve_line(model, role, size, conditions, boundary), role, p, h)


def test_flash_event_prefix_is_consistent_and_committed_once(service):
    conditions = StudyConditions(subcooling_k=1.0, total_length_m=40.0, vertical_length_m=25.0)
    model = FluidModel(service, "R32")
    boundary = solve_boundary(model, conditions)
    event = solve_line(model, "liquid", "acr_1_4", conditions, boundary)
    assert event.code == FailureCode.LIQUID_FLASH and 0 < event.position_m < 40.0
    _assert_profile_consistent(event, "liquid", boundary.condensing_pressure_pa, boundary.state4.enthalpy_j_kg)
    last = event.partial_profile[-1]
    assert last.position_m == pytest.approx(event.position_m)
    assert last.margin_k < 0.05  # 事件位置貼近飽和邊界
    assert event.partial_profile[-1].elevation_m <= conditions.net_height_m + 1e-9
