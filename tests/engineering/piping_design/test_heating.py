"""暖房循環、冷媒存量與原廠追加規則：物理一致性、案例存檔、匯出與畫面。整個檔案共用一次完整計算。"""

import csv
import json
import math
from dataclasses import replace

import pytest

from application.engineering.piping_design import cases, heating_view
from application.engineering.piping_design import inventory_view as iv
from application.engineering.piping_design.auto_liquid import auto_liquid_notice
from application.engineering.piping_design.presentation import Fmt, UnitSystem, failure_message
from application.engineering.piping_design.services import ExportBlockedError
from application.engineering.piping_design.session import Freshness, PipingDesignSession, choose_pipes, fingerprint
from domain.engineering.piping_design import heating, oem_rules, pipe_inventory
from domain.engineering.piping_design.catalog import SIZE_IDS, resolve_size
from domain.engineering.piping_design.common import (
    HEATING_LIQUID_ROLE, HOT_GAS_ROLE, FailureCode, IndoorPosition, Metering, PipingDesignInputError,
)
from domain.engineering.piping_design.inputs import HeatingDuty, PipeSelection, RouteSegment, StudyConditions, with_route
from domain.engineering.piping_design.marching import march_line
from domain.engineering.piping_design.properties import FluidModel
from domain.engineering.piping_design.results import InvalidCombination, LineSolution
from domain.engineering.piping_design.study import solve_study
from Flet_ui.engineering.piping_design_composition import build_piping_design
from Flet_ui.ui.calculation_runner import run_work
from Flet_ui.ui.views.piping_design import PipingDesignView
from infrastructure.storage.json_document_store import JsonDocumentStore

from .test_outdoor_workspace import texts

FMT = Fmt()
PAIR = ("acr_1_4", "acr_1_2")


class InlineRunner:
    def submit(self, work, on_done):
        on_done(run_work(work))


@pytest.fixture(scope="module")
def view(tmp_path_factory):
    root = tmp_path_factory.mktemp("heating")
    session, services = build_piping_design(JsonDocumentStore(root / "cases"), root / "out")
    assert session.conditions.heating == HeatingDuty()  # 新案例預設冷暖機
    session.with_conditions(segments=50, indoor_position=IndoorPosition.BELOW)
    workspace = PipingDesignView(session, runner=InlineRunner(), services=services)
    workspace.perform_calculation()
    return workspace


@pytest.fixture(scope="module")
def result(view):
    assert view.session.freshness == Freshness.FRESH
    return view.session.result


@pytest.fixture(scope="module")
def model(view):
    return FluidModel(view.session.provider, "R32", view.session.conditions.reference_state)


@pytest.fixture(autouse=True)
def restore(view):
    session = view.session
    before = session.selection, session.charge, view.ctx.mode
    yield
    session.selection, session.charge, view.ctx.mode = before


# ----- 循環 -----
def test_every_combination_closes_the_energy_balance(result):
    combos = result.heating.combinations
    assert len(combos) == 25
    for combo in combos.values():
        assert isinstance(combo, heating.HeatingCombination)
        perf, s = combo.cycle.performance, combo.cycle.states
        assert perf.heating_capacity_w == pytest.approx(6000, rel=1e-9)
        assert abs(perf.energy_balance_residual_w) <= 1e-6 * perf.heating_capacity_w
        assert s["3"].pressure_pa == pytest.approx(result.heating.boundary.condensing_pressure_pa, rel=1e-8)
        assert combo.gas.outlet_pressure_pa == pytest.approx(s["3"].pressure_pa, rel=1e-8)
        assert s["2"].pressure_pa == combo.gas.inlet_pressure_pa
        assert s["5"].pressure_pa == combo.liquid.outlet_pressure_pa
        assert s["5"].enthalpy_j_kg - s["4"].enthalpy_j_kg == pytest.approx(9.80665 * result.conditions.net_height_m)


def test_pipes_without_length_reproduce_the_no_pipe_cycle(model):
    short = StudyConditions(metering=Metering.OUTDOOR, heating=HeatingDuty(), total_length_m=1e-9, vertical_length_m=0,
                            elbows_per_line=0, segments=20)
    duty, boundary = short.heating, heating.solve_heating_boundary(model, short, short.heating)
    gas = heating.solve_hot_gas(model, "acr_1_2", short, duty, boundary)
    cycle = heating.assemble(model, short, duty, boundary, gas.inlet_pressure_pa, boundary.condensing_pressure_pa)
    base = heating.assemble(model, short, duty, boundary, boundary.condensing_pressure_pa, boundary.condensing_pressure_pa)
    assert cycle.performance.cop == pytest.approx(base.performance.cop, rel=1e-9)


def test_route_segments_run_in_the_heating_direction(model):
    """多段路徑第 1 段接室外機：熱氣順著走、液體倒著走；與「水平＋垂直」兩段式的結果相同。"""
    simple = StudyConditions(metering=Metering.OUTDOOR, heating=HeatingDuty(), indoor_position=IndoorPosition.BELOW, elbows_per_line=0, segments=20)
    high = simple.vertical_length_m
    route = with_route(simple, (RouteSegment(simple.total_length_m - high, 0, 0, 0), RouteSegment(high, -high, 0, 0)))
    boundary = heating.solve_heating_boundary(model, simple, simple.heating)
    tube = resolve_size("acr_1_4")
    for role, start in ((HOT_GAS_ROLE, model.state([("P", 2.9e6), ("T", 350.0)], "t")), (HEATING_LIQUID_ROLE, None)):
        p, h = (2.9e6, float(start["H"])) if start else (boundary.condensing_pressure_pa, boundary.state4.enthalpy_j_kg)
        a, b = (march_line(model, role, tube, c, 0.02, p, h) for c in (simple, route))
        assert a.outlet_pressure_pa == pytest.approx(b.outlet_pressure_pa, rel=1e-7)
        assert a.profile[1].elevation_m == pytest.approx(b.profile[1].elevation_m) and (a.profile[1].elevation_m == 0) == (role == HOT_GAS_ROLE)


def test_smaller_gas_pipe_costs_more_power_and_warns(result):
    rows = [result.heating.combinations[("acr_1_4", size)] for size in SIZE_IDS]
    cops = [row.cycle.performance.cop for row in rows]
    assert cops == sorted(cops)
    assert heating.hot_gas_notices(rows[0].gas) == ("壓降偏大", "流速偏高") and heating.hot_gas_notices(rows[2].gas) == ()


def test_valve_without_pressure_difference_gives_no_cop(model):
    conditions = StudyConditions(metering=Metering.OUTDOOR, heating=HeatingDuty())
    boundary = heating.solve_heating_boundary(model, conditions, conditions.heating)
    with pytest.raises(heating.CycleAssemblyError, match="無法節流"):
        heating.assemble(model, conditions, conditions.heating, boundary, boundary.condensing_pressure_pa, boundary.evaporating_pressure_pa)


def test_impossible_hot_gas_line_reports_the_reason(model):
    conditions = StudyConditions(metering=Metering.OUTDOOR, heating=HeatingDuty(capacity_w=80_000), segments=20)
    boundary = heating.solve_heating_boundary(model, conditions, conditions.heating)
    event = heating.solve_hot_gas(model, "acr_1_4", conditions, conditions.heating, boundary)
    assert not isinstance(event, LineSolution) and event.role == HOT_GAS_ROLE and "熱氣管壓降過大" in event.message


def _hot_gas(provider, fluid, size, segments=20, **duty):
    conditions = StudyConditions(fluid=fluid, metering=Metering.OUTDOOR, heating=HeatingDuty(**duty), segments=segments)
    model = FluidModel(provider, fluid, conditions.reference_state)
    boundary = heating.solve_heating_boundary(model, conditions, conditions.heating)
    return model, conditions, boundary, heating.solve_hot_gas(model, size, conditions, conditions.heating, boundary)


def test_discharge_search_agrees_with_an_independent_scan(view):
    """R600a 排氣壓力太高時一出壓縮機就凝結：可行範圍很窄，求解器說無解前要真的沒有解。"""
    for capacity in (4700, 6500):
        conditions = StudyConditions(fluid="R600a", metering=Metering.OUTDOOR, heating=HeatingDuty(capacity_w=capacity), segments=20)
        model = FluidModel(view.session.provider, "R600a", conditions.reference_state)
        boundary = heating.solve_heating_boundary(model, conditions, conditions.heating)
        target, gaps = boundary.condensing_pressure_pa, []
        for step in range(40):
            pressure = target * (0.99 + step * 0.008)
            h2 = float(heating._discharge(model, boundary, 1.0, pressure)["H"])
            line = march_line(model, HOT_GAS_ROLE, resolve_size("acr_1_2"), conditions,
                              heating._mass_flow(boundary, conditions.heating, h2), pressure, h2)
            if isinstance(line, LineSolution):
                gaps.append(line.outlet_pressure_pa - target)
        found = isinstance(heating.solve_hot_gas(model, "acr_1_2", conditions, conditions.heating, boundary), LineSolution)
        crosses = bool(gaps) and min(gaps) <= 0 <= max(gaps)
        assert found or not crosses, capacity
        if capacity == 4700:
            assert found


def test_discharge_search_skips_a_condensing_band(view):
    """R1234yf：中段壓力會凝結，解在更高的可行區間；鄰近臨界壓力時出口壓力還會反轉。"""
    for tc, te, target in ((325, 275.15, 1_873_054), (316.1999339203953, 279.4297102174534, 1_632_214)):
        conditions = StudyConditions(fluid="R1234yf", metering=Metering.OUTDOOR, isentropic_efficiency=1.0, segments=20,
                                     indoor_position=IndoorPosition.BELOW, heating=HeatingDuty(12000, te, tc, 3.5 if tc == 325 else 5, 5))
        model = FluidModel(view.session.provider, "R1234yf", conditions.reference_state)
        boundary = heating.solve_heating_boundary(model, conditions, conditions.heating)
        line = heating.solve_hot_gas(model, "acr_3_8", conditions, conditions.heating, boundary)
        assert isinstance(line, LineSolution) and line.inlet_pressure_pa == pytest.approx(target, rel=1e-4)
        assert line.outlet_pressure_pa == pytest.approx(boundary.condensing_pressure_pa, rel=1e-8)


@pytest.mark.parametrize(("fluid", "duty", "efficiency", "pipe", "pressure"), [
    ("R410A", HeatingDuty(16000, 275.15, 303.15, 5, 8), 0.8, (30, 5, IndoorPosition.ABOVE), 2_672_846),
    ("R1234yf", HeatingDuty(16300, 268.15, 338.15, 1, 12), 1.0, (15, 15, IndoorPosition.BELOW), 2_518_513),
])
def test_discharge_search_keeps_going_past_unusable_pressures(view, fluid, duty, efficiency, pipe, pressure):
    """長管在低壓試算時會先降到物性範圍外；大高差的下降管則靠焓增維持單相。兩者都還有更高壓的解。"""
    length, vertical, position = pipe
    conditions = StudyConditions(fluid=fluid, metering=Metering.OUTDOOR, isentropic_efficiency=efficiency, segments=20, heating=duty,
                                 total_length_m=length, vertical_length_m=vertical, indoor_position=position)
    model = FluidModel(view.session.provider, fluid, conditions.reference_state)
    line = heating.solve_hot_gas(model, "acr_3_8", conditions, duty, heating.solve_heating_boundary(model, conditions, duty))
    assert isinstance(line, LineSolution) and line.inlet_pressure_pa == pytest.approx(pressure, rel=1e-5)


def test_missing_viscosity_is_reported_as_such(view):
    event = _hot_gas(view.session.provider, "R114", "acr_1_2", superheat_k=15)[3]
    assert event.code == FailureCode.PROPERTY_OUT_OF_RANGE and "無法查詢管內物性" in event.message


def test_lumped_loss_is_resolved_with_few_segments(view, monkeypatch):
    """短段大損失、最低過冷只比門檻高一點：不細分會算成 0.4967 K 而判不合格（327 段細算為 0.5037 K）。"""
    conditions = with_route(StudyConditions(fluid="R32", metering=Metering.OUTDOOR, segments=200, heating=HeatingDuty(15000, subcooling_k=2.8)),
                            (RouteSegment(14.9, 0, 0, 0), RouteSegment(0.1, 0, 0, 250)))
    monkeypatch.setattr(heating, "SIZE_IDS", ("acr_3_8",))
    study = heating.solve_heating(FluidModel(view.session.provider, "R32", conditions.reference_state), conditions)
    line = study.combinations[("acr_3_8", "acr_3_8")].liquid
    assert line.min_margin_k == pytest.approx(0.50366, abs=1e-4)


def test_low_evaporating_temperature_still_draws_the_chart(view, result):
    conditions = replace(result.conditions, fluid="R410A", segments=20, heating=HeatingDuty(2500, 210), total_length_m=5, vertical_length_m=0)
    study = heating.solve_heating(FluidModel(view.session.provider, "R410A", conditions.reference_state), conditions)
    cold = replace(result, conditions=conditions, heating=study)
    assert view.ctx.services.heating_diagram_data(cold, "acr_3_8", "acr_1_2") is not None


def test_broken_summary_becomes_missing_values(view, result):
    document = cases.snapshot(view.session, "x")
    document["summary"] = {**document["summary"], "heating_cop": "bad", "cop": math.nan}
    summary = cases.parse(document)[3]
    assert summary["heating_cop"] is None and summary["cop"] is None
    assert cases.compare_summaries(summary, cases.snapshot(view.session, "x")["summary"])[0].delta is None


def test_condensing_discharge_is_not_reported_as_pressure_drop(view):
    event = _hot_gas(view.session.provider, "R600a", "acr_3_4", superheat_k=0)[3]
    assert event.code == FailureCode.SUCTION_NOT_VAPOR and "凝結" in event.message
    assert "熱氣開始凝結" in failure_message(event, FMT) and "吸氣管" not in failure_message(event, FMT)


def test_heating_without_outdoor_heat_absorption_is_rejected(view):
    conditions = StudyConditions(fluid="R1234yf", metering=Metering.OUTDOOR, isentropic_efficiency=0.6, segments=20,
                                 heating=HeatingDuty(2500, 230, 366, 5, 1))
    with pytest.raises(PipingDesignInputError, match="沒有吸熱"):
        heating.solve_heating(FluidModel(view.session.provider, "R1234yf", conditions.reference_state), conditions)


def test_heating_needs_the_valve_outdoors_and_valid_numbers():
    with pytest.raises(PipingDesignInputError, match="室外機"):
        StudyConditions(heating=HeatingDuty(), metering=Metering.INDOOR).validate()
    for bad in ({"capacity_w": 0}, {"evaporating_temperature_k": 320}, {"superheat_k": -1}, {"subcooling_k": math.nan}):
        with pytest.raises(PipingDesignInputError, match="^暖房"):
            HeatingDuty(**bad).validate()


def test_cooling_only_cases_keep_their_old_content():
    conditions = StudyConditions(metering=Metering.OUTDOOR)
    assert "heating" not in conditions.to_dict()
    warm = replace(conditions, heating=HeatingDuty(capacity_w=7200))
    assert fingerprint(conditions) != fingerprint(warm) and StudyConditions.from_dict(json.loads(json.dumps(warm.to_dict()))) == warm


# ----- 選型 -----
def test_automatic_sizing_requires_heating_to_pass(result):
    chosen = choose_pipes(result, PipeSelection())
    pair = chosen.selection.liquid_size_id, chosen.selection.suction_size_id
    assert not chosen.reason and heating_view.cooling_accepts(result, *pair) and heating_view.heating_accepts(result.heating, *pair)
    combos = dict(result.heating.combinations)
    for gas in SIZE_IDS:
        old = combos[(pair[0], gas)]
        combos[(pair[0], gas)] = InvalidCombination(old.key, HOT_GAS_ROLE, None)
    blocked = replace(result, heating=replace(result.heating, combinations=combos))
    other = choose_pipes(blocked, PipeSelection())
    assert other.selection.liquid_size_id != pair[0] and heating_view.heating_accepts(blocked.heating, other.selection.liquid_size_id,
                                                                                   other.selection.suction_size_id)
    none = {key: InvalidCombination(old.key, HOT_GAS_ROLE, None) for key, old in result.heating.combinations.items()}
    conflict = choose_pipes(replace(result, heating=replace(result.heating, combinations=none)), PipeSelection())
    assert "暖房" in conflict.reason and (conflict.selection.liquid_size_id, conflict.selection.suction_size_id) == pair


# ----- 存量 -----
def test_single_phase_mass_equals_density_times_volume(result, model):
    line = result.heating.combinations[PAIR].liquid
    flat = replace(line, profile=tuple(replace(s, density_kg_m3=900.0) for s in line.profile))
    got = pipe_inventory.line_inventory(model, flat)
    volume = math.pi / 4 * line.tube.inner_diameter_m**2 * result.conditions.total_length_m
    assert got.volume_m3 == pytest.approx(volume, rel=1e-9) and got.low_kg == got.high_kg == pytest.approx(900 * volume, rel=1e-9)


def test_two_phase_range_is_ordered_and_missing_lines_are_unknown(result):
    thin = result.inventory.cooling[("liquid", "acr_1_4")]
    assert 0 < thin.low_kg < thin.high_kg
    assert pipe_inventory.zivi_density(0, 1000, 30) == 1000 and pipe_inventory.zivi_density(1, 1000, 30) == pytest.approx(30)
    broken = replace(result, inventory=replace(result.inventory, cooling={}, heating={}))
    assert iv.pipe_rows(broken, *PAIR, FMT) == [["冷房", "未知", "未知", "未知"], ["暖房", "未知", "未知", "未知"]]


def test_slip_sampling_keeps_a_concentrated_loss(view):
    """短段大 ΣK：抽樣積分與逐點積分相同。"""
    conditions = with_route(StudyConditions(metering=Metering.OUTDOOR, segments=50),
                            (RouteSegment(0.1, 0, 0, 250), RouteSegment(14.9, 0, 0, 0)))
    model = FluidModel(view.session.provider, "R32", conditions.reference_state)
    line = solve_study(view.session.provider, conditions).liquid_lines["acr_1_4"]
    slip = [pipe_inventory.zivi_density(s.quality, sat.rho_liquid_kg_m3, sat.rho_vapor_kg_m3)
            for s in line.profile for sat in [model.saturation(s.pressure_pa)]]
    full = pipe_inventory._integrate(line.profile, slip, math.pi / 4 * line.tube.inner_diameter_m**2)
    assert pipe_inventory.line_inventory(model, line).high_kg == pytest.approx(full, rel=1e-3)


def test_blank_component_is_unknown_and_zero_is_zero(result):
    assert iv.component_results(iv.ChargeInputs(), result) == {}
    partial = iv.component_results(iv.ChargeInputs(volumes_l={"outdoor": "1.5", "receiver": "0"}), result)
    masses = {line.item_id: line.mass_kg for line in partial["冷房"].lines}
    assert partial["冷房"].status == "partial" and masses["indoor"] is None and masses["receiver"] == 0 and masses["outdoor"] > 0
    rows = iv.component_rows(partial, FMT)
    assert rows[1][1:] == ["未知", "未知"] and rows[-1][0].startswith("已知小計")
    full = iv.component_results(iv.ChargeInputs(volumes_l={k: "1" for k, _ in iv.VOLUME_FIELDS}), result)
    assert full["暖房"].status == "complete"


# ----- 原廠規則 -----
def _assess(rule, **changes):
    args = {"length_m": 15.0, "net_height_m": 5.0, "fluid": "R32", "liquid_size_id": rule.liquid_size_id, "gas_size_id": rule.gas_size_id}
    return oem_rules.assess(rule, **{**args, **changes})


def test_builtin_rules_are_complete_records():
    assert len({rule.key for rule in oem_rules.OEM_RULES}) == len(oem_rules.OEM_RULES)
    for rule in oem_rules.OEM_RULES:
        assert rule.liquid_size_id in SIZE_IDS and rule.gas_size_id in SIZE_IDS and rule.source and rule.page and rule.url.startswith("https://")
        assert (rule.chargeless_m is None) == (rule.extra_g_per_m is None) and 0 < rule.max_height_m <= rule.max_length_m


def test_extra_charge_matches_the_manuals():
    """Panasonic 說明書例題：CU-LJ63 配管 12 m 追加 (12−10)×12 = 24 g；富士通表列 20 m 追加 100 g。"""
    assert _assess(oem_rules.rule_by_key("Panasonic|CU-LJ63 機種"), length_m=12).extra_charge_g == pytest.approx(24)
    assert _assess(oem_rules.rule_by_key("富士通|AOCG050CMTC"), length_m=20).extra_charge_g == pytest.approx(100)


def test_limits_are_checked_before_any_amount():
    rule = oem_rules.rule_by_key("Panasonic|CU-LJ50 機種")
    assert _assess(rule, length_m=8).extra_charge_g == 0 and _assess(rule, length_m=20).extra_charge_g == pytest.approx(144)
    for change in ({"length_m": 20.1}, {"length_m": 1.9}, {"net_height_m": 15.1}, {"net_height_m": -15.1}, {"gas_size_id": "acr_3_8"}):
        found = _assess(rule, **change)
        assert found.violations and found.extra_charge_g is None
    assert _assess(oem_rules.rule_by_key("聲寶|AU-T20D")).violations  # 原廠是 R410A
    assert _assess(oem_rules.rule_by_key("富士通|AOCG050CMTC"), fluid="R410A").extra_charge_g is None  # 原廠是 R32
    tight = replace(rule, max_height_outdoor_above_m=10)
    assert _assess(tight, net_height_m=-12).violations and not _assess(tight, net_height_m=12).violations
    assert _assess(rule, net_height_m=-10).notes and not _assess(rule, net_height_m=10).notes  # 存油彎只在室內機較低時
    with pytest.raises(ValueError):
        _assess(rule, length_m=0)


def test_missing_oem_data_is_pending_not_zero(result):
    daikin = iv.ChargeInputs("大金|RXM50ZVLT")
    report = iv.oem_report(daikin, result, *PAIR, FMT)
    assert report.assessment.extra_charge_g is None and report.status[0] == "w" and "待核對" in report.status[1]


def test_custom_rule_uses_typed_text(result):
    inputs = iv.ChargeInputs(iv.CUSTOM_KEY)
    for key, text in {"max_length_m": "30", "max_height_m": "20", "chargeless_m": "7", "extra_g_per_m": "20"}.items():
        inputs = inputs.with_value("custom", key, text)
    assert iv.oem_report(inputs, result, *PAIR, FMT).assessment.extra_charge_g == pytest.approx(160)
    for bad in ("abc", "-1", "nan", "inf"):
        wrong = inputs.with_value("custom", "chargeless_m", bad)
        assert "chargeless_m" in wrong.errors()
        with pytest.raises(ValueError):
            iv.oem_report(wrong, result, *PAIR, FMT)
    assert "chargeless_m" not in inputs.with_value("custom", "chargeless_m", " ").custom
    assert "extra_g_per_m" in inputs.with_value("custom", "extra_g_per_m", "1e308").errors()  # 乘積溢位會讓匯出中斷
    hidden = replace(inputs.with_value("custom", "chargeless_m", "abc"), rule_key="Panasonic|CU-LJ50 機種")
    assert not hidden.errors() and iv.oem_report(hidden, result, *PAIR, FMT).assessment.extra_charge_g == pytest.approx(84)


# ----- 案例與匯出 -----
def test_case_keeps_heating_and_inventory_inputs(view, result):
    session, store = view.session, view.ctx.services.cases
    session.charge = iv.ChargeInputs("Panasonic|CU-LJ50 機種", {}, {"outdoor": "1.5"})
    store.save(session, "warm")
    assert not cases.has_unsaved_changes(session)
    session.charge = session.charge.with_value("volumes_l", "indoor", "0.8")
    assert cases.has_unsaved_changes(session)
    fresh = PipingDesignSession(session.provider)
    summary = store.load("pipedesign_warm", fresh)
    assert fresh.conditions == session.conditions and fresh.charge.volumes_l == {"outdoor": "1.5"} and summary["heating_cop"] > 1
    document = cases.snapshot(session, "x")
    for bad in ({"rule": "不存在"}, {"volumes_l": {"outdoor": 1}}, {"volumes_l": {"x": "1"}}, [],
                {"volumes_l": {"receiver": "-1"}}, {"volumes_l": {"receiver": "nan"}}):
        store.store.write("pipedesign_bad", {**document, "charge": bad})
        with pytest.raises(cases.CaseFormatError):
            store.load("pipedesign_bad", fresh)
        assert fresh.conditions == session.conditions
    assert fresh.charge.volumes_l == {"outdoor": "1.5"}
    session.charge = iv.ChargeInputs(volumes_l={"outdoor": "x"})
    with pytest.raises(cases.CaseFormatError, match="冷媒存量"):
        store.save(session, "invalid")
    with pytest.raises(ExportBlockedError, match="冷媒存量"):
        view.ctx.services.export(session)


def test_export_contains_heating_and_three_separate_amounts(view, result):
    session = view.session
    session.selection = PipeSelection(*PAIR)
    session.charge = iv.ChargeInputs("Panasonic|CU-LJ50 機種", {}, {"outdoor": "1.5"})
    files = view.ctx.services.export(session)
    assert len(files) == len(cases.export_files(session)) == 8
    document = json.loads(next(f for f in files if f.name == "result.json").read_text(encoding="utf-8"))
    combo = result.heating.combinations[PAIR]
    assert document["heating"]["performance"]["cop"] == combo.cycle.performance.cop
    stock = document["refrigerant_inventory"]
    assert stock["oem"]["extra_charge_g"] == pytest.approx(84) and stock["pipe_model"]["cooling"]["thin"]["low_kg"] > 0
    assert stock["assumed_components"]["heating"]["status"] == "partial"
    with next(f for f in files if f.name == "matrix.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 25 and all(None not in row and row["heating_status"] == "valid" for row in rows)


# ----- 畫面 -----
def test_every_tab_draws_in_heating_view(view, result):
    view.ctx.mode = "heating"
    seen = {}
    for key in ("cycle", "pipe", "ana", "inventory", "manual", "verify", "case"):
        view.select(key)
        seen[key] = texts(view.body)
    assert "暖房 COP" in seen["cycle"] and "六個狀態點" in seen["cycle"]
    assert "冷暖共用檢查" in seen["pipe"] and "冷暖皆可" in seen["pipe"] and "25 組管徑矩陣" not in seen["pipe"]
    assert "熱氣管" in seen["ana"] and "只有冷房" in seen["verify"] and "只有冷房" in seen["manual"]
    assert all(title in seen["inventory"] for title in ("管路模型存量", "原廠追加量", "整機假設存量", iv.FIXED_NOTE))
    for metric in ("pressure", "margin", "velocity", "temperature", "cumulative"):
        for line in ("gas", "liquid"):
            view.heating.metric, view.heating.line = metric, line
            assert view.heating.render("ana")
    panel = view._tab("cycle").heating_panel
    for kind in ("ph", "ts"):
        for zoom in ("", "suction", "liquid"):
            panel.kind, panel.zoom = kind, zoom
            assert panel.render("cycle")
    view.ctx.mode = "cooling"
    view.select("pipe")
    assert "25 組管徑矩陣" in texts(view.body)


def test_heating_form_reports_errors_and_converts_units(view, result):
    view.select("cycle")
    tab = view._tab("cycle")
    form = tab.heating
    before = view.session.conditions
    form._set("capacity", "abc")
    assert view.session.freshness == Freshness.STALE and tab.apply() is False and "capacity" in form.errors
    form._set("capacity", "7.2")
    form.convert(UnitSystem.SI, UnitSystem.IP)
    assert float(form.values["capacity"]) == pytest.approx(24567, abs=2) and float(form.values["te"]) == pytest.approx(35.6)
    form.convert(UnitSystem.IP, UnitSystem.SI)
    assert form.values["capacity"] == "7.2" and form.parse()[0].capacity_w == pytest.approx(7200, rel=1e-12)
    form._set("te", "60")
    assert tab.apply() is False and "te" in form.errors and view.session.conditions == before
    tab.discard()
    assert form.values["capacity"] == "6" and view.session.freshness == Freshness.FRESH
    tab.metering = Metering.INDOOR
    assert form.parse() == (None, True)
    tab.discard()
    form._toggle("off")
    assert form.parse() == (None, True)
    tab.discard()
    assert view.session.conditions == before


def test_typing_in_the_inventory_tab_updates_results_in_place(view, result):
    view.select("inventory")
    tab = view._tab("inventory")
    body = view.body.controls[0]
    tab._set("volumes_l", "outdoor", "1.5")
    assert view.body.controls[0] is body and "已知小計" in texts(tab.components)
    tab._set("volumes_l", "outdoor", "-1")
    assert tab.notes["outdoor"].value and "已知小計" not in texts(tab.components)
    tab._set("volumes_l", "outdoor", "")
    tab._pick_brand("Panasonic")
    view.session.selection = PipeSelection(*PAIR)
    tab._pick_rule("Panasonic|CU-LJ50 機種")
    assert "原廠追加量 84 g" in texts(tab.oem)
    tab._pick_brand(iv.CUSTOM_KEY)
    assert "最長管長" in texts(view.body) and tab.notes.keys() >= {"max_length_m"}
    view.session.charge = iv.ChargeInputs()  # 等同載入沒有存量欄位的舊案例
    view.refresh()
    assert "max_length_m" not in tab.notes
    assert view.session.freshness == Freshness.FRESH


def test_cooling_view_warns_when_the_pair_fails_in_heating(view, result):
    combos = dict(result.heating.combinations)
    weak = combos[PAIR]
    combos[PAIR] = replace(weak, liquid=replace(weak.liquid, min_margin_k=0.4))
    view.session.selection, original = PipeSelection(*PAIR), view.session.result
    view.session.result = replace(result, heating=replace(result.heating, combinations=combos))
    try:
        view.select("pipe")
        assert "暖房不合格" in texts(view._tab("pipe")._side_card())
        assert "暖房不合格" in auto_liquid_notice(view.session, FMT)[1]
    finally:
        view.session.result = original
    view.refresh()
    assert "暖房不合格" not in texts(view.body)


def test_heating_view_shows_the_heating_duty(view, result):
    view.ctx.mode = "heating"
    view.select("cycle")
    assert "熱氣管" in texts(view.status_line) and "Q\nh\n：\n6\n kW" in texts(view.body)
    view.ctx.mode = "cooling"
    view.refresh()
    assert "吸氣管" in texts(view.status_line)


def test_export_marks_only_the_exported_result_as_done(view, result):
    view.select("case")
    tab = view._tab("case")
    tab._export()
    assert tab._matches()
    view.session.charge = iv.ChargeInputs(volumes_l={"outdoor": "2"})
    assert not tab._matches()
