"""Cross-check the sizing, profile, sweep and export views of the same study."""

import csv
import json

import pytest

from application.engineering.piping_design import comparison
from application.engineering.piping_design.auto_liquid import selection_reasons, sizing_status
from application.engineering.piping_design.presentation import Fmt, UnitSystem
from application.engineering.piping_design.sweep import SweepRequest, parse_range, run_sweep, scan_summary
from domain.engineering.piping_design.common import Metering
from domain.engineering.piping_design.inputs import PipeSelection, StudyConditions
from domain.units import engineering_units as eu
from Flet_ui.engineering.piping_design_composition import build_piping_design
from infrastructure.storage.json_document_store import JsonDocumentStore


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    root = tmp_path_factory.mktemp("piping")
    session, services = build_piping_design(JsonDocumentStore(root / "cases"), root / "out")
    session.with_conditions(metering=Metering.INDOOR, heating=None)
    session.set_conditions(StudyConditions(segments=20, capacity_w=16000))
    session.run_blocking()
    return session, services


def test_equivalent_loss_uses_saturation_inverse_and_excludes_static_head(example):
    session, _ = example
    study = session.result
    assert session.selection == PipeSelection("acr_3_8", "acr_3_4")
    assert any("閃蒸" in s for s in selection_reasons(session, Fmt()))
    assert any("壓降" in s and "5" in s for s in selection_reasons(session, Fmt()))
    for line, expected in ((study.liquid_lines["acr_3_8"], 0.553), (study.suction_lines["acr_3_4"], 0.697),
                           (study.suction_lines["acr_5_8"], 1.918), (study.suction_lines["acr_1_2"], 7.172)):
        assert line.profile[0].friction_delta_t_k == 0
        assert line.profile[-1].friction_delta_t_k == pytest.approx(expected, abs=0.005)
    assert sizing_status(session, study.suction_lines["acr_5_8"], study.suction_limit_pa)[0] == "壓降超限"
    assert sizing_status(session, study.suction_lines["acr_3_4"], study.suction_limit_pa)[0] == "自動選型"


def test_shared_chart_units_and_ref_lines(example):
    session, _ = example
    line = session.current_combination().liquid
    ip = Fmt(UnitSystem.IP)
    def spec(metric):
        return comparison.profile_spec(line, metric, "liquid", ip)
    assert [v for _, v in spec("margin").ref_lines] == pytest.approx([0, 3.6])
    assert [v for _, v in spec("equivalent").ref_lines] == pytest.approx([1.8])
    suction = comparison.friction_chart(session.result, "suction", ip).ref_lines
    assert [v for _, v in suction] == pytest.approx([1.8, 2.7])
    assert [comparison.friction_grade(v, suction) for v in (1.8, 2.7, 2.8)] == ["ok", "wa", "hi"]
    assert comparison.friction_grade(9.0, spec("equivalent").ref_lines) == "wa"  # 液管只提醒
    assert spec("equivalent").series[0].values[-1] == pytest.approx(1.8 * line.profile[-1].friction_delta_t_k)
    actual, sat = spec("temperature").series
    assert sat.values[-1] - actual.values[-1] == pytest.approx(spec("margin").series[0].values[-1])
    straight, elbows, elevation, total = spec("cumulative").series
    assert total.values[-1] == pytest.approx(sum(s.values[-1] for s in (straight, elbows, elevation)))
    for metric in ("density", "reynolds", "darcy"):
        assert min(spec(metric).series[0].values) > 0


def test_fixed_capacity_scan_summary_and_csv(example):
    session, services = example
    req = SweepRequest(session.conditions, PipeSelection("acr_3_8", "acr_5_8"), "capacity", start=10, stop=16, step=3)
    result = run_sweep(session.provider, req)
    assert [p.design_status for p in result.points] == ["符合條件", "符合條件", "吸氣管壓降超限"]
    assert [p.design_notice for p in result.points[:2]] == ["", "吸氣管摩擦超過參考值"]
    assert "13.000 kW" in scan_summary(result, Fmt())
    assert all(p.suction_id == "acr_5_8" for p in result.points)
    ip = Fmt(UnitSystem.IP)
    spec = comparison.sweep_charts(result, ip)[0]
    assert spec.xs[0] == pytest.approx(eu.w_to_btu_h(10000))
    assert parse_range("capacity", dict(start=str(spec.xs[0]), stop=str(spec.xs[1]), step=str(eu.w_to_btu_h(3000))), True) == pytest.approx((10, 13, 3))
    with services.export_sweep(result).open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert rows[-1]["design_status"] == "吸氣管壓降超限"
    assert float(rows[-1]["suction_dt_K"]) > 1.5
    assert rows[1]["design_notice"] == "吸氣管摩擦超過參考值"


def test_exports_preserve_existing_files_and_new_diagnostics(example):
    session, services = example
    files = {p.name: p for p in services.export(session)}
    assert len(files) == 6
    doc = json.loads(files["result.json"].read_text(encoding="utf8"))
    with files["liquid_profile.csv"].open(encoding="utf-8-sig") as f:
        row = list(csv.DictReader(f))[-1]
    assert float(row["friction_delta_t_K"]) == doc["liquid_line"]["friction_delta_t_k"]
    with files["matrix.csv"].open(encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    assert len(rows) == 26 and len({len(row) for row in rows}) == 1
    pngs = services.export(session, charts_only=True)
    assert len(pngs) == 22 and all(path.read_bytes().startswith(bytes.fromhex("89504e47")) for path in pngs)


@pytest.mark.parametrize("mode", ["length", "capacity", "subcooling"])
def test_scan_unit_change_preserves_values_and_invalid_draft(mode):
    from application.engineering.piping_design.sweep import convert_range_texts

    fields = {"start": "8", "stop": "16", "step": "2"}
    ip = convert_range_texts(mode, fields, True)
    assert parse_range(mode, ip, True) == pytest.approx((8, 16, 2))
    assert convert_range_texts(mode, {"start": "-"}, True) == {"start": "-"}
