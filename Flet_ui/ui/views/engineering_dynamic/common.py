"""五個任務區共用的控制項：表格、欄位編輯器、時間序列圖。"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import flet as ft
import flet_charts as fch

from application.engineering.dynamic import display

from ...theme import TOKENS, style_dropdown, style_text_field
from ..engineering.widgets import PagedTable, caption, text

SERIES_COLORS = {"cold": "#2A78D6", "hot": "#D9601A", "room": "#2E7D4F", "power": "#1E2421", "neutral": "#878E89"}


def table(headers: Sequence[str], rows: Sequence[Sequence[str]], widths: Sequence[int], *, page_size: int = 30,
          on_select: Callable[[int], None] | None = None, row_colors: Sequence[str | None] | None = None) -> ft.Control:
    """分頁表格；沒有資料時顯示說明而不是空表。"""
    if not rows:
        return caption("（沒有資料）")
    return PagedTable(headers, rows, widths, page_size=page_size, on_select=on_select, row_colors=row_colors)


def bullet_list(items: Sequence[str]) -> ft.Column:
    """條列。"""
    return ft.Column([text(f"• {item}", size=TOKENS.caption) for item in items], spacing=2)


def field_control(field: display.Field, value: Any, commit: Callable[[display.Field, Any], None], *, disabled: bool = False) -> ft.Control:
    """一個草稿欄位的編輯控制項。文字欄在離開或按 Enter 時送出；選單與勾選立即送出。"""
    label = f"{field.label}（{field.unit}）" if field.unit else field.label
    if field.kind == "bool":
        return ft.Checkbox(label=label, value=bool(value), disabled=disabled, tooltip=field.hint or None,
                           on_change=lambda e: commit(field, e.control.value))
    if field.kind == "choice":
        return style_dropdown(ft.Dropdown(label=label, value=value, width=260, disabled=disabled,
                                          options=[ft.dropdown.Option(k, v) for k, v in field.options],
                                          on_select=lambda e: commit(field, e.control.value)))
    shown = "" if value is None else display.fmt(value, 8)
    box = ft.TextField(label=label, value=shown, width=200, dense=True, disabled=disabled, hint_text="未啟用" if value is None else None,
                       helper=field.hint or None, on_submit=lambda e: commit(field, e.control.value),
                       on_blur=lambda e: commit(field, e.control.value) if e.control.value != shown else None)
    return style_text_field(box, dense=True)


def line_chart(chart: display.Chart, *, height: int = 220) -> ft.Control:
    """時間序列圖（缺值處斷開；圖例列出每條線）。"""
    if not chart.series:
        return ft.Column([text(chart.title, weight=ft.FontWeight.W_600), caption("（這個情境沒有這類資料）")], spacing=2)
    data = []
    for s in chart.series:
        for seg in s.segments:
            data.append(fch.LineChartData(points=[fch.LineChartDataPoint(x, y) for x, y in seg], color=SERIES_COLORS[s.color],
                                          stroke_width=1.5 if s.dashed else 2, curved=False, dash_pattern=[4, 3] if s.dashed else None))
    legend = ft.Row([ft.Row([ft.Container(width=14, height=3, bgcolor=SERIES_COLORS[s.color]),
                             caption(s.label + ("（虛線）" if s.dashed else ""))], tight=True, spacing=4) for s in chart.series],
                    wrap=True, spacing=TOKENS.spacing_md)
    span = max(chart.x_max, 1.0)
    graph = fch.LineChart(
        data_series=data, height=height, min_x=0, max_x=span, min_y=chart.y_min, max_y=chart.y_max, interactive=False,
        horizontal_grid_lines=fch.ChartGridLines(interval=chart.y_step, color=TOKENS.border, width=0.6),
        left_axis=fch.ChartAxis(label_size=44, label_spacing=chart.y_step, title=ft.Text(chart.unit, size=TOKENS.caption)),
        bottom_axis=fch.ChartAxis(label_size=24, title=ft.Text("模擬時間（min）", size=TOKENS.caption)),
        top_axis=fch.ChartAxis(show_labels=False, label_size=0), right_axis=fch.ChartAxis(show_labels=False, label_size=0))
    return ft.Column([text(chart.title, weight=ft.FontWeight.W_600), legend, graph], spacing=TOKENS.spacing_xs)


def banner(message: str, kind: str = "warning") -> ft.Container:
    """提示列（warning／error／info／success）。"""
    color = getattr(TOKENS, kind)
    return ft.Container(content=text(message, size=TOKENS.caption, color=color), padding=TOKENS.spacing_sm,
                        bgcolor=getattr(TOKENS, f"{kind}_soft"), border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
