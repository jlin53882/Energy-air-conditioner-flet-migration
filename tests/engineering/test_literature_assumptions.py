"""文獻依據與工程假設：資料完整性、文獻數據反算、session 管理、不確定參數敏感度、第五份報告與 UI。"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from application.engineering.cases import LITERATURE_KEY
from application.engineering.session import VALID
from domain.engineering.assumptions import (
    AssumptionBook,
    AssumptionError,
    AssumptionRecord,
    BasisKind,
    LiteratureStatus,
    claims_confidence_interval,
)
from tests.engineering.conftest import ImmediateRunner

ROOT = Path(__file__).resolve().parents[2]
LIT = ROOT / "examples" / "engineering_phase1" / "literature"


def _index(inputs):
    params, cases = inputs
    index = {p["parameter_id"]: p for p in params["parameters"]}
    for c in cases.values():
        index.update({p["parameter_id"]: p for p in c.get("parameters", [])})
    return index


def _record(**over):
    data = dict(assumption_id="A-X", name="測試", symbol="x", unit="—", basis=BasisKind.ANALOG, data_category="L",
                status=LiteratureStatus.SOURCE_CONFIRMED, value=1.0, reference_ids=("R",), locator="表 1",
                condition_difference="不同設備", future_verification="量測")
    data.update(over)
    return AssumptionRecord(**data)


# ------------------------------------------------------------------ 資料完整性
def test_assumption_book_is_complete_and_consistent_with_inputs(inputs):
    book = AssumptionBook.from_dict(inputs[0][LITERATURE_KEY])
    index = _index(inputs)
    assert len(book.references) >= 5 and len(book.records) >= 25
    for ref in book.references.values():
        assert ref.url or ref.doi
        assert ref.verified_fields, f"{ref.reference_id} 沒有列出已核對欄位"
    for r in book.records.values():
        assert all(pid in index for pid in r.parameter_ids), r.assumption_id
        assert r.future_verification
        if r.basis in (BasisKind.DIRECT, BasisKind.ANALOG):
            assert r.reference_ids and r.locator, r.assumption_id
        if r.basis is BasisKind.ANALOG:
            assert r.condition_difference, r.assumption_id
        if r.basis is BasisKind.UNKNOWN:
            assert all(index[p]["si_value"] is None for p in r.parameter_ids), r.assumption_id
    # 預設輸入與假設數值一致（使用者未修改）
    assert set(book.consistency(index).values()) == {"一致"}
    # 每個 L 文獻推估參數都有對應的工程假設，且出處字串引用該假設 ID（Trace 的來源說明因此帶有假設 ID）
    for pid, p in index.items():
        if p["source_type"] == "L":
            recs = book.for_parameter(pid)
            assert recs, pid
            assert any(f"假設 {r.assumption_id}" in p["source_locator"] for r in recs), pid


def test_no_range_is_described_as_confidence_interval(inputs):
    raw = json.dumps(inputs[0][LITERATURE_KEY], ensure_ascii=False)
    assert not claims_confidence_interval(raw)
    assert claims_confidence_interval("95 % 信賴區間 0.6–0.8")
    assert not claims_confidence_interval("研究掃描範圍，非統計信賴區間")
    assert claims_confidence_interval("Another confidence interval")  # 「not」須為獨立單字
    assert not claims_confidence_interval("this is not a confidence interval")
    with pytest.raises(AssumptionError, match="信賴區間"):
        _record(range_low=0.5, range_high=1.5, range_basis="95 % 信賴區間")


@pytest.mark.parametrize("over, message", [
    ({"condition_difference": ""}, "差異"),
    ({"basis": BasisKind.UNKNOWN, "data_category": "F"}, "未知"),
    ({"reference_ids": ()}, "文獻"),
    ({"future_verification": ""}, "驗證方法"),
    ({"range_low": 2.0, "range_high": 3.0, "range_basis": "依據"}, "範圍內"),
    ({"data_category": "Z"}, "資料類別"),
])
def test_assumption_record_rules(over, message):
    with pytest.raises(AssumptionError, match=message):
        _record(**over)


@pytest.mark.parametrize("field, bad", [("parameter_ids", "P.W.RHO"), ("sensitivity", "false"), ("basis", "guess")])
def test_malformed_record_fields_are_rejected(inputs, field, bad):
    doc = copy.deepcopy(inputs[0][LITERATURE_KEY])
    doc["assumptions"][1][field] = bad
    with pytest.raises(AssumptionError):
        AssumptionBook.from_dict(doc)


def test_book_rejects_missing_reference_and_duplicates(inputs):
    doc = copy.deepcopy(inputs[0][LITERATURE_KEY])
    doc["assumptions"][0]["reference_ids"] = ["REF-NOT-THERE"]
    with pytest.raises(AssumptionError, match="不存在的文獻"):
        AssumptionBook.from_dict(doc)
    doc = copy.deepcopy(inputs[0][LITERATURE_KEY])
    doc["assumptions"].append(doc["assumptions"][0])
    with pytest.raises(AssumptionError, match="重複"):
        AssumptionBook.from_dict(doc)


# ------------------------------------------------------------------ 文獻數據反算（類比推估值可由轉錄的表 A1 重現）
def _efficiencies(name):
    """由轉錄的量熱計表以 CoolProp 反算 η_is、η_em、η_v 與報告的 η_is；回傳（各點值、45/130 °F 點、轉速 n、列數）。"""
    import CoolProp.CoolProp as CP

    data = json.loads((LIT / name).read_text(encoding="utf-8"))
    f = lambda t: (t - 32.0) * 5.0 / 9.0 + 273.15  # noqa: E731
    vd = data["conditions"]["displacement_in3_rev"] * 0.0254 ** 3
    n = data["conditions"]["displacement_ft3_h"] * 0.3048 ** 3 / 3600.0 / vd
    out = {"is": [], "em": [], "v": [], "rep": []}
    std = None
    for row in data["rows"]:
        te, tc = f(row["suction_dew_F"]), f(row["discharge_dew_F"])
        pe, pc = CP.PropsSI("P", "T", te, "Q", 1, "R410A"), CP.PropsSI("P", "T", tc, "Q", 1, "R410A")
        t1 = te + data["conditions"]["superheat_F"] / 1.8
        h1, s1, d1 = (CP.PropsSI(k, "T", t1, "P", pe, "R410A") for k in ("H", "S", "D"))
        h2s = CP.PropsSI("H", "P", pc, "S", s1, "R410A")
        h2 = CP.PropsSI("H", "P", pc, "T", f(row["discharge_T_F"]), "R410A")
        m = row["mass_flow_lb_h"] * 0.45359237 / 3600.0
        vals = ((h2s - h1) / (h2 - h1), m * (h2 - h1) / row["power_w"], m / (d1 * vd * n), row["isentropic_eff_pct"] / 100.0)
        for key, v in zip(("is", "em", "v", "rep"), vals):
            out[key].append(v)
        if (row["suction_dew_F"], row["discharge_dew_F"]) == (45, 130):
            std = vals
    return out, std, n, len(data["rows"]), data


def test_compressor_analog_values_reproduce_from_transcribed_table(service, inputs):
    out, std, n, count, _data = _efficiencies("ornl_arep11_table_a1.json")
    book = AssumptionBook.from_dict(inputs[0][LITERATURE_KEY])
    assert count == 66 and std is not None
    # 報告列出的等熵效率可由排氣溫度反算重現（定義與模型的冷媒側 η_is 一致）
    assert max(abs(a - b) for a, b in zip(out["is"], out["rep"])) < 0.01
    rec = book.records
    assert std[3] == pytest.approx(rec["A-CMP-ETA-IS"].value, abs=5e-4)
    assert std[1] == pytest.approx(rec["A-CMP-ETA-EM"].value, abs=1e-3)
    assert std[2] == pytest.approx(rec["A-CMP-ETA-V"].value, abs=1e-3)
    assert (min(out["rep"]), max(out["rep"])) == pytest.approx((rec["A-CMP-ETA-IS"].range_low, rec["A-CMP-ETA-IS"].range_high), abs=5e-4)
    assert (min(out["em"]), max(out["em"])) == pytest.approx((rec["A-CMP-ETA-EM"].range_low, rec["A-CMP-ETA-EM"].range_high), abs=1e-3)
    assert (min(out["v"]), max(out["v"])) == pytest.approx((rec["A-CMP-ETA-V"].range_low, rec["A-CMP-ETA-V"].range_high), abs=1e-3)
    assert n / 60.0 == pytest.approx(rec["A-CMP-KREV"].value, abs=1e-3)


def test_repeat_test_of_same_compressor_supports_cross_check_note(service, inputs):
    """同型號壓縮機重測（ORNL/TM-2013/414）：紀錄的交叉檢查數字可由轉錄表重現，且與 AREP #11 值相近（非本機驗證）。"""
    out, std, _n, count, data = _efficiencies("ornl_tm2013_414_table_a1.json")
    book = AssumptionBook.from_dict(inputs[0][LITERATURE_KEY])
    assert count == 66 and std is not None and data["reference_id"] in book.references
    assert max(abs(a - b) for a, b in zip(out["is"], out["rep"])) < 0.01
    assert (std[3], std[1], std[2]) == pytest.approx((0.745, 0.901, 0.934), abs=1e-3)
    assert (min(out["rep"]), max(out["rep"])) == pytest.approx((0.604, 0.813), abs=5e-4)
    assert (min(out["em"]), max(out["em"])) == pytest.approx((0.888, 0.991), abs=1e-3)
    assert (min(out["v"]), max(out["v"])) == pytest.approx((0.836, 1.013), abs=1e-3)
    for aid in ("A-CMP-ETA-IS", "A-CMP-ETA-EM", "A-CMP-ETA-V"):
        rec = book.records[aid]
        assert data["reference_id"] in rec.reference_ids and "0.745" in rec.notes
    # 兩份試驗的標準工況差異都小於 0.03（同型號、不同量測配置）
    assert abs(std[3] - book.records["A-CMP-ETA-IS"].value) < 0.03
    assert abs(std[2] - book.records["A-CMP-ETA-V"].value) < 0.03


# ------------------------------------------------------------------ session 管理
def test_assumption_text_edit_keeps_results_and_value_apply_invalidates(make_session):
    s = make_session()
    s.run()
    assert s.all_valid
    with pytest.raises(ValueError, match="理由"):
        s.update_assumption("A-EVAP-UA", "", notes="x")
    with pytest.raises(ValueError, match="只能修改"):
        s.update_assumption("A-EVAP-UA", "測試", value=1.0)
    s.update_assumption("A-EVAP-UA", "已向廠商索取選型資料", status="source_not_accessible", notes="等待回覆")
    assert s.all_valid  # 文字欄位不影響結果
    assert s.assumption_book.records["A-EVAP-UA"].notes == "等待回覆"
    assert s.edits[-1]["assumption_id"] == "A-EVAP-UA"
    # 使用者改參數 → 假設比對顯示已修改；恢復假設值 → 來源標回 L、結果依依賴失效
    affected = s.set_parameter("P.CMP.ETA_IS_DEMO", 0.65, "情境")
    assert {"C01", "C05"} <= set(affected)
    assert "使用者已修改" in s.assumption_book.consistency(s.parameter_index())["A-CMP-ETA-IS"]
    s.apply_assumption_value("A-CMP-ETA-IS", "恢復文獻類比值")
    item = s.parameter_index()["P.CMP.ETA_IS_DEMO"]
    assert item["si_value"] == 0.719 and item["source_type"] == "L" and "假設 A-CMP-ETA-IS" in item["source_locator"]
    assert s.assumption_book.consistency(s.parameter_index())["A-CMP-ETA-IS"] == "一致"
    assert s.case_validity("C05") != VALID  # 參數紀錄改變（來源與出處）→ 需重新計算，不沿用舊結果
    with pytest.raises(ValueError, match="沒有單一參數數值"):
        s.apply_assumption_value("A-RECEIVER", "未知不可套用")


def test_assumptions_survive_save_and_load_and_bad_literature_is_rejected(make_session):
    s = make_session()
    s.update_assumption("A-SH", "現場量測規劃", notes="下次停機量測")
    s.save("lit_case", "文獻測試")
    s.new_case("other", "其他")
    assert s.assumption_book.records["A-SH"].notes == ""
    assert s.load("lit_case")
    assert s.assumption_book.records["A-SH"].notes == "下次停機量測"
    doc = s.store.read(s.store_name("lit_case"))
    doc["parameters"][LITERATURE_KEY]["assumptions"][0]["basis"] = "analog"
    doc["parameters"][LITERATURE_KEY]["assumptions"][0]["condition_difference"] = ""
    s.store.write(s.store_name("bad"), doc)
    with pytest.raises(ValueError, match="工程假設"):
        s.load("bad")


def test_uncertainty_result_validity_and_workspace_guard(make_session):
    s = make_session()
    calls = []

    def fake(params, cases, progress, cancelled):
        calls.append(1)
        return {"rows": [], "groups": {}, "elapsed_s": 0.0, "cancelled": False}

    s.uncertainty_fn = fake
    assert not s.uncertainty_valid
    assert s.run_uncertainty() and s.uncertainty_valid
    s.update_assumption("A-SH", "備註", notes="x")
    assert s.uncertainty_valid  # 文字欄位不影響
    s.set_parameter("P.EVAP.UA", 1700.0, "情境")
    assert not s.uncertainty_valid

    def switching(params, cases, progress, cancelled):
        s.new_case("x2", "切換")
        return {"rows": [], "cancelled": False}

    s.uncertainty_fn = switching
    assert s.run_uncertainty() is False and s.uncertainty is None


# ------------------------------------------------------------------ 不確定參數敏感度（真實計算，縮小假設集合）
def test_uncertainty_study_reruns_only_dependent_cases(service, inputs):
    from application.engineering.uncertainty import run_uncertainty_study

    params, cases = copy.deepcopy(inputs[0]), copy.deepcopy(inputs[1])
    keep = {"A-CMP-ETA-EM", "A-SUC-L"}
    lit = params[LITERATURE_KEY]
    lit["assumptions"] = [a if a["assumption_id"] in keep else {**a, "sensitivity": False} for a in lit["assumptions"]]
    ran: list[tuple[str, ...]] = []

    def run_cases(p, c, ids, previous):
        ran.append(tuple(ids))
        return service.run_cases(p, c, ids, previous)

    study = run_uncertainty_study(run_cases, params, cases)
    rows = {r["assumption_id"]: r for r in study["rows"]}
    assert set(rows) == keep
    assert ran[0] == ("C01", "C03", "C04", "C05")
    assert rows["A-CMP-ETA-EM"]["cases_rerun"] == ["C05"]
    assert rows["A-SUC-L"]["cases_rerun"] == ["C03", "C04"]
    em, sl = rows["A-CMP-ETA-EM"], rows["A-SUC-L"]
    # η_em 只影響電功率與 COP，不影響冷量、溫度與管路
    assert em["rel_change"]["P_comp_kW"] > 0.05 and em["rel_change"]["Q_e_kW"] == pytest.approx(0.0, abs=1e-9)
    assert em["abs_change_k"]["Te_C"] == pytest.approx(0.0, abs=1e-9)
    assert sl["rel_change"]["dp_suction_kPa"] > 1.0 and sl["rel_change"]["COP_unit"] == pytest.approx(0.0, abs=1e-12)
    assert "Te_C" not in em["rel_change"]  # 攝氏溫度不算相對變化
    assert study["ranking"][0] == "A-SUC-L"
    assert study["groups"]["piping"]["ranking"][0]["assumption_id"] == "A-SUC-L"
    assert study["groups"]["performance"]["ranking"][0]["assumption_id"] == "A-CMP-ETA-EM"
    assert "非統計信賴區間" in study["method"] and not em["failures"]
    json.dumps(study)  # 可序列化（報告與存檔用）


# ------------------------------------------------------------------ 第五份報告
def test_literature_report_has_all_deliverables(full_run):
    from infrastructure.engineering_reports.literature_report import VALIDATION_LIMIT, literature_report
    from infrastructure.engineering_reports.markdown import ReportContext

    study = {"method": "方法（非統計信賴區間）", "base_variant": "C05-WQ", "elapsed_s": 1.0,
             "outputs": [{"key": "Q_e_kW", "label": "冷量", "unit": "kW"}, {"key": "Te_C", "label": "Te", "unit": "°C"}],
             "baseline": {"Q_e_kW": 13.8, "Te_C": 4.4}, "weights": {"exploratory": 1.0, "analog": 0.6, "direct": 0.3},
             "rows": [{"assumption_id": "A-EVAP-UA", "name": "UA", "low": 1000, "high": 2500, "unit": "W/K", "basis_label": "探索",
                       "rel_change": {"Q_e_kW": 0.1}, "abs_change_k": {"Te_C": 5.0, "Tc_C": 1.0}, "failures": [], "rank": 1,
                       "future_verification": "量測"}],
             "top_by_output": {"Q_e_kW": ["A-EVAP-UA"]},
             "groups": {"performance": {"label": "性能", "ranking": [{"assumption_id": "A-EVAP-UA", "max_rel_change": 0.1}],
                                        "priority": [{"assumption_id": "A-EVAP-UA", "priority_score": 0.1}]}}}
    ctx = ReportContext(full_run["outcomes"], full_run["rows"], {}, full_run["registry"], {"run_id": "t"},
                        literature=full_run["params"][LITERATURE_KEY], uncertainty=study, case_inputs=full_run["cases"])
    md = literature_report(ctx)
    for heading in ("## 1. 參考文獻清單", "## 2. 參數來源表", "## 3. 完整工程假設清單", "## 4. 模型數值與文獻比對", "## 5. 適用範圍與限制",
                    "## 6. 不確定參數敏感度", "## 7. 實驗優先順序"):
        assert heading in md
    assert VALIDATION_LIMIT in md and "不代表已完成實機性能驗證" in md
    for label in ("實測資料", "原廠資料", "歷史設計資料", "文獻推估", "理論計算", "研究假設"):
        assert label in md
    assert "Shrestha" in md and "Pub44928" in md
    assert "| C03.ROUGH.CU | A-ROUGH-CU | 1.5 × 10⁻⁶ |" in md  # 案例專屬參數的模型值也比對
    no_study = literature_report(ReportContext(full_run["outcomes"], full_run["rows"], {}, full_run["registry"], {},
                                               literature=full_run["params"][LITERATURE_KEY]))
    assert "未包含不確定參數敏感度結果" in no_study


# ------------------------------------------------------------------ UI（不新增側欄入口；在 02 與 08 分頁內）
def test_parameters_tab_shows_and_edits_assumptions(make_session):
    from Flet_ui.ui.views.engineering import EngineeringWorkspaceView
    from Flet_ui.ui.views.engineering.assumption_panel import AssumptionPanel
    from tests.engineering.test_workspace_ui import _texts

    s = make_session()
    view = EngineeringWorkspaceView(s, runner=ImmediateRunner())
    view.select("parameters", update=False)
    tab = view.tabs["parameters"]
    panel = tab.assumptions
    assert isinstance(panel, AssumptionPanel)
    shown = _texts(tab.root)
    assert "工程假設與文獻依據" in shown and "A-CMP-ETA-IS" in shown and "L 文獻推估" in shown
    panel.selected.value = "A-CMP-ETA-IS"
    panel.refresh(update=False)
    detail = _texts(panel)
    assert "Shrestha" in detail and "與本機條件的差異" in detail and "表 A1" in detail
    panel.reason.value = "測試"
    panel.notes.value = "UI 備註"
    panel._save(None)
    assert s.assumption_book.records["A-CMP-ETA-IS"].notes == "UI 備註"
    view.select("parameters", update=False)
    assert "假設 A-CMP-ETA-IS" in _texts(view.tabs["parameters"].root)  # 修改紀錄列出假設修改


def test_analysis_tab_runs_uncertainty_in_background_and_shows_ranking(make_session):
    from Flet_ui.ui.views.engineering import EngineeringWorkspaceView
    from tests.engineering.test_workspace_ui import _texts

    s = make_session()
    study = {"base_variant": "C05-WQ", "elapsed_s": 0.1, "cancelled": False, "outputs": [{"key": "Q_e_kW", "label": "冷量", "unit": "kW"}],
             "baseline": {"Q_e_kW": 13.8},
             "rows": [{"assumption_id": "A-EVAP-UA", "name": "蒸發器 UA", "basis_label": "探索", "abs_change_k": {"Te_C": 5.7, "Tc_C": 1.2},
                       "failures": [], "future_verification": "以廠商選型軟體計算"}],
             "groups": {"performance": {"label": "系統性能", "ranking": [{"assumption_id": "A-EVAP-UA", "max_rel_change": 0.177}],
                                        "priority": [{"assumption_id": "A-EVAP-UA", "priority_score": 0.177}]}}}
    s.uncertainty_fn = lambda p, c, progress, cancelled: study
    runner = ImmediateRunner()
    view = EngineeringWorkspaceView(s, runner=runner)
    view.select("analysis", update=False)
    tab = view.tabs["analysis"]
    tab._set("section", "uncertainty")
    assert "尚未計算" in _texts(tab.show())
    _find_button(tab.root.controls, "執行不確定參數敏感度").on_click(None)
    assert runner.submitted == 1 and s.uncertainty_valid
    shown = _texts(tab.show())
    assert "A-EVAP-UA" in shown and s.assumption_book.records["A-EVAP-UA"].future_verification in shown and "17.7" in shown
    # 未來驗證方法是可編輯文字：優先表顯示目前紀錄，不是計算當時的快照
    s.update_assumption("A-EVAP-UA", "測試", future_verification="新的驗證方法 XYZ")
    assert s.uncertainty_valid and "新的驗證方法 XYZ" in _texts(tab.show())


def _find_button(controls, label):
    from tests.engineering.test_workspace_ui import _texts

    stack = list(controls)
    while stack:
        c = stack.pop()
        if getattr(c, "on_click", None) is not None and label in _texts(c):
            return c
        stack.extend(getattr(c, "controls", None) or [])
        content = getattr(c, "content", None)
        if content is not None and hasattr(content, "__dict__"):
            stack.append(content)
    raise AssertionError(f"找不到按鈕 {label}")


def test_generated_text_outputs_pass_whitespace_check():
    """入庫的參考執行要通過 CI 的 ``git diff --check``：報告無行尾空白、單一換行結尾；CSV 用 LF。"""
    from infrastructure.engineering_reports.writer import normalize_text, tank_csv

    assert normalize_text("a  \n- 引擎 \n\n\n") == "a\n- 引擎\n"
    assert "\r" not in tank_csv({})
