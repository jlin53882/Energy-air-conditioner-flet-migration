"""參數表 UI：基礎／完整欄位、點列只看詳情（不跳頁）、按編輯才呼叫、搜尋／篩選／清除、翻頁後選取 ID 正確、
篩掉選取列時清除選取、搜尋不重建輸入欄、搜尋與篩選不呼叫模型。"""

from __future__ import annotations

from types import SimpleNamespace

import flet as ft

from application.engineering.param_tools import filter_parameters, parameter_rows_for_search
from Flet_ui.ui.views.engineering.context import TabContext
from Flet_ui.ui.views.engineering.parameter_table import BASIC_HEADERS, FULL_HEADERS, ParameterTable
from Flet_ui.ui.views.engineering.widgets import PagedTable
from tests.engineering.conftest import ImmediateRunner


def _ctx(session):
    """分頁環境：記錄切頁、編輯、重建與計算要求（不實際計算）。"""
    rec = SimpleNamespace(edits=[], selects=[], refreshes=0, runs=[])

    def refresh() -> None:
        rec.refreshes += 1

    def request_run(*args, **_kw) -> str:
        rec.runs.append(args)
        return ""

    ctx = TabContext(session, ImmediateRunner(), request_run, lambda _m: None, refresh, rec.selects.append,
                     edit_parameter=rec.edits.append)
    return ctx, rec


def _table(session, case_ids=None):
    ctx, rec = _ctx(session)
    return ParameterTable(ctx, case_ids), rec


def _walk(root):
    """走訪控制項樹（含 controls 與 content）。"""
    stack = [root]
    while stack:
        c = stack.pop()
        yield c
        stack.extend(getattr(c, "controls", None) or [])
        content = getattr(c, "content", None)
        if content is not None and not isinstance(content, str):
            stack.append(content)


def _tables(root) -> list[PagedTable]:
    return [c for c in _walk(root) if isinstance(c, PagedTable)]


def _texts(root) -> str:
    out = []
    for c in _walk(root):
        if isinstance(c, ft.Text):
            out.append(str(c.value))
        if isinstance(c, ft.Button) and isinstance(c.content, str):
            out.append(c.content)
    return "\n".join(out)


def _button(root, label: str) -> ft.Button:
    found = [c for c in _walk(root) if isinstance(c, ft.Button) and c.content == label]
    assert found, label
    return found[0]


def _search(tab: ParameterTable, query: str) -> None:
    """模擬使用者輸入並套用（與 SearchBox 停止輸入後的行為相同）。"""
    tab.search.field.value = query
    tab.search.apply()


def _shown(session, **kw) -> list[str]:
    return [r.parameter_id for r in filter_parameters(parameter_rows_for_search(session), **kw)]


# ------------------------------------------------------------------ 欄位
def test_basic_mode_has_four_columns_and_unknown_is_written_out(make_session):
    s = make_session()
    tab, _rec = _table(s)
    table = _tables(tab)[0]
    assert table.headers == BASIC_HEADERS
    assert all(len(r) == len(BASIC_HEADERS) for r in table.rows)
    assert any(r[1] == "未知" for r in table.rows)  # 未知以文字顯示，不只靠顏色


def test_full_mode_keeps_every_column(make_session):
    s = make_session()
    s.set_display_mode("full", persist=False)
    tab, _rec = _table(s)
    table = _tables(tab)[0]
    assert table.headers == FULL_HEADERS and len(FULL_HEADERS) == 11
    assert all(len(r) == len(FULL_HEADERS) for r in table.rows)
    assert "值（SI）" in table.headers and "出處／說明" in table.headers


def test_case_scoped_table_shows_the_case_column(make_session):
    s = make_session()
    s.set_display_mode("full", persist=False)
    tab, _rec = _table(s, ("C05",))
    rows = _tables(tab)[0].rows
    assert rows and all("C05" in r[9] for r in rows)  # 使用案例欄


# ------------------------------------------------------------------ 點列、詳情、編輯
def test_row_click_shows_detail_without_jump_or_model_run(make_session):
    s = make_session()
    tab, rec = _table(s)
    first = parameter_rows_for_search(s)[0].parameter_id
    runs, edits = len(s.run_calls), len(s.edits)
    _tables(tab)[0].on_select(0)
    assert tab.selected == first
    assert rec.selects == [] and rec.edits == [] and rec.refreshes == 0  # 不跳頁、不切分頁、不呼叫 refresh
    assert len(s.run_calls) == runs and len(s.edits) == edits
    shown = _texts(tab)
    assert f"參數 ID：{first}" in shown and "研究建議範圍" in shown and "不是安全界線" in shown
    assert "無（沒有物理硬限制）" in shown  # 硬限制與研究範圍分開標示


def test_edit_button_calls_edit_parameter_only_when_pressed(make_session):
    s = make_session()
    tab, rec = _table(s)
    _search(tab, "UA_e")
    pid = _shown(s, query="UA_e")[0]
    _tables(tab)[0].on_select(0)
    assert rec.edits == []  # 點列本身不編輯
    _button(tab, "編輯／試算").on_click(None)
    assert rec.edits == [pid] and rec.selects == [] and s.edits == []


# ------------------------------------------------------------------ 搜尋與篩選
def test_search_accepts_chinese_english_id_and_symbol(make_session):
    s = make_session()
    tab, _rec = _table(s)
    for query in ("蒸發器", "UA", "P.EVAP.UA", "UA_e"):
        expected = _shown(s, query=query)
        _search(tab, query)
        assert expected, query
        assert f"共 {len(expected)} 個參數" in _texts(tab), query
        assert sum(len(t.rows) for t in _tables(tab)) == len(expected), query


def test_no_result_hint_and_clear_restores_everything(make_session):
    s = make_session()
    tab, _rec = _table(s)
    total = len(_shown(s))
    _search(tab, "zzz-不存在")
    shown = _texts(tab)
    assert "沒有符合目前搜尋與篩選條件" in shown and "清除篩選" in shown
    assert _tables(tab) == []
    _button(tab, "清除篩選").on_click(None)
    assert tab.query == "" and tab.search.field.value == "" and f"共 {total} 個參數" in _texts(tab)


def test_group_source_unknown_filters_and_clear(make_session):
    s = make_session()
    tab, rec = _table(s)
    runs = len(s.run_calls)
    tab._on_group("P.EVAP")
    assert tab.group == "P.EVAP" and f"共 {len(_shown(s, group='P.EVAP'))} 個參數" in _texts(tab)
    tab._on_group("all")
    tab.source_dd.value = "A"
    tab._on_source(None)
    assert f"共 {len(_shown(s, source='A'))} 個參數" in _texts(tab)
    tab.source_dd.value = "all"
    tab._on_source(None)
    tab.unknown_box.value = True
    tab._on_unknown(None)
    unknown = _shown(s, unknown_only=True)
    assert unknown and f"共 {len(unknown)} 個參數" in _texts(tab)
    tab._clear(None)
    assert tab.unknown_only is False and tab.group == "all" and tab.source_dd.value == "all"
    assert tab.unknown_box.value is False
    assert rec.runs == [] and len(s.run_calls) == runs


def test_search_keeps_the_input_field_and_never_refreshes_or_runs(make_session):
    s = make_session()
    tab, rec = _table(s)
    field = tab.search.field
    runs = len(s.run_calls)
    _search(tab, "蒸發器")
    assert tab.search.field is field and field.value == "蒸發器"  # 輸入欄沿用（不打斷中文輸入）
    assert rec.refreshes == 0 and rec.runs == [] and len(s.run_calls) == runs


def test_switching_display_mode_does_not_run_model(make_session):
    s = make_session()
    tab, _rec = _table(s)
    runs = len(s.run_calls)
    s.set_display_mode("full", persist=False)
    tab.refresh(update=False)
    assert len(s.run_calls) == runs and len(_tables(tab)[0].headers) == len(FULL_HEADERS)


# ------------------------------------------------------------------ 翻頁、選取、狀態保留
def test_paging_then_click_selects_the_right_parameter_id(make_session):
    s = make_session()
    tab, _rec = _table(s)
    shown = _shown(s)
    assert len(shown) > 26
    _tables(tab)[0].go(1)
    assert tab.page_no == 1
    _tables(tab)[0].on_select(26)  # 第二頁的第二列（畫面索引 26）
    assert tab.selected == shown[26]
    assert f"參數 ID：{shown[26]}" in _texts(tab)


def test_page_selection_and_query_survive_a_rebuild(make_session):
    """從試算返回（分頁重建）時，頁碼、選取與搜尋關鍵字都保留。"""
    s = make_session()
    tab, _rec = _table(s)
    shown = _shown(s)
    _tables(tab)[0].go(1)
    _tables(tab)[0].on_select(26)
    tab.refresh(update=False)
    assert tab.page_no == 1 and _tables(tab)[0].page_index == 1
    assert tab.selected == shown[26]
    _search(tab, "蒸發器")
    selected, field = tab.selected, tab.search.field
    tab.refresh(update=False)
    assert tab.query == "蒸發器" and tab.selected == selected and tab.search.field is field


def test_filtering_out_the_selected_row_clears_the_selection(make_session):
    s = make_session()
    tab, rec = _table(s)
    _search(tab, "UA_e")
    pid = _shown(s, query="UA_e")[0]
    _tables(tab)[0].on_select(0)
    assert tab.selected == pid
    assert "P.CMP" not in pid
    tab._on_group("P.CMP")  # 分類不含所選列：清除選取，不留下看不到的詳情
    assert tab.selected is None
    assert "點選左側一列查看詳情" in _texts(tab)
    assert not [c for c in _walk(tab) if isinstance(c, ft.Button) and c.content == "編輯／試算"]  # 詳情按鈕已消失
    assert rec.edits == []


def test_parameters_tab_keeps_the_existing_cards(make_session):
    from Flet_ui.ui.views.engineering.tab_parameters import ParametersTab

    s = make_session()
    s.run()
    ctx, _rec = _ctx(s)
    unknown = sum(1 for p in s.all_parameters() if p["si_value"] is None)
    shown = _texts(ParametersTab(ctx).show())
    for title in ("參數來源分布", "工程假設與文獻依據", f"未知參數（{unknown}）", "設備規格與參數", "修改前後比較", "修改紀錄"):
        assert title in shown, title
