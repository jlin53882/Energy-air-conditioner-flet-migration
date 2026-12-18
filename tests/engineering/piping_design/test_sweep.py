"""敏感度掃描：單變因、與單次求解一致、無效點保留、輸入驗證。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from application.engineering.piping_design.sweep import MAX_POINTS, SweepRequest, run_sweep
from domain.engineering.piping_design.common import IndoorPosition, PipingDesignInputError, StudyCancelled
from domain.engineering.piping_design.inputs import PipeSelection, StudyConditions
from domain.engineering.piping_design.study import solve_study
from domain.thermodynamics.state_service import ThermodynamicStateService
from domain.units.converter import CanonicalUnitConverter

SEL = PipeSelection("acr_3_8", "acr_1_2")


@pytest.fixture(scope="module")
def provider():
    return ThermodynamicStateService(CanonicalUnitConverter())


def test_diameter_sweep_matches_the_matrix_and_keeps_invalid_points(provider):
    base = StudyConditions()
    result = run_sweep(provider, SweepRequest(base, SEL, "diameter", role="suction"))
    study = solve_study(provider, base)
    assert [p.suction_id for p in result.points] == ["acr_1_4", "acr_3_8", "acr_1_2", "acr_5_8", "acr_3_4"]
    assert result.points[0].status == "invalid" and result.points[0].cop is None and result.points[0].reason
    for point in result.points[1:]:
        assert point.cop == pytest.approx(study.combination("acr_3_8", point.suction_id).cycle.performance.cop, rel=1e-12)


def test_length_sweep_keeps_ratio_and_matches_single_solve(provider):
    base = StudyConditions()
    request = SweepRequest(base, SEL, "length", start=10, stop=30, step=10)
    result = run_sweep(provider, request)
    assert [p.total_length_m for p in result.points] == [10, 20, 30]
    for point in result.points:
        assert point.vertical_length_m / point.total_length_m == pytest.approx(base.vertical_ratio)
    single = solve_study(provider, replace(base, total_length_m=20.0, vertical_length_m=20.0 * base.vertical_ratio))
    assert result.points[1].cop == pytest.approx(single.combination(*SEL.__dict__.values()).cycle.performance.cop, rel=1e-12)
    assert result.points[0].cop > result.points[2].cop  # 管越長壓降越大
    assert request.base == base  # 基準不被改寫


def test_vertical_sweep_riser_and_descent_applicability(provider):
    below = replace(StudyConditions(), indoor_position=IndoorPosition.BELOW)
    result = run_sweep(provider, SweepRequest(below, SEL, "vertical", start=0, stop=100, step=50))
    zero, half, full = result.points
    assert zero.oil_applicable is False and zero.oil_ratio is None  # 0% 垂直：不適用，不是 0
    assert half.oil_applicable and full.oil_applicable and half.oil_ratio > 0
    above = run_sweep(provider, SweepRequest(StudyConditions(), SEL, "vertical", start=50, stop=50, step=10))
    assert above.points[0].oil_applicable is False  # 室內機在上：吸氣下降


def test_subcooling_sweep_uses_the_matching_baseline_per_point(provider):
    result = run_sweep(provider, SweepRequest(StudyConditions(), SEL, "subcooling", start=2, stop=8, step=3))
    baselines = [p.baseline_cop for p in result.points]
    assert len(set(baselines)) == 3  # 每個 SC₄ 有自己的無管路基準
    for p in result.points:
        assert p.delta_cop_percent == pytest.approx((p.cop - p.baseline_cop) / p.baseline_cop * 100, rel=1e-9)


def test_invalid_ranges_are_rejected(provider):
    base = StudyConditions()
    for kwargs in ({"start": 5, "stop": 1, "step": 1}, {"start": 1, "stop": 5, "step": 0},
                   {"start": float("nan"), "stop": 5, "step": 1}, {"start": 1, "stop": 5000, "step": 1},
                   {"start": 0, "stop": 5, "step": 1}):
        with pytest.raises(PipingDesignInputError):
            SweepRequest(base, SEL, "length", **kwargs).axis_values()
    with pytest.raises(PipingDesignInputError):
        SweepRequest(base, SEL, "vertical", start=-5, stop=50, step=5).axis_values()
    assert len(SweepRequest(base, SEL, "length", start=1, stop=MAX_POINTS, step=1).axis_values()) == MAX_POINTS


def test_cancel_stops_the_sweep(provider):
    def cancel():
        raise StudyCancelled

    with pytest.raises(StudyCancelled):
        run_sweep(provider, SweepRequest(StudyConditions(), SEL, "length", start=5, stop=10, step=5), cancel)


def test_sweep_charts_break_lines_at_invalid_points_and_csv_keeps_all_rows(provider, tmp_path):
    import csv

    from application.engineering.piping_design import comparison, presentation
    from infrastructure.engineering_reports import piping_charts, piping_design

    result = run_sweep(provider, SweepRequest(StudyConditions(), SEL, "diameter", role="suction"))
    fmt = presentation.Fmt()
    specs = comparison.sweep_charts(result, fmt)
    assert specs[0].series[0].values[0] is None and specs[0].gaps[0] == "物理無效"
    assert all(piping_charts.render_chart(s)[:4] == b"\x89PNG" for s in specs)
    path = piping_design.write_sweep_csv(result, tmp_path / "s.csv")
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig", newline="")))
    assert len(rows) == 5 and rows[0]["status"] == "invalid" and rows[0]["COP"] == "" and rows[0]["reason"]
    assert rows[2]["mode"] == "diameter" and float(rows[2]["COP"]) == pytest.approx(result.points[2].cop)
    assert rows[2]["oil_applicable"] == "N/A_no_riser" and rows[2]["oil_demand_ratio"] == ""  # 不是 0
    assert rows[2]["fingerprint"] == result.fingerprint
    line = run_sweep(provider, SweepRequest(StudyConditions(), SEL, "length", start=10, stop=20, step=5))
    ip = comparison.sweep_charts(line, presentation.Fmt(presentation.UnitSystem.IP))
    assert ip[0].xlabel.endswith("ft）") and ip[0].xs[0] == pytest.approx(32.8084, rel=1e-4)
