"""室外機膨脹的操作流程：預設值、各分頁、案例格式、比較、掃描、圖、匯出與獨立驗算。"""

from __future__ import annotations

import csv
import json
from dataclasses import replace

import pytest

from application.engineering.piping_design import ab, cases, comparison, presentation, sweep
from application.engineering.piping_design.auto_liquid import MIXED_THIN_TEXT, auto_liquid_notice
from application.engineering.piping_design.component_detail import component_detail, component_order
from application.engineering.piping_design.loop_scene import loop_scene
from application.engineering.piping_design.services import convergence_verdict
from application.engineering.piping_design.session import PipingDesignSession
from application.engineering.piping_design.thermo_scene import thermo_scene
from domain.engineering.piping_design.common import Metering
from domain.engineering.piping_design.inputs import PipeSelection, StudyConditions
from domain.engineering.piping_design.results import ValidCombination
from domain.thermodynamics.state_service import ThermodynamicStateService
from domain.units.converter import CanonicalUnitConverter
from Flet_ui.engineering.piping_design_composition import build_piping_design
from Flet_ui.ui.calculation_runner import run_work
from Flet_ui.ui.views.piping_design import PipingDesignView
from infrastructure.storage.json_document_store import JsonDocumentStore

FMT = presentation.Fmt()


class InlineRunner:
    def submit(self, work, on_done):
        on_done(run_work(work))


@pytest.fixture(scope="module")
def view(tmp_path_factory):
    root = tmp_path_factory.mktemp("outdoor")
    session, services = build_piping_design(JsonDocumentStore(root / "cases"), root / "out")
    session.with_conditions(segments=50, heating=None)
    workspace = PipingDesignView(session, runner=InlineRunner(), services=services)
    workspace.perform_calculation()
    return workspace


@pytest.fixture(scope="module")
def result(view):
    return view.session.result


def texts(control) -> str:
    """遞迴收集畫面上的文字（含分段文字與提示）。"""
    out, seen = [], set()

    def walk(node):
        if node is None or id(node) in seen or isinstance(node, (str, int, float, bool)):
            return
        seen.add(id(node))
        if isinstance(node, (list, tuple)):
            for item in node:
                walk(item)
            return
        for name in ("value", "text", "tooltip"):
            value = getattr(node, name, None)
            if isinstance(value, str):
                out.append(value)
        for name in ("spans", "controls", "content", "title", "subtitle", "shapes", "rows", "cells", "columns", "label"):
            walk(getattr(node, name, None))

    walk(control)
    return "\n".join(out)


def test_new_workspace_starts_with_the_valve_outdoors(view, result):
    assert result.conditions.metering == Metering.OUTDOOR
    assert view.session.selection == PipeSelection("acr_1_4", "acr_1_2")  # R32 5 kW：2 分／4 分
    row = texts(view.system_row)
    assert all(word in row for word in ("一對一", "冷專", "室外機膨脹", "R32"))


@pytest.mark.parametrize("key", ["cycle", "pipe", "ana", "verify", "case"])
def test_tabs_name_the_two_phase_pipe_and_never_show_subcooling_for_it(view, key):
    view.select(key)
    shown = texts(view.body)
    assert "細管" in shown or key in ("case", "verify")
    for wrong in ("液管最低", "液管摩擦", "液管壓差", "液管總壓", "液管沿程", "全程維持過冷"):
        assert wrong not in shown


def test_every_component_and_profile_metric_renders(view):
    view.select("cycle")
    panel = view.tabs["cycle"].diagram
    for key in component_order(True):
        panel._pick_component(key)
        assert "液管" not in texts(panel.host)
    for point in ("4,5", "6", "7"):
        panel._pick_point(point)
    panel._pick_point("7")
    view.select("ana")
    tab = view.tabs["ana"]
    tab.which = "liquid"
    for metric in ("pressure", "margin", "velocity", "temperature", "cumulative", "equivalent", "density", "reynolds", "darcy"):
        tab.metric = metric
        tab.table_open = metric == "margin"
        view.refresh()
        assert view.body.controls
    tab.which, tab.metric, tab.table_open = "suction", "pressure", False


def test_state_table_rows_pick_points_that_exist_on_the_chart(view):
    from Flet_ui.ui.views.piping_design import tab_cycle_diagram as module

    view.select("cycle")
    panel = view.tabs["cycle"].diagram
    picked, captured = [], {}
    original_table, original_pick = module.table, panel._pick_point
    try:
        module.table = lambda *args, **kwargs: captured.setdefault("on_row", args[4]) and original_table(*args, **kwargs)
        panel._pick_point = picked.append
        shown = texts(panel._states_card(view.session.current_combination()))
        for index in range(8):
            captured["on_row"](index)
    finally:
        module.table, panel._pick_point = original_table, original_pick
    assert picked == ["1", "2,3", "2,3", "4,5", "4,5", "6", "7", "8"]
    assert "4≡5" in shown and "6≡7" not in shown


def test_component_detail_follows_the_flow_order(result):
    combo = result.combination("acr_1_4", "acr_1_2")
    valve, thin = (component_detail(key, result, combo, FMT) for key in ("valve", "liquid"))
    assert (thin.name, thin.inlet.number, thin.outlet.number) == ("細管", "6", "7")
    assert sum(v for _n, v in thin.pressure_bar) == pytest.approx(combo.liquid.dp_total_pa)
    assert valve.outlet.number == "6" and any("閥壓差" in d.label for d in valve.derived)
    drawn = [getattr(item, "text", "") for item in loop_scene("liquid", 1.0, True).overlay]
    assert "細管" in drawn and "液管" not in drawn and {"4", "5", "6", "7"} <= set(drawn)


def test_diagram_puts_the_thin_pipe_after_the_valve(view, result):
    _dome, current, baseline = data = view.ctx.services.diagram_data(result, "acr_1_4", "acr_1_2")
    names = [p.name.split(" ")[0] for p in current.paths]
    assert names == ["壓縮機", "冷凝器", "膨脹閥", "細管", "蒸發器", "吸氣管"]
    valve, thin = current.paths[2], current.paths[3]
    assert valve.points[-1].p == pytest.approx(thin.points[0].p) and thin.points[-1].p == pytest.approx(current.evaporating[1])
    for mode in ("ph", "ts"):
        for component in component_order(True):
            assert thermo_scene(*data, mode=mode, width=600, height=400, component=component, point="", with_baseline=True).overlay
    assert baseline.outdoor


def test_matrix_and_charts_use_the_share_of_the_available_pressure(result):
    line = result.liquid_lines["acr_1_4"]
    cell = presentation.matrix_cells(result, "min_sc", FMT)[0][2]
    assert cell.text == f"{line.dp_share * 100:.1f}%"
    assert presentation.metric_label("min_sc", result.conditions) == "細管占可用壓差"
    for spec in (comparison.liquid_chart(result, FMT), comparison.friction_chart(result, "liquid", FMT)):
        assert spec.series[0].values[0] == pytest.approx(line.dp_share * 100)
    parts = {s.name: s.values[0] for s in comparison.pressure_chart(result, "liquid", FMT).series}
    assert parts["總壓差"] == pytest.approx(sum(v for k, v in parts.items() if k != "總壓差"))


def test_case_round_trip_and_version_one_stays_indoor(view, tmp_path):
    session = view.session
    document = cases.snapshot(session, "outdoor")
    assert document["schema"].endswith("/2.0") and document["summary"]["thin_dp_share"] > 0
    assert document["summary"]["liquid_min_subcooling_k"] is None
    assert cases.parse(document)[0].metering == Metering.OUTDOOR
    old = json.loads(json.dumps(document))
    old["schema"] = "piping-design-case/1.0"
    del old["conditions"]["metering"]
    conditions = cases.parse(old)[0]
    assert conditions == replace(session.conditions, metering=Metering.INDOOR)
    with pytest.raises(cases.CaseFormatError):
        cases.parse({**document, "schema": "piping-design-case/3.0"})


def test_compare_two_metering_positions(view):
    session = view.session
    a = ab.make_slot(session, "A")
    outdoor_only = [row[0] for row in ab.compare_rows(a, a, FMT)]
    assert "細管 總壓差" in outdoor_only and "液管最低過冷度" not in outdoor_only
    other = replace(session.conditions, metering=Metering.INDOOR)
    from application.engineering.piping_design.session import PipingDesignSession

    indoor = PipingDesignSession(session.provider)
    indoor.set_conditions(other)
    indoor.run_blocking()
    b = ab.make_slot(indoor, "B")
    assert ab.attribution_hint(a, replace(b, selection=a.selection)) == "單變因比較：只有膨脹閥位置不同。"
    labels = [row.label for row in ab.compare_table(a, b, FMT)]
    assert "液管最低過冷度" in labels and "液管／細管 總壓差" in labels
    assert len(ab.compare_chart_specs(a, b, FMT)) == 4 and ab.compare_bars(a, b, FMT)


def test_capacity_sweep_reports_share_and_exports(view, tmp_path):
    from infrastructure.engineering_reports.piping_design import write_sweep_csv

    base = replace(view.session.conditions, segments=20)
    request = sweep.SweepRequest(base, PipeSelection("acr_1_4", "acr_5_8"), "capacity", start=4.0, stop=12.0, step=4.0)
    swept = sweep.run_sweep(view.session.provider, request)
    shares = [p.thin_dp_share for p in swept.points]
    assert shares == sorted(shares) and swept.points[-1].design_status.startswith("細管壓降超限")
    assert all(p.min_subcooling_k is None for p in swept.points)
    specs = {s.key: s for s in comparison.sweep_charts(swept, FMT)}
    assert specs["sw_sc"].title == "細管占可用壓差" and "sw_liquid_dt" not in specs
    with write_sweep_csv(swept, tmp_path / "s.csv").open(encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    assert float(rows[0]["thin_dp_share"]) == pytest.approx(shares[0]) and rows[0]["liquid_min_subcooling_K"] == ""
    view.select("ana")
    panel = view.tabs["ana"].sweep
    panel.result = swept
    view.refresh()
    assert "液管" not in texts(panel.render())


def test_exports_carry_quality_instead_of_subcooling(view):
    files = {f.name: f for f in view.ctx.services.export(view.session, "o")}
    document = json.loads(files["result.json"].read_text(encoding="utf-8"))
    line = document["liquid_line"]
    assert document["conditions"]["metering"] == "outdoor"
    assert line["friction_threshold_k"] is None and line["max_dp_share"] == 0.43
    assert line["two_phase"] and line["min_margin_k"] is None and 0 < line["outlet_quality"] < 1
    with files["liquid_profile.csv"].open(encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["margin_K"] == "" and float(rows[-1]["quality"]) > float(rows[0]["quality"])
    charts = {f.stem for f in view.ctx.services.export(view.session, "c", charts_only=True)}
    assert "profile_liquid_margin" in charts and "profile_liquid_equivalent" not in charts


def test_independent_check_agrees(view):
    request = view.ctx.services.make_request(view.session)
    checks = view.ctx.services.verification_checks(request)
    assert [c.name for c in checks if not c.passed] == []
    assert any(c.name == "細管總壓降" for c in checks)


def test_convergence_compares_the_total_drop(view):
    rows = view.ctx.services.convergence(view.ctx.services.make_request(view.session))
    verdict = convergence_verdict(rows)
    assert verdict and all(item[3] for item in verdict)
    assert any(item[0].startswith("細管總壓降") for item in verdict)


def test_switching_the_valve_is_a_draft_until_calculated(view):
    view.select("cycle")
    tab = view.tabs["cycle"]
    tab.metering = Metering.INDOOR
    tab._mark()
    assert view.session.freshness.value == "stale" and view.session.conditions.metering == Metering.OUTDOOR
    tab.discard()
    assert tab.metering == Metering.OUTDOOR and view.session.freshness.value == "fresh"


def test_overloaded_thin_pipe_explains_itself(view, result):
    from domain.engineering.piping_design.study import solve_study

    study = solve_study(view.session.provider, replace(result.conditions, capacity_w=16_000.0, total_length_m=60.0, segments=20))
    combo = study.combination("acr_1_4", "acr_3_4")
    assert not isinstance(combo, ValidCombination)
    message = presentation.failure_message(combo, FMT)
    assert message.startswith("細管無效") and "液管" not in message
    assert presentation.status_of(combo) == "invalid"


@pytest.mark.parametrize("fluid, capacity_kw, limit, mixed", (
    ("R410A", 8.0, "48%", True), ("R410A", 9.2, "48%", True), ("R410A", 5.0, "48%", False), ("R32", 8.0, "43%", False)))
def test_thin_limit_and_maker_notice_follow_the_fluid( fluid, capacity_kw, limit, mixed):
    session = PipingDesignSession(ThermodynamicStateService(CanonicalUnitConverter()))
    session.set_conditions(StudyConditions(fluid=fluid, capacity_w=capacity_kw * 1000, metering=Metering.OUTDOOR, segments=10))
    session.run_blocking()
    text = auto_liquid_notice(session, FMT)[1]
    assert f"壓差的 {limit}" in text and (MIXED_THIN_TEXT in text) is mixed
    line = session.result.liquid_lines["acr_1_4"]
    assert presentation.thin_check(line, FMT)[2] == f"（上限 {limit}）"
    assert [label for label, _value in comparison.thin_chart(session.result, "k", "").ref_lines] == [f"上限 {limit}"]


def test_ab_chart_draws_both_limits_when_the_fluids_differ():
    slots = []
    for name, fluid in (("A", "R32"), ("B", "R410A")):
        session = PipingDesignSession(ThermodynamicStateService(CanonicalUnitConverter()))
        session.set_conditions(StudyConditions(fluid=fluid, metering=Metering.OUTDOOR, segments=10))
        session.run_blocking()
        slots.append(ab.make_slot(session, name))
    chart = next(x for x in ab.compare_chart_specs(*slots, FMT) if x.key == "ab_sc")
    assert [label for label, _value in chart.ref_lines] == ["上限 43%", "上限 48%"]
