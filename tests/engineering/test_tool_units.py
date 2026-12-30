"""PR 27 的工程量綱、輸出狀態與資料回歸案例。"""

import csv
import sys
from io import StringIO

import pytest

from application.engineering.tools import TOOLS, ToolSuite
from Flet_ui.ui.calculation_runner import run_work
from Flet_ui.ui.views.engineering_tools import EngineeringToolsView
from infrastructure.hvac_engines import HvacEngines
from infrastructure.storage import JsonDocumentStore


@pytest.fixture
def suite(tmp_path):
    return ToolSuite(HvacEngines(), JsonDocumentStore(tmp_path))


def example(key, **changes):
    return {**{f.key: f.default for f in TOOLS[key].fields}, **changes}


class Delayed:
    def submit(self, work, done):
        self.complete = lambda: done(run_work(work))


def test_plant_eer(suite):
    result = suite.calculate("plant", example("plant", kw=35.16852842, power=10))
    for system in ("SI", "Imperial"):
        assert result.present(system)[2].value == pytest.approx(12)
        assert result.present(system)[3].value == pytest.approx(1)


@pytest.mark.parametrize("key", TOOLS)
def test_output_roundtrip(suite, key):
    if sys.version_info >= (3, 13) and key in ("duct", "rooms", "curve"):
        with pytest.raises(ValueError, match="3.12"):
            suite.calculate(key, example(key))
        return
    raw = example(key)
    result = suite.calculate(key, raw)
    before = result.csv()
    transfers = list(result.transfers())
    ip = list(csv.reader(StringIO(result.csv("Imperial"))))
    assert all(len(row) == 5 for row in ip)
    assert [r for r in ip if r[1] == "輸入"] == [r for r in csv.reader(StringIO(before)) if r[1] == "輸入"]
    assert list(result.transfers()) == transfers
    assert result.csv() == before
    assert raw == example(key)
    assert not {r[-1] for r in ip if r[1] == "輸出"} & {
        "°C",
        "K",
        "kPa",
        "Pa",
        "mm",
        "m/s",
        "Pa/m",
        "m³/h",
        "kg/s",
        "kJ/kg",
        "kg",
        "kW/°C",
    }
    if key == "duct":
        table = result.present("Imperial")[-1]
        assert [unit for _, unit in table.columns] == ["in", "FPM", "inWG/100 ft"]
        assert table.rows[0] == pytest.approx((18, 1000, 0.09667), abs=0.00002)
        assert result.present()[-1].rows[0][:2] == pytest.approx((457.2, 5.08))
        assert any(r[-1] == "in" and float(r[3]) == 18 for r in ip if r[1] == "輸出")


def test_unit_roles(suite):
    r = suite.calculate("valve", example("valve"))
    cv = r.present("Imperial")[0]
    assert cv.unit == "Cv" and cv.value == pytest.approx(1.1561 * r.metrics[0].value, rel=0.0002)
    w = suite.calculate("water", example("water"))
    assert w.present("Imperial")[1].unit == "US gpm"
    assert w.present("Imperial")[1].value == pytest.approx(w.metrics[1].value * 4.4028675)
    a = suite.calculate("weather", example("weather", rows="1,26,50", base=20))
    assert a.present("Imperial")[1].value == pytest.approx(78.8)
    assert a.present("Imperial")[3].value == pytest.approx(10.8)
    for slot, t in [("a", 26), ("b", 27)]:
        suite.save("weather", example("weather", rows=f"1,{t},50"), slot)
    assert list(suite.comparison("weather").rows("Imperial"))[1][-1] == pytest.approx(1.8)


def test_global_units_during_work(suite):
    runner = Delayed()
    view = EngineeringToolsView(suite, runner)
    view.activate_route(None)
    view.select("water")
    raw = view.values()
    view.perform_calculation()
    view.set_output_unit_system("Imperial")
    runner.complete()
    result = view.snapshot
    assert "US gpm" in result.csv(view.system)
    assert view.output.controls
    view.set_output_unit_system("SI")
    assert view.values() == raw and view.snapshot is result
    assert "US gpm" not in result.csv(view.system)
    view.points.value = "5\n10"
    view.axis.value = "delta"
    view.run(False, scan=True)
    runner.complete()
    view.set_output_unit_system("Imperial")
    assert "US gpm" in view.snapshot.csv(view.system) and view.output.controls


def test_decisions(suite):
    for key, axis, x, reason in [("pipe", "velocity", 0.001, "無解"), ("expansion", "kw", 500, "無符合資料")]:
        raw = example(key)
        suite.save(key, raw, "a")
        suite.save(key, {**raw, axis: x}, "b")
        for system in ("SI", "Imperial"):
            comparison = suite.compare(key, system)
            assert reason in comparison
            assert reason in suite.sweep(key, raw, axis, str(x), system)
            assert all(r[-1] == "—" for r in csv.reader(StringIO(comparison)) if reason in r[3])


def test_hourly_csv(suite):
    rows = "\n".join(f"{i},25.375,65.25" for i in range(1, 8761))
    assert len(rows) > 131072
    result = suite.calculate("weather", example("weather", rows=rows))
    for system in ("SI", "Imperial"):
        data = list(csv.reader(StringIO(result.csv(system))))
        hourly = [r for r in data if r[1] == "輸入" and r[2].endswith("]")]
        assert len(hourly) == 8760
        assert hourly[-1][3] == "8760.0, 25.375, 65.25"
        assert max(len(x) for row in data for x in row) < 32767


def test_bill_cycle(suite):
    for months, days in ((1, 62), (2, 31), (2, 58)):
        with pytest.raises(ValueError, match="計費週期"):
            suite.calculate("bill", example("bill", months=months, days=days, summer=0))
    for months, days in ((1, 28), (1, 31), (2, 59), (2, 62)):
        suite.calculate("bill", example("bill", months=months, days=days, summer=0))


@pytest.mark.parametrize("pending", [True, False])
def test_replacing_comparison(suite, pending):
    for slot in ("a", "b"):
        suite.save("water", example("water", delta=6), slot)
    runner = Delayed()
    view = EngineeringToolsView(suite, runner)
    view.activate_route(None)
    view.select("water")
    view.run(True)
    if not pending:
        runner.complete()
        view.set_output_unit_system("Imperial")
        assert "US gpm" in view.snapshot.csv(view.system)
    view.perform_save()
    if pending:
        runner.complete()
    assert view.snapshot is None and not view.output.controls and not view.submit.disabled


def test_protect_table(suite):
    suite.save("weather", example("weather"), "a")
    with pytest.raises(ValueError):
        suite.save("weather", example("weather", rows="t,h"), "a")
    assert suite.restore("weather", "a") == example("weather")


def test_long_input(suite):
    view = EngineeringToolsView(suite, None)
    view.activate_route(None)
    view.select("duct")
    assert view.auto and "nu" not in view.fields
    view.select("duct",auto=False)
    assert view.fields["nu"].col == 12
    assert float(view.fields["nu"].value) == 1 / 66400


def test_sweep_summary_before_details(suite):
    result = suite.scan("pipe", example("pipe"), "velocity", "1\n0.0001\n0")
    headers, data = result.grid("Imperial")
    assert [row[0] for row in data] == [1, 0.0001, 0]
    assert headers[1] == "錯誤" and data[-1][1]
    assert "無解" in str(data[1])
    rows = list(csv.reader(StringIO(result.csv("Imperial"))))
    assert [r[-2] for r in rows[1:4]] == ["工況 1", "工況 2", "工況 3"]
    assert "候選水管" in rows[4][-2]


def test_split_sweep_counts(suite):
    raw = example("split")
    sweep = suite.scan("split", raw, "minimum", "0.01\n1")
    for system in ("SI", "Imperial"):
        labels, rows = sweep.grid(system)
        n = labels.index("低載低於門檻的上升支路 (支)")
        total = labels.index("受檢上升支路 (支)")
        assert [(row[n], row[total]) for row in rows] == [(1, 1), (0, 1)]
        csv_rows = list(csv.reader(StringIO(sweep.csv(system))))
        assert [row[csv_rows[0].index(labels[n])] for row in csv_rows[1:3]] == ["1", "0"]
    raw["rows"] = "2.8,180,3,8,-3\n3.6,180,4,10,0"
    _, rows = suite.scan("split", raw, "minimum", "0.01").grid("SI")
    assert rows[0][total] == rows[0][n] == 0
