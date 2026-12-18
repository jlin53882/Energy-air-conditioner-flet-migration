"""管路配置與選型：管徑選擇、25 組矩陣、液管最小不閃蒸尺寸與吸氣管並列比較（不給「推薦」）。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.presentation import (
    MATRIX_METRICS, METRIC_GROUPS, OIL_METRICS, OIL_REFERENCES, STATUS_LABELS, matrix_cells, oil_ratio_text, size_label,
)
from application.engineering.piping_design.session import Freshness
from domain.engineering.piping_design.catalog import SIZE_IDS
from domain.engineering.piping_design.inputs import PipeSelection

from ...theme import TOKENS
from ..engineering.widgets import button, caption, chips, panel, text
from .context import PipingTab
from .tab_pipe_charts import ChartsSection

STATUS_COLORS = {
    "valid": (TOKENS.success_soft, TOKENS.success), "flash": (TOKENS.error_soft, TOKENS.error),
    "saturation": (TOKENS.error_soft, TOKENS.error), "invalid": (TOKENS.error_soft, TOKENS.error),
    "failure": (TOKENS.error_soft, TOKENS.error), "missing": (TOKENS.surface_muted, TOKENS.text_muted),
    "stale": (TOKENS.warning_soft, TOKENS.warning), "pending": (TOKENS.surface_variant, TOKENS.text_muted),
    "oil_ok": (TOKENS.success_soft, TOKENS.success), "oil_below": (TOKENS.warning_soft, TOKENS.warning),
    "na": (TOKENS.surface_muted, TOKENS.text_muted),
}


class PipeTab(PipingTab):
    """管路配置與選型任務區。"""

    key = "pipe"
    label = "管路配置與選型"

    def __init__(self, ctx) -> None:
        """建立。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        super().__init__(ctx)
        self.charts = ChartsSection(ctx)
        self.preview: tuple[str, str, str] | None = None
        """(液管, 吸氣管, 預覽時的結果指紋)；預覽不改目前組合。"""

    def _select(self, liquid_id: str, suction_id: str) -> None:
        self.preview = (liquid_id, suction_id, self.ctx.session.result_fingerprint or "")
        self.ctx.refresh()

    def _apply(self, _e=None) -> None:
        preview = self.preview
        self.preview = None
        session = self.ctx.session
        if (preview is not None and preview[2] == (session.result_fingerprint or "") and not session.draft_dirty
                and session.freshness == Freshness.FRESH):
            self.ctx.session.set_selection(PipeSelection(preview[0], preview[1]))
        else:
            self.ctx.notify("結果已更新，候選預覽已失效，請重新選擇。")
        self.ctx.refresh()

    def _cancel(self, _e=None) -> None:
        self.preview = None
        self.ctx.refresh()

    def _preview_panel(self) -> ft.Control | None:
        session, fmt = self.ctx.session, self.ctx.fmt
        if self.preview is None:
            return None
        liquid_id, suction_id, fingerprint = self.preview
        if fingerprint != (session.result_fingerprint or "") or session.draft_dirty or session.freshness != Freshness.FRESH:
            self.preview = None
            return None
        combo = session.result.combination(liquid_id, suction_id)
        from application.engineering.piping_design.presentation import failure_message
        from domain.engineering.piping_design.results import ValidCombination

        title = f"候選預覽：液管 {size_label(liquid_id)} ／ 吸氣管 {size_label(suction_id)}（尚未套用）"
        if not isinstance(combo, ValidCombination):
            return panel(title, text(failure_message(combo, fmt), color=TOKENS.error),
                         ft.Row([button("取消", self._cancel)]), note="此組合無效，不可套用；沒有 COP、功與下游狀態")
        oil_text = f"回油需求比例（7.62 m/s）：{oil_ratio_text(combo, 7.62)}"
        return panel(title, caption(
            f"COP {fmt.number(combo.cycle.performance.cop, 3)}（ΔCOP {fmt.percent(combo.delta_cop_percent)}）；"
            f"液管壓差 {fmt.pressure_difference(combo.liquid.dp_total_pa, 2)}、吸氣管壓差 "
            f"{fmt.pressure_difference(combo.suction.dp_total_pa, 2)}；液管最低 SC {fmt.delta_t(combo.liquid.min_margin_k)} "
            f"@ {fmt.length(combo.liquid.min_margin_position_m)}；{oil_text}"),
            ft.Row([button("套用此組合", self._apply, primary=True), button("取消", self._cancel)], spacing=TOKENS.spacing_sm),
            note="點選矩陣只預覽；按「套用」才改變目前管徑組合")

    def _metric_chips(self) -> ft.Control:
        def pick(metric: str) -> None:
            self.ctx.selected_metric = metric
            self.ctx.refresh()

        groups = [ft.Row([caption(name), chips(tuple((k, MATRIX_METRICS[k]) for k in keys), self.ctx.selected_metric, pick)],
                         wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER) for name, keys in METRIC_GROUPS]
        if self.ctx.selected_metric in OIL_METRICS:
            def pick_ref(value: str) -> None:
                self.charts.oil_ref = float(value)
                self.ctx.refresh()

            groups.append(ft.Row([caption("參考流速"), chips(tuple((f"{v:g}", label) for v, label in OIL_REFERENCES),
                                                          f"{self.charts.oil_ref:g}", pick_ref)], wrap=True))
        return ft.Column(groups, spacing=TOKENS.spacing_xs)

    def _cell(self, cell, selected: bool, previewed: bool = False) -> ft.Control:
        background, foreground = STATUS_COLORS[cell.status]
        selectable = cell.status != "missing" or True
        body = ft.Column([text(cell.text, size=TOKENS.caption, color=foreground, weight=ft.FontWeight.W_600)], spacing=0,
                         horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        return ft.Container(
            body, width=104, height=44, bgcolor=background, alignment=ft.Alignment.CENTER, tooltip=cell.detail or None,
            border=ft.Border.all(3 if previewed else (2 if selected else 1),
                                 TOKENS.info if previewed else (TOKENS.primary if selected else TOKENS.border)),
            border_radius=ft.BorderRadius.all(TOKENS.radius_sm), ink=selectable,
            on_click=(lambda _e, a=cell.liquid_id, b=cell.suction_id: self._select(a, b)) if selectable else None)

    def _matrix(self) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        stale = session.freshness == Freshness.STALE
        grid = matrix_cells(session.result, self.ctx.selected_metric, fmt, stale, self.charts.oil_ref)
        header = ft.Row([ft.Container(caption("液管＼吸氣管"), width=104),
                         *[ft.Container(text(size_label(sid), size=TOKENS.caption, weight=ft.FontWeight.W_600), width=104)
                           for sid in SIZE_IDS]], spacing=TOKENS.spacing_xs)
        rows = [header]
        for liquid_id, row in zip(SIZE_IDS, grid):
            rows.append(ft.Row([
                ft.Container(text(size_label(liquid_id), size=TOKENS.caption, weight=ft.FontWeight.W_600), width=104),
                *[self._cell(c, (c.liquid_id, c.suction_id) == (session.selection.liquid_size_id,
                                                                  session.selection.suction_size_id),
                             self.preview is not None and (c.liquid_id, c.suction_id) == self.preview[:2]) for c in row]],
                spacing=TOKENS.spacing_xs))
        legend = ft.Row([ft.Container(caption(label), bgcolor=STATUS_COLORS[key][0], padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                                      border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
                         for key, label in STATUS_LABELS.items()
                         if key in (("oil_ok", "oil_below", "na", "invalid", "missing", "stale") if self.ctx.selected_metric in OIL_METRICS
                                    else ("valid", "flash", "invalid", "missing", "stale"))],
                        wrap=True, spacing=TOKENS.spacing_xs)
        return panel("25 組管徑矩陣", self._metric_chips(), ft.Row([ft.Column(rows, spacing=TOKENS.spacing_xs)],
                                                                     scroll=ft.ScrollMode.ALWAYS), legend,
                     note="點選一格先預覽（藍框）、按「套用」才變成目前組合（深色框＝目前已套用）；無效格沒有 COP、功與下游狀態；同一吸氣管欄的 COP 相同是模型特性")

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        if self.ctx.session.result is None:
            return ft.Column([self.no_result(), self.charts.specs()], spacing=TOKENS.spacing_md)
        banner = self.stale_banner()
        stale = self.ctx.session.freshness == Freshness.STALE
        sections = [self._matrix(), *([p] if (p := self._preview_panel()) is not None else [])]
        if not stale:
            sections += [self.charts.liquid(), self.charts.suction(), self.charts.pressure(), self.charts.oil()]
        sections.append(self.charts.specs())
        return ft.Column([*([banner] if banner else []), *sections], spacing=TOKENS.spacing_md,
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
