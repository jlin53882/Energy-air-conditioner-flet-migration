"""Scientific-notation presentation regression checks across the repository."""
from pathlib import Path
import ast
import re

from domain.number_format import display_number, display_scientific


def test_scientific_number_presentation():
    from Flet_ui.ui.structured_result import split_value_and_unit
    from Flet_ui.ui.views.engineering_tools import _format
    from Flet_ui.ui.views.engineering.presentation import fmt
    from domain.engineering.trace import format_full
    from domain.engineering.toolkit import Metric
    from infrastructure.engineering_reports.markdown import num
    from application.engineering.piping_design.presentation import sci

    assert display_number(1.81e-5, '.2e') == '1.81 × 10⁻⁵'
    assert display_number(2.50e6, '.2e') == '2.50 × 10⁶'
    assert display_number(-1.2e-10, '.2g') == '-1.2 × 10⁻¹⁰'
    assert display_number(1.2e-5, '+.2g') == '+1.2 × 10⁻⁵'
    assert display_number(0, '.6g') == '0'
    assert display_number(123.456, '.5g') == '123.46'
    assert display_number(float('inf')) == 'inf'
    assert display_scientific('R32: 1.81E-005 Pa·s, 2e+06 W') == 'R32: 1.81 × 10⁻⁵ Pa·s, 2 × 10⁶ W'
    assert display_scientific('Case-1e-5x') == 'Case-1e-5x'
    for format_value in (_format, fmt, num, format_full, sci):
        assert format_value(1.81e-12).endswith(' × 10⁻¹²')
    assert split_value_and_unit('1.81e-5 Pa·s') == ('1.81 × 10⁻⁵', 'Pa·s')
    assert split_value_and_unit('1.81 × 10⁻⁵ Pa·s') == ('1.81 × 10⁻⁵', 'Pa·s')
    table = Metric.table('viscosity', (('μ', 'Pa·s'),), [(1.81e-5,)])
    assert table.value == '1.81 × 10⁻⁵' and table.rows == ((1.81e-5,),)


def test_scientific_chart_and_pdf():
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from chart.axis_format import scientific_axes
    from infrastructure.engineering_reports.pdf import _inline, register_font

    fig = Figure()
    FigureCanvasAgg(fig)
    ax = fig.add_subplot()
    ax.plot([0, 1], [1e-9, 2e-9])
    scientific_axes(fig)
    fig.canvas.draw()
    offset = ax.yaxis.get_offset_text().get_text()
    assert '10^' in offset and 'e-9' not in offset
    register_font()
    formatted = _inline('1.81e-5 Pa·s')
    assert 'e-5' not in formatted and '⁵' in formatted and '□' not in formatted


def test_no_raw_scientific_output_formatters():
    # These are editable numeric inputs, an internal endpoint key and a decimal expansion.
    allowed = {
        'Flet_ui/ui_components/property_tab.py': 4,
        'Flet_ui/ui/components/record_editor.py': 2,
        'Flet_ui/ui/views/engineering/guide_view.py': 1,
        'Flet_ui/ui_components/analysis_modules/base_analysis_module.py': 3,
        'application/engineering/runner.py': 1,
        'application/engineering/piping_design/plain.py': 1,
    }
    root = Path(__file__).resolve().parents[1]
    found = {}
    for layer in ('Flet_ui', 'application', 'chart', 'infrastructure', 'Telegram_bot', 'domain', 'scripts', 'examples'):
        for path in (root / layer).rglob('*.py'):
            source = path.read_text(encoding='utf-8-sig')
            count = sum(
                isinstance(node, ast.FormattedValue) and node.format_spec is not None
                and bool(re.fullmatch(r':[+\-]?\d*\.?(?:\d+|\{[^{}]+\})?[gGeE]', ast.get_source_segment(source, node.format_spec)))
                for node in ast.walk(ast.parse(source))
            )
            if count:
                found[path.relative_to(root).as_posix()] = count
    assert found == allowed



def test_duct_scientific_display_and_csv(tmp_path):
    import csv
    from io import StringIO
    import flet as ft
    from application.engineering.tools import ToolSuite
    from infrastructure.hvac_engines import HvacEngines
    from infrastructure.storage import JsonDocumentStore
    from Flet_ui.ui.views.engineering_tools import EngineeringToolsView, _format

    suite = ToolSuite(HvacEngines(), JsonDocumentStore(tmp_path))
    view = EngineeringToolsView(suite, None)
    view.activate_route("engineering_tools")
    view.select("duct", auto=True)
    result = suite.calculate("duct", view.values())

    def texts(control):
        if isinstance(control, ft.Text):
            yield control.value
        for child in getattr(control, "controls", ()) or ():
            yield from texts(child)
        content = getattr(control, "content", None)
        if isinstance(content, ft.Control):
            yield from texts(content)

    for system in ("SI", "Imperial"):
        view.system = system
        metric = next(m for m in result.present(system) if m.label == "運動黏度")
        expected = f"{_format(metric.value)} {metric.unit}"
        labels = [v for control in view.result_controls(result) for v in texts(control)]
        assert expected in labels and not re.search(r"\d[eE][+-]?\d", expected)
        if system == "SI":
            assert " × 10⁻⁵" in expected
        row = next(row for row in csv.reader(StringIO(result.csv(system))) if row[1:3] == ["輸出", "運動黏度"])
        assert float(row[3]) == metric.value
