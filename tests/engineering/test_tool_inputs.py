"""逐格輸入、舊案例相容與按工況推算物性的整合回歸。"""

import math
from types import SimpleNamespace
import pytest

from application.engineering.tools import AUTO_TOOLS, TABLES, TOOLS, ToolSuite, REFRIGERANTS
from infrastructure.hvac_engines import HvacEngines
from infrastructure.storage import JsonDocumentStore
from Flet_ui.ui.views.engineering_tools import EngineeringToolsView
from Flet_ui.ui.components.record_editor import RecordEditor


@pytest.fixture
def view(tmp_path):
    page = EngineeringToolsView(ToolSuite(HvacEngines(), JsonDocumentStore(tmp_path)), None)
    page.activate_route(None)
    return page


def edit(grid, i, j, value):
    field = grid.cells[i, j]
    field.value = value
    field.on_change(SimpleNamespace(control=field))


def switch(view, auto):
    view.auto_switch.value = auto
    view.auto_switch.on_change(SimpleNamespace(control=view.auto_switch))


@pytest.mark.parametrize("key", TABLES)
def test_record_tables(view, key):
    assert set(TABLES) == {t.key for t in TOOLS.values() if any(f.key == "rows" for f in t.fields)}
    view.select(key, auto=False)
    grid = view.fields["rows"]
    assert isinstance(grid, RecordEditor)
    assert grid.value == next(f.default for f in TOOLS[key].fields if f.key == "rows")
    before = grid.rows[0].copy()
    grid.insert(0)
    edit(grid, 1, 0, "123")
    assert grid.rows[0] == before
    grid.remove(1)
    assert grid.rows[0] == before
    edit(grid, 0, 0, "2,3")
    assert grid.cells[0, 0].error
    view.select("fan")
    view.select(key)
    with pytest.raises(ValueError, match=grid.columns[0][0].split("（")[0]):
        view.values()
    assert view.fields["rows"].rows[0][0] == "2,3"


def test_stage_then_confirm(view):
    view.select("weather")
    grid = view.fields["rows"]
    old = grid.value
    with pytest.raises(ValueError, match="相對濕度"):
        grid.stage("1\t20\t")
    assert grid.value == old
    grid.stage("1\t20\t50")
    with pytest.raises(ValueError, match="套用"):
        view.values()
    edit(grid, 0, 0, "3")
    grid.apply_pending()
    assert grid.rows[0][0] == "3"
    grid.stage("\n".join(f"{i}\t22\t50" for i in range(1, 8761)))
    grid.apply_pending()
    assert len(grid.cells) == 15 and len(grid.rows) == 8760
    grid.show(8759)
    edit(grid, 8759, 2, "nan")
    grid.show(0)
    with pytest.raises(ValueError, match="8760"):
        view.values()
    assert grid.cells[8759, 2].error
    edit(grid, 8759, 2, "55")
    assert grid.value.endswith("8760,22,55")


def test_air_properties_and_re(view):
    view.select("round")
    assert view.auto and not {"rho", "nu"} & view.values().keys()
    r = view.suite.calculate("round", view.values())
    si = {m.label: m.value for m in r.present()}
    ip = {m.label: m for m in r.present("Imperial")}
    assert si["空氣密度"] == pytest.approx(1.19936, rel=0.001)
    assert si["動力黏度 μ"] == pytest.approx(18.143, rel=0.001)
    assert si["運動黏度"] == pytest.approx(si["動力黏度 μ"] * 1e-6 / si["空氣密度"])
    assert si["雷諾數 Re"] == pytest.approx(si["風速"] * 0.4 / si["運動黏度"])
    assert ip["雷諾數 Re"].value == si["雷諾數 Re"]
    assert ip["空氣密度"].value == pytest.approx(0.07488, rel=0.002)
    assert ip["大氣絕壓"].unit == "psia"
    assert ip["運動黏度"].value == pytest.approx(si["運動黏度"] / 0.3048**2)
    assert ip["動力黏度 μ"].value == pytest.approx(si["動力黏度 μ"] * 1e-6 * 0.3048 / 0.45359237)
    scan = view.suite.scan("round", view.values(), "prop_temp", "10\n40")
    assert scan.points[0][1].metrics[1].value > scan.points[1][1].metrics[1].value
    assert "CoolProp" in r.csv("Imperial")


def test_water_limits_and_viscosity(view):
    view.select("pipe")
    r = view.suite.calculate("pipe", view.values())
    s = {m.label: m for m in r.metrics}
    assert s["動力黏度"].value == pytest.approx(1.002, rel=0.001)
    d, v, _, _, re, *_ = s["候選水管"].rows[0]
    assert re == pytest.approx(d * v * s["水密度"].value / s["動力黏度"].value)
    view.select("npsh")
    with pytest.raises(ValueError, match="飽和蒸氣壓"):
        view.suite.calculate("npsh", {**view.values(), "prop_temp": 110})
    view.select("tank")
    with pytest.raises(ValueError, match="熱態"):
        view.suite.calculate("tank", {**view.values(), "prop_hot": 10})


def test_restore_does_not_reinterpret_manual_properties(view):
    view.select("round")
    view.fields["air"].value = "1000"
    view.perform_save()
    switch(view, False)
    assert "prop_temp" not in view.fields and view.fields["air"].value == "1000"
    view.fields["rho"].value = "1.111"
    view.slot.value = "b"
    view.perform_save()
    switch(view, True)
    view.restore()
    assert not view.auto and float(view.fields["rho"].value) == 1.111
    comparison = view.suite.comparison("round")
    assert comparison.a.tool is AUTO_TOOLS["round"] and comparison.b.tool is TOOLS["round"]
    assert comparison.a.metrics[1].value != comparison.b.metrics[1].value
    assert "CoolProp" in comparison.csv()
    view.select("charge")
    edit(view.fields["rows"], 0, 2, "1200")
    switch(view, False)
    assert len(view.fields["rows"].columns) == 4
    switch(view, True)
    assert view.fields["rows"].rows[0][2] == "1200"


@pytest.mark.parametrize("fluid", REFRIGERANTS)
def test_refrigerant_properties(view, fluid):
    for key in ("split", "twophase", "charge", "expansion"):
        view.select(key)
        raw = {**view.values(), "prop_fluid": fluid}
        r = view.suite.calculate(key, raw)
        assert fluid in r.csv("Imperial")
        assert all(isinstance(m.value, str) or math.isfinite(m.value) for m in r.metrics)
        if key == "charge":
            with pytest.raises(ValueError, match="元件 1"):
                view.suite.calculate(key, {**raw, "rows": "0.4,0,100000"})
        if key == "twophase":
            with pytest.raises(ValueError, match="物性"):
                view.suite.calculate(key, {**raw, "prop_p": 20000})
            with pytest.raises(ValueError, match="冷媒"):
                view.suite.calculate(key, {**raw, "prop_fluid": "Water"})


def test_reject_refrigerant_extrapolation(view):
    for key in ("charge", "split", "expansion", "twophase"):
        view.select(key)
        raw = {**view.values(), "prop_fluid": "R134a"}
        for pressure in (0.1, 4100):
            if key == "charge":
                raw["rows"] = f"1,0,950\n2,0,{pressure}"
            elif key == "expansion":
                raw["high"] = pressure
            else:
                raw.update(prop_p=pressure)
            with pytest.raises(ValueError, match="元件 2.*飽和絕壓" if key == "charge" else "飽和絕壓"):
                view.suite.calculate(key, raw)
    view.select("expansion")
    with pytest.raises(ValueError, match="高側液溫.*溫度範圍"):
        view.suite.calculate(
            "expansion", {**view.values(), "prop_fluid": "R134a", "high": 10, "low": 5, "prop_sc": 80}
        )
    view.select("split")
    raw = {**view.values(), "prop_fluid": "R32", "prop_p": 5500}
    scan = view.suite.scan("split", raw, "prop_sh", "0\n100\n5")
    assert [result is not None for _, result, _ in scan.points] == [True, False, True]
    assert "吸氣溫度" in scan.points[1][2] and "溫度範圍" in scan.csv("Imperial")
