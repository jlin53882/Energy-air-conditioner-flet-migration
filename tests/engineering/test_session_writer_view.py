"""工作階段（修改、過期、人工核對、存檔）與輸出路徑安全。"""

from __future__ import annotations

import pytest

from application.engineering.verification import ManualCheckBook


def _session(make_session):
    return make_session()


def test_parameter_edit_requires_reason_marks_assumption_and_makes_results_stale(make_session):
    s = _session(make_session)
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
        s.set_manual_check(next(r for r in s.verification if r.case_id.startswith("C05")), "已核對無誤", "某人", "2026-01-01", "手算", "")


def test_manual_check_binds_to_fingerprint_and_expires(make_session, full_run):
    s = _session(make_session)
    s.run()
    row = next(r for r in s.verification if r.case_id.startswith("C05"))
    with pytest.raises(ValueError):
        s.set_manual_check(row, "已核對無誤", "", "2026-01-01", "手算", "")
    s.set_manual_check(row, "已核對無誤", "學生 A", "2026-01-01", "計算機", "一致")
    assert s.manual_status(row)["status"] == "已核對無誤"
    assert "過期" in s.manual.status_for(row, "other-fingerprint")["status"]
    assert ManualCheckBook().status_for(row, s.row_fingerprint(row))["status"] == "未核對"
    # 只改 C03 的參數：C05 的核對仍有效；改 C05 讀取的參數：核對過期且不可再核對
    s.set_parameter(s.cases["C03"]["parameters"][0]["parameter_id"], 2.0, "管長情境")
    assert s.manual_status(row)["status"] == "已核對無誤"
    s.set_parameter("P.EVAP.UA", 1700.0, "研究情境")
    assert "過期" in s.manual_status(row)["status"]
    with pytest.raises(ValueError):
        s.set_manual_check(row, "已核對無誤", "學生 A", "2026-01-01", "計算機", "")


def test_save_and_load_round_trip(make_session):
    s = _session(make_session)
    s.set_parameter("P.EVAP.UA", 1700.0, "測試")
    s.save("study_a", "研究案例 A")
    other = _session(make_session)
    other.store = s.store
    assert other.saved_cases() == ["study_a"]
    assert other.load("study_a")
    assert next(p for p in other.params["parameters"] if p["parameter_id"] == "P.EVAP.UA")["si_value"] == 1700.0
    assert other.edits and other.outcomes == {} and other.case_title == "研究案例 A"
    with pytest.raises(ValueError):
        other.save("../bad")


def test_run_directory_rejects_unsafe_ids(tmp_path):
    from infrastructure.engineering_reports.writer import OutputPathError, run_directory

    for bad in ("../x", "a/b", "", "x" * 200):
        with pytest.raises(OutputPathError):
            run_directory(tmp_path, bad)
    assert run_directory(tmp_path, "ok_1").is_dir()
