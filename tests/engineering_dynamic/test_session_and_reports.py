"""工作區（草稿、不可變快照、計算槽、取消）、驗證矩陣的獨立性，以及成果輸出。"""

from __future__ import annotations

import ast
import copy
import json
import threading
from pathlib import Path

import pytest

from application.engineering.dynamic import display, verification
from application.engineering.dynamic.build import DYNAMIC_MODEL_VERSION, ScenarioError
from application.engineering.dynamic.session import STORE_NAME, DynamicSession, SessionBusy
from application.engineering.dynamic.study import run_study
from infrastructure.storage.json_document_store import JsonDocumentStore

SHORT = {"duration_s": 300, "dt_s": 30}


@pytest.fixture()
def session(dyn, cases, tmp_path):
    """有存檔的工作區，草稿縮短成 5 分鐘。"""
    s = DynamicSession(dyn, cases, JsonDocumentStore(tmp_path))
    s.update_draft(SHORT)
    return s


def test_draft_run_is_dropped_when_draft_changes(session):
    run = session.run_draft()
    assert session.draft_run() is run and session.busy is None
    original = session.draft["internal_sensible_w"]
    session.update_draft({"internal_sensible_w": original + 500})
    assert session.draft_run() is None  # 草稿改過就不顯示舊結果
    session.update_draft({"internal_sensible_w": original})
    assert session.draft_fingerprint() == run.fingerprint and session.draft_run() is run


def test_snapshot_is_immutable_and_survives_reload(session, dyn, cases, tmp_path):
    run = session.run_draft()
    snap = session.save_as("基準A")
    assert snap.summary["summary_from_draft"] == run.fingerprint and snap.summary["scenario_id"] == "基準A"
    frozen = copy.deepcopy(snap.doc)
    session.update_draft({"internal_sensible_w": 3500})
    assert session.saved["基準A"].doc == frozen  # 改草稿不動快照
    with pytest.raises(ValueError, match="覆寫"):
        session.save_as("基準A")
    session.save_as("較大負載")
    session.set_baseline("基準A")
    reopened = DynamicSession(dyn, cases, JsonDocumentStore(tmp_path))
    assert set(reopened.saved) == {"基準A", "較大負載"} and reopened.baseline_name == "基準A"
    assert reopened.saved["基準A"].doc == frozen and reopened.draft["internal_sensible_w"] == 3500
    assert not reopened.is_stale("基準A")
    # 基準尚未在這次工作階段執行：不拿存檔摘要當結果比較
    assert reopened.compare_with_baseline(run) is None
    base = reopened.run_saved("基準A")
    other = reopened.run_saved("較大負載")
    cmp = reopened.compare_with_baseline(other)
    assert cmp is not None and cmp.base_id == base.run_id and not cmp.comparable  # 負載不同


def test_stale_snapshot_is_flagged(session, tmp_path, dyn, cases):
    session.save_as("old")
    doc = json.loads((tmp_path / f"{STORE_NAME}.json").read_text(encoding="utf-8"))
    doc["scenarios"][0]["model_version"] = "0.0.1"
    (tmp_path / f"{STORE_NAME}.json").write_text(json.dumps(doc), encoding="utf-8")
    assert DynamicSession(dyn, cases, JsonDocumentStore(tmp_path)).is_stale("old")


@pytest.mark.parametrize("name", ["", "a b", "a/b", "x" * 41])
def test_invalid_snapshot_names(session, name):
    with pytest.raises(ValueError, match="名稱"):
        session.save_as(name)


def test_invalid_draft_cannot_be_saved_and_releases_slot(session):
    session.update_draft({"dt_s": -1})
    assert session.validate_draft()
    with pytest.raises(ValueError, match="草稿"):
        session.save_as("bad")
    with pytest.raises(ScenarioError, match="步長"):  # 建立失敗也必須釋放計算槽
        session.run_draft()
    assert session.busy is None


def test_slot_is_exclusive_and_cancel_keeps_valid_time(session):
    session.update_draft({"duration_s": 3600})
    reached = threading.Event()
    seen: list[float] = []

    def progress(t: float, _total: float) -> None:
        seen.append(t)
        if t >= 90:
            reached.set()
            session.cancel()

    result: dict = {}
    worker = threading.Thread(target=lambda: result.setdefault("run", session.run_draft(progress)))
    worker.start()
    assert reached.wait(60)
    # 取消旗標已設、背景工作還沒結束之前計算槽一定被佔用；若工作已在這一瞬間結束，join 之後的斷言仍會檢查槽已釋放
    busy_seen = session.busy is not None
    if busy_seen:
        with pytest.raises(SessionBusy):
            session.begin("另一個工作")
    worker.join(60)
    run = result["run"]
    assert run.result.termination == "cancelled" and 0 < run.result.valid_duration_s < 3600
    assert session.busy is None
    session.begin("下一個")  # 取消後計算槽已釋放，旗標已清除
    assert not session.cancelled()
    session.end()


def test_corrupt_store_is_reported_and_never_overwritten(dyn, cases, tmp_path):
    path = tmp_path / f"{STORE_NAME}.json"
    path.write_text("{not json", encoding="utf-8")
    s = DynamicSession(dyn, cases, JsonDocumentStore(tmp_path))
    assert s.load_error and "原檔未變更" in s.load_error and not s.saved
    s.update_draft(SHORT)
    s.save_as("x")
    assert path.read_text(encoding="utf-8") == "{not json"


def test_manual_check_is_bound_to_fingerprint(session):
    from application.engineering.verification import VerificationRow

    row = VerificationRow(verification_id="DV04", case_id="DV", item="x", check="c", formula_source="f", known_inputs={}, assumptions="",
                          method="m", expected=1.0, model=1.0, unit="W", tolerance_abs=None, tolerance_rel=1e-9, tolerance_basis="t",
                          verification_type="數學", independence="獨立").evaluate()
    rec = session.record_manual(row, "fp-1", status="已核對無誤", reviewer="tester", date="2026-12-08", manual_result=1.0)
    assert rec.model_version == DYNAMIC_MODEL_VERSION
    assert session.manual.status_for(row, "fp-1")["status"] == "已核對無誤"
    assert session.manual.status_for(row, "fp-2")["stale"]


def test_verification_rows_do_not_import_model_formulas():
    """獨立重算只能用 math：驗證模組不得匯入動態模型的公式、設備或積分模組。"""
    tree = ast.parse(Path(verification.__file__).read_text(encoding="utf-8"))
    banned = ("domain.engineering.dynamic.formulas", "domain.engineering.dynamic.plant", "domain.engineering.dynamic.energy",
              "domain.engineering.formulas", "domain.engineering.dynamic.wet_coil", "domain.engineering.dynamic.psychrometrics")
    imported = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module]
    imported += [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    assert not [m for m in imported if m.startswith(banned)]
    build_rows = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build_rows")
    assert not [n for n in ast.walk(build_rows) if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = {n.id for n in ast.walk(build_rows) if isinstance(n, ast.Name)}
    assert not names & {"service", "simulate", "evaluate", "period_metrics", "refrigerant_side"}


@pytest.fixture(scope="module")
def verification_rows(dyn, cases, phase1_refs):
    return verification.build_dynamic_verification(dyn, cases, phase1_refs)[0]


def test_verification_matrix_covers_dv01_to_dv18(verification_rows):
    ids = {r.verification_id for r in verification_rows}
    assert ids == {f"DV{i:02d}" for i in range(1, 19)} == set(verification.ITEMS)
    assert not [f"{r.verification_id} {r.item}" for r in verification_rows if r.status == "fail"]
    pending = {r.verification_id for r in verification_rows if r.status == "pending"}
    anti = [r for r in verification_rows if r.verification_id == "DV14" and "抗飽和" in r.check]
    assert pending == {"DV11"}  # 只剩冷媒存量未耦合
    # 抗飽和：重放的 PI 與紀錄逐點相同，而且不做抗飽和的對照控制器在同一時刻還卡在上限（這個情境分辨得出來）
    assert len(anti) == 1 and anti[0].status == "pass" and anti[0].known_inputs["飽和段數"] >= 1
    assert anti[0].known_inputs["重放與紀錄的最大頻率差 Hz"] <= 1e-9
    assert all(f == anti[0].known_inputs["上限 Hz"] for f in anti[0].known_inputs["離開上限時對照控制器的頻率 Hz"])
    assert all(r.model is not None for r in verification_rows if r.status == "pass")


def test_cli_writes_reproducible_outputs(tmp_path, monkeypatch):
    """短跑兩個案例：輸出齊全、清冊雜湊正確、時間序列帶單位與指紋、報告如實標示縮短。"""
    from scripts import run_engineering_phase2 as cli

    monkeypatch.setattr(cli, "build_dynamic_verification", lambda *_a, **_k: ([], {}))  # 驗證矩陣另有測試
    code = cli.main(["--run-id", "t", "--output-root", str(tmp_path), "--cases", "D02,D04", "--limit-duration", "240",
                     "--skip-sweeps", "--skip-phase1", "--no-pdf"])
    assert code == 0
    root = tmp_path / "t"
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["metadata"]["model_version"] == DYNAMIC_MODEL_VERSION and manifest["metadata"]["limited_duration_s"] == 240
    assert set(manifest["scenario_fingerprints"]) == {"D02-BASE", "D04-DUAL"}
    import hashlib

    for item in manifest["files"]:
        assert hashlib.sha256((root / item["path"]).read_bytes()).hexdigest() == item["sha256"]
    paths = {f["path"] for f in manifest["files"]}
    assert {"input_snapshot.json", "results.json", "verification_results.json", "step_trace.json", "performance.json",
            "timeseries/D02-BASE.csv", "timeseries/D02-BASE.json", "figures/ts_D02-BASE.png", "figures/cmp_D04.png"} <= paths
    assert len([p for p in paths if p.startswith("reports/") and p.endswith(".md")]) == 5
    ts = json.loads((root / "timeseries" / "D02-BASE.json").read_text(encoding="utf-8"))
    assert ts["input_fingerprint"] == manifest["scenario_fingerprints"]["D02-BASE"] and ts["columns"]
    lines = (root / "timeseries" / "D02-BASE.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0].split(",")[0] == "time_s" and lines[1].split(",")[0] == "s"  # 第一列欄位鍵、第二列單位
    assert len(lines[2].split(",")) == len(lines[0].split(","))
    results = json.loads((root / "results.json").read_text(encoding="utf-8"))
    assert results["limited_duration_s"] == 240 and results["cases"]["D04"]["status"] == "completed"
    report = (root / "reports" / "04_performance_improvement_study.md").read_text(encoding="utf-8")
    assert "240" in report and "不是性能認證" in report
    trace = json.loads((root / "step_trace.json").read_text(encoding="utf-8"))
    assert trace["step"]["steps"] and trace["step_info"]["fingerprint"] == ts["input_fingerprint"]


def test_study_cancel_stops_between_scenarios(dyn, cases):
    seen: list[str] = []
    out = run_study(dyn, cases, select=["D05"], limit_duration_s=120, skip_sweeps=True,
                    progress=lambda name, _d, _t: seen.append(name), cancelled=lambda: len(seen) >= 2)
    assert out.cancelled and len(out.runs) < 3
    assert out.case("D05").status != "completed"  # 沒跑到的變體不會被當成完成
    assert all(run.result.termination in ("completed", "cancelled") for run in out.runs.values())


def test_messages_and_tables_have_no_exponent_notation(dyn, verification_rows):
    import re

    from .conftest import doc
    exponent = re.compile(r"(?<![\w.])\d+(?:\.\d+)?e[-+]?\d+(?!\w)")  # 獨立的數字，不含雜湊字串裡的片段
    with pytest.raises(ScenarioError) as err:
        dyn.run(doc(duration_s=1.0, dt_s=1e-7))
    assert not exponent.search(str(err.value)) and "1 微秒" in str(err.value)
    texts = [display.inputs_text(r.known_inputs) for r in verification_rows]
    texts += [r.tolerance_basis for r in verification_rows]
    texts += [display.fmt(x, 4) for r in verification_rows for x in (r.expected, r.model, r.abs_error, r.rel_error)]
    bad = [t for t in texts if exponent.search(t)]
    assert not bad, bad[:5]
    assert display.inputs_text({"a": 1e-9, "b": [0.5, 2e-7], "c": None}) == "a = 0.000000001、b = [0.5, 0.0000002]、c = " + display.UNKNOWN
