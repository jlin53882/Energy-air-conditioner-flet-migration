"""人工驗算指南工作區（步驟式）與驗證矩陣的人工核對同步：步驟前進後退、公式內容、不代填、獨立驗算、草稿、記錄、結果過期與存檔重載。"""

from __future__ import annotations

import flet as ft
import pytest

from application.engineering.catalog import formula_rows
from application.engineering.verification import ManualCheckBook
from Flet_ui.ui.views.engineering.presentation import fmt
from Flet_ui.ui.views.engineering.widgets import PagedTable
from tests.engineering.conftest import ImmediateRunner
from tests.engineering.test_workspace_ui import _texts


def _view(session):
    from Flet_ui.ui.views.engineering import EngineeringWorkspaceView

    return EngineeringWorkspaceView(session, runner=ImmediateRunner())


def _guide(session):
    """切到計算驗證的指南區（回傳視圖與分頁）。"""
    view = _view(session)
    view.select("verification")
    tab = view.tabs["verification"]
    tab.section = "guide"
    tab.touch()
    return view, tab


def _walk(control):
    """逐一走訪控制項樹（測試用）。"""
    yield control
    for child in [*(getattr(control, "controls", None) or []), getattr(control, "content", None)]:
        if child is not None and hasattr(child, "__dict__"):
            yield from _walk(child)


def _button(root, label):
    return next(c for c in _walk(root) if isinstance(c, ft.Button) and c.content == label)


def _topic_comparison(session, tid, i=0):
    topic = next(t for t in session.manual_guide() if t.topic.topic_id == tid)
    return topic.comparisons[i]


def _key(c):
    return f"{c['verification_id']}|{c['case_id']}|{c['item']}"


@pytest.fixture()
def run_c02(make_session):
    """真實計算 C02（G03 的依賴案例）。"""
    s = make_session(real=True)
    s.run(case_ids=["C02"])
    return s


def test_step_navigation_moves_forward_back_and_clamps(run_c02):
    view, tab = _guide(run_c02)
    g = tab.guide
    g.open_topic("G03")
    assert g.step == 1
    g.step_next()
    g.step_next()
    assert g.step == 3
    g.step_next()
    g.step_next()
    assert g.step == 4  # 不超過第 4 步
    g.step_prev()
    assert g.step == 3
    g.goto_step(0)
    assert g.step == 1  # 不低於第 1 步
    g.step_prev()
    assert g.step == 1
    assert g.last == ("G03", 1)


def test_step2_shows_formula_text_not_only_id(run_c02):
    view, tab = _guide(run_c02)
    tab.guide.open_topic("G03")
    tab.guide.goto_step(2)
    txt = _texts(tab.root)
    f = next(r for r in formula_rows() if r["formula_id"] == "CMP.MASS_FLOW")
    assert f["text"] in txt and f["reference"] in txt  # 實際公式原文與出處，不是只有 ID
    assert "D. 適用條件" in txt and "E. 計算步驟" in txt and "F. 人工步驟" in txt


def test_blank_fields_are_never_autofilled(run_c02):
    view, tab = _guide(run_c02)
    g = tab.guide
    c = _topic_comparison(run_c02, "G03")
    g.open_topic("G03")
    g.select_row(_key(c))
    g.goto_step(3)
    assert g.f_result.value == "" and g.f_unit.value == c["unit"]  # 單位唯讀帶入本列單位，人工值留空
    g.goto_step(4)
    g.record(False)  # 空白人工值只會記錄為未填，不會代入模型值或參考值
    assert run_c02.manual_status(c["row"])["manual_result"] is None


def test_independent_mode_hides_model_and_reference_until_revealed(run_c02):
    view, tab = _guide(run_c02)
    g = tab.guide
    c = _topic_comparison(run_c02, "G03")
    model_txt, ref_txt = fmt(c["model"], 7), fmt(c["reference"], 7)
    g.open_topic("G03")
    g.select_row(_key(c))
    row = c["row"]
    for step in (1, 2, 3, 4):
        g.goto_step(step)
        txt = _texts(tab.root)
        assert model_txt not in txt and ref_txt not in txt, step
        if step == 2:  # E 步驟「本次代入」行不得含結果值
            assert f"→ {row.expected:.6g}" not in txt
    g.back_to_list()
    assert model_txt not in _texts(tab.root) and ref_txt not in _texts(tab.root)  # 清單也不洩漏
    g.open_topic("G03")
    g.select_row(_key(c))
    g.goto_step(4)
    g.set_reveal(True)  # 使用者主動顯示參考答案
    txt = _texts(tab.root)
    assert model_txt in txt and ref_txt in txt
    assert "隱藏參考答案" in txt


def test_draft_survives_topic_switch_and_is_not_a_check(run_c02):
    view, tab = _guide(run_c02)
    g = tab.guide
    c = _topic_comparison(run_c02, "G03")
    g.open_topic("G03")
    g.select_row(_key(c))
    g.goto_step(3)
    g.f_result.value = "0.0123"
    g.f_result.on_change(None)  # 欄位變更即寫入草稿
    g.f_reviewer.value = "甲"
    g.f_reviewer.on_change(None)
    g.open_topic("G04")
    g.back_to_list()
    g.open_topic("G03")
    g.goto_step(3)
    assert g.f_result.value == "0.0123" and g.f_reviewer.value == "甲"
    assert "草稿" in _texts(tab.root) and "不算已核對" in _texts(tab.root)
    assert run_c02.manual_status(c["row"])["status"] == "未核對"  # 草稿不算人工核對
    assert run_c02.manual_draft(c["row"])["manual_result"] == "0.0123"


def test_record_clears_draft_and_matrix_shows_same_record(run_c02):
    view, tab = _guide(run_c02)
    g = tab.guide
    c = _topic_comparison(run_c02, "G03")
    row = c["row"]
    idx = next(i for i, x in enumerate(run_c02.verification) if ManualCheckBook.key(x) == ManualCheckBook.key(row))
    tab._select_matrix_row(idx)  # 矩陣先選此列
    g.open_topic("G03")
    g.select_row(_key(c))
    g.goto_step(3)
    g.f_result.value = f"{c['model'] * 1.001:.10g}"
    g.f_result.on_change(None)
    g.f_reviewer.value = "甲"
    g.goto_step(4)
    g.f_status.value = "已核對無誤"
    g.record(False)
    assert run_c02.manual_draft(row) is None  # 記錄後草稿清除
    assert run_c02.manual_status(row)["status"] == "已核對無誤"
    tab.section = "matrix"
    tab.touch()
    assert tab.m_status.value == "已核對無誤" and tab.m_reviewer.value == "甲"  # 矩陣表單同步為同一份紀錄
    assert "已核對無誤" in _texts(tab.root)


def test_invalid_result_disables_record_and_keeps_old_record_visible(make_session):
    s = make_session(real=True)
    s.run(case_ids=["C02"])
    c = _topic_comparison(s, "G03")
    s.set_manual_check(c["row"], "已核對無誤", "甲", "2026-12-06", "計算機", "一致", manual_result=c["model"] * 1.001,
                       unit="kg/s", data_source="物性表")
    s.set_parameter("P.CMP.VD", 50.0e-6, "改排氣容積")  # 不重算：C02 結果失效
    view, tab = _guide(s)
    tab.guide.open_topic("G03")
    txt = _texts(tab.root)
    assert "舊紀錄" in txt and "甲" in txt and "2026-12-06" in txt and "已核對無誤" in txt
    assert _button(tab.root, "記錄").disabled and _button(tab.root, "記錄並前往下一項").disabled


def test_stale_record_is_shown_as_old_and_form_stays_blank(run_c02):
    s = run_c02
    c = _topic_comparison(s, "G03")
    s.set_manual_check(c["row"], "已核對無誤", "甲", "2026-12-06", "計算機", "一致", manual_result=c["model"] * 1.001, unit="kg/s")
    s.set_parameter("P.CMP.VD", 50.0e-6, "改排氣容積")
    s.run(case_ids=["C02"])  # 重算後結果有效，但人工紀錄已過期
    view, tab = _guide(s)
    g = tab.guide
    g.open_topic("G03")
    g.select_row(_key(_topic_comparison(s, "G03")))
    g.goto_step(3)
    assert g.f_result.value == "" and g.f_reviewer.value == ""  # 過期紀錄不帶入表單
    assert "過期的舊紀錄" in _texts(tab.root) and "2026-12-06" in _texts(tab.root)


def test_basic_mode_has_no_scrolling_tables_and_full_mode_adds_collapsible(run_c02):
    view, tab = _guide(run_c02)
    g = tab.guide
    c = _topic_comparison(run_c02, "G03")
    g.open_topic("G03")
    g.select_row(_key(c))
    for step in (1, 2, 3, 4):
        g.goto_step(step)
        assert not any(isinstance(x, PagedTable) for x in _walk(tab.root)), step
    assert "完整 A–I 內容與完整比較表" not in _texts(tab.root)
    view.set_mode("full")
    assert "完整 A–I 內容與完整比較表" in _texts(view.tabs["verification"].root)


def test_draft_survives_case_save_and_reload(run_c02):
    s = run_c02
    c = _topic_comparison(s, "G03")
    view, tab = _guide(s)
    g = tab.guide
    g.open_topic("G03")
    g.select_row(_key(c))
    g.f_result.value = "0.5"
    g.f_result.on_change(None)
    s.save("guide_case", "人工指南")
    s.clear_manual_draft(c["row"])
    before = s.manual.to_dict()
    assert s.load("guide_case")
    assert list(s.manual_drafts.values())[0]["manual_result"] == "0.5"  # 草稿隨案例存檔重載
    assert s.manual.to_dict() == before  # 人工核對紀錄一致


def test_continue_last_position_and_list_search_and_filter(make_session):
    s = make_session()
    s.run()
    view, tab = _guide(s)
    g = tab.guide
    assert g.last is None
    g.open_topic("G05")
    g.goto_step(3)
    g.back_to_list()
    g.continue_last()
    assert g.topic_id == "G05" and g.step == 3
    g.back_to_list()
    box = g._list_box
    g.search.field.value = "G07"
    g.search.apply()
    assert g._list_box is box  # 搜尋只更新清單區
    listed = _texts(box)
    assert "G07" in listed and "G05" not in listed
    g.search.clear()
    g.set_filter("checked")
    assert "沒有符合條件的主題" in _texts(tab.root)
