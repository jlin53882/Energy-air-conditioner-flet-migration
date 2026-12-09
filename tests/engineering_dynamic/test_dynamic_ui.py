"""「動態模擬與性能改善」頁：單一入口、五個任務區、背景執行與取消、舊結果不顯示、快照與比較、匯出，以及架構護欄。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from application.engineering.dynamic import animation, display
from application.engineering.dynamic.session import DynamicSession
from Flet_ui.engineering.dynamic_composition import DynamicExporter
from Flet_ui.ui.calculation_runner import run_work
from infrastructure.storage.json_document_store import JsonDocumentStore

ROOT = Path(__file__).resolve().parents[2]
UI_PACKAGE = ROOT / "Flet_ui" / "ui" / "views" / "engineering_dynamic"


class ImmediateRunner:
    """同步執行器。"""

    def submit(self, work, on_done):
        on_done(run_work(work))


class DeferredRunner:
    """先收著、由測試決定何時完成。"""

    def __init__(self):
        self.pending = []

    def submit(self, work, on_done):
        self.pending.append((work, on_done))

    def finish(self):
        work, on_done = self.pending.pop(0)
        on_done(run_work(work))


# 獨立的科學記號數字（不含雜湊、路徑、識別碼裡的片段）
EXPONENT = re.compile(r"(?<![\w.#/-])[-+]?\d+(?:\.\d+)?e[-+]?\d+(?!\w)")


def _texts(control) -> str:
    out: list[str] = []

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


@pytest.fixture()
def make_view(dyn, cases, phase1_refs, inputs, services, tmp_path):
    from Flet_ui.ui.views.engineering_dynamic import DynamicWorkspaceView

    def make(runner=None):
        session = DynamicSession(dyn, cases, JsonDocumentStore(tmp_path / "store"), phase1_refs=phase1_refs)
        session.update_draft({"duration_s": 300})
        exporter = DynamicExporter(tmp_path / "out", inputs[0], inputs[1], cases, services[1])
        return DynamicWorkspaceView(session, runner=runner or ImmediateRunner(), exporter=exporter)

    return make


def test_one_sidebar_entry_and_five_areas():
    from Flet_ui.ui.navigation import ROUTE_BY_KEY
    from Flet_ui.ui.views.engineering_dynamic import AREAS

    route = ROUTE_BY_KEY["engineering_phase2"]
    assert (route.label, route.section) == ("動態模擬與性能改善", "工程模型")
    assert [title for _k, title in AREAS] == ["01 系統配置", "02 動態模擬", "03 控制策略", "04 性能改善", "05 驗證與報告"]


def test_every_area_renders_before_and_after_a_run(make_view):
    view = make_view()
    for key in ("system", "simulation", "control", "improvement", "report"):
        view.select_area(key)
        assert view.body.controls and "無法顯示" not in _texts(view), key
    view.select_area("simulation")
    assert "草稿尚未執行" in _texts(view)
    view.perform_calculation()
    shown = _texts(view)
    assert "完成：模擬 0:05:00" in shown and "系統冷房整段 COP" in shown and "部分邊界" in shown
    assert "不含未知功率項" in shown and "FCU 風機功率未知" in shown
    assert "暫停" not in shown  # 沒有真實的暫停功能就不放按鈕
    for key in ("simulation", "control", "improvement", "report", "system"):
        view.select_area(key)
        assert view.body.controls and "無法顯示" not in _texts(view), key
        assert not EXPONENT.findall(_texts(view)), (key, EXPONENT.findall(_texts(view))[:5])  # 畫面不出現 1e-06 這類寫法


def test_editing_the_draft_hides_the_old_result(make_view):
    view = make_view()
    view.perform_calculation()
    assert view.session.draft_run() is not None
    field = next(f for f in display.SCENARIO_FIELDS if f.path == "internal_sensible_w")
    view.edit_field(field, "2600")
    assert view.session.draft_run() is None and "草稿尚未執行" in _texts(view)
    view.edit_field(field, "abc")
    assert view.alert_box.visible and "需要數值" in view.alert_text.value
    assert view.session.draft["internal_sensible_w"] == 2600  # 不合法的輸入不改草稿


def test_run_buttons_follow_background_state_and_cancel_keeps_partial_result(make_view):
    runner = DeferredRunner()
    view = make_view(runner)
    view.session.update_draft({"duration_s": 3600})
    view.perform_calculation()
    assert view.running and view.cancel_button.visible and view.run_button.disabled and view.reset_button.disabled
    view.perform_calculation()  # 執行中再按一次不會排第二件工作
    assert len(runner.pending) == 1
    view.cancel()
    runner.finish()
    run = view.session.draft_run()
    assert not view.running and not view.cancel_button.visible and view.session.busy is None
    assert run.result.termination == "cancelled" and run.result.valid_duration_s < 3600
    view.select_area("simulation")
    assert "部分結果：有效模擬時間" in _texts(view)
    assert "部分結果（已取消或中止）" in view.status.value  # 狀態列不把部分結果說成最新
    view.perform_calculation()  # 取消後計算槽已釋放，可以再跑
    assert len(runner.pending) == 1


def test_progress_shows_simulated_time(make_view):
    view = make_view()
    view.session.progress = ("模擬時間", 90.0, 300.0)
    view.show_progress()
    assert view.progress_text.value.startswith("模擬時間 0:01:30 / 0:05:00") and view.progress.value == pytest.approx(0.3)


def test_reset_clears_result_but_not_snapshots(make_view):
    view = make_view()
    view.perform_calculation()
    view.save_as("基準", overwrite=False)
    view.reset()
    assert view.session.draft_run() is None and "基準" in view.session.saved


def test_snapshot_baseline_and_comparison_flow(make_view):
    view = make_view()
    view.select_area("improvement")
    view.perform_calculation()
    view.save_as("基準", overwrite=False)
    view.save_as("基準", overwrite=False)
    assert "覆寫" in view.alert_text.value
    view.set_baseline("基準")
    field = next(f for f in display.CONTROL_FIELDS if f.path == "control.strategy")
    view.edit_field(field, "vfd")
    view.perform_calculation()
    assert "還沒執行" in _texts(view)  # 基準尚未在這次開啟後執行：不拿存檔摘要來比
    view.run_saved("基準")
    shown = _texts(view)
    assert "可直接比較" in shown and "已知電能合計" in shown and "不是實機節能量" in shown


def test_exploratory_frequency_is_flagged(make_view):
    view = make_view()
    view.load_template("D08-VFD3060")
    view.select_area("control")
    assert "探索情境" in _texts(view)


def test_step_trace_and_run_export(make_view, tmp_path):
    view = make_view()
    view.perform_calculation()
    view.select_area("report")
    view.replay_step("3")
    shown = _texts(view)
    assert "第 3 步" in shown and "水桶" in shown
    view.replay_step("999")
    assert "超出範圍" in view.alert_text.value
    view.export_run()
    folder = Path(view.last_export["folder"])
    assert (folder / "summary.json").is_file() and (folder / "timeseries.csv").is_file() and (folder / "timeseries.png").is_file()
    assert view.session.draft_run().fingerprint[:12] in folder.name
    view.export_study()
    assert "需要先執行案例研究" in view.alert_text.value


def test_animation_frames_come_from_the_model_result(make_view):
    from Flet_ui.ui.heat_pump_presentation import schematic_state

    view = make_view()
    view.perform_calculation()
    run = view.session.draft_run()
    record = animation.record_at(run, 5)
    cols = run.result.columns
    assert record.cold_water_k == cols["cold_tank_k"][5] and record.evaporating_k == cols["Te_k"][5]
    assert record.compressor_power_w == cols["P_comp_el_w"][5] and record.compressor_on is True
    state = schematic_state(record)
    assert state.compressor_on and state.fans_on
    player = view.area("simulation").player
    assert player.frames == animation.frame_count(run) and not player.playing
    player.show(player.frames - 1, update=False)
    assert "0:05:00" in player.clock.value


def test_corrupt_store_is_reported_on_the_page(dyn, cases, tmp_path, inputs, services):
    from application.engineering.dynamic.session import STORE_NAME
    from Flet_ui.ui.views.engineering_dynamic import DynamicWorkspaceView

    (tmp_path / f"{STORE_NAME}.json").write_text("{bad", encoding="utf-8")
    session = DynamicSession(dyn, cases, JsonDocumentStore(tmp_path))
    view = DynamicWorkspaceView(session, runner=ImmediateRunner(), exporter=DynamicExporter(tmp_path / "o", inputs[0], inputs[1], cases, services[1]))
    assert view.alert_box.visible and "原檔未變更" in view.alert_text.value


# ------------------------------------------------------------------ 架構護欄（與第一階段工程頁相同的規則）
def _imports(path: Path) -> list[str]:
    import ast

    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    names += [("." * n.level) + (n.module or "") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    return names


def test_ui_package_does_not_import_models_or_rendering_and_stays_small():
    forbidden = ("domain.", "infrastructure", "application.engineering.runner", "CoolProp", "numpy", "scipy", "sympy", "matplotlib", "math")
    files = sorted(UI_PACKAGE.glob("*.py"))
    assert len(files) >= 8
    for path in files:
        assert not [n for n in _imports(path) if n.startswith(forbidden)], path.name
        assert len(path.read_text(encoding="utf-8").splitlines()) < 400, path.name


def test_ui_package_has_no_physical_constants_or_unit_scaling():
    pattern = re.compile(r"273\.15|4186|4\.186|9\.80?6?|3\.6e6|\bpi\b|math\.|\*\*\s*0\.5|np\.|[*/]\s*(100|1000|1e3|1e-3|60)(\.0)?\b")
    for path in sorted(UI_PACKAGE.glob("*.py")):
        code = "\n".join(line.split("#")[0] for line in path.read_text(encoding="utf-8").splitlines())
        assert not pattern.search(code), (path.name, pattern.search(code))


def test_domain_and_application_dynamic_layers_do_not_import_flet():
    for folder in (ROOT / "domain" / "engineering" / "dynamic", ROOT / "application" / "engineering" / "dynamic"):
        for path in folder.glob("*.py"):
            assert not [n for n in _imports(path) if n.startswith(("flet", "Flet_ui"))], path
