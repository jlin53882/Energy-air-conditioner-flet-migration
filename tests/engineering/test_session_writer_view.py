"""工作階段（修改、過期、人工核對、存檔）、輸出路徑安全與 Flet 工程頁呈現。"""

from __future__ import annotations

import copy

import pytest

from application.engineering.session import EngineeringSession
from application.engineering.verification import ManualCheckBook


class MemoryStore:
    def __init__(self):
        self.docs = {}

    def read(self, name):
        return copy.deepcopy(self.docs.get(name))

    def write(self, name, document):
        self.docs[name] = copy.deepcopy(dict(document))


def _session(inputs, full_run=None):
    params, cases = copy.deepcopy(inputs[0]), copy.deepcopy(inputs[1])

    def run(p, c, progress, cancelled):
        return full_run["outcomes"], full_run["rows"]

    return EngineeringSession(params, cases, run, lambda *a: {"run_dir": "x", "reports": {}, "figures": {}, "warnings": []}, MemoryStore())


def test_parameter_edit_requires_reason_marks_assumption_and_makes_results_stale(inputs, full_run):
    s = _session(inputs, full_run)
    s.run()
    assert not s.results_stale
    with pytest.raises(ValueError):
        s.set_parameter("P.EVAP.UA", 1800.0, "  ")
    s.set_parameter("P.EVAP.UA", 1800.0, "研究情境")
    item = next(p for p in s.params["parameters"] if p["parameter_id"] == "P.EVAP.UA")
    assert item["si_value"] == 1800.0 and item["source_type"] == "E" and "原值 1590" in item["source_locator"]
    assert s.results_stale
    with pytest.raises(ValueError):
        s.export()
    with pytest.raises(ValueError):
        s.set_manual_check(full_run["rows"][0], "已核對無誤", "某人", "2026-01-01", "手算", "")


def test_manual_check_binds_to_fingerprint_and_expires(inputs, full_run):
    s = _session(inputs, full_run)
    s.run()
    row = full_run["rows"][0]
    with pytest.raises(ValueError):
        s.set_manual_check(row, "已核對無誤", "", "2026-01-01", "手算", "")
    s.set_manual_check(row, "已核對無誤", "學生 A", "2026-01-01", "計算機", "一致")
    assert s.manual.status_for(row, s.fingerprint)["status"] == "已核對無誤"
    assert "過期" in s.manual.status_for(row, "other-fingerprint")["status"]
    assert ManualCheckBook().status_for(row, s.fingerprint)["status"] == "未核對"


def test_save_and_load_round_trip(inputs, full_run):
    s = _session(inputs, full_run)
    s.set_parameter("P.EVAP.UA", 1700.0, "測試")
    s.save()
    other = _session(inputs, full_run)
    other.store = s.store
    assert other.load()
    assert next(p for p in other.params["parameters"] if p["parameter_id"] == "P.EVAP.UA")["si_value"] == 1700.0
    assert other.edits and other.last_run is None


def test_run_directory_rejects_unsafe_ids(tmp_path):
    from infrastructure.engineering_reports.writer import OutputPathError, run_directory

    for bad in ("../x", "a/b", "", "x" * 200):
        with pytest.raises(OutputPathError):
            run_directory(tmp_path, bad)
    assert run_directory(tmp_path, "ok_1").is_dir()


class ImmediateRunner:
    def submit(self, work, on_done):
        from Flet_ui.ui.calculation_runner import run_work

        on_done(run_work(work))


def test_engineering_view_renders_every_section_after_run(inputs, full_run):
    from Flet_ui.ui.views.engineering_view import SECTIONS, EngineeringView

    s = _session(inputs, full_run)
    view = EngineeringView(s, runner=ImmediateRunner())
    view._on_run(None)
    assert "完成 8 個案例" in view.message.value
    for key, _label in SECTIONS:
        view.section = key
        view._render()
        assert view.body.controls, key
    view.section = "trace"
    view._render()
    assert view.trace_group.value is not None  # 預設選第一個演算群組


def test_engineering_view_reports_failure_without_crashing(inputs):
    from Flet_ui.ui.views.engineering_view import EngineeringView

    params, cases = copy.deepcopy(inputs[0]), copy.deepcopy(inputs[1])

    def boom(*_a):
        raise RuntimeError("模擬失敗")

    view = EngineeringView(EngineeringSession(params, cases, boom, boom), runner=ImmediateRunner())
    view._on_run(None)
    assert "執行失敗" in view.message.value and not view.busy
