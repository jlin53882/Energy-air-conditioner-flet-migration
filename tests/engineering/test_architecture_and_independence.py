"""分層與獨立驗算的結構性保證（AST 檢查）。"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            names.add(base)
    return names


def test_domain_engineering_has_no_coolprop_ui_or_rendering_imports():
    for path in (ROOT / "domain" / "engineering").glob("*.py"):
        for name in _imports(path):
            assert name.split(".")[0] not in {"CoolProp", "flet", "matplotlib", "reportlab", "telegram"}, (path, name)
            assert not name.startswith(("infrastructure", "application", "Flet_ui")), (path, name)


def test_application_engineering_has_no_ui_or_infrastructure_imports():
    for path in (ROOT / "application" / "engineering").glob("*.py"):
        for name in _imports(path):
            assert name.split(".")[0] not in {"flet", "matplotlib", "reportlab", "CoolProp"}, (path, name)
            assert not name.startswith(("infrastructure", "Flet_ui")), (path, name)


def test_verification_does_not_import_the_models_it_checks():
    names = _imports(ROOT / "application" / "engineering" / "verification.py")
    forbidden = ("domain.engineering", ".runner", ".cases", "sympy", "scipy", "numpy")
    assert not any(n.startswith(forbidden) for n in names), names


def test_infrastructure_reports_do_not_import_ui():
    for path in (ROOT / "infrastructure" / "engineering_reports").glob("*.py"):
        assert not any(n.startswith(("Flet_ui", "flet")) for n in _imports(path)), path


def test_engineering_view_does_not_import_formula_or_model_modules():
    names = _imports(ROOT / "Flet_ui" / "ui" / "views" / "engineering_view.py")
    assert not any(n.startswith(("domain.engineering.formulas", "domain.engineering.system", "domain.engineering.cycle",
                                 "domain.engineering.equipment", "CoolProp")) for n in names), names
