"""以表單及真實引擎走完每一項工具，另用守恆與已知算例檢查主要結果。"""

import ast
import csv
import sys
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path

import pytest

from application.engineering.tools import ToolSuite, TOOLS, GROUPS, NEXT, read_table
from domain.engineering.toolkit import series
from infrastructure.hvac_engines import HvacEngines
from infrastructure.storage import JsonDocumentStore
from Flet_ui.ui.views.engineering_tools import EngineeringToolsView
from Flet_ui.ui.calculation_runner import run_work

requires_hvac = pytest.mark.skipif(sys.version_info >= (3, 13), reason="python-hvac 僅支援到 3.12")


@pytest.fixture
def suite(tmp_path):
    return ToolSuite(HvacEngines(), JsonDocumentStore(tmp_path))


def example(key, **overrides):
    return {**{f.key: f.default for f in TOOLS[key].fields}, **overrides}


def numbers(suite, key, **kwargs):
    return [m.value for m in suite.calculate(key, example(key, **kwargs)).metrics]


def test_registration():
    assert len(TOOLS) == sum(map(len, GROUPS.values()))
    assert NEXT.keys() <= TOOLS.keys()
    for t in TOOLS.values():
        assert len(t.fields) == len(example(t.key)) and t.source and t.basis


@pytest.mark.parametrize("key", TOOLS)
def test_form_result_report_roundtrip(suite, key):
    view = EngineeringToolsView(suite, None)
    assert not view.controls
    view.activate_route("engineering_tools")
    view.select(key)
    if sys.version_info >= (3, 13) and key in ("curve", "rooms", "duct"):
        with pytest.raises(ValueError, match="3.12"):
            suite.calculate(key, view.values())
        return
    report = suite.calculate(key, view.values())
    assert report.metrics
    view.render_result(report)
    assert view.output.controls
    rows = list(csv.reader(StringIO(report.csv())))
    assert all(len(row) == 5 for row in rows)
    assert all(any(row[2].startswith(f.label) for row in rows if row[1] == "輸入") for f in report.tool.fields)
    assert all(any(row[2].startswith(m.label) for row in rows if row[1] == "輸出") for m in report.present())
    view.perform_save()
    assert suite.restore(key, "a") == {f.key:f.default for f in report.tool.fields}
    if view.auto:
        view.select(key,auto=False)
        view.perform_save()
        assert suite.restore(key, "a") == example(key)
    assert {t.key for t, changes in report.transfers()} == set(NEXT.get(key, ()))
    for target, changes in report.transfers():
        assert changes and changes.keys() <= example(target.key).keys()
        suite.parse(target.key, example(target.key, **changes))


@requires_hvac
@pytest.mark.parametrize("width,expected", [(16, 0.12759), (18, 0.09667), (20, 0.07572)])
def test_duct_reference(suite, width, expected):
    values = numbers(suite, "duct", width=width)
    assert values[1] == pytest.approx(1500 / (12 * width / 144))
    assert values[2] == pytest.approx(expected, abs=0.00002)
    assert values[4] == pytest.approx(2 * width * 12 / (width + 12) * 25.4)
    assert values[4] != values[5]
    assert values[-2] == 18


@requires_hvac
def test_curve_intersection(suite):
    flow, dp, power = numbers(suite, "curve")
    assert dp == pytest.approx(500 - 350 * (flow / 3600) ** 2)
    assert dp == pytest.approx(100 + 300 * (flow / 3600) ** 2)
    assert power == pytest.approx(dp * flow / 3.6e6 / 0.6)
    with pytest.raises(ValueError, match="工作點"):
        numbers(suite, "curve", static=501)


@requires_hvac
def test_room_gain_and_duct_handoff(suite):
    result = suite.calculate("rooms", example("rooms", rows="0,0,0,4,0"))
    assert result.metrics[0].value == pytest.approx(0.52)
    transfers = {t.key: changes for t, changes in result.transfers()}
    assert float(transfers["supply"]["kw"]) == pytest.approx(0.3)
    assert float(transfers["water"]["kw"]) == pytest.approx(0.52)


def test_moist_air(suite):
    total, s, latent, md, drain, humid, design = numbers(suite, "coil")
    assert total == pytest.approx(3.44355, abs=0.0001)
    assert total == pytest.approx(s + latent)
    assert drain == pytest.approx(3.636, abs=0.005)
    assert humid == 0 and design == pytest.approx(drain * 1.5 / 60)
    assert numbers(suite, "coil", outside=26, ro=50)[0] == 0
    assert numbers(suite, "coil", outside=20, ro=40)[5] > 0


def test_water_and_network(suite):
    assert numbers(suite, "water", density=1000)[1] == pytest.approx(17.20, abs=0.01)
    assert numbers(suite, "branches")[:3] == [2000, 300, 2]
    assert numbers(suite, "pump", pressure=0)[0] == 0
    assert numbers(suite, "pump", pressure=0, rise=10)[0] == pytest.approx(10)
    evap, drift, blow, makeup, cycles = numbers(suite, "tower")
    assert makeup == pytest.approx(evap + drift + blow)
    assert cycles == pytest.approx(4)
    assert numbers(suite, "pipe", velocity=0.001)[0].startswith("無解")


def test_food_and_cold(suite):
    assert numbers(suite, "product")[:3] == pytest.approx([1000 * 3.8 * 15 / 3600, 0, 0])
    assert numbers(suite, "product", end=-10)[:3] == pytest.approx(
        [1000 * 3.8 * 21 / 3600, 250000 / 3600, 1000 * 1.9 * 9 / 3600]
    )
    assert numbers(suite, "cold", inside=-18)[2] > 0
    assert numbers(suite, "cold")[2] == 0


def test_refrigeration_balance(suite):
    q, p, h, *_ = numbers(suite, "co2")
    assert q + p == pytest.approx(h)
    x, m1, m2, a, b, cop, t, reject = numbers(suite, "two_stage")
    assert m1 == pytest.approx((1 - x) * m2)
    assert reject == pytest.approx(5 + a + b)
    assert cop == pytest.approx(5 / (a + b))
    assert numbers(suite, "map", te=0, tc=40)[:2] == [4.8, 1.45]
    e, c, residual, q, p, *_ = numbers(suite, "joint")
    assert residual < 0.01
    assert 0.55 * (15 - e) == pytest.approx(q)
    assert 0.7 * (c - 35) == pytest.approx(q + p)
    assert numbers(suite, "charge", length=10)[1] == 0
    assert numbers(suite, "charge", length=20)[1] == pytest.approx(0.05)
    assert min(numbers(suite, "twophase")) > 0


def test_branch_and_risers(suite):
    assert "無上升段" in numbers(suite, "split")[-1]
    assert "低於門檻" in numbers(suite, "split", minimum=0.1)[-1]
    assert numbers(suite, "split", trunk=3)[4:6] == [21, 13]
    assert numbers(suite, "split", trunk=3, main=6)[-1] > 0


@pytest.mark.parametrize(
    "options,expected",
    [
        (dict(base=100, kwh=40), 20 * 1.78 + 20 * 2.55),
        (dict(base=320, kwh=40, summer=0), 10 * 2.26 + 30 * 3.13),
        (dict(base=320, kwh=40, summer=15), (10 * (2.26 + 2.55) + 30 * (3.13 + 3.8)) / 2),
        (dict(base=230, kwh=40, months=2, days=60, summer=60), 10 * 1.78 + 30 * 2.55),
        (dict(base=900, kwh=200), 100 * 6.44 + 100 * 8.86),
        (dict(base=300, kwh=0), 0),
    ],
)
def test_incremental_bill(suite, options, expected):
    assert numbers(suite, "bill", **options)[2] == pytest.approx(expected)


def test_consumption(suite):
    assert numbers(suite, "bins", rows="6,5,2,10")[:4] == [10, 50, 10, 25]
    assert numbers(suite, "demand")[:2] == [23, 16.5]
    assert numbers(suite, "dynamic", rows="25,0", initial=25)[0] == 0
    assert numbers(suite, "payback", after=20000)[2] == "無法回收"
    assert numbers(suite, "plant")[4] == pytest.approx(1.2)
    assert numbers(suite, "mv")[4] == 4950


@pytest.mark.parametrize(
    "key,kwargs",
    [
        ("water", dict(delta=0)),
        ("pump", dict(eff="nan")),
        ("bill", dict(days=2.2)),
        ("bill", dict(summer=31)),
        ("charge", dict(rows="1,1.2,800,5")),
        ("split", dict(rows="2.5,180,7,15,2")),
        ("co2", dict(high=6)),
        ("map", dict(te=11)),
        ("map", dict(rows="0,45,1,1")),
        ("joint", dict(tin=60)),
        ("cold", dict(hours=24)),
        ("twophase", dict(x=0)),
        ("state", dict(h=102)),
        ("mv", dict(rows="0,0,0,0")),
        ("weather", dict(rows="1,26,60\n3,27,70")),
        ("tank", dict(initial=500)),
        ("tower", dict(cycles=1)),
        ("bins", dict(rows="1,2,3,-1")),
        ("branches", dict(rows="1,2,inf")),
        ("dynamic", dict(low=28)),
        ("expansion", dict(high=800)),
        ("rooms", dict(rows="1,1,1,-1,1")),
    ],
)
def test_rejections(suite, key, kwargs):
    with pytest.raises(ValueError):
        numbers(suite, key, **kwargs)


def test_cases_and_scan(suite):
    with pytest.raises(ValueError):
        suite.restore("fan", "a")
    suite.save("fan", example("fan"), "a")
    suite.save("fan", example("fan", pressure=600), "b")
    assert "輸入功率" in suite.compare("fan")
    suite.store.write("tool_fan_a", {"schema": 2})
    with pytest.raises(ValueError):
        suite.restore("fan", "a")
    with pytest.raises(ValueError):
        suite.save("fan", example("fan"), "../b")
    raw = example("water")
    data = list(csv.reader(StringIO(suite.sweep("water", raw, "delta", "5\n0\n10"))))
    assert len(data) == 4 and data[2][-1]
    assert float(data[3][1]) * 2 == pytest.approx(float(data[1][1]))
    assert raw == example("water")
    with pytest.raises(ValueError):
        suite.sweep("water", raw, "delta", "1\n" * 26)


def test_stale_output(suite):
    class Runner:
        def submit(self, work, done):
            self.complete = lambda: done(run_work(work))

    runner = Runner()
    view = EngineeringToolsView(suite, runner)
    view.perform_calculation()
    old = runner.complete
    view.select("water")
    view.perform_calculation()
    old()
    assert not view.output.controls and view.submit.disabled
    runner.complete()
    assert view.output.controls and not view.submit.disabled
    view.fields["delta"].value = "0"
    view.invalidate()
    assert not view.output.controls
    view.perform_calculation()
    runner.complete()
    assert "大於" in view.status.value
    view.select("fan")
    view.select("water")
    assert view.fields["delta"].value == "0"


@pytest.mark.parametrize("year,hours", [(2000, 8784), (2001, 8760)])
def test_epw(year, hours):
    header = "LOCATION,Taipei,X,TW,Z,10,25,121,8,9\n" + "x\n" * 6 + "DATA PERIODS,1,1,test\n"
    rows = []
    for i in range(hours):
        dt = datetime(year, 1, 1) + timedelta(hours=i)
        rows.append(f"{year},{dt.month},{dt.day},{dt.hour + 1},60,X,27,22,65")
    data = (header + "\n".join(rows)).encode()
    raw, msg = read_table("weather", "test.epw", data)
    assert len(series(raw, 3)) == hours and "Taipei" in msg
    with pytest.raises(ValueError, match="第 9"):
        read_table("weather", "test.epw", data.replace(b",27,", b",99.9,", 1))
    with pytest.raises(ValueError):
        read_table("weather", "test.epw", data[:-60])
    assert read_table("vent", "data.tsv", b"1\t2")[0] == "1\t2"


def test_four_layers():
    root = Path(__file__).resolve().parents[2]
    for path, forbidden in [
        (
            root / "Flet_ui/ui/views/engineering_tools.py",
            ("domain", "infrastructure", "scipy", "hvac", "CoolProp"),
        ),
        (
            root / "domain/engineering/toolkit.py",
            ("application", "infrastructure", "Flet_ui", "domain.engineering."),
        ),
        (root / "infrastructure/hvac_engines.py", ("application", "Flet_ui", "domain.engineering.")),
        (root / "infrastructure/psychrometrics/legacy_model_adapter.py", ("Flet_ui",)),
    ]:
        for item in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(item, ast.ImportFrom):
                assert not (item.module or "").startswith(forbidden)
            elif isinstance(item, ast.Import):
                assert all(not name.name.startswith(forbidden) for name in item.names)


def test_home_deep_link():
    from Flet_ui.ui.views.home_view import HomeView

    selected = []
    home = HomeView(lambda key: None, on_tool=selected.append)
    home.search.value = "矩形 選徑"
    home._filter_tools(None)
    assert home.suggestions.visible
    home.suggestions.controls[0].on_click(None)
    assert selected == ["duct"]


def test_no_charge_when_routing_limits_fail(suite):
    for kwargs in [dict(length=26), dict(rise=-12), dict(rise=4, length=3), dict(included=30)]:
        with pytest.raises(ValueError, match="停止估算"):
            numbers(suite, "charge", **kwargs)


def test_csv_diagnostics():
    with pytest.raises(ValueError, match="第 2 列"):
        series('1,2\n"3,4', 2)
