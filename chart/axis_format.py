"""Scientific notation on Matplotlib axes without altering tick locations or units."""

from matplotlib.ticker import ScalarFormatter


def scientific_axes(figure):
    """Use mathtext for scalar offsets; retain custom, categorical and logarithmic formatters."""
    for axes in figure.axes:
        for axis in (axes.xaxis, axes.yaxis):
            formatter = axis.get_major_formatter()
            if isinstance(formatter, ScalarFormatter):
                formatter.set_useMathText(True)
