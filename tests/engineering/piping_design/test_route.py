"""多段管路與零件：與兩段式一致、手算、回油上升段、輸入表、掃描、案例與獨立驗算。"""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import pytest

from application.engineering.piping_design import ab, cases, presentation, sweep
from application.engineering.piping_design.input_form import convert_route_rows, parse_form, parse_route, route_preview, route_rows, to_form
from application.engineering.piping_design.session import PipingDesignSession
from domain.engineering.piping_design.common import (
    LIQUID_ROLE, SUCTION_ROLE, IndoorPosition, Metering, PipingDesignInputError,
)
from domain.engineering.piping_design.geometry import build_subsegments
from domain.engineering.piping_design.inputs import PipeSelection, RouteSegment, StudyConditions, with_route
from domain.engineering.piping_design.results import LineSolution
from domain.engineering.piping_design.study import solve_study
from domain.thermodynamics.state_service import ThermodynamicStateService
from domain.units.converter import CanonicalUnitConverter
from Flet_ui.engineering.piping_design_composition import build_piping_design
from Flet_ui.ui.calculation_runner import run_work
from Flet_ui.ui.views.piping_design import PipingDesignView
from infrastructure.storage.json_document_store import JsonDocumentStore

SI = presentation.UnitSystem.SI
IP = presentation.UnitSystem.IP
FMT = presentation.Fmt()
BASE = StudyConditions(segments=60)
UP_AND_DOWN = (RouteSegment(3, 3, 1), RouteSegment(8, 0, 2, 1.5), RouteSegment(4, -4, 1))
"""先上升 3 m 再下降 4 m：淨高差 −1 m，吸氣管兩種方向都有。"""


@pytest.fixture(scope="module")
def provider():
    return ThermodynamicStateService(CanonicalUnitConverter())


def equivalent_route(c: StudyConditions) -> StudyConditions:
    turns = c.elbows_per_line / c.total_length_m
    return with_route(c, (RouteSegment(c.horizontal_length_m, 0.0, turns * c.horizontal_length_m),
                          RouteSegment(c.vertical_length_m, c.net_height_m, turns * c.vertical_length_m)))


@pytest.mark.parametrize("metering", list(Metering))
@pytest.mark.parametrize("position", list(IndoorPosition))
def test_two_segment_route_equals_the_simple_geometry(provider, metering, position):
    simple = replace(BASE, metering=metering, indoor_position=position)
    a, b = solve_study(provider, simple), solve_study(provider, equivalent_route(simple))
    for lines in ("liquid_lines", "suction_lines"):
        for size, line in getattr(a, lines).items():
            other = getattr(b, lines)[size]
            assert type(other) is type(line)
            if isinstance(line, LineSolution):
                assert other.dp_total_pa == pytest.approx(line.dp_total_pa, rel=1e-9)
                if line.oil_return is not None:
                    assert other.oil_return.applicable == line.oil_return.applicable
                    assert [t.demand_ratio for t in other.oil_return.thresholds] == pytest.approx([t.demand_ratio for t in line.oil_return.thresholds])


def test_subsegments_keep_length_height_elbows_and_direction():
    c = with_route(replace(BASE, segments=61), UP_AND_DOWN)
    assert (c.total_length_m, c.vertical_length_m, c.net_height_m, c.elbows_per_line) == (15, 7, -1, 4)
    assert c.indoor_position == IndoorPosition.BELOW
    liquid, suction = build_subsegments(LIQUID_ROLE, c), build_subsegments(SUCTION_ROLE, c)
    for parts in (liquid, suction):
        assert len(parts) == 61 and [p.index for p in parts] == list(range(61))
        assert math.fsum(p.length_m for p in parts) == pytest.approx(15)
        assert math.fsum(p.elbows for p in parts) == pytest.approx(4)
        assert math.fsum(p.loss_k for p in parts) == pytest.approx(1.5)
        assert all(a.elevation_out_m == pytest.approx(b.elevation_in_m) for a, b in zip(parts, parts[1:], strict=False))
    assert list(dict.fromkeys(p.section for p in liquid)) == ["riser", "horizontal", "drop"]
    assert list(dict.fromkeys(p.section for p in suction)) == ["riser", "horizontal", "drop"]
    assert (suction[0].elevation_in_m, suction[-1].elevation_out_m) == (pytest.approx(-1), pytest.approx(0))
    whole = liquid[30]
    first, second = whole.split()
    assert first.loss_k + second.loss_k == pytest.approx(whole.loss_k) and whole.scaled(0.25).loss_k == pytest.approx(whole.loss_k / 4)


def test_many_short_segments_each_get_at_least_one_step():
    c = with_route(replace(BASE, segments=7), tuple(RouteSegment(length) for length in (0.1, 30, 0.1, 0.2, 5)))
    parts = build_subsegments(LIQUID_ROLE, c)
    assert len(parts) == 7
    assert {round(p.length_m, 3) for p in parts} >= {0.1, 0.2}


@pytest.mark.parametrize("metering", list(Metering))
def test_fitting_loss_is_k_times_dynamic_pressure(provider, metering):
    plain = with_route(replace(BASE, metering=metering), (RouteSegment(15),))
    fitted = with_route(plain, (RouteSegment(15, loss_k=10.0),))
    a, b = solve_study(provider, plain), solve_study(provider, fitted)
    line, other = a.suction_lines["acr_1_2"], b.suction_lines["acr_1_2"]
    flux = line.mass_flow_kg_s / (math.pi * line.tube.inner_diameter_m**2 / 4)
    density = sum(s.density_kg_m3 for s in other.profile) / len(other.profile)
    assert other.dp_elbows_pa == pytest.approx(10.0 * flux**2 / (2 * density), rel=2e-3)
    assert line.dp_elbows_pa == 0
    thin = b.liquid_lines["acr_3_8"]
    assert thin.dp_elbows_pa > 0 and thin.dp_total_pa > a.liquid_lines["acr_3_8"].dp_total_pa


def test_any_rising_suction_leg_is_checked_for_oil_return(provider):
    # 淨高差為下降，但吸氣管從室內機出來先上升 4 m：不可判為「不適用」
    result = solve_study(provider, with_route(BASE, UP_AND_DOWN))
    line = result.suction_lines["acr_5_8"]
    oil = line.oil_return
    assert oil.applicable and oil.riser_length_m == pytest.approx(4)
    assert oil.descending_velocity is not None and oil.horizontal_velocity is not None
    assert oil.min_riser_velocity_m_s == pytest.approx(line.profile[0].velocity_m_s)
    falling = solve_study(provider, with_route(BASE, (RouteSegment(5), RouteSegment(3, 3), RouteSegment(4))))
    assert not falling.suction_lines["acr_5_8"].oil_return.applicable


@pytest.mark.parametrize(("route", "message"), [
    ((RouteSegment(0),), "第 1 段長度"), ((RouteSegment(2), RouteSegment(1, 2)), "第 2 段高差"),
    ((RouteSegment(2, 0, -1),), "不可為負"), ((RouteSegment(2, 0, 0, -1),), "不可為負"),
    ((RouteSegment(float("nan")),), "請輸入數值"), (tuple(RouteSegment(1) for _ in range(21)), "最多 20 段"),
])
def test_unreasonable_routes_are_rejected(route, message):
    with pytest.raises(PipingDesignInputError, match=message):
        with_route(BASE, route).validate()


def test_route_must_match_the_derived_totals():
    c = with_route(BASE, UP_AND_DOWN)
    c.validate()
    for change in ({"total_length_m": 20.0}, {"vertical_length_m": 1.0}, {"elbows_per_line": 9}, {"indoor_position": IndoorPosition.ABOVE}):
        with pytest.raises(PipingDesignInputError, match="不一致"):
            replace(c, **change).validate()
    with pytest.raises(PipingDesignInputError, match="分段數"):
        replace(c, segments=2).validate()
    assert StudyConditions.from_dict(c.to_dict()) == c
    back = with_route(c, ())
    assert back.route == () and back.elbows_per_line == 4


def test_route_table_text_round_trip_and_errors():
    c = with_route(BASE, UP_AND_DOWN)
    rows = route_rows(c, SI)
    assert parse_route(rows, SI) == (UP_AND_DOWN, "")
    there = convert_route_rows(rows, SI, IP)
    route, error = parse_route(there, IP)
    assert not error and [p.length_m for p in route] == pytest.approx([3, 8, 4], abs=1e-4)
    assert parse_route([{**rows[0], "dz": "abc"}], SI)[1] == "第 1 段請輸入數值"
    assert parse_route([{**rows[0], "dz": "inf"}], SI)[1] == "第 1 段請輸入有限的數值"
    assert parse_route([], SI)[1]
    assert [(r["length"], r["elbows"]) for r in route_rows(BASE, SI)] == [("10", "3"), ("5", "1")]
    assert route_preview(rows, SI).points[-1] == (pytest.approx(8), pytest.approx(-1))
    assert route_preview([{**rows[0], "dz": "9"}], SI) is None
    parsed, errors = parse_form(to_form(BASE, SI), SI, BASE, IndoorPosition.ABOVE, frozenset(), (RouteSegment(1, 2),))
    assert parsed is None and "第 1 段高差" in errors["route"]


def test_length_sweep_scales_the_route_and_vertical_sweep_is_refused(provider):
    base = with_route(replace(BASE, segments=20), UP_AND_DOWN)
    request = sweep.SweepRequest(base, PipeSelection("acr_3_8", "acr_5_8"), "length", start=15.0, stop=30.0, step=15.0)
    points = sweep.run_sweep(provider, request).points
    assert [p.total_length_m for p in points] == pytest.approx([15, 30]) and points[1].vertical_length_m == pytest.approx(14)
    assert points[1].suction_dp_friction_pa > points[0].suction_dp_friction_pa
    with pytest.raises(PipingDesignInputError, match="多段管路"):
        replace(request, mode="vertical", start=0.0, stop=50.0, step=25.0).axis_values()


class InlineRunner:
    def submit(self, work, on_done):
        on_done(run_work(work))


@pytest.fixture(scope="module")
def view(tmp_path_factory):
    root = tmp_path_factory.mktemp("route")
    session, services = build_piping_design(JsonDocumentStore(root / "cases"), root / "out")
    session.with_conditions(segments=50, heating=None)
    return PipingDesignView(session, runner=InlineRunner(), services=services)


def test_route_is_edited_calculated_shown_and_verified(view):
    session = view.session
    view.select("cycle")
    editor = view.tabs["cycle"].route
    editor._pick("route")
    assert len(editor.rows) == 2 and session.draft_dirty
    editor._add()
    editor._set(2, "dz", "-1")
    editor._set(1, "loss_k", "2")
    view.set_output_unit_system("IP")
    view.set_output_unit_system("SI")
    assert editor.rows[2]["dz"] == "-1"
    view.perform_calculation()
    c = session.conditions
    assert [p.dz_m for p in c.route] == [0, 5, -1] and c.route[1].loss_k == 2 and session.freshness.value == "fresh"
    for key in ("cycle", "pipe", "ana", "verify", "case"):
        view.select(key)
        assert view.body.controls
    panel = view.tabs["ana"].sweep
    panel.position = IndoorPosition.BELOW  # 先前在兩段式選過的位置不可套到多段路徑
    panel._base().validate()
    view.select("ana")
    panel.position = None
    assert "3 段管路" in presentation.route_short(c, FMT) and "垂直" not in presentation.route_short(c, FMT)
    assert "3 段管路" in presentation.conditions_summary(c, None, None, FMT)
    checks = view.ctx.services.verification_checks(view.ctx.services.make_request(session))
    assert [x.name for x in checks if not x.passed] == []
    assert cases.parse(cases.snapshot(session, "route"))[0] == c


def test_typing_in_a_segment_updates_the_summary_without_rebuilding(view, monkeypatch):
    """填寫途中重建整頁會讓下一格失去游標，接著打的字就不見了；合計與示意圖要就地更新。"""
    from Flet_ui.ui.views.piping_design import tab_route

    view.select("cycle")
    editor = view.tabs["cycle"].route
    assert editor.active
    rebuilt = []
    with monkeypatch.context() as patch:
        patch.setattr(view.ctx, "refresh", lambda: rebuilt.append(1))
        cell = editor._cell(0, "length").content
        cell.on_change(type("E", (), {"control": type("C", (), {"value": "12"})})())
        assert "總長 18.00 m" in editor.summary.content.value and editor.drawing.content is not None
        editor._set(0, "length", "x")
        assert "有效數值" in editor.summary.content.value and editor.drawing.content is None
        assert cell.on_blur is None and cell.on_focus is None and not rebuilt
    source = [p.read_text(encoding="utf-8") for p in Path(tab_route.__file__).parent.glob("*.py")]
    assert not any("on_blur=" in text for text in source)  # 離開欄位就重建，會吃掉下一格的輸入
    view.tabs["cycle"].discard()


def test_bad_row_keeps_the_draft_and_shows_which_segment(view):
    view.select("cycle")
    tab = view.tabs["cycle"]
    committed = view.session.conditions
    tab.route._set(0, "length", "x")
    view.perform_calculation()
    assert tab.errors["route"] == "第 1 段請輸入數值" and view.session.conditions is committed
    tab.discard()
    assert tab.route.rows[0]["length"] == "10"
    tab.route._pick("simple")
    view.perform_calculation()
    assert view.session.conditions.route == () and view.session.conditions.elbows_per_line == 4


def test_switching_to_segments_starts_from_the_draft_and_ignores_hidden_fields(view):
    view.select("cycle")
    tab = view.tabs["cycle"]
    assert not tab.route.active
    tab._on_change("length", "abc")
    tab.route._pick("route")
    assert not tab.route.active and "length" in tab.errors  # 草稿無效時不展開，留在原欄位說明
    tab._on_change("length", "30")
    tab._on_change("vertical", "5")
    tab.position = IndoorPosition.BELOW
    tab.route._pick("route")
    assert [(r["length"], r["dz"]) for r in tab.route.rows] == [("25", "0"), ("5", "-5")]
    tab.route._set(0, "loss_k", "3")
    tab.route._pick("route")  # 重按已選的「多段」不可清掉草稿
    assert tab.route.rows[0]["loss_k"] == "3"
    tab.route._pick("simple")
    tab.route._pick("route")
    assert tab.route.rows[0]["loss_k"] == "3"  # 沒改兩段式欄位：保留已填的路徑
    for change in (lambda: None, lambda: setattr(tab, "position", tab.position),
                   lambda: (tab.convert_units(SI, IP), tab.convert_units(IP, SI))):  # 沒有實際修改：草稿都要留著
        tab.route._pick("simple")
        change()
        tab.route._pick("route")
        assert tab.route.rows[0]["loss_k"] == "3"
    tab.route._pick("simple")
    tab.values["vertical"] = "6"  # 垂直比例滑桿直接寫入草稿值
    tab.route._pick("route")
    assert [r["length"] for r in tab.route.rows] == ["24", "6"]
    tab.route._pick("simple")
    tab._on_change("vertical", "5")
    tab._on_change("length", "20.0004")  # 小幅修改也要重新展開
    tab.route._pick("route")
    assert [r["length"] for r in tab.route.rows] == ["15.0004", "5"]
    tab.route._pick("simple")
    tab._on_change("length", "20")
    tab.route._pick("route")
    assert [r["length"] for r in tab.route.rows] == ["15", "5"]
    tab._on_change("length", "abc")  # 隱藏欄位的壞文字不可擋住提交
    assert tab.apply()
    assert view.session.conditions.total_length_m == 20 and view.session.conditions.net_height_m == -5


def test_untouched_segments_keep_their_exact_values_across_units():
    exact = with_route(BASE, (RouteSegment(1.23456789, 0.123456789, 1 / 3, 0.987654321), RouteSegment(2.0)))
    rows = convert_route_rows(convert_route_rows(route_rows(exact, SI), SI, IP), IP, SI)
    assert parse_route(rows, SI) == (exact.route, "")
    rows[0]["length"] = "1.5"
    assert parse_route(rows, SI)[0] == (replace(exact.route[0], length_m=1.5), exact.route[1])


@pytest.mark.parametrize("segments", [2, 20, 50, 200])
def test_local_loss_in_a_short_last_segment_does_not_break_the_next_one(provider, segments):
    c = with_route(replace(BASE, metering=Metering.OUTDOOR, segments=segments), (RouteSegment(10), RouteSegment(0.01, 0, 0, 10)))
    line = solve_study(provider, c).liquid_lines["acr_1_4"]
    assert isinstance(line, LineSolution)
    assert line.dp_total_pa == pytest.approx(216_079.6, rel=2e-2 if segments == 2 else 1e-4)


@pytest.mark.parametrize("sign", [1, -1])
def test_a_vertical_segment_typed_from_the_displayed_length_is_valid(sign):
    rows = convert_route_rows(route_rows(with_route(BASE, (RouteSegment(1.0),)), SI), SI, IP)
    rows[0]["dz"] = str(sign * float(rows[0]["length"]))
    parts, error = parse_route(rows, IP)
    assert not error and parts[0].length_m == 1.0 and parts[0].dz_m == sign
    with_route(BASE, parts).validate()


def test_a_slowly_converging_step_is_not_reported_as_impossible(provider):
    parts = (RouteSegment(10, 0, 0, 510), RouteSegment(0.01, 0, 0, 10))
    c = with_route(replace(BASE, metering=Metering.OUTDOOR, segments=2), parts)
    line = solve_study(provider, c).liquid_lines["acr_1_4"]
    assert isinstance(line, LineSolution)
    assert line.dp_total_pa == pytest.approx(1_213_978.96, rel=1e-6)


def test_downward_step_can_end_below_its_outlet_pressure(provider):
    parts = (RouteSegment(10, -10), RouteSegment(0.01, 0, 0, 781))
    line = solve_study(provider, with_route(replace(BASE, metering=Metering.OUTDOOR, segments=2), parts)).liquid_lines["acr_1_4"]
    assert isinstance(line, LineSolution)
    assert line.profile[0].pressure_pa == pytest.approx(2_417_119.3, rel=1e-6)
    assert line.profile[0].pressure_pa < line.profile[1].pressure_pa


def test_impossible_thin_pipe_still_reports_the_physical_reason(provider):
    c = with_route(replace(BASE, metering=Metering.OUTDOOR, segments=20), (RouteSegment(10, 0, 0, 1000),))
    line = solve_study(provider, c).liquid_lines["acr_1_4"]
    assert not isinstance(line, LineSolution) and line.code.value in ("invalid_expansion_pressure", "choked_flow")


def test_oil_comparison_names_the_case_without_a_riser(provider):
    def slot(conditions, name):
        session = PipingDesignSession(provider)
        session.set_conditions(replace(conditions, segments=20))
        session.run_blocking()
        return ab.make_slot(session, name)

    a, b = slot(BASE, "A"), slot(with_route(BASE, UP_AND_DOWN), "B")
    note = ab.compare_bars(a, b, FMT)[-1].empty
    assert note.startswith("A 案沒有吸氣上升段") and "兩案都" not in note
    assert "兩案都不適用" in ab.compare_bars(a, a, FMT)[-1].empty


def test_a_route_change_counts_as_one_variable(provider):
    def slot(conditions, name):
        session = PipingDesignSession(provider)
        session.set_conditions(replace(conditions, segments=20))
        session.run_blocking()
        return replace(ab.make_slot(session, name), selection=PipeSelection())

    a, b = slot(BASE, "A"), slot(with_route(BASE, UP_AND_DOWN), "B")
    assert ab.attribution_hint(a, b) == "單變因比較：只有管路路徑不同。"
