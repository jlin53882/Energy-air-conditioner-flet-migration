"""系統總覽與系統細節頁的版面契約：KPI 六項與標籤、結果過期不顯示舊值、總覽沒有第二個主要計算按鈕、案例管理經由 ctx.flow、匯出過期顯示原因、圖表寬度適應。"""

from __future__ import annotations

import flet as ft

from tests.engineering.conftest import ImmediateRunner


def _view(session, runner=None):
    from Flet_ui.ui.views.engineering import EngineeringWorkspaceView

    return EngineeringWorkspaceView(session, runner=runner or ImmediateRunner())


def _walk(control):
    """收集控制項樹（含 content 與 controls）。"""
    out = []
    stack = [control]
    while stack:
        c = stack.pop()
        if c is None or isinstance(c, str):
            continue
        out.append(c)
        content = getattr(c, "content", None)
        if content is not None:
            stack.append(content)
        stack.extend(getattr(c, "controls", None) or [])
    return out


def _texts(control) -> str:
    """控制項樹中的所有文字（測試用）。"""
    parts = []
    for c in _walk(control):
        for attr in ("value", "label", "tooltip"):
            v = getattr(c, attr, None)
            if isinstance(v, str):
                parts.append(v)
        if isinstance(c, ft.Button) and isinstance(c.content, str):
            parts.append(c.content)
    return "\n".join(parts)


# ------------------------------------------------------------------ KPI
def test_cop_kpi_partial_and_out_of_range_labels_are_shown():
    from Flet_ui.ui.views.engineering.tab_overview import OverviewTab

    k = OverviewTab._cop_kpi("主機 COP（COP_unit）", {"value": 3.1, "status": "partial"}, "來源：C05", "超出適用範圍（探索情境）")
    text = _texts(k)
    assert "部分邊界" in text and "超出適用範圍" in text and "3.1" in text


def test_missing_cop_is_unknown_not_zero():
    from Flet_ui.ui.views.engineering.tab_overview import OverviewTab

    absent = _texts(OverviewTab._cop_kpi("系統 COP（COP_system）", None, "來源", ""))
    undefined = _texts(OverviewTab._cop_kpi("系統 COP（COP_system）", {"value": None, "status": "undefined"}, "來源", ""))
    for text in (absent, undefined):
        assert "未知" in text and "無法定義" in text


def test_overview_shows_six_kpi_labels_and_dual_cop_only_when_present(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    view.select("overview")
    root = view.tabs["overview"].root
    text = _texts(root)
    for label in ("冷凍能力 Q_e", "冷凝排熱 Q_c", "壓縮機電功率 P_el", "主機 COP（COP_unit）", "系統 COP（COP_system）"):
        assert label in text, label
    cops = s.case_results("C05")["C05-WQ"]["result"]["cops"]
    assert ("雙效 COP（COP_dual）" in text) == any(c["boundary"] == "雙效" for c in cops)
    if any(c.get("status") != "complete" for c in cops):
        assert "部分邊界" in text
    assert "分子僅乾盤管顯熱" in text
    assert "運轉情境（僅本頁）" in text


def test_stale_result_hides_old_kpi_values(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    s.set_parameter("P.EVAP.UA", 1700.0, "測試變更")
    view.select("overview")
    text = _texts(view.tabs["overview"].root)
    assert "C05 目前沒有有效結果" in text
    assert "冷凍能力 Q_e" not in text and "主機 COP（COP_unit）" not in text


# ------------------------------------------------------------------ 總覽按鈕與案例管理
def test_overview_has_no_second_calculation_button(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    view.select("overview")
    labels = [c.content for c in _walk(view.tabs["overview"].root) if isinstance(c, ft.Button) and isinstance(c.content, str)]
    assert not [x for x in labels if "計算" in x], labels
    # 結果失效時，總覽改以文字指向頁首按鈕（不再放第二個主要計算按鈕）
    s.set_parameter("P.EVAP.UA", 1700.0, "測試變更")
    view.select("overview")
    stale_labels = [c.content for c in _walk(view.tabs["overview"].root) if isinstance(c, ft.Button) and isinstance(c.content, str)]
    assert not [x for x in stale_labels if "計算" in x], stale_labels
    assert "頁首" in _texts(view.tabs["overview"].root)


class _FakeFlow:
    def __init__(self):
        self.calls = []

    def new_case(self):
        self.calls.append("new_case")

    def load_case(self):
        self.calls.append("load_case")

    def save(self, then=None):
        self.calls.append("save")

    def save_as(self):
        self.calls.append("save_as")


def test_case_management_goes_through_ctx_flow(make_session):
    import inspect

    from Flet_ui.ui.views.engineering import tab_overview

    s = make_session()
    view = _view(s)
    view.request_run(None)
    view.select("overview")
    tab = view.tabs["overview"]
    fake = _FakeFlow()
    tab.ctx.flow = fake
    buttons = [c for part in tab._case_management() for c in _walk(part) if isinstance(c, ft.Button)]
    assert len(buttons) == 4
    for b in buttons:
        b.on_click(None)
    assert {"new_case", "load_case", "save", "save_as"} <= set(fake.calls)
    src = inspect.getsource(tab_overview)
    assert "session.save" not in src and "session.load" not in src and "session.new_case" not in src
    assert "new_key" not in src and "load_key" not in src


# ------------------------------------------------------------------ 匯出過期顯示原因
def test_export_refused_with_reason_when_results_stale(make_session):
    s = make_session()
    runner = ImmediateRunner()
    view = _view(s, runner)
    view.request_run(None)
    s.set_parameter("P.EVAP.UA", 1700.0, "測試變更")
    view.select("analysis")
    ana = view.tabs["analysis"]
    ana.section = "report"
    ana.touch()
    alerts: list[str] = []
    ana.ctx.alert = alerts.append
    before = runner.submitted
    ana._export(None)
    assert runner.submitted == before  # 不送出匯出
    assert alerts and "需重新計算" in alerts[0] and "下一步" in alerts[0]


# ------------------------------------------------------------------ 圖表寬度
def test_figure_width_fits_narrow_content_area(make_session):
    from Flet_ui.ui.views.engineering.widgets import fit_width

    s = make_session()
    view = _view(s)
    view.request_run(None)
    view.select("overview")
    ctx = view.tabs["overview"].ctx
    ctx.viewport.width = 500
    assert 200 <= fit_width(ctx, 620) <= 500
    ctx.viewport.width = 0  # 尚未回報：用設計寬度
    assert fit_width(ctx, 620) == 620
