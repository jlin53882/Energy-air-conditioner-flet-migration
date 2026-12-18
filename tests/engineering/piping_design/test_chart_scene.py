"""圖表場景與顯示輔助的回歸測試（審查抓到的邊界：全無效、孤立有效點、能量平衡容許值）。"""

from application.engineering.piping_design.chart_scene import line_scene, vbars_scene
from application.engineering.piping_design.comparison import ChartSeries, ChartSpec
from application.engineering.piping_design.presentation import energy_closed, relative_error, share_of
from application.engineering.piping_design.scene import Dot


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
