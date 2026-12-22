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
    for path in (ROOT / "domain" / "engineering").rglob("*.py"):
        for name in _imports(path):
            assert name.split(".")[0] not in {"CoolProp", "flet", "matplotlib", "reportlab", "telegram"}, (path, name)
            assert not name.startswith(("infrastructure", "application", "Flet_ui")), (path, name)


def test_application_engineering_has_no_ui_or_infrastructure_imports():
    for path in (ROOT / "application" / "engineering").rglob("*.py"):
        for name in _imports(path):
            assert name.split(".")[0] not in {"flet", "matplotlib", "reportlab", "CoolProp"}, (path, name)
            assert not name.startswith(("infrastructure", "Flet_ui")), (path, name)


def test_verification_does_not_import_the_models_it_checks():
    names = _imports(ROOT / "application" / "engineering" / "verification.py")
    forbidden = ("domain.engineering", ".runner", ".cases", "sympy", "scipy", "numpy")
    assert not any(n.startswith(forbidden) for n in names), names


def test_infrastructure_reports_do_not_import_ui():
    for path in (ROOT / "infrastructure" / "engineering_reports").rglob("*.py"):
        assert not any(n.startswith(("Flet_ui", "flet")) for n in _imports(path)), path


UI_PACKAGE = ROOT / "Flet_ui" / "ui" / "views" / "engineering"
# UI 只允許讀取 Trace 型別、單位換算與 application 層；不得匯入模型、公式、物性、數值或繪圖模組。
UI_FORBIDDEN = ("domain.engineering.formulas", "domain.engineering.system", "domain.engineering.cycle", "domain.engineering.equipment",
                "domain.engineering.piping", "domain.engineering.charge", "domain.engineering.tank", "domain.engineering.sensitivity",
                "domain.engineering.properties", "domain.refrigeration", "domain.thermodynamics", "domain.psychrometrics",
                "application.engineering.runner", "infrastructure", "CoolProp", "numpy", "scipy", "sympy", "matplotlib", "math.")


def test_engineering_ui_package_does_not_import_formula_model_or_rendering_modules():
    files = sorted(UI_PACKAGE.glob("*.py"))
    assert len(files) >= 13
    for path in files:
        names = _imports(path)
        assert not any(n.startswith(UI_FORBIDDEN) or n in {"numpy", "scipy", "sympy", "CoolProp"} for n in names), (path.name, names)


def test_engineering_ui_contains_no_physical_constants_or_engineering_formulas():
    """UI 檔案不得出現物理常數或工程算式（273.15、4186、9.81、π、log、sqrt、exp…）；換算一律經單位轉換器。"""
    import re

    pattern = re.compile(r"273\.15|4186|4\.186|9\.80?6?|\bpi\b|math\.(log|sqrt|exp|pi)|\*\*\s*0\.5|np\.|sp\.")
    scaling = re.compile(r"[*/]\s*(100|1000|1e3|1e-3)(\.0)?\b")
    for path in sorted(UI_PACKAGE.glob("*.py")):
        code = "\n".join(line.split("#")[0] for line in path.read_text(encoding="utf-8").splitlines())
        assert not pattern.search(code), (path.name, pattern.search(code))
        if path.name != "presentation.py":  # 顯示縮放（W→kW、比值→%）只集中在 presentation.py
            assert not scaling.search(code), (path.name, scaling.search(code))


def test_engineering_ui_is_split_into_components():
    sizes = {p.name: len(p.read_text(encoding="utf-8").splitlines()) for p in UI_PACKAGE.glob("*.py")}
    assert {f"tab_{n}.py" for n in ("overview", "whatif", "parameters", "equipment", "piping", "charge", "steady", "verification", "analysis")} <= set(sizes)
    assert max(sizes.values()) < 400, sizes  # 不得集中在單一大型 View
    assert not (ROOT / "Flet_ui" / "ui" / "views" / "engineering_view.py").exists()


def test_piping_design_verification_does_not_import_the_models_it_checks():
    names = _imports(ROOT / "application" / "engineering" / "piping_design" / "verification.py")
    forbidden = ("domain.engineering", "application.engineering.piping_design.session", ".session", ".presentation", "sympy", "scipy", "numpy")
    assert not any(n.startswith(forbidden) for n in names), names
