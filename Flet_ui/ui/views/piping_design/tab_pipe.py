"""管路配置與選型：管徑選擇、25 組矩陣、液管最小不閃蒸尺寸與吸氣管並列比較（不給「推薦」）。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.presentation import (
    MATRIX_METRICS, STATUS_LABELS, failure_message, matrix_cells, minimum_liquid_size, size_label,
    suction_comparison_rows,
)
from application.engineering.piping_design.session import Freshness
from domain.engineering.piping_design.catalog import SIZE_IDS, catalog_entry
from domain.engineering.piping_design.inputs import PipeSelection

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, caption, panel, text
from .context import PipingTab

STATUS_COLORS = {
    "valid": (TOKENS.success_soft, TOKENS.success), "flash": (TOKENS.error_soft, TOKENS.error),
    "saturation": (TOKENS.error_soft, TOKENS.error), "invalid": (TOKENS.error_soft, TOKENS.error),
    "failure": (TOKENS.error_soft, TOKENS.error), "missing": (TOKENS.surface_muted, TOKENS.text_muted),
    "stale": (TOKENS.warning_soft, TOKENS.warning), "pending": (TOKENS.surface_variant, TOKENS.text_muted),
}


class PipeTab(PipingTab):
    """管路配置與選型任務區。"""

    key = "pipe"
    label = "管路配置與選型"

    def _select(self, liquid_id: str, suction_id: str) -> None:
        self.ctx.session.set_selection(PipeSelection(liquid_id, suction_id))
        self.ctx.refresh()

    def _metric_chips(self) -> ft.Control:
        def pick(metric: str) -> None:
            self.ctx.selected_metric = metric
            self.ctx.refresh()

        return ft.Row([ft.Chip(label=text(label, size=TOKENS.caption), selected=self.ctx.selected_metric == key,
                               on_click=lambda _e, k=key: pick(k)) for key, label in MATRIX_METRICS.items()],
                      wrap=True, spacing=TOKENS.spacing_xs)

    def _cell(self, cell, selected: bool) -> ft.Control:
        background, foreground = STATUS_COLORS[cell.status]
        selectable = cell.status != "missing" or True
        body = ft.Column([text(cell.text, size=TOKENS.caption, color=foreground, weight=ft.FontWeight.W_600)], spacing=0,
                         horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        return ft.Container(
            body, width=104, height=44, bgcolor=background, alignment=ft.Alignment.CENTER, tooltip=cell.detail or None,
            border=ft.Border.all(2 if selected else 1, TOKENS.primary if selected else TOKENS.border),
            border_radius=ft.BorderRadius.all(TOKENS.radius_sm), ink=selectable,
            on_click=(lambda _e, a=cell.liquid_id, b=cell.suction_id: self._select(a, b)) if selectable else None)

    def _matrix(self) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        stale = session.freshness == Freshness.STALE
        grid = matrix_cells(session.result, self.ctx.selected_metric, fmt, stale)
        header = ft.Row([ft.Container(caption("液管＼吸氣管"), width=104),
                         *[ft.Container(text(size_label(sid), size=TOKENS.caption, weight=ft.FontWeight.W_600), width=104)
                           for sid in SIZE_IDS]], spacing=TOKENS.spacing_xs)
        rows = [header]
        for liquid_id, row in zip(SIZE_IDS, grid):
            rows.append(ft.Row([
                ft.Container(text(size_label(liquid_id), size=TOKENS.caption, weight=ft.FontWeight.W_600), width=104),
                *[self._cell(c, (c.liquid_id, c.suction_id) == (session.selection.liquid_size_id,
                                                                  session.selection.suction_size_id)) for c in row]],
                spacing=TOKENS.spacing_xs))
        legend = ft.Row([ft.Container(caption(label), bgcolor=STATUS_COLORS[key][0], padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                                      border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
                         for key, label in STATUS_LABELS.items() if key in ("valid", "flash", "invalid", "missing", "stale")],
                        wrap=True, spacing=TOKENS.spacing_xs)
        return panel("25 組管徑矩陣", self._metric_chips(), ft.Row([ft.Column(rows, spacing=TOKENS.spacing_xs)],
                                                                     scroll=ft.ScrollMode.ALWAYS), legend,
                     note="點選一格即切換目前管徑；無效格沒有 COP、功與下游狀態")

    def _geometry_note(self) -> ft.Control:
        entry_rows = []
        for sid in SIZE_IDS:
            entry = catalog_entry(sid)
            inner = "待核對" if entry.inner_diameter_in is None else f"{entry.inner_diameter_in:.3f} in"
            entry_rows.append([entry.label, entry.nominal_label, f"{entry.outer_diameter_in:.3f} in", inner,
                               "已核對" if entry.verification_status == "verified" else "資料待核對（不可計算）"])
        return panel("管規（ASTM B280 盤管）", PagedTable(["尺寸", "標稱外徑", "外徑", "內徑", "狀態"], entry_rows,
                                                         [60, 90, 90, 90, 190]),
                     note="內徑待核對的尺寸會顯示「資料不足」，不使用候選值")

    def _liquid_summary(self) -> ft.Control:
        result, fmt = self.ctx.session.result, self.ctx.fmt
        smallest = minimum_liquid_size(result)
        lines: list[ft.Control] = [text(
            f"整段不閃蒸的最小液管尺寸：{size_label(smallest)}" if smallest else "五種液管都無法在整段維持過冷（或缺資料）",
            weight=ft.FontWeight.W_600)]
        for sid in SIZE_IDS:
            line = result.liquid_lines[sid]
            if hasattr(line, "min_margin_k") and hasattr(line, "profile") and line.profile and not hasattr(line, "code"):
                lines.append(caption(f"{size_label(sid)}：最低過冷度 {fmt.delta_t(line.min_margin_k)}，位置 {fmt.length(line.min_margin_position_m)}"))
            else:
                lines.append(caption(f"{size_label(sid)}：{failure_message(line, fmt)}"))
        return panel("液管檢查（不閃蒸的最小尺寸）", *lines, note="只看液管本身是否全程維持過冷；不代表最佳或推薦")

    def _suction_compare(self) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        rows = suction_comparison_rows(session.result, session.selection.liquid_size_id, fmt)
        return panel(f"吸氣管並列比較（液管固定 {size_label(session.selection.liquid_size_id)}）", PagedTable(
            ["吸氣管", "狀態", "COP", "ΔCOP", "摩擦＋彎頭", "靜壓（帶號）", "最大流速", "最低流量需求比例"], rows,
            [110, 80, 70, 80, 110, 110, 110, 130]),
            note="摩擦與靜壓分開、靜壓帶正負號；本工具不給「推薦」，由工程師判斷")

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        if self.ctx.session.result is None:
            return ft.Column([self.no_result(), self._geometry_note()], spacing=TOKENS.spacing_md)
        banner = self.stale_banner()
        return ft.Column([*([banner] if banner else []), self._matrix(), self._liquid_summary(), self._suction_compare(),
                          self._geometry_note()], spacing=TOKENS.spacing_md, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
