"""工程建模與驗證頁：單一側欄入口、八個分頁、共用案例、結果失效、背景結果防覆蓋、按需載入、一致性與重現。"""

from __future__ import annotations

import copy
import re

import pytest

from application.engineering.cases import CASE_DEPENDENCIES, CASE_IDS
from application.engineering.session import STALE, VALID
from tests.engineering.conftest import ImmediateRunner

STALE_TEXT = "失效結果不顯示"


def _view(session, runner=None):
    from Flet_ui.ui.views.engineering import EngineeringWorkspaceView

    return EngineeringWorkspaceView(session, runner=runner or ImmediateRunner())


# 獨立的科學記號數字（不含雜湊、路徑、識別碼裡的片段）
EXPONENT = re.compile(r"(?<![\w.#/-])[-+]?\d+(?:\.\d+)?e[-+]?\d+(?!\w)")


def _texts(control) -> str:
    """收集控制項樹中的文字（測試用）。"""
    out = []

    def walk(c):
        for attr in ("value", "label", "text", "tooltip"):
            v = getattr(c, attr, None)
            if isinstance(v, str):
                out.append(v)
        content = getattr(c, "content", None)
        if isinstance(content, str):
            out.append(content)
        elif content is not None and hasattr(content, "__dict__"):
            walk(content)
        for child in getattr(c, "controls", None) or []:
            walk(child)

    walk(control)
    return "\n".join(out)


# ------------------------------------------------------------------ 側欄與分頁
def test_sidebar_has_one_entry_per_phase_and_keeps_existing_routes():
    from Flet_ui.ui.navigation import ROUTES

    # 主分支（7ee1b10）既有的 17 個入口全部保留；第一、二階段各只有一個側欄入口；PR17 的即時動畫示範維持原入口
    main_routes = ["home", "state_library", "thermo_properties", "compressor", "evaporator", "condenser", "refrigeration_cycle",
                   "saturation", "superheat_subcooling", "batch", "psychrometrics", "air_loads", "air_processes", "ph_chart", "ts_chart",
                   "psychrometric_chart", "unit_converter"]
    keys = [r.key for r in ROUTES]
    assert [k for k in keys if k not in main_routes] == ["heat_pump_simulation", "engineering_phase1", "engineering_phase2", "piping_design"]
    assert set(main_routes) <= set(keys)
    phase1 = [r for r in ROUTES if r.section == "工程模型"]
    assert [(r.key, r.label) for r in phase1] == [("engineering_phase1", "工程建模與驗證"), ("engineering_phase2", "動態模擬與性能改善"),
                                                 ("piping_design", "冷凍循環與冷媒管路設計")]
    # 「動態」只有一個入口：PR17 的示範頁不以動態模擬為名，避免兩個入口看起來是同一件事
    assert [r.key for r in ROUTES if "動態" in r.label or "第二階段" in r.label] == ["engineering_phase2"]


def test_nine_tabs_in_spec_order():
    from Flet_ui.ui.views.engineering import TAB_CLASSES

    assert [c.title for c in TAB_CLASSES] == ["系統總覽", "試算", "設備參數", "設備模型", "管路設計", "冷媒存量", "穩態求解", "計算驗證", "研究分析"]


def test_lazy_tabs_only_first_built_on_entry(make_session):
    view = _view(make_session())
    assert list(view.tabs) == ["overview"]
    assert view.tabs["overview"].render_count == 1


def test_every_tab_and_subsection_renders_with_results(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    assert s.all_valid and "完成 8 個案例" in view.message.value
    for key in ("overview", "whatif", "parameters", "equipment", "piping", "charge", "steady", "verification", "analysis"):
        view.select(key)
        tab = view.tabs[key]
        assert tab.root.controls, key
        assert STALE_TEXT not in _texts(tab.root), key
        assert not EXPONENT.findall(_texts(tab.root)), (key, EXPONENT.findall(_texts(tab.root))[:5])  # 畫面不出現 1e-06 這類寫法
    eq = view.tabs["equipment"]
    for device in ("cycle", "compressor", "evaporator", "condenser", "expansion", "pump", "fcu"):
        eq.device = device
        eq.touch()
        assert eq.root.controls
        assert not EXPONENT.findall(_texts(eq.root)), (device, EXPONENT.findall(_texts(eq.root))[:5])
    ver = view.tabs["verification"]
    for section in ("formulas", "trace", "matrix", "errors"):
        ver.section = section
        ver.touch()
        assert len(ver.root.controls) >= 2, section
        assert not EXPONENT.findall(_texts(ver.root)), (section, EXPONENT.findall(_texts(ver.root))[:5])
    ana = view.tabs["analysis"]
    for section in ("sensitivity", "matching", "tank", "history", "report"):
        ana.section = section
        ana.touch()
        assert len(ana.root.controls) >= 3, section


# ------------------------------------------------------------------ 共用案例與切換
def test_tabs_share_one_session_and_switching_keeps_state_without_rerun(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    calls = list(s.run_calls)
    for key in ("equipment", "verification", "steady"):
        view.select(key)
    assert {id(t.ctx.session) for t in view.tabs.values()} == {id(s)}
    view.select("equipment")
    view.tabs["equipment"].device = "pump"
    view.tabs["equipment"].touch()
    view.select("verification")
    view.tabs["verification"].section = "matrix"
    view.tabs["verification"].touch()
    renders = {k: t.render_count for k, t in view.tabs.items()}
    outcomes = dict(s.outcomes)
    for key in ("overview", "steady", "equipment", "verification", "piping", "equipment"):
        view.select(key)
    assert view.tabs["equipment"].device == "pump" and view.tabs["verification"].section == "matrix"
    assert s.outcomes == outcomes and s.run_calls == calls  # 切換分頁不重算
    for key in ("steady", "equipment", "verification"):
        assert view.tabs[key].render_count == renders[key]  # 狀態未變不重建


def test_rebuilt_tab_uses_new_root_and_unchanged_tab_keeps_it(make_session):
    """狀態改變後重建的分頁換新根控制項（不改已卸載的舊控制項，避免網頁用戶端重新掛載時空白）。"""
    s = make_session()
    view = _view(s)
    view.request_run(None)
    view.select("piping")
    old = view.tabs["piping"].root
    view.select("overview")
    view.select("piping")
    assert view.tabs["piping"].root is old  # 狀態未變：同一物件、不重建
    view.select("equipment")
    s.set_parameter("P.CYC.SH_DEMO", 6.0, "情境")  # 在其他分頁修改，piping（C03）此時未掛載
    view.select("piping")
    new = view.tabs["piping"].root
    assert new is not old and view.body.content is new
    assert STALE_TEXT in _texts(new)


def test_parameter_edit_in_one_tab_invalidates_results_shown_in_others(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    view.select("steady")
    assert "COP（依邊界）" in _texts(view.tabs["steady"].root)
    assert s.affected_by("P.EVAP.UA", presence_change=False) == ["C02", "C05", "C06", "C07"]  # 預覽：數值修改
    assert s.affected_by("P.EVAP.UA") == ["C02", "C05", "C06", "C07", "C08"]  # 預覽：保守（含改為未知）
    affected = s.set_parameter("P.EVAP.UA", 1700.0, "研究情境")
    assert affected == ["C02", "C05", "C06", "C07"]  # C08 只讀取「是否已知」，數值改變不使其失效
    assert s.stale_cases() == affected
    view.select("steady")
    shown = _texts(view.tabs["steady"].root)
    assert "參數已變更，需重新計算" in shown and STALE_TEXT in shown and "COP（依邊界）" not in shown  # 失效結果不顯示為有效
    view.select("piping")
    assert STALE_TEXT not in _texts(view.tabs["piping"].root)  # 未受影響的分頁保持有效
    assert s.plan() == ("C02", "C05", "C06", "C07")
    s.set_parameter("P.EVAP.UA", None, "改為未知")  # 已知 → 未知：讀取未知清單的 C08 也失效
    assert "C08" in s.stale_cases()


def test_dependency_tracking_matches_case_dependencies(make_session):
    s = make_session()
    s.run()
    c03_param = s.cases["C03"]["parameters"][0]["parameter_id"]
    assert s.affected_by(c03_param) == ["C03", "C04"]
    # 每個案例都記錄了讀取的參數，且下游依賴與 runner 一致
    for cid in CASE_IDS:
        assert s.outcomes[cid].accessed_parameters, cid
        assert s.outcomes[cid].dependency_fingerprint
    assert CASE_DEPENDENCIES["C04"] == ("C01", "C03") and CASE_DEPENDENCIES["C07"] == ("C01", "C05")
    # 未被任何案例讀取的參數改變：不使任何結果失效
    unused = next(p["parameter_id"] for p in s.params["parameters"]
                  if not any(p["parameter_id"] in o.accessed_parameters for o in s.outcomes.values()))
    s.set_parameter(unused, 1.0, "無關參數")
    assert s.all_valid


def test_incremental_rerun_matches_full_rerun(make_session, service):
    s = make_session(real=True)
    s.run(case_ids=("C01", "C03", "C04"))
    pid = s.cases["C03"]["parameters"][0]["parameter_id"]
    s.set_parameter(pid, 4.0, "管長情境")
    assert s.plan(("C04",)) == ("C03", "C04")
    s.run(case_ids=("C04",))
    assert s.run_calls[-1] == ("C03", "C04")  # 只重算受影響案例
    fresh = service.run_cases(copy.deepcopy(s.params), copy.deepcopy(s.cases), ("C01", "C03", "C04"))
    from application.engineering.runner import to_jsonable
    from application.engineering.session import _compare, _flatten

    for cid in ("C03", "C04"):
        assert s.case_validity(cid) == VALID
        assert s.outcomes[cid].dependency_fingerprint == fresh[cid].dependency_fingerprint
        assert _compare(_flatten(to_jsonable(s.outcomes[cid].results)), _flatten(to_jsonable(fresh[cid].results)), 1e-9) == []


# ------------------------------------------------------------------ 背景結果防覆蓋
def test_background_result_of_old_workspace_is_discarded(make_session):
    s = make_session()
    job = s.begin_run()
    fresh = s.execute(job)
    s.new_case("other", "另一案例")  # 計算期間切換工作案例
    result = s.commit(job, fresh)
    assert not result.accepted and "丟棄" in result.reason and s.outcomes == {}


def test_older_run_cannot_overwrite_newer_run(make_session):
    s = make_session()
    old = s.begin_run()
    old_fresh = s.execute(old)
    s.commit(old, None, RuntimeError("中斷"))  # 舊工作結束（失敗）
    new = s.begin_run()
    new_fresh = s.execute(new)
    assert s.commit(new, new_fresh).accepted
    assert not s.commit(old, old_fresh).accepted  # 遲到的舊結果被丟棄


def test_edit_during_run_marks_committed_results_stale(make_session):
    s = make_session()
    job = s.begin_run()
    fresh = s.execute(job)
    s.set_parameter("P.EVAP.UA", 1700.0, "執行中修改")
    assert s.commit(job, fresh).accepted
    assert s.case_validity("C05") == STALE and s.case_validity("C03") == VALID


def test_second_run_rejected_while_running(make_session):
    s = make_session()
    s.begin_run()
    with pytest.raises(RuntimeError):
        s.begin_run()


def test_view_reports_discarded_result(make_session):
    class DeferredRunner(ImmediateRunner):
        def __init__(self):
            super().__init__()
            self.pending = []

        def submit(self, work, on_done):
            self.pending.append((work, on_done))

    s = make_session()
    runner = DeferredRunner()
    view = _view(s, runner)
    view.request_run(None)
    s.new_case("x2", "切換")
    from Flet_ui.ui.calculation_runner import run_work

    work, done = runner.pending.pop(0)
    done(run_work(work))
    assert "已丟棄過期的計算結果" in view.message.value and s.outcomes == {}


# ------------------------------------------------------------------ 按需載入與快取
def test_figures_are_generated_on_demand_and_cached(make_session, service):
    calls = []

    def figure_fn(name, outcomes):
        calls.append(name)
        return b"\x89PNG-fake"

    s = make_session(figure_fn=figure_fn, figure_deps={"C05_cop": ("C05",), "C01_ph": ("C01",), "C01_ts": ("C01",)})
    view = _view(s)
    view.request_run(None)
    assert calls == []  # 總覽不產生圖
    view.select("steady")
    assert calls == ["C05_cop"]
    for key in ("overview", "steady", "analysis", "steady"):
        view.select(key)
    view.tabs["steady"].touch()  # 重建分頁：圖從快取取得
    assert calls == ["C05_cop"]
    s.set_parameter("P.EVAP.UA", 1700.0, "x")
    s.run_fn = lambda p, c, ids, prev, prog, canc: service.run_cases(p, c, ids, prev, progress=prog, cancelled=canc)
    view.request_run(("C05",))
    view.select("steady")
    assert calls == ["C05_cop", "C05_cop"]  # 結果改變才重新產生
    assert s.cache_stats["hits"] >= 1


def test_large_trace_and_tables_are_paged(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    view.select("verification")
    ver = view.tabs["verification"]
    ver.section = "trace"
    ver.touch()
    tv = ver.trace_viewer
    tv.case_id, tv.group_id = "C08", "__all__"
    tv.refresh(update=False)
    assert len(s.outcomes["C08"].trace.steps) > 30 and tv.built_steps == 30
    from Flet_ui.ui.views.engineering.widgets import PagedTable

    big = PagedTable(["a"], [[str(i)] for i in range(1000)], page_size=40)
    assert big.built_rows == 40 and big.page_count == 25


# ------------------------------------------------------------------ 一致性、匯出、重現
def test_screen_report_and_session_use_the_same_results(make_session):
    captured = {}

    def export_fn(params, cases, outcomes, rows, manual, progress, row_fingerprint, **_kw):
        captured.update(outcomes=outcomes, rows=rows)
        return {"run_dir": "x", "reports": {}, "figures": {}, "warnings": []}

    s = make_session(export_fn=export_fn)
    view = _view(s)
    view.request_run(None)
    view.select("analysis")
    ana = view.tabs["analysis"]
    ana.section = "report"
    ana.touch()
    ana._export(None)
    assert all(captured["outcomes"][c] is s.outcomes[c] for c in CASE_IDS)
    assert captured["rows"] == s.verification
    view.select("steady")
    cop = next(c for c in s.case_results("C05")["C05-WQ"]["result"]["cops"] if c["boundary"] == "主機")
    assert f"{cop['value']:.4g}" in _texts(view.tabs["steady"].root)
    assert s.case_results("C05")["C05-WQ"]["result"]["values"]["Te_k"] == s.outcomes["C05"].results["C05-WQ"]["result"].values["Te_k"]


def test_export_refused_when_any_result_stale(make_session):
    s = make_session()
    s.run()
    s.set_parameter("P.EVAP.UA", 1700.0, "x")
    with pytest.raises(ValueError, match="需重新計算"):
        s.export()


def test_save_reload_recompute_reproduces_results(make_session):
    s = make_session(real=True)
    s.run(case_ids=("C01", "C02", "C08"))
    s.save("repro", "重現測試")
    other = make_session(real=True)
    other.store = s.store
    assert other.load("repro")
    assert other.reproduction_check()["C01"] == "尚未重算"
    other.run(case_ids=("C01", "C02", "C08"))
    check = other.reproduction_check()
    assert check["C01"] == check["C02"] == check["C08"] == "一致", check
    assert check["C05"] == "存檔時無結果"


def test_dependency_tracking_is_sound_for_unread_parameters(service, inputs):
    """改變案例沒有讀取的參數，從頭重算的結果必須完全相同（依賴追蹤沒有漏記）。"""
    from application.engineering.runner import to_jsonable
    from application.engineering.session import _compare, _flatten

    params, cases = copy.deepcopy(inputs[0]), copy.deepcopy(inputs[1])
    base = service.run_cases(params, cases, ("C01", "C02"))
    for cid in ("C01", "C02"):
        read = set(base[cid].accessed_parameters) | set(base[cid].presence_parameters)
        unread = [p for p in params["parameters"] if p["parameter_id"] not in read and p["si_value"] is not None][:5]
        assert unread, cid
        changed = copy.deepcopy(params)
        for p in changed["parameters"]:
            if any(p["parameter_id"] == u["parameter_id"] for u in unread):
                if p.get("lower") is not None and p.get("upper") is not None:
                    mid = (p["lower"] + p["upper"]) / 2
                    p["si_value"] = mid if mid != p["si_value"] else p["lower"]
                else:
                    p["si_value"] = p["si_value"] * 1.37 + 0.11
        again = service.run_cases(changed, cases, (cid,), {k: v for k, v in base.items() if k != cid})
        assert _compare(_flatten(to_jsonable(base[cid].results)), _flatten(to_jsonable(again[cid].results)), 1e-9) == [], cid
        assert again[cid].dependency_fingerprint == base[cid].dependency_fingerprint, cid
        # 改變一個有讀取的參數：指紋必定改變
        touched = copy.deepcopy(params)
        pid = base[cid].accessed_parameters[0]
        for p in touched["parameters"]:
            if p["parameter_id"] == pid and p["si_value"] is not None:
                p["si_value"] = p["si_value"] * 1.0001 + 1e-6
        from application.engineering.cases import dependency_fingerprint

        if any(p["parameter_id"] == pid and p["si_value"] is not None for p in touched["parameters"]):
            assert dependency_fingerprint(touched, cases[cid], base[cid].accessed_parameters, {}, base[cid].presence_parameters) != \
                dependency_fingerprint(params, cases[cid], base[cid].accessed_parameters, {}, base[cid].presence_parameters)


# ------------------------------------------------------------------ 第二輪審查修正的回歸測試
def test_switching_case_during_run_blocks_overlapping_runs_until_old_job_reports(make_session):
    s = make_session()
    job = s.begin_run()
    s.new_case("other", "另一案例")  # 舊執行仍在背景：不可同時再開一個計算
    with pytest.raises(RuntimeError, match="收尾"):
        s.begin_run()
    assert job.cancelled
    result = s.commit(job, s.execute(job))
    assert not result.accepted and not s.running
    s.begin_run()  # 舊工作回報後即可計算新案例


def test_load_rejects_incomplete_documents(make_session):
    s = make_session()
    s.save("good", "好")
    doc = s.store.read(s.store_name("good"))
    s.store.write(s.store_name("broken"), {**doc, "cases": {"C01": {"case_id": "C01"}}})
    with pytest.raises(ValueError, match="不完整|schema"):
        s.load("broken")
    s.store.write(s.store_name("nocases"), {k: v for k, v in doc.items() if k != "cases"})
    with pytest.raises(ValueError, match="缺少"):
        s.load("nocases")


def test_reference_comparison_treats_nan_as_equal_and_detects_changes():
    from application.engineering.session import _compare

    nan = float("nan")
    assert _compare({"a": nan, "b": 1.0}, {"a": nan, "b": 1.0}, 1e-6) == []
    assert _compare({"a": 1.0}, {"a": 1.01}, 1e-6) == ["a"]
    assert _compare({"a": "Te = 3.80 °C"}, {"a": "Te = 3.90 °C"}, 1e-6) == ["a"]


def test_verification_reference_rows_follow_the_case_fluid(monkeypatch):
    """V01 參考列依案例冷媒產生並各自快取：切換到其他冷媒的案例不會沿用舊冷媒的列。"""
    from Flet_ui.engineering import composition

    calls = []
    monkeypatch.setattr(composition, "build_service", lambda: type("S", (), {"state_service": object()})())
    monkeypatch.setattr(composition, "reference_state_rows", lambda _svc, fluid, _table=None: calls.append(fluid) or [fluid])
    monkeypatch.setattr(composition, "build_verification", lambda outcomes, reference: list(reference))
    session = composition.build_session(store=None)
    r410a = {"C01": {"settings": {"fluid": "R410A"}}}
    r32 = {"C01": {"settings": {"fluid": "R32"}}}
    assert session.verify_fn({}, r410a) == ["R410A"]
    assert session.verify_fn({}, r410a) == ["R410A"] and calls == ["R410A"]  # 同冷媒只算一次
    assert session.verify_fn({}, r32) == ["R32"] and calls == ["R410A", "R32"]


# ------------------------------------------------------------------ 任務區導覽、主按鈕與收合區塊
def test_areas_cover_every_tab_exactly_once():
    from Flet_ui.ui.views.engineering import AREAS, TAB_KEYS

    members = [t for _area, _label, tabs in AREAS for t in tabs]
    assert sorted(members) == sorted(TAB_KEYS) and len(members) == len(set(members))


def test_select_switches_area_and_area_button_returns_to_last_page(make_session):
    view = _view(make_session())
    view.select("steady")
    view.select("overview")
    view.select_area("system")  # 回到系統細節區上次看的分頁
    assert view.current == "steady" and view.tab_bar.visible  # 區內多頁：顯示子分頁列
    view.select_area("verify")
    assert view.current == "verification" and not view.tab_bar.visible  # 區內只有一頁


def test_main_button_text_and_state_follow_the_plan(make_session):
    from application.engineering.glossary import BUTTONS

    s = make_session()
    view = _view(s)
    plan = s.plan()
    assert view.run_button.content == f"{BUTTONS['run_all']}（{len(plan)}）" and not view.run_button.disabled
    view.request_run(None)
    assert view.run_button.content == "結果為最新" and view.run_button.disabled


def test_main_button_hidden_and_cancel_shown_while_running(make_session):
    class DeferredRunner(ImmediateRunner):
        def __init__(self):
            super().__init__()
            self.pending = []

        def submit(self, work, on_done):
            self.pending.append((work, on_done))

    s = make_session()
    view = _view(s, DeferredRunner())
    view.request_run(None)
    assert s.running and not view.run_button.visible and view.cancel_button.visible
    assert view.more_menu.visible  # 計算中仍可切換案例（舊結果會被丟棄）


def test_perform_calculation_runs_pending_cases_like_the_main_button(make_session):
    s = make_session()
    view = _view(s)
    view.perform_calculation(None)
    assert s.all_valid and s.run_calls


def test_workspace_owns_its_header():
    from Flet_ui.ui.views.engineering import EngineeringWorkspaceView

    assert EngineeringWorkspaceView.owns_header is True


def test_collapsible_defaults_closed_and_keeps_state_across_rebuilds():
    import flet as ft

    from Flet_ui.ui.views.engineering.collapsible import Collapsible

    open_sections: set[str] = set()
    c = Collapsible("說明", ft.Text("內容"), section_key="demo", open_sections=open_sections)
    assert c._body.visible is False and "demo" not in open_sections
    c._toggle(None)
    assert c._body.visible and "demo" in open_sections
    rebuilt = Collapsible("說明", ft.Text("內容"), section_key="demo", open_sections=open_sections)
    assert rebuilt._body.visible  # 重建後保留展開狀態
    rebuilt._toggle(None)
    assert not rebuilt._body.visible and "demo" not in open_sections


def test_overview_is_result_first_and_collapses_secondary_sections(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    view.select("overview")
    root = view.tabs["overview"].root
    assert "運轉結果（所選運轉情境）" in _texts(root) and "模型適用性與資料完整性" in _texts(root)
    assert "調整參數（直達試算）" in _texts(root) and "開始人工核對" in _texts(root)
    secondary = [c for c in root.controls if getattr(c, "content", None) is not None and hasattr(c.content, "section_key")]
    assert secondary and all(not c.content._body.visible for c in secondary)  # 其他區塊預設收合


def test_wrapping_rows_have_no_expanding_children(make_session):
    """Flet 的自動換行 Row 內放 expand 子控制項會整塊畫成灰色錯誤框；控制項樹測試抓不到畫面，改檢查結構。"""
    import flet as ft

    view = _view(make_session())
    view.request_run(None)
    bad = []

    def walk(c, path):
        if isinstance(c, ft.Row) and c.wrap:
            bad.extend(f"{path}>{type(x).__name__}" for x in c.controls if getattr(x, "expand", None))
        content = getattr(c, "content", None)
        if content is not None and not isinstance(content, str):
            walk(content, f"{path}>{type(content).__name__}")
        for child in getattr(c, "controls", None) or []:
            walk(child, f"{path}>{type(child).__name__}")

    for key in view_keys():
        view.select(key)
        walk(view, key)
    assert bad == []


def view_keys():
    from Flet_ui.ui.views.engineering import TAB_KEYS

    return TAB_KEYS


# ------------------------------------------------------------------ 參數試算
def _whatif(view, pid: str = "P.CYC.SH_DEMO", value: str = "6.0", reason: str = "情境試算"):
    view.select("whatif")
    tab = view.tabs["whatif"]
    tab.select_parameter(pid)
    tab.draft_value, tab.draft_reason = value, reason
    return tab


def test_whatif_apply_changes_once_and_marks_research_assumption(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    tab = _whatif(view)
    before = len(s.edits)
    tab._apply_only(None)
    assert len(s.edits) == before + 1 and s.edits[-1]["parameter_id"] == "P.CYC.SH_DEMO"
    row = next(p for p in s.all_parameters() if p["parameter_id"] == "P.CYC.SH_DEMO")
    assert row["si_value"] == 6.0 and row["source_type"] == "E"  # 來源改為研究假設
    assert tab.feedback_ok and "已套用" in tab.feedback and "沒有有效結果受影響" not in tab.feedback


def test_whatif_apply_and_run_recomputes_the_planner_scope(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    requested = []
    view.ctx.request_run = lambda ids, **_kw: requested.append(tuple(ids))  # 只記錄要求，不實際計算
    tab = _whatif(view)
    tab._apply_run(None)
    assert len(s.edits) == 1
    assert requested == [tuple(s.plan())] and "C05" in requested[0]  # 依相依規劃器，不寫死只算 C05


def test_whatif_empty_reason_and_bad_number_are_not_applied_and_shown_in_place(make_session):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    tab = _whatif(view, reason="   ")
    tab._apply_run(None)
    assert s.edits == [] and not tab.feedback_ok and "修改失敗" in _texts(tab.root)
    tab = _whatif(view, value="abc")
    tab._apply_run(None)
    assert s.edits == [] and "修改失敗" in _texts(tab.root)
    tab = _whatif(view, value="nan")
    tab._apply_only(None)
    assert s.edits == [] and not tab.feedback_ok


def test_whatif_diff_shows_pending_instead_of_old_values_when_stale(make_session):
    from Flet_ui.ui.views.engineering.whatif_rows import PENDING, diff_rows

    s = make_session()
    view = _view(s)
    view.request_run(None)
    s.set_parameter("P.EVAP.UA", 1700.0, "研究情境")  # C05 失效
    cmp = s.comparison()
    summary = cmp.summary_rows("C05-WQ")
    assert cmp.status == "pending" and any(r["level"] == "pending" for r in summary)
    for r, row in zip(summary, diff_rows(cmp, "C05-WQ")):
        if r["level"] == "pending":
            assert row[2] == PENDING
    view.select("whatif")
    assert PENDING in _texts(view.tabs["whatif"].root)


def test_parameter_table_click_jumps_to_whatif_and_selects(make_session):
    from application.engineering.param_tools import parameter_rows_for_search

    s = make_session()
    view = _view(s)
    view.request_run(None)
    view.select("parameters")
    params = view.tabs["parameters"]
    first = parameter_rows_for_search(s)[0].parameter_id
    params.editor.table.on_select(0)  # 等同點選第一列：只顯示詳情，不跳頁、不切到試算
    assert view.current == "parameters" and params.editor.selected == first
    assert "點選一列只顯示詳情" in _texts(view.tabs["parameters"].root)


def test_kelvin_parameters_show_celsius_only_for_absolute_temperature(inputs):
    from Flet_ui.ui.views.engineering.presentation import is_absolute_temperature, to_display, to_display_value, to_si

    rows = list(inputs[0]["parameters"]) + [p for case in inputs[1].values() for p in case.get("parameters", [])]
    kelvin = [p for p in rows if p.get("si_unit") == "K"]
    assert kelvin
    for p in kelvin:
        sym = p["symbol"]
        assert is_absolute_temperature(p) == sym.startswith("T"), sym
        if sym.startswith(("SH", "SC", "LMTD")):
            assert to_display(p)[1] == "K", sym
    t = next(p for p in kelvin if p["symbol"].startswith("T"))
    assert to_si(t, 5.0) == pytest.approx(278.15)
    value, unit = to_display({**t, "si_value": 278.15})
    assert value == pytest.approx(5.0) and unit == "°C"
    assert to_display_value(t, 278.15) == pytest.approx(5.0)  # 範圍端點同樣換算
    delta = next(p for p in kelvin if p["symbol"].startswith("SH"))
    assert to_si(delta, 5.0) == 5.0 and to_display({**delta, "si_value": 5.0}) == (5.0, "K")
    assert to_si(t, None) is None  # 空白 = 未知


def test_whatif_full_comparison_button_opens_analysis_compare_section(make_session):
    from application.engineering.glossary import BUTTONS

    s = make_session()
    view = _view(s)
    view.request_run(None)
    _whatif(view)
    assert BUTTONS["compare_full"] in _texts(view.tabs["whatif"].root)
    view.ctx.open_section("analysis", "compare")  # 與「完整比較與解讀」按鈕相同的呼叫
    assert view.current == "analysis" and view.tabs["analysis"].section == "compare"
    assert view.tabs["analysis"].root.controls


def test_whatif_blank_value_is_rejected_unless_unknown_is_ticked(make_session):
    """忘了填新值就按套用，不可把參數靜靜改成未知。"""
    s = make_session()
    view = _view(s)
    view.request_run(None)
    tab = view.tab("whatif")
    tab.select_parameter("P.CYC.SH_DEMO")
    view.select("whatif")
    tab.draft_value, tab.draft_reason = "", "情境試算"
    tab._apply(run=True)
    assert s.edits == [] and not tab.feedback_ok and "請輸入新值" in tab.feedback
    tab.draft_unknown, tab.draft_reason = True, "情境試算"
    tab._apply(run=False)
    assert tab.feedback_ok and tab._find("P.CYC.SH_DEMO")["si_value"] is None and not tab.draft_unknown


# ------------------------------------------------------------------ Codex 審查發現的回歸測試
def _whatif_case(make_session, pid="P.CYC.SH_DEMO"):
    s = make_session()
    view = _view(s)
    view.request_run(None)
    tab = view.tab("whatif")
    tab.select_parameter(pid)
    view.select("whatif")
    return s, view, tab


@pytest.mark.parametrize("switch", ["new", "load"])
def test_whatif_draft_is_cleared_when_the_case_changes(make_session, switch):
    """案例 A 的選取與草稿不可套用到案例 B。"""
    s, view, tab = _whatif_case(make_session)
    s.save("other", "另一案例")
    tab.draft_value, tab.draft_reason, tab.feedback = "9", "A 的理由", "A 的訊息"
    view.select("overview")
    s.new_case("fresh", "新案例") if switch == "new" else s.load("other")
    view.select("whatif")
    assert view.tabs["whatif"] is not tab  # 切換案例後分頁整個重建
    tab = view.tabs["whatif"]
    assert (tab.selected, tab.draft_value, tab.draft_reason, tab.feedback) == (None, "", "", "")
    tab._apply(run=False)
    assert s.edits == []


def test_collapsible_titles_do_not_swallow_clicks(make_session):
    import flet as ft

    view = _view(make_session())
    titles = []

    def walk(c):
        if isinstance(c, (ft.TextButton, ft.Button)):
            content = getattr(c, "content", None)
            stack = [content]
            while stack:
                x = stack.pop()
                if isinstance(x, ft.Text):
                    titles.append(x)
                elif x is not None and not isinstance(x, str):
                    stack += list(getattr(x, "controls", None) or []) + [getattr(x, "content", None)]
        content = getattr(c, "content", None)
        if content is not None and not isinstance(content, str):
            walk(content)
        for child in getattr(c, "controls", None) or []:
            walk(child)

    walk(view)
    assert titles and not [t.value for t in titles if t.selectable]


def test_whatif_diff_rows_show_units(make_session):
    from Flet_ui.ui.views.engineering.whatif_rows import diff_rows

    s, view, tab = _whatif_case(make_session, "P.EVAP.UA")
    tab.draft_value, tab.draft_reason = "1700", "情境試算"
    tab._apply(run=True)
    cmp = s.comparison()
    labels = [row[0] for row in diff_rows(cmp, "C05-WQ")]
    with_unit = [r for r in cmp.summary_rows("C05-WQ") if r.get("unit") not in (None, "", "—", "1")]
    assert with_unit
    for r in with_unit:
        assert f"{r['label']}（{r['unit']}）" in labels


def test_whatif_feedback_does_not_claim_a_run_that_did_not_start(make_session):
    s, view, tab = _whatif_case(make_session)
    job = s.begin_run(("C05",), force=True)  # 已有計算進行中
    tab.draft_value, tab.draft_reason = "6", "情境試算"
    tab._apply(run=True)
    assert "已送出重算" not in tab.feedback and "尚未重算" in tab.feedback and "C05" in tab.feedback
    s.commit(job, None, RuntimeError("結束"))


def test_whatif_feedback_when_c05_needs_no_rerun(make_session):
    s, view, tab = _whatif_case(make_session)
    unaffected = next(p["parameter_id"] for p in s.all_parameters()
                      if p["si_value"] is not None and "C05" not in s.affected_by(p["parameter_id"]))
    tab.select_parameter(unaffected)
    view.select("whatif")
    tab.draft_value, tab.draft_reason = "1.5", "情境試算"
    tab._apply(run=True)
    assert tab.feedback_ok, tab.feedback
    assert "已送出重算 C05" not in tab.feedback and "C05 不需重算" in tab.feedback
    assert s.case_validity("C05") == "valid"


def test_whatif_feedback_when_background_submit_fails(make_session):
    s, view, tab = _whatif_case(make_session)

    def broken(_work, _on_done):
        raise RuntimeError("無法建立背景工作")

    view.runner.submit = broken
    tab.draft_value, tab.draft_reason = "6", "情境試算"
    tab._apply(run=True)
    assert "已送出重算" not in tab.feedback and "無法送出" in tab.feedback and not tab.feedback_ok
    assert not s.running and len(s.edits) == 1
