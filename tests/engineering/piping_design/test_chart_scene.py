"""圖表場景與顯示輔助的回歸測試（審查抓到的邊界：全無效、孤立有效點、能量平衡容許值）。"""

import pytest

from application.engineering.piping_design.chart_scene import convergence_scene, line_scene, vbars_scene
from application.engineering.piping_design.comparison import ChartSeries, ChartSpec
from application.engineering.piping_design.presentation import energy_closed, relative_error, share_of
from application.engineering.piping_design.scene import Dot, Label, Poly


def _spec(values, kind="bar"):
    n = len(values)
    return ChartSpec("k", "t", "y", tuple(str(i) for i in range(n)), (ChartSeries("s", tuple(values)),), tuple("" for _ in range(n)),
                     kind=kind, xs=tuple(float(i) for i in range(n)) if kind == "line" else ())


def test_bars_with_no_valid_value_do_not_crash():
    scene = vbars_scene(_spec([None, None, None]), 600, 300, ("pr",))
    assert scene.overlay is not None


def test_line_draws_dots_for_isolated_valid_points_before_a_gap():
    scene = line_scene(_spec([5.8, None, 5.9, None, 5.7], "line"), 600, 300, ("pr",))
    assert sum(isinstance(item, Dot) for item in scene.overlay) == 3


def test_energy_balance_closure_scales_with_the_cycle_size():
    assert energy_closed(2e-6, 5000.0)
    assert not energy_closed(1e-3, 5000.0)


def test_relative_error_and_share_helpers():
    assert relative_error(5.0, 4.0) == 0.25
    assert share_of(1.0, 0.0) == 0.0 and share_of(1.0, 4.0) == 0.25


def test_line_chart_leaves_room_between_axis_title_and_long_tick_labels():
    """Y 軸標題（轉 90°、在 x=13）不得壓到刻度數字：左邊距要放得下最長的刻度文字。"""
    spec = _spec([1000.0, 1005.0, 1010.0], "line")
    scene = line_scene(spec, 600, 300, ("pr",), y_text=lambda v: f"{v:.1f}")
    assert scene.plot[0] >= 13 + 9 + 6 + 6.6 * len("1010.0")


def test_line_chart_wraps_crowded_x_labels_instead_of_overlapping():
    names = ["2 分 1/4 in", "3 分 3/8 in", "4 分 1/2 in", "5 分 5/8 in", "6 分 3/4 in"]
    spec = _spec([1.0, 2.0, 3.0, 4.0, 5.0], "line")
    scene = line_scene(spec, 330, 220, ("pr",), x_range=(-0.4, 4.4), x_ticks=spec.xs, x_text=lambda v: names[round(v)])
    texts = [item.text for item in scene.overlay if hasattr(item, "text")]
    assert not any(name in texts for name in names), "太擠時要換行（第一個空格），不能整串擠在一行"
    assert "1/4 in" in texts and "2 分" in texts


def test_line_chart_thins_x_labels_when_even_wrapped_labels_do_not_fit():
    names = ["2 分 1/4 in", "3 分 3/8 in", "4 分 1/2 in", "5 分 5/8 in", "6 分 3/4 in"]
    spec = _spec([1.0, 2.0, 3.0, 4.0, 5.0], "line")
    scene = line_scene(spec, 200, 220, ("pr",), x_range=(-0.4, 4.4), x_ticks=spec.xs, x_text=lambda v: names[round(v)])
    xs = sorted(item.x for item in scene.overlay if hasattr(item, "text") and item.text in {"2 分", "3 分", "4 分", "5 分", "6 分"})
    assert len(xs) >= 2 and all(b - a >= 6.6 * 6 for a, b in zip(xs, xs[1:], strict=False)), "相鄰 X 標籤必須留得下文字寬度"


def test_plain_number_never_uses_exponent_notation():
    from application.engineering.piping_design.plain import grouped, plain_number

    assert plain_number(17055.3) == "17055" and plain_number(0.000123) == "0.000123" and plain_number(7.62, 6) == "7.62"
    assert plain_number(6.0, 6) == "6" and plain_number(-1234.5678) == "-1235" and plain_number(-12.345678) == "-12.35" and plain_number(0) == "0"
    assert "e" not in plain_number(1.5e9) and "e" not in plain_number(2.5e-7, 3)
    assert grouped("17060") == "17,060" and grouped("-1234.5") == "-1,234.5" and grouped("15") == "15"


def test_plain_number_keeps_tiny_values_and_sci_never_prints_exponent_for_mid_range():
    from application.engineering.piping_design.plain import plain_number
    from application.engineering.piping_design.presentation import sci

    assert plain_number(1e-13) != "0" and plain_number(-1.2e-13).startswith("-0.0000000000001") and plain_number(-0.0) == "0"
    assert plain_number(6e-41) == "0." + "0" * 40 + "6" and plain_number(1.234e-40) == "0." + "0" * 39 + "1234"
    assert plain_number(1e-41) != "0" and plain_number(-1e-41) != "-0" and plain_number(5e-324) != "0"
    assert plain_number(9999.99) == "10000" and plain_number(float("nan")) == "nan"
    assert [sci(100, 2), sci(999.9, 3), sci(12345, 3)] == ["100", "1000", "12345"]  # 以前會是 1e+02／1e+03／1.23e+04


@pytest.mark.parametrize("fluid", ["R32", "R134a", "R717", "R600a", "R290"])
def test_fluid_specific_charts_include_cycle_and_bound_zoom_paths(fluid, tmp_path):
    from application.engineering.piping_design.thermo_scene import thermo_scene
    from domain.engineering.piping_design.inputs import StudyConditions
    from Flet_ui.engineering.piping_design_composition import build_piping_design
    from infrastructure.storage.json_document_store import JsonDocumentStore

    session, services = build_piping_design(JsonDocumentStore(tmp_path / "cases"), tmp_path / "out")
    session.set_conditions(StudyConditions(fluid=fluid, segments=16))
    result = session.run_blocking()
    sel = session.selection
    data = services.diagram_data(result, sel.liquid_size_id, sel.suction_size_id)
    dome, current, baseline = data
    assert dome.fluid == fluid
    assert dome.liquid[-1] == dome.vapor[-1] == dome.critical
    for branch in (dome.liquid, dome.vapor):
        assert all(0 < b.t - a.t <= 3.01 for a, b in zip(branch, branch[1:], strict=False))
    for mode in ("ph", "ts"):
        for component in ("compressor", "liquid", "suction"):
            scene = thermo_scene(dome, current, baseline, mode=mode, width=480, height=430,
                                 component=component, point="", with_baseline=True, p_factor=0.01, p_label="bar")
            left, top, width, height = scene.plot
            dots = [p for p in scene.overlay if isinstance(p, Dot)]
            ticks = [p.text for p in scene.overlay if isinstance(p, Label) and p.x == left - 6]
            assert len(set(ticks)) == len(ticks) >= 2
            if component == "compressor":
                assert len(dots) == 6
                assert any(isinstance(p, Dot) and top < p.y < top + height for p in scene.clipped)
                for item in scene.clipped:
                    if isinstance(item, Poly) and item.color in ("pr", "hi"):
                        assert all(left <= x <= left + width and top <= y <= top + height for x, y in item.pts)
            else:
                assert len(dots) >= 2
                for item in scene.clipped:
                    if isinstance(item, Poly):
                        assert all(-8 <= x <= scene.width + 8 and -8 <= y <= scene.height + 8 for x, y in item.pts)


def test_convergence_keeps_extreme_and_zero_errors_inside_plot():
    scene = convergence_scene([(50, 0.002), (100, 1e-15), (200, 0)], 500, 230)
    left, top, width, height = scene.plot
    dots = [p for p in scene.overlay if isinstance(p, Dot)]
    assert len(dots) == 3 and all(left < p.x < left + width and top < p.y < top + height for p in dots)
    assert any(isinstance(p, Label) and p.text == "0" for p in scene.overlay)


def test_pressure_total_labels_stay_over_their_own_bars():
    from dataclasses import replace

    spec = _spec([14.0, 11.0, 2.0, 1.0, 0.79])
    scene = vbars_scene(replace(spec, series=spec.series * 2), 420, 210, ("pr",), totals_last=True, labels=False)
    last = next(p for p in scene.overlay if isinstance(p, Label) and p.text == "0.79")
    assert last.anchor == "middle" and last.x < 400
