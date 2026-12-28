"""規則目錄與測試一起維護，防止舊案例在搬移時消失。"""

import ast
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
        assert not any(re.search(r"\b(skip|skipif|xfail)\b", ast.unparse(d)) for d in matches[0].decorator_list), (
            line
        )
        assert any(
            isinstance(n, ast.Assert) or (isinstance(n, ast.Call) and ast.unparse(n.func) == "pytest.raises")
            for n in ast.walk(matches[0])
        ), line
    assert len(numbers) >= 17 and numbers == list(range(1, len(numbers) + 1)), numbers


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
