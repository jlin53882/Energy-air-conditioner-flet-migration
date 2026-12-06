"""C01–C08 整合：實際執行結果、驗證矩陣覆蓋、失敗與部分結果、報告產生與重現。"""

from __future__ import annotations

import copy
import json

import pytest

from application.engineering.runner import to_jsonable
from application.engineering.verification import ITEMS, matrix_summary


def test_all_cases_run_and_c05_variants_close_within_acceptance(full_run):
    outcomes = full_run["outcomes"]
    assert list(outcomes) == ["C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08"]
    assert all(o.status == "success" for k, o in outcomes.items() if k not in ("C04", "C05")), {k: o.error for k, o in outcomes.items()}
    # C04：簡化迴路完整，但整台系統元件存在與容積未確認 → 部分結果（不以簡化迴路冒充整台系統）
    assert outcomes["C04"].status == "partial" and not outcomes["C04"].raw["system_inventory"].total_confirmable
    # C05 數值收斂且通過能量驗收，但示範工況 FCU 進水低於露點 → 超出乾盤管適用範圍：案例為部分結果，不以 success 呈現
    assert outcomes["C05"].status == "partial"
    for vid, entry in outcomes["C05"].raw.items():
        res = entry["result"]
        assert res.success, vid
        assert res.applicability == "outside" and not res.engineering_valid
        assert any("乾盤管適用範圍外" in n for n in res.applicability_notes)
        assert all(s["accepted"] for s in res.solver["starts"])
        assert all(abs(r) <= res.acceptance_w for r in res.residuals_w.values())
        assert res.values["Te_k"] < res.values["Tc_k"]
    whole = outcomes["C05"].raw["C05-WS"]["result"]
    assert whole.mode == "whole_steady" and "T_cold_k" in whole.unknowns and "T_hot_k" in whole.unknowns


def test_quasi_steady_is_not_reported_as_whole_steady(full_run):
    res = full_run["outcomes"]["C05"].raw["C05-WQ"]["result"]
    assert res.mode == "quasi_steady" and "T_cold_k" not in res.unknowns
    assert abs(res.values["cold_tank_net_w"]) > 100.0  # 桶不平衡被揭露，而不是被隱藏


def test_unknown_power_terms_make_system_cop_partial(full_run):
    cops = {c.boundary: c for c in full_run["outcomes"]["C05"].raw["C05-WQ"]["result"].cops}
    assert cops["系統"].status == "partial" and any("FCU" in m for m in cops["系統"].missing)
    assert cops["循環"].status == "complete"


def test_verification_matrix_covers_v01_to_v22_with_no_failures(full_run):
    rows = full_run["rows"]
    summary = matrix_summary(rows)
    assert summary["missing"] == [] and set(summary["by_id"]) == set(ITEMS)
    assert summary["fail"] == 0
    pending = [r for r in rows if r.status == "pending"]
    assert pending and all(r.reason for r in pending)  # 待驗證必須具名理由


def test_independent_friction_checks_are_present(full_run):
    checks = [r.check for r in full_run["rows"] if r.verification_id == "V14"]
    assert any("Colebrook" in c for c in checks), checks


def test_c08_separates_calibration_from_comparison(full_run):
    rows = full_run["outcomes"]["C08"].results["comparisons"]
    kinds = {r["comparison_type"] for r in rows}
    assert any("校正" in k for k in kinds) and any("不可比較" in k for k in kinds)
    assert all("驗證" not in k or "非驗證" in k for k in kinds)


def test_mass_flow_and_inventory_are_reported_separately(full_run):
    c04 = full_run["outcomes"]["C04"].results
    assert "不同物理量" in c04["mass_flow_vs_inventory_note"]
    assert c04["inventory_complete_demo"].status == "complete"
    assert c04["inventory_partial_unknown"].status == "partial"
    lo, hi = c04["inventory_partial_bounded"].conditional_range_kg
    assert lo < hi


def test_results_serialize_to_strict_json(full_run):
    for o in full_run["outcomes"].values():
        json.dumps(to_jsonable(o.summary()), allow_nan=False)
        json.dumps(o.trace.to_dict(), allow_nan=False)


def test_missing_required_parameter_fails_only_that_case(service, inputs):
    params, cases = copy.deepcopy(inputs[0]), copy.deepcopy(inputs[1])
    for item in params["parameters"]:
        if item["parameter_id"] == "P.CMP.ETA_IS_DEMO":
            item["si_value"], item["source_type"] = None, "F"
    out = service.run_all(params, {k: cases[k] for k in ("C01", "C06")})
    assert out["C01"].status == "failed" and "資料缺口" in out["C01"].error
    assert out["C06"].status in ("success", "partial")


def test_dependent_case_reports_missing_upstream(service, inputs):
    params, cases = inputs
    out = service.run_all(copy.deepcopy(params), {"C03": copy.deepcopy(cases["C03"])})
    assert out["C03"].status == "failed" and "C01" in out["C03"].error


def test_rerun_is_reproducible(service, inputs, full_run):
    params, cases = copy.deepcopy(inputs[0]), copy.deepcopy(inputs[1])
    out = service.run_all(params, {"C01": cases["C01"]})
    a = out["C01"].results["C01-D"]["summary"]
    b = full_run["outcomes"]["C01"].results["C01-D"]["summary"]
    # CoolProp 的閃蒸迭代會受同一程序先前呼叫影響，重複執行在 ~1e-12 相對誤差內一致（非逐位元相同）。
    assert out["C01"].input_fingerprint == full_run["outcomes"]["C01"].input_fingerprint
    for key, value in a.items():
        if isinstance(value, float):
            assert value == pytest.approx(b[key], rel=1e-9, abs=1e-9), key
        else:
            assert value == b[key], key


def test_reports_are_generated_from_run(tmp_path, full_run):
    from infrastructure.engineering_reports.writer import write_run

    meta = {"run_id": "t1", "input_fingerprint": "x", "command": "pytest"}
    written = write_run(output_root=tmp_path, run_id="t1", metadata=meta, input_snapshot={}, outcomes=full_run["outcomes"],
                        verification=full_run["rows"], registry=full_run["registry"], cycle_diagram=None, make_pdf=False)
    md = (tmp_path / "t1" / "reports" / "04_模型結果與初步改善分析.md").read_text(encoding="utf-8")
    te = full_run["outcomes"]["C05"].raw["C05-WQ"]["result"].values["Te_k"] - 273.15
    assert f"{te:.2f}" in md and "非實機性能認證" in md
    assert "未注入熱力圖繪製函式" in " ".join(written["warnings"])
    data = json.loads((tmp_path / "t1" / "verification_results.json").read_text(encoding="utf-8"))
    assert all(r["manual_check"]["status"] == "未核對" for r in data["rows"])


def test_pdf_generation_with_system_font(tmp_path):
    from infrastructure.engineering_reports.pdf import PdfFontError, markdown_to_pdf

    md = "# 標題\n\n代入：q = 340427 − 284040 = 56387 J/kg；ṁ_r ⚠\n\n```math\nQ = \\dot{m} c_p \\Delta T\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    try:
        stats = markdown_to_pdf(md, tmp_path / "x.pdf", base_dir=tmp_path, title="t", work_dir=tmp_path / "f")
    except PdfFontError:
        pytest.skip("系統未安裝 CJK 字型")
    assert (tmp_path / "x.pdf").stat().st_size > 1000
    assert stats["formula_images"] == 1 and stats["unrenderable_chars"] == 0
