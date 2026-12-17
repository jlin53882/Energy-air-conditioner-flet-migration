"""管路設計 UI：結構護欄（無物理公式、元件拆分、不匯入模型）與實際建構（不啟動視窗）。"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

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
