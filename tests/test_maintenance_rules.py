"""規則目錄與測試一起維護，防止舊案例在搬移時消失。"""

import ast
from importlib.util import resolve_name
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_rule_index():
    index = ROOT / "docs/自動檢查規則/README.md"
    numbers = []
    for line in index.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| HVAC-"):
            continue
        code, trigger, expected, test = (c.strip() for c in line.strip("|").split("|"))
        assert re.fullmatch(r"HVAC-\d{3}", code) and trigger and expected, line
        numbers.append(int(code[5:]))
        assert re.fullmatch(r"`tests/(?:\w+/)*test_\w+\.py::test_\w+`", test), line
        path, name = test.strip("`").split("::")
        module = ast.parse((ROOT / path).read_text(encoding="utf-8-sig"))
        matches = [n for n in module.body if isinstance(n, ast.FunctionDef) and n.name == name]
        assert len(matches) == 1, line
        assert not any(
            re.search(r"\b(skip|skipif|xfail)\b", ast.unparse(d)) for d in matches[0].decorator_list
        ), line
        assert any(
            isinstance(n, ast.Assert) or (isinstance(n, ast.Call) and ast.unparse(n.func) == "pytest.raises")
            for n in ast.walk(matches[0])
        ), line
    assert len(numbers) >= 27 and numbers == list(range(1, len(numbers) + 1)), numbers


def test_coverage_inventory():
    text = (ROOT / "docs/engineering-toolbox-coverage.md").read_text(encoding="utf-8")
    rows = [line.split("|")[1:5] for line in text.splitlines() if re.match(r"^\| \d\d　", line)]
    assert [int(row[0][:3]) for row in rows] == list(range(1, 68))
    assert all(len(row) == 4 and all(cell.strip() for cell in row) for row in rows)


def test_domain_dependencies():
    forbidden = {"Flet_ui", "flet", "Telegram_bot", "infrastructure", "chart"}
    for layer in ("domain", "application"):
        for path in (ROOT / layer).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [node.module or ""]
                else:
                    continue
                for name in names:
                    root = name.split(".")[0]
                    assert root not in forbidden and not (layer == "domain" and root == "application"), (
                        path,
                        node.lineno,
                        name,
                    )


def test_toolbox_module_direction():
    # 只套用於工具箱自己定義的四層，舊頁面與組裝入口另有規則。
    layers = {
        "Flet_ui.ui.views.engineering_tools": 1,
        "application.engineering.tools": 2,
        "Flet_ui.ui.components.record_editor": 1,
        "domain.engineering.energy": 3,
        "domain.engineering.fluid_properties": 3,
        "domain.engineering.distribution": 3,
        "domain.engineering.building_loads": 3,
        "domain.engineering.refrigeration_tools": 3,
        "domain.engineering.toolkit": 4,
        "domain.units.toolbox": 4,
        "infrastructure.hvac_engines": 4,
    }
    for module, depth in layers.items():
        source = ROOT.joinpath(*module.split(".")).with_suffix(".py")
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                name = "." * node.level + (node.module or "")
                parent = resolve_name(name, module.rpartition(".")[0])
                targets = [parent, *(parent + "." + alias.name for alias in node.names)]
            else:
                continue
            for target in targets:
                if target in layers:
                    assert (
                        layers[target] > depth
                        or (depth == layers[target] == 4)
                        or (
                            module == "Flet_ui.ui.views.engineering_tools"
                            and target == "Flet_ui.ui.components.record_editor"
                        )
                    ), (module, node.lineno, target)
