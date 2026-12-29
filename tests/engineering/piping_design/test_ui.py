"""管路設計 UI：結構護欄（無物理公式、元件拆分、不匯入模型）與實際建構（不啟動視窗）。"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from domain.engineering.piping_design.common import Metering
from domain.engineering.piping_design.results import InvalidCombination

ROOT = Path(__file__).resolve().parents[3]
UI = ROOT / "Flet_ui" / "ui" / "views" / "piping_design"
FORBIDDEN_IMPORTS = (
    "domain.engineering.piping_design.marching", "domain.engineering.piping_design.cycle",
    "domain.engineering.piping_design.properties", "domain.engineering.piping_design.oil_return",
    "domain.engineering.piping_design.study", "domain.engineering.piping_design.geometry",
    "domain.engineering.piping_design.formulas", "domain.engineering.formulas", "domain.engineering.piping",
    "domain.refrigeration", "domain.thermodynamics", "infrastructure", "CoolProp", "numpy", "scipy", "sympy",
    "matplotlib", "math",
)


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            names.add("." * node.level + (node.module or ""))
    return names


def test_ui_does_not_import_models_properties_or_rendering():
    files = sorted(UI.rglob("*.py"))
    assert len(files) >= 8
    for path in files:
        bad = {n for n in _imports(path) for f in FORBIDDEN_IMPORTS if n == f or n.startswith(f + ".")}
        assert not bad, (path.name, bad)


def test_ui_contains_no_physical_constants_or_formulas():
    pattern = re.compile(r"273\.15|4186|9\.80?6?|\bpi\b|math\.|\*\*\s*0\.5|np\.|sp\.")
    scaling = re.compile(r"[*/]\s*(100|1000|1e3|1e-3)(\.0)?\b")
    for path in sorted(UI.rglob("*.py")):
        code = "\n".join(line.split("#")[0] for line in path.read_text(encoding="utf-8").splitlines())
        assert not pattern.search(code), (path.name, pattern.search(code))
        assert not scaling.search(code), (path.name, scaling.search(code))


def test_ui_is_split_into_components_and_lf_only():
    sizes = {p.name: len(p.read_text(encoding="utf-8").splitlines()) for p in UI.glob("*.py")}
    assert {f"tab_{n}.py" for n in ("cycle", "pipe", "analysis", "manual", "verify", "case")} <= set(sizes)
    assert max(sizes.values()) < 400, sizes
    assert all(b"\r" not in p.read_bytes() for p in UI.glob("*.py"))


@pytest.fixture(scope="module")
def view(tmp_path_factory):
    from Flet_ui.engineering.piping_design_composition import build_piping_design
    from Flet_ui.ui.calculation_runner import CalculationOutcome, run_work
    from Flet_ui.ui.views.piping_design import PipingDesignView
    from infrastructure.storage.json_document_store import JsonDocumentStore

    class InlineRunner:
        def submit(self, work, on_done):
            on_done(run_work(work))

    root = tmp_path_factory.mktemp("piping")
    session, services = build_piping_design(JsonDocumentStore(root / "cases"), root / "out")
    session.with_conditions(metering=Metering.INDOOR, heating=None)
    assert CalculationOutcome
    return PipingDesignView(session, runner=InlineRunner(), services=services)


def test_view_runs_study_and_renders_every_tab(view):
    from Flet_ui.ui.views.piping_design.view import TAB_KEYS

    for key in TAB_KEYS:
        view.select(key)
        assert view.body.controls
    view.select("cycle")
    view.perform_calculation()
    assert view.session.result is not None and view.session.freshness.value == "fresh"
    for key in TAB_KEYS:
        view.select(key)
        assert view.body.controls


def test_unit_switch_is_display_only(view):
    from application.engineering.piping_design.session import Freshness

    assert view.session.freshness == Freshness.FRESH
    fingerprint = view.session.current_fingerprint
    view.set_output_unit_system("IP")
    view.set_output_unit_system("SI")
    assert view.session.current_fingerprint == fingerprint and view.session.freshness == Freshness.FRESH


def test_stale_result_blocks_export_in_ui(view):
    from application.engineering.piping_design.services import ExportBlockedError

    view.session.with_conditions(total_length_m=16.0)
    with pytest.raises(ExportBlockedError):
        view.ctx.services.export(view.session)
    view.select("case")
    assert view.body.controls
    view.session.with_conditions(total_length_m=15.0)


def test_export_writes_files_when_fresh(view):
    files = view.ctx.services.export(view.session, "t")
    assert {f.suffix for f in files} == {".csv", ".json", ".png"}
    assert all(f.is_file() and f.stat().st_size > 0 for f in files)


def test_uncommitted_draft_blocks_export_and_survives_tab_switch(view):
    from application.engineering.piping_design.session import Freshness
    from application.engineering.piping_design.services import ExportBlockedError

    view.select("cycle")
    view.perform_calculation()
    assert view.session.freshness == Freshness.FRESH
    cycle = view.tabs["cycle"]
    cycle._on_change("length", "30")  # 只改文字，不按計算
    assert view.session.draft_dirty and view.session.freshness == Freshness.STALE
    with pytest.raises(ExportBlockedError):
        view.ctx.services.export(view.session)
    view.select("pipe")
    view.select("case")
    view.select("cycle")
    assert cycle.values["length"] == "30" and view.session.draft_dirty
    assert view.session.conditions.total_length_m == 15.0
    cycle.discard()
    assert not view.session.draft_dirty and view.session.freshness == Freshness.FRESH


def test_invalid_draft_is_not_committed(view):
    cycle = view.tabs["cycle"]
    cycle._on_change("te", "abc")
    assert cycle.apply() is False and "te" in cycle.errors
    assert view.session.conditions.evaporating_temperature_k == pytest.approx(280.15)
    cycle.discard()


def test_global_imperial_toggle_converts_draft_without_recompute(view):
    from application.engineering.piping_design.presentation import UnitSystem

    cycle = view.tabs["cycle"]
    fingerprint = view.session.current_fingerprint
    cycle._on_change("length", "20")
    queries = view.ctx.services.provider
    del queries
    view.set_output_unit_system("Imperial")
    assert view.unit_system == UnitSystem.IP
    assert float(cycle.values["length"]) == pytest.approx(65.6168, rel=1e-4)  # 草稿 20 m 換成 ft，沒有丟失
    view.set_output_unit_system("SI")
    assert float(cycle.values["length"]) == pytest.approx(20.0, rel=1e-6)
    assert view.session.current_fingerprint == fingerprint
    cycle.discard()


def test_pressure_unit_selection_is_display_only(view):
    fingerprint = view.session.current_fingerprint
    view.ctx.pressure_unit = "kgcm2"
    assert "kg/cm²(abs)" in view.ctx.fmt.absolute_pressure(1011500.0)
    view.ctx.pressure_unit = "psi"
    assert view.ctx.fmt.absolute_pressure(1011500.0).endswith("psia")
    view.ctx.pressure_unit = "auto"
    assert view.session.current_fingerprint == fingerprint


def test_invalid_combination_still_shows_diagnostics(view):

    view.select("pipe")
    view.perform_calculation()
    view.session.set_selection(type(view.session.selection)("acr_1_4", "acr_1_4"))
    view.select("ana")
    assert isinstance(view.session.current_combination(), InvalidCombination)
    assert view.tabs["ana"].render() is not None


def test_ctrl_s_works_before_cycle_tab_exists(view, tmp_path):
    assert "cycle" not in view.tabs or view.tabs["cycle"] is not None
    view.perform_save()  # 冷啟動：沒有先開過冷凍循環頁
    case = view.tabs["case"]
    assert case.message.startswith("已儲存") or "無法儲存" in case.message  # 有明確結果，不是無聲


def _texts(control) -> list[str]:
    """遞迴收集控制項內所有文字（狀態標籤是巢狀容器）。"""
    found = [control.value] if isinstance(getattr(control, "value", None), str) else []
    children = list(getattr(control, "controls", None) or [])
    if getattr(control, "content", None) is not None:
        children.append(control.content)
    if isinstance(control, list):
        children = control
    for child in children:
        found += _texts(child)
    return found


def test_stale_result_status_names_the_original_conditions(view):
    view.select("cycle")
    view.perform_calculation()
    view.tabs["cycle"]._on_change("length", "30")
    text = " ".join(_texts(view._status()))
    assert "結果對應" in text and "L 15 m" in text and "輸入未提交" in text
    view.tabs["cycle"].discard()


def test_sweep_panel_runs_in_background_blocks_drafts_and_exports(view, tmp_path):
    view.select("cycle")
    view.perform_calculation()
    panel = view._tab("ana").sweep
    panel.mode = "length"
    panel.texts = {"start": "10", "stop": "20", "step": "10"}
    view.tabs["cycle"]._on_change("length", "99")
    panel._start()
    assert "尚未提交" in panel.error and panel.result is None  # 草稿不能當掃描基準
    view.tabs["cycle"].discard()
    panel._start()
    assert panel.result is not None and [p.total_length_m for p in panel.result.points] == [10.0, 20.0]
    assert view.session.conditions.total_length_m == 15.0  # 基準不被改寫
    panel._export()
    assert panel.message.startswith("已匯出")
    panel.texts = {"start": "abc", "stop": "20", "step": "10"}
    panel._start()
    assert "起點" in panel.error


def test_manual_answers_are_kept_per_case_and_do_not_touch_the_study(view):
    from application.engineering.piping_design.manual_guide import evaluate_answer, textbook_checks

    manual = view.tabs.get("manual") or view._tab("manual")
    manual.case = "ex194"
    manual.answers.setdefault("ex194", {})[2] = "12.0"
    check = textbook_checks("ex194")[2]
    assert evaluate_answer(check, manual.answers["ex194"][2]).status == "pass"
    before = view.session.conditions
    manual.case = "ex192"
    assert manual.answers.get("ex192", {}) == {}  # 另一案例沒有沿用答案
    assert view.session.conditions is before
    assert manual._checks() is not None


def test_matrix_click_previews_without_changing_selection_and_apply_confirms(view):
    view.select("cycle")
    view.perform_calculation()
    pipe = view._tab("pipe")
    before = view.session.selection
    pipe._select("acr_3_8", "acr_5_8")
    assert pipe.preview is not None and view.session.selection == before  # 預覽不改目前組合
    pipe._cancel()
    assert pipe.preview is None and view.session.selection == before
    pipe._select("acr_3_8", "acr_5_8")
    pipe._apply()
    assert view.session.selection.suction_size_id == "acr_5_8" and pipe.preview is None
    pipe._select("acr_1_4", "acr_1_2")
    view.session.set_conditions(view.session.conditions.__class__(total_length_m=21.0, vertical_length_m=7.0))
    pipe._apply()  # 結果指紋已變：預覽失效，不套用
    assert view.session.selection.suction_size_id == "acr_5_8"


def test_ab_panel_saves_frozen_slots_and_exports(view):
    view.select("cycle")
    view.perform_calculation()
    case = view._tab("case")
    case.ab._save("A")
    assert case.ab.slots["A"] is not None and "已把" in case.ab.message
    view.tabs["cycle"]._on_change("length", "30")
    case.ab._save("B")  # 草稿未提交：拒絕
    assert case.ab.slots["B"] is None and "無法保存" in case.ab.message
    view.tabs["cycle"].discard()
    case.ab._save("B")
    case.ab._export()
    assert case.ab.message.startswith("已匯出")
    assert case.render() is not None


def test_manual_tab_shows_formula_images_or_text_fallback(view):
    from Flet_ui.ui.views.engineering.formula_view import formula_view
    from application.engineering.formula_image import FormulaImageService, FormulaItem
    import flet as ft

    item = FormulaItem("t", r"x = y", "x = y")
    ok = formula_view(item, FormulaImageService(type("P", (), {"image": lambda s, latex, st: b"\x89PNG\r\n\x1a\n" + b"\0" * 8
                                                              + (10).to_bytes(4, "big") + (20).to_bytes(4, "big") + b"\0" * 20})()))
    image = ok.controls[0]
    assert isinstance(image, ft.Image) and (image.width, image.height) == (6, 13)  # 原尺寸：像素 × 96/dpi，不依欄寬縮放
    assert isinstance(formula_view(item, FormulaImageService(None)), ft.Text)  # 畫不出來 → 文字
    view.select("manual")
    table = view._tab("manual").render()
    assert table is not None


def test_ui_has_no_inline_numeric_tolerances():
    """容許值、封閉判定、相對誤差公式要由 application 層提供（見 presentation.energy_tolerance_w／relative_error），
    UI 若各寫各的，畫面上的判定與圖表、表格會悄悄不一致。"""
    literal = re.compile(r"\b\d(?:\.\d+)?e-\d+\b")
    for path in sorted(UI.rglob("*.py")):
        code = "\n".join(line.split("#")[0] for line in path.read_text(encoding="utf-8").splitlines())
        assert not literal.search(code), f"{path.name}: {literal.search(code).group()} — 容許值請放到 application 層"


def test_stale_banner_recalculates_through_the_draft_committing_path(view):
    """過期提示的「重新計算」必須和 Ctrl+Enter 同一條路（先套用草稿），否則按了仍算舊輸入。"""
    assert view.ctx.calculate == view.perform_calculation


def test_state_table_headers_follow_the_display_unit_system(view):
    from domain.engineering.piping_design.inputs import PipeSelection

    view.select("cycle")
    if view.session.result is None or view.session.draft_dirty:
        view.perform_calculation()
    view.session.set_selection(PipeSelection("acr_1_4", "acr_1_2"))  # 已知有效的組合（前面的測試可能選了無效組合）
    view.set_output_unit_system("Imperial")
    try:
        shown = " ".join(_texts(view.tabs["cycle"].diagram._states_card(view.session.current_combination())))
        assert "比焓（" in shown, "狀態點表沒有畫出來，這條檢查就沒有意義"
        assert "kJ/kg" not in shown and "kg/m³" not in shown, "Imperial 下狀態點表頭不得仍標 SI 單位"
    finally:
        view.set_output_unit_system("SI")


def test_manual_display_mode_switch_changes_what_is_shown(view):
    """「顯示方式」切換要看得出反應：看解答＝每題參考值直接列出；自己算＝結果遮住、參考值要按「揭示答案」。"""
    view.select("manual")
    manual = view.tabs["manual"]
    manual.ctx.services.locked_study()
    manual.case = "r32"
    manual.mode = "read"
    read = " ".join(_texts(manual.render()))
    manual.mode = "practice"
    practice = " ".join(_texts(manual.render()))
    manual.mode = "read"
    assert "（CoolProp R32，容差" in read or "，容差 ±" in read
    assert "，容差 ±" not in practice
    assert "答案已隱藏" in practice and "答案已隱藏" not in read


def test_ui_and_application_never_format_numbers_with_exponent_notation():
    """``f"{x:.4g}"`` 在 ≥ 10⁴ 的數（英制 BTU/h 很常見）會變成 ``1.706e+04``。要用 ``plain.plain_number``。"""
    bad = re.compile(r"\{[^{}]*:[+\-]?\d*\.?(?:\d+|\{[^{}]+\})?[gGeE]\}")  # sci() 內拆尾數與指數那一行例外（見下）
    app = ROOT / "application" / "engineering" / "piping_design"
    for path in [*sorted(UI.rglob("*.py")), *sorted(app.glob("*.py"))]:
        if path.name == "plain.py":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if '.split("e")' in line:
                continue
            assert not bad.search(line.split("#")[0]), f"{path.name}:{number} 請改用 plain_number（不要 e 記號）：{line.strip()}"


def test_imperial_display_has_no_exponent_notation_anywhere(view):
    from domain.engineering.piping_design.inputs import PipeSelection

    view.select("cycle")
    if view.session.result is None or view.session.draft_dirty:
        view.perform_calculation()
    view.session.set_selection(PipeSelection("acr_1_4", "acr_1_2"))
    view.set_output_unit_system("Imperial")
    exponent = re.compile(r"(?<![0-9A-Za-z])\d+(?:\.\d+)?[eE][+-]\d+")
    try:
        from Flet_ui.ui.views.piping_design.view import TAB_KEYS

        for key in TAB_KEYS:
            view.select(key)
            assert view.current == key, key
            shown = " ".join(_texts(view.body))
            assert not exponent.search(shown), (key, exponent.search(shown).group(), shown[max(0, exponent.search(shown).start() - 30):][:80])
        summary = "".join(_texts(view.tabs["cycle"]._summary())).replace(" ", "")
        assert "17,061BTU/h" in summary, summary  # 5 kW ＝ 17,061 BTU/h：一般數字加千分位
    finally:
        view.set_output_unit_system("SI")


def test_matrix_labels_say_which_pipe_is_the_row_and_the_column(view):
    """列＝液管（細）、欄＝吸氣管（粗）很容易看反：角落、欄上方、列左側與每格 hover 都要寫明。"""
    view.select("cycle")
    if view.session.result is None or view.session.draft_dirty:
        view.perform_calculation()
    view.select("pipe")
    pipe = view.tabs["pipe"]
    shown = " ".join(_texts(pipe.render()))
    assert "↓ 液管（細管）" in shown and "吸氣管（粗管）→" in shown and "吸氣管（粗管）" in shown
    from Flet_ui.ui.views.piping_design.tab_pipe import _pair

    pair = _pair("acr_3_8", "acr_5_8")
    assert pair.startswith("液管 ") and "／吸氣管 " in pair and "（細）" not in pair and "（粗）" not in pair  # 逐格不寫細／粗


def test_auto_selected_pair_is_shown_on_cycle_pipe_tabs_and_status_line(view):
    from dataclasses import replace

    from domain.engineering.piping_design.inputs import PipeSelection

    view.session.set_conditions(replace(view.session.conditions, capacity_w=15000.0))
    view.session.set_selection(PipeSelection("acr_1_4", "acr_1_2"))
    view.session.run_blocking()
    try:
        for key in ("cycle", "pipe"):
            view.select(key)
            shown = "".join(_texts(view.body)).replace(" ", "")
            assert "自動選型" in shown and "摩擦含彎頭上限" in shown, key
        status = "".join(_texts(view._status_row())).replace(" ", "")
        assert "R32" in status and "液管3分" in status and "吸氣管6分" in status
    finally:
        view.session.set_conditions(replace(view.session.conditions, capacity_w=5000.0))
        view.session.set_selection(PipeSelection("acr_1_4", "acr_1_2"))
        view.session.run_blocking()


def test_fluid_draft_discard_and_recalculation(view):
    from domain.engineering.piping_design.inputs import StudyConditions

    view.session.set_conditions(StudyConditions(segments=20))
    view.select("cycle")
    cycle = view.tabs["cycle"]
    cycle.discard()
    import flet as ft
    from types import SimpleNamespace

    def enter(name):
        field = ft.TextField(value=name)
        cycle._edit_fluid(SimpleNamespace(control=field))

    for invalid in ("  ", "XYZ123", "R404A", "R32&R125"):
        enter(invalid)
        assert not cycle.apply() and cycle.errors["fluid"]
        assert view.session.conditions.fluid == "R32"
    enter("R22")
    assert view.session.draft_dirty and view.session.conditions.fluid == "R32"
    cycle.discard()
    assert cycle.fluid == "R32" and not view.session.draft_dirty
    enter("  r600a  ")
    cycle.calculate()
    assert view.session.result.conditions.fluid == "R600a"
    assert "R600a" in "".join(_texts(cycle._summary()))
    sel = view.session.selection
    dome, *_ = view.ctx.services.diagram_data(view.session.result, sel.liquid_size_id, sel.suction_size_id)
    assert dome.fluid == "R600a"
