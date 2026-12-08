"""工程術語登錄表、確定性結果解讀、顯示模式（基礎解讀／完整工程）、分頁說明與操作導引（追加規格 §15）。"""

from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest

from application.engineering import glossary as G
from application.engineering import interpretation as I
from application.engineering.runner import to_jsonable
from tests.engineering.conftest import ImmediateRunner
from tests.engineering.test_workspace_ui import _texts

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "Flet_ui" / "ui" / "views" / "engineering"


@pytest.fixture(scope="module")
def results(full_run):
    return {cid: to_jsonable(o.results) for cid, o in full_run["outcomes"].items()}


def _view(session):
    from Flet_ui.ui.views.engineering import EngineeringWorkspaceView

    return EngineeringWorkspaceView(session, runner=ImmediateRunner())


# ------------------------------------------------------------------ 術語登錄表
def test_glossary_is_consistent_with_formula_and_assumption_registries(full_run):
    assert G.check_registry() == []  # 預設比對 SymPy Formula Registry
    assert len(G.TERMS) >= 120 and set(G.CATEGORIES) == {e.category for e in G.TERMS.values()}
    for e in G.TERMS.values():  # 每個術語至少有中文、英文、定義、用途
        assert e.zh and e.en and e.definition and e.purpose, e.term_id


def test_glossary_links_to_real_assumption_records():
    import json

    doc = json.loads((ROOT / "examples" / "engineering_phase1" / "literature" / "assumptions.json").read_text(encoding="utf-8"))
    known = {r["assumption_id"] for r in doc["assumptions"]}
    assert G.check_registry(assumption_ids=known) == []


def test_every_visible_result_field_has_a_chinese_label(results):
    """C05 主要結果欄位全部有中文名稱（程式欄位名稱不直接顯示）。"""
    from Flet_ui.ui.views.engineering.presentation import label

    values = next(iter(results["C05"].values()))["result"]["values"]
    missing = [k for k in values if label(k) == k]
    assert missing == [], missing
    assert G.unknown_fields(values) == []
    assert label("no_such_field_xyz") == "no_such_field_xyz"  # 未登錄欄位保留原名（明確可見，不臆造）


def test_status_labels_follow_spec_wording():
    from Flet_ui.ui.views.engineering.presentation import status_label

    assert status_label("partial") == "部分結果"
    assert status_label("undefined") == "不適用／無法定義"
    assert status_label("stale") == "參數已變更，需重新計算"


def test_every_parameter_has_purpose_terms():
    import json

    ids = [p["parameter_id"] for p in json.loads((ROOT / "examples/engineering_phase1/parameters.json").read_text(encoding="utf-8"))["parameters"]]
    for f in sorted((ROOT / "examples/engineering_phase1").glob("C0*.json")):
        ids += [p["parameter_id"] for p in json.loads(f.read_text(encoding="utf-8")).get("parameters", [])]
    assert [i for i in ids if not G.terms_for_parameter(i)] == []


def test_entry_document_takes_ranges_from_assumption_book(make_session):
    s = make_session()
    doc = G.entry_document(G.TERMS["ETA_IS"], s.assumption_book)
    assert doc["formulas"] and doc["ranges"], doc
    assert all(r["range_basis"] for r in doc["ranges"])  # 範圍一定附依據（或「無有依據的範圍」）


def test_case_and_variant_guides_cover_all_ids(results):
    assert set(G.CASE_GUIDE) == {f"C0{i}" for i in range(1, 9)}
    assert set(results["C05"]) <= set(G.VARIANT_GUIDE)


# ------------------------------------------------------------------ 確定性解讀
def test_cop_interpretation_quotes_actual_values_and_partial_boundary(results):
    item = results["C05"]["C05-WQ"]
    it = I.interpret_cop("C05-WQ", item)
    unit = next(c for c in item["result"]["cops"] if c["boundary"] == "主機")
    assert f"主機 COP {unit['value']:.2f}" in it.summary and unit["numerator_label"] in it.summary
    text = " ".join(it.meaning)
    assert "系統 COP 為部分邊界" in text and "不以 0 代入" in text
    assert "kWh" not in it.summary  # COP 是無因次比值


def test_unknown_power_is_not_treated_as_zero(results):
    rows = I.energy_flow(results["C05"]["C05-WQ"])
    fan = next(r for r in rows if r["item"].startswith("FCU 風機"))
    assert fan["value_w"] is None  # 未知 → None，不是 0
    from Flet_ui.ui.views.engineering.presentation import quantity

    assert quantity("x_w", None)[0] == "未知"


def test_charge_interpretation_uses_spec_wording(results):
    it = I.interpret_charge(results["C04"])
    assert "尚不能確認整套雙效熱泵的實際總冷媒充填量" in it.summary
    assert it.status == "partial" and any("未計入" in x for x in it.unconfirmed)


def test_dry_coil_outside_range_is_flagged(results):
    item = results["C05"]["C05-WQ"]
    it = I.interpret_cop("C05-WQ", item)
    if item["result"].get("applicability") == "outside":
        assert it.status == "outside" and any("乾盤管" in x for x in it.applicability)


def test_failed_solver_produces_no_engineering_conclusion(results):
    bad = copy.deepcopy(results["C05"]["C05-WQ"])
    bad["result"]["success"] = False
    bad["result"]["message"] = "未收斂"
    cop = I.interpret_cop("X", bad)
    assert cop.status == "failed" and "不產生 COP 結論" in cop.summary
    assert I.energy_flow(bad) == []
    assert I.interpret_solver("X", bad).status == "failed"
    assert I.interpret_cop("X", None).summary == I.INSUFFICIENT


def test_tank_interpretation_states_sign_and_time_scale(results):
    it = I.interpret_tank("C05-WQ", results["C05"]["C05-WQ"])
    assert "K/h" in it.summary and ("上升" in it.summary or "下降" in it.summary)


def test_analog_data_is_never_called_measured(results):
    it = I.interpret_cop("C05-WQ", results["C05"]["C05-WQ"])
    assert any("非本機實測" in x for x in it.assumed)
    analog = G.TERMS["ANALOG"]
    assert "實測" not in analog.definition
    assert "不是實測" in analog.misconceptions


def test_sensitivity_is_not_read_as_savings():
    study = {"rows": [{"assumption_id": "A1", "name": "η_is", "basis_label": "類比", "failures": []}],
             "groups": {"cop": {"label": "COP", "ranking": [{"assumption_id": "A1", "max_rel_change": 0.12}]}}}
    it = I.interpret_sensitivity(study)[0]
    assert "不代表該設備故障" in it.summary and "節能" in it.summary
    assert I.interpret_sensitivity(None)[0].summary == I.INSUFFICIENT


def test_manual_verification_is_never_auto_completed():
    it = I.interpret_verification({"total": 10, "pass": 10, "fail": 0, "pending": 0}, 0)
    assert "人工核對須由使用者逐項填寫；系統不會自動標為完成。" in it.unconfirmed
    assert "0 筆" in it.summary
    status = dict(I.model_status({"C01": {"validity": "valid", "status": "success"}}, 0))
    assert "0 筆" in status["人工驗證"] and "尚待實機驗證" in status["實機驗證"]
    assert "不代表已通過完整工程物理驗收" in status["結果有效性"]


def test_verification_learning_has_sixteen_aspects(full_run):
    row = next(r for r in full_run["rows"] if r.verification_id == "V02")
    aspects = I.verification_learning(row, {"status": "未核對"})
    assert len(aspects) == 16 and aspects[-1][1].startswith("未核對")
    assert set(I.VERIFICATION_PURPOSE) == {f"V{i:02d}" for i in range(1, 23)}


def test_interpretation_has_no_ai_service_dependency():
    src = (ROOT / "application" / "engineering" / "interpretation.py").read_text(encoding="utf-8")
    assert not re.search(r"anthropic|openai|requests|httpx|urllib", src)


# ------------------------------------------------------------------ 顯示模式
def test_display_mode_switch_does_not_recompute_or_invalidate(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    calls, rv, rev = len(s.run_calls), s.result_version, s.revision
    misses = s.cache_stats["misses"]
    for key in ("overview", "steady", "charge", "piping", "verification", "analysis", "parameters", "equipment"):
        view.select(key)
        view.set_mode("full")
        assert view.tabs[key].root.controls, key
        view.set_mode("basic")
    assert len(s.run_calls) == calls and s.result_version == rv and s.revision == rev and s.all_valid
    view.select("steady")
    before = s.cache_stats["misses"]
    view.set_mode("full")
    view.set_mode("basic")
    assert s.cache_stats["misses"] == before  # 切換不產生新的衍生計算（解讀與結果皆命中快取）
    assert misses <= before


def test_display_mode_persists_and_invalid_mode_rejected(make_session):
    s = make_session()
    assert s.display_mode == "basic"  # 預設基礎解讀
    s.set_display_mode("full")
    from application.engineering.session import PREFERENCES_NAME

    assert s.store.read(PREFERENCES_NAME)["display_mode"] == "full"
    other = make_session()
    other.store = s.store
    other.load_preferences()
    assert other.display_mode == "full"
    assert "ui" not in s.to_document()  # 單一來源：使用者偏好，不隨案例保存
    s.save("case_a")
    s.set_display_mode("basic")
    assert s.load("case_a") and s.display_mode == "basic"  # 載入案例不改變目前顯示模式


def test_preference_errors_do_not_break_session(make_session):
    s = make_session()

    class Broken:
        def read(self, name):
            raise ValueError("壞掉的 JSON")

        def write(self, name, doc):
            raise OSError("磁碟已滿")

    s.store = Broken()
    s.load_preferences()
    assert s.display_mode == "basic"
    s.set_display_mode("full")  # 寫入失敗只記錄警告
    assert s.display_mode == "full"
    with pytest.raises(ValueError):
        s.set_display_mode("expert")


def test_basic_mode_hides_raw_results_but_keeps_limitations(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    view.select("steady")
    basic = _texts(view.tabs["steady"].root)
    assert "A. 主要結果摘要" in basic and "B. 系統能量流向" in basic and "C. 工程解讀" in basic
    assert "D. 完整求解紀錄" not in basic and "完整結果" not in basic
    assert "工程適用性" in basic and "警示" in basic  # 限制不因基礎模式隱藏
    view.set_mode("full")
    full = _texts(view.tabs["steady"].root)
    assert "D. 完整求解紀錄" in full and "不是被接受的迭代步" in full


# ------------------------------------------------------------------ 分頁說明與操作導引
def test_every_tab_has_a_guide_and_guide_is_shown(make_session):
    from Flet_ui.ui.views.engineering import TAB_KEYS

    assert set(G.TAB_GUIDES) == set(TAB_KEYS)
    view = _view(make_session())
    assert "這頁可以做什麼" in _texts(view.tabs["overview"].root)


def test_guides_only_mention_buttons_that_exist_in_the_ui():
    """導引中以「」引用的按鈕名稱必須出現在 UI 程式碼或 BUTTONS（且 BUTTONS 每個都被 UI 使用）。"""
    ui_src = "\n".join(p.read_text(encoding="utf-8") for p in UI.glob("*.py"))
    for key, name in G.BUTTONS.items():
        assert f'BUTTONS["{key}"]' in ui_src or f'"{name}"' in ui_src, key
    texts = [g.first + g.next_tab + " ".join(g.extra) for g in G.TAB_GUIDES.values()] + [b for _a, b in G.OPERATION_GUIDE]
    quoted = {m for t in texts for m in re.findall(r"「([^」]+)」", t)}
    tab_titles = {"系統總覽", "試算", "設備參數", "設備模型", "管路設計", "冷媒存量", "穩態求解", "計算驗證", "研究分析", "工程建模與驗證"}
    # 其餘「」內容只能是狀態文字（不是按鈕）
    allowed = set(G.BUTTONS.values()) | tab_titles | {"參數已變更，需重新計算", "基礎解讀", "完整工程", "數值收斂", "有效結果 8/8"}
    ui_labels = {"已存檔案例", "參數與結果比較"}  # 下拉選單與區塊標籤，必須真的出現在 UI
    assert all(f'"{x}"' in ui_src for x in ui_labels)
    assert quoted <= allowed | ui_labels, quoted - allowed - ui_labels


def test_overview_shows_case_guide_status_and_run_button(make_session):
    s = make_session()
    view = _view(s)
    text = _texts(view.tabs["overview"].root)
    assert G.BUTTONS["run_all"] in text and "指定設計點冷凍循環" in text and "水冷準穩態" in text
    view.request_run(None)
    view.refresh()
    text = _texts(view.tabs["overview"].root)
    assert "不等於工程物理驗證" in text or "不代表通過工程物理驗證" in text
    header = _texts(view)
    assert "基礎解讀" in header and "完整工程" in header and "計算完成" in header


def test_info_dialog_is_built_lazily(make_session):
    from Flet_ui.ui.views.engineering import explain

    s = make_session()
    view = _view(s)
    view.request_run(None)
    view.select("steady")
    # 頁面只放說明按鈕；對話框在按下時才建立
    dialog = explain.open_term_dialog(None, "UA", s.assumption_book, full=True)
    text = _texts(dialog.content)
    assert "整體熱傳能力" in _texts(dialog.title) and "適用條件" in text
    basic = _texts(explain.open_term_dialog(None, "UA", s.assumption_book, full=False).content)
    assert "文獻" not in basic and "物理意義" in basic
    assert explain.open_term_dialog(None, "NO_SUCH", None) is None


def test_glossary_browser_searches_by_symbol_and_chinese(make_session):
    from Flet_ui.ui.views.engineering.explain import GlossaryBrowser
    from Flet_ui.ui.views.engineering.context import TabContext

    s = make_session()
    ctx = TabContext(s, ImmediateRunner(), lambda *a, **k: None, lambda m: None, lambda: None, lambda k: None)
    b = GlossaryBrowser(ctx)
    assert len(b.controls) == 1  # 未開啟前只有按鈕
    b._toggle(None)
    b.query.value = "η_is"
    b._render()
    assert "壓縮機等熵效率" in _texts(b)
    assert G.search("蒸發溫度") and G.search("", "管路設計")


def test_reports_include_symbol_table_and_interpretations(full_run):
    from application.engineering.verification import matrix_summary
    from infrastructure.engineering_reports.markdown import ReportContext, interpretation_section, model_specification, verification_report

    ctx = ReportContext(full_run["outcomes"], full_run["rows"], matrix_summary(full_run["rows"]), full_run["registry"], {"run_id": "t"}, {})
    spec = model_specification(ctx)
    assert "符號、縮寫與名詞對照" in spec and "指定設計點冷凍循環" in spec and "壓縮機等熵效率" in spec
    section = "\n".join(interpretation_section(ctx))
    assert "工程解讀" in section and "尚不能確認整套雙效熱泵的實際總冷媒充填量" in section and "未知" in section
    assert "目前資料不足，無法判定" in section  # 未執行不確定參數敏感度
    ver = verification_report(ctx)
    assert "建議閱讀順序" in ver and "CoolProp 物性查詢說明" in ver


def test_analysis_studies_section_computes_on_request_once(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    view.select("analysis")
    ana = view.tabs["analysis"]
    ana.section = "studies"
    ana.touch()
    assert "目前資料不足" in _texts(ana.root)  # 測試 session 沒有研究函式：明確說明，不無限重試
    calls = []

    def studies(_p, _c05):
        calls.append(1)
        return {"compressor_fit": None, "ua": {"condenser": {"comparison": "不是同一工況", "backcalculation": {"checks": []}},
                                               "evaporator": {"reason": "不能反推"}, "flow_correction": {"reason": "未採用"}, "limitations": []}}

    s.studies_fn = studies
    ana.studies_tried = None
    ana.touch()
    assert calls == []  # 切換分組或重繪不啟動研究計算
    ana._run_studies()
    assert calls == [1] and "不是同一工況" in _texts(ana.root)
    ana.touch()
    assert calls == [1]  # 快取命中


def test_tank_tolerance_uses_solver_acceptance(results):
    item = results["C05"]["C05-WQ"]
    res = item["result"]
    tol = res["acceptance_w"]
    it = I.interpret_tank("C05-WQ", item)
    near = [k for k in ("cold_tank_net_w", "hot_tank_net_w") if abs(res["values"].get(k, 1e9)) <= tol]
    assert ("求解驗收容差" in it.summary) == bool(near)
    assert "50 W" not in it.summary


def test_solver_summary_uses_chinese_residual_names(results):
    it = I.interpret_solver("C05-WQ", results["C05"]["C05-WQ"])
    assert "蒸發器能量平衡殘差" in it.summary and "冷凝器能量平衡殘差" in it.summary
    assert G.field_label("R_evap").startswith("蒸發器能量平衡殘差")


def test_operation_guide_has_compare_step_and_buttons_exist():
    steps = dict(G.OPERATION_GUIDE)
    assert "比較修改前後" in steps and "自動" in steps["比較修改前後"]
    assert G.BUTTONS["set_baseline"] in steps["比較修改前後"]
