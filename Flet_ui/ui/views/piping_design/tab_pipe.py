"""管路配置與選型：管徑選擇、25 組矩陣、液管最小不閃蒸尺寸與吸氣管並列比較（不給「推薦」）。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.presentation import (
    MATRIX_METRICS, METRIC_GROUPS, OIL_METRICS, OIL_REFERENCES, STATUS_LABELS, failure_message, matrix_cells, oil_ratio_text,
    size_label,
)
from application.engineering.piping_design.session import Freshness
from domain.engineering.piping_design.catalog import SIZE_IDS
from domain.engineering.piping_design.inputs import PipeSelection
from domain.engineering.piping_design.results import ValidCombination

from ...theme import TOKENS
from ..engineering.widgets import button, caption, chips, panel, text
from .context import PipingTab
from .tab_pipe_charts import ChartsSection

CELL_W, CELL_H, LABEL_W, INVALID_W = 92, 44, 100, 64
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

    # ----- 右側：目前組合／候選預覽 -----
    @staticmethod
    def _facts(combo, fmt, ref: float) -> ft.Control:
        rows = [("COP", f"{fmt.number(combo.cycle.performance.cop, 3)}（ΔCOP {fmt.percent(combo.delta_cop_percent)}）"),
                ("液管壓差", fmt.pressure_difference(combo.liquid.dp_total_pa, 2)),
                ("吸氣管壓差", fmt.pressure_difference(combo.suction.dp_total_pa, 2)),
                ("液管最低 SC", f"{fmt.delta_t(combo.liquid.min_margin_k)} @ {fmt.length(combo.liquid.min_margin_position_m)}"),
                (f"回油需求比例（{ref:g} m/s）", oil_ratio_text(combo, ref))]
        return ft.Column([ft.Row([ft.Container(caption(k), width=130), text(v, size=TOKENS.caption, weight=ft.FontWeight.W_600)],
                                 spacing=TOKENS.spacing_xs) for k, v in rows], spacing=3)

    def _side_card(self) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        ref = self.charts.oil_ref
        current = session.current_combination()
        preview = self._valid_preview()
        if preview is None:
            title = f"液管 {size_label(session.selection.liquid_size_id)}／吸氣管 {size_label(session.selection.suction_size_id)}"
            body: list[ft.Control] = [text(title, size=TOKENS.body, weight=ft.FontWeight.W_600)]
            body.append(self._facts(current, fmt, ref) if isinstance(current, ValidCombination)
                        else caption("目前組合無效，沒有 COP、功與下游狀態。"))
            body.append(caption("點矩陣任一格先預覽，按「套用此組合」才會改變目前組合，其他分頁跟著更新。"))
            return _side("目前組合", "已套用", TOKENS.success, TOKENS.success_soft, body)
        liquid_id, suction_id = preview
        combo = session.result.combination(liquid_id, suction_id)
        title = text(f"液管 {size_label(liquid_id)}／吸氣管 {size_label(suction_id)}", size=TOKENS.body, weight=ft.FontWeight.W_600)
        if not isinstance(combo, ValidCombination):
            return _side("候選預覽", "物理無效，不可套用", TOKENS.error, TOKENS.error_soft, [
                title, text("× " + failure_message(combo, fmt), size=TOKENS.caption, color=TOKENS.error),
                caption("此組合沒有 COP、功與下游狀態，也不拿無管路基準的數值補上。"),
                ft.Row([button("取消", self._cancel)])])
        delta = ""
        if isinstance(current, ValidCombination):
            delta = (f"和目前組合比：COP {combo.cycle.performance.cop - current.cycle.performance.cop:+.3f}，"
                     f"液管最低 SC {fmt.delta_t(combo.liquid.min_margin_k - current.liquid.min_margin_k)}。")
        return _side("候選預覽", "尚未套用", TOKENS.info, TOKENS.info_soft, [
            title, self._facts(combo, fmt, ref), *([caption(delta)] if delta else []),
            ft.Row([button("套用此組合", self._apply, primary=True), button("取消", self._cancel)], spacing=TOKENS.spacing_sm)])

    def _valid_preview(self) -> tuple[str, str] | None:
        session = self.ctx.session
        if self.preview is None:
            return None
        liquid_id, suction_id, fingerprint = self.preview
        if fingerprint != (session.result_fingerprint or "") or session.draft_dirty or session.freshness != Freshness.FRESH:
            self.preview = None
            return None
        return liquid_id, suction_id

    # ----- 矩陣 -----
    def _metric_chips(self) -> ft.Control:
        def pick(metric: str) -> None:
            self.ctx.selected_metric = metric
            self.ctx.refresh()

        groups = [ft.Row([ft.Container(caption(name), width=70),
                          chips(tuple((k, MATRIX_METRICS[k]) for k in keys), self.ctx.selected_metric, pick)],
                         wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER) for name, keys in METRIC_GROUPS]
        if self.ctx.selected_metric in OIL_METRICS:
            def pick_ref(value: str) -> None:
                self.charts.oil_ref = float(value)
                self.ctx.refresh()

            groups.append(ft.Row([ft.Container(caption("回油參考流速"), width=70),
                                  chips(tuple((f"{v:g}", label) for v, label in OIL_REFERENCES),
                                        f"{self.charts.oil_ref:g}", pick_ref)], wrap=True))
        return ft.Column(groups, spacing=TOKENS.spacing_xs)

    @staticmethod
    def _tint(shade: float) -> str:
        """主色與白色依相對大小混合（底色越深＝數值越大）。"""
        base = TOKENS.primary.lstrip("#")
        rgb = [int(base[i:i + 2], 16) for i in (0, 2, 4)]
        weight = 0.08 + 0.34 * shade
        return "#" + "".join(f"{round(255 + (c - 255) * weight):02X}" for c in rgb)

    def _cell(self, cell, selected: bool, previewed: bool = False) -> ft.Control:
        background, foreground = STATUS_COLORS[cell.status]
        if cell.shade is not None and cell.status in ("valid",):
            background = self._tint(cell.shade)
            foreground = TOKENS.text_primary
        label = f"{cell.symbol} {cell.text}".strip()
        return ft.Container(
            text(label, size=TOKENS.caption, color=foreground, weight=ft.FontWeight.W_600, selectable=False),
            width=CELL_W, height=CELL_H, bgcolor=background, alignment=ft.Alignment.CENTER, tooltip=cell.detail or None,
            border=ft.Border.all(3 if previewed else (2 if selected else 1),
                                 TOKENS.info if previewed else (TOKENS.text_primary if selected else TOKENS.border)),
            border_radius=ft.BorderRadius.all(TOKENS.radius_sm), ink=True,
            on_click=lambda _e, a=cell.liquid_id, b=cell.suction_id: self._select(a, b))

    def _matrix(self) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        stale = session.freshness == Freshness.STALE
        grid = matrix_cells(session.result, self.ctx.selected_metric, fmt, stale, self.charts.oil_ref)
        current = (session.selection.liquid_size_id, session.selection.suction_size_id)
        shown = self.preview[:2] if self.preview is not None else None
        label_col = ft.Column([ft.Container(caption("液管＼吸氣管"), width=LABEL_W, height=28),
                               *[ft.Container(text(size_label(sid), size=TOKENS.caption, weight=ft.FontWeight.W_600),
                                              width=LABEL_W, height=CELL_H, alignment=ft.Alignment.CENTER_LEFT)
                                 for sid in SIZE_IDS]], spacing=TOKENS.spacing_xs)
        columns: list[ft.Control] = [label_col]
        for index, suction_id in enumerate(SIZE_IDS):
            cells = [row[index] for row in grid]
            head = ft.Container(text(size_label(suction_id), size=TOKENS.caption, weight=ft.FontWeight.W_600),
                                width=CELL_W if not all(c.status == "invalid" for c in cells) else INVALID_W, height=28)
            if all(c.status == "invalid" for c in cells):  # 整欄物理無效合併成一條窄欄
                first = cells[0]
                height = CELL_H * len(cells) + TOKENS.spacing_xs * (len(cells) - 1)
                body: ft.Control = ft.Container(
                    ft.Column([text("×", size=TOKENS.body, color=TOKENS.error, weight=ft.FontWeight.W_700, selectable=False),
                               text("物理\n無效", size=TOKENS.caption, color=TOKENS.error, selectable=False),
                               text(f"{len(cells)} 組", size=TOKENS.caption, color=TOKENS.error, selectable=False)],
                              spacing=2, alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                    width=INVALID_W, height=height, bgcolor=TOKENS.error_soft, alignment=ft.Alignment.CENTER,
                    tooltip=first.detail, border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
                    border=ft.Border.all(3 if shown is not None and shown[1] == suction_id and shown[0] in
                                         [c.liquid_id for c in cells] else 1,
                                         TOKENS.info if shown is not None and shown[1] == suction_id else TOKENS.border),
                    ink=True, on_click=lambda _e, a=first.liquid_id, b=suction_id: self._select(a, b))
                columns.append(ft.Column([head, body], spacing=TOKENS.spacing_xs))
                continue
            columns.append(ft.Column([head, *[self._cell(c, (c.liquid_id, c.suction_id) == current,
                                                         shown is not None and (c.liquid_id, c.suction_id) == shown)
                                              for c in cells]], spacing=TOKENS.spacing_xs))
        oil_metric = self.ctx.selected_metric in OIL_METRICS
        legend_keys = ("oil_ok", "oil_below", "na", "invalid", "missing", "stale") if oil_metric else (
            "valid", "flash", "invalid", "missing", "stale")
        symbols = {"valid": "可計算：底色越深數值越大", "invalid": "× 物理無效", "oil_ok": "✓ 達到參考值", "oil_below": "! 未達參考值",
                   "flash": "× 閃蒸"}
        legend = ft.Row([ft.Container(caption(symbols.get(key, STATUS_LABELS[key])), bgcolor=STATUS_COLORS[key][0],
                                      padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                                      border_radius=ft.BorderRadius.all(TOKENS.radius_sm)) for key in legend_keys]
                        + [ft.Container(caption("深框＝目前已套用"), border=ft.Border.all(2, TOKENS.text_primary),
                                        padding=ft.Padding.symmetric(horizontal=6, vertical=2)),
                           ft.Container(caption("藍框＝預覽中"), border=ft.Border.all(2, TOKENS.info),
                                        padding=ft.Padding.symmetric(horizontal=6, vertical=2))],
                        wrap=True, spacing=TOKENS.spacing_xs)
        note = ("列＝液管、欄＝吸氣管。同一吸氣管欄的 COP 相同（液管不影響 COP，是模型特性）。"
                if self.ctx.selected_metric in ("cop", "delta_cop") else "列＝液管、欄＝吸氣管。")
        notice = []
        if oil_metric and session.current_combination() is not None and all(
                c.status == "na" for row in grid for c in row if c.status != "invalid"):
            notice.append(caption("目前吸氣管沒有上升段，回油三項全部「不適用」（不是 0）。到分頁 1 改成室內機在下即可比較。",
                                  color=TOKENS.info))
        return panel("25 組管徑矩陣", self._metric_chips(), *notice,
                     ft.Row([ft.Row(columns, spacing=TOKENS.spacing_xs)], scroll=ft.ScrollMode.AUTO), legend, note=note)

    def _current_bar(self) -> ft.Control | None:
        session, fmt = self.ctx.session, self.ctx.fmt
        combo = session.current_combination()
        title = f"目前組合：液管 {size_label(session.selection.liquid_size_id)}／吸氣管 {size_label(session.selection.suction_size_id)}"
        if not isinstance(combo, ValidCombination):
            return ft.Container(text(title + "（無效）", weight=ft.FontWeight.W_600, color=TOKENS.error),
                                padding=TOKENS.spacing_sm, bgcolor=TOKENS.error_soft,
                                border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
        items = [f"COP {fmt.number(combo.cycle.performance.cop, 3)}（ΔCOP {fmt.percent(combo.delta_cop_percent)}）",
                 f"液管最低 SC {fmt.delta_t(combo.liquid.min_margin_k)}",
                 f"吸氣管壓差 {fmt.pressure_difference(combo.suction.dp_total_pa, 2)}"]
        return ft.Container(ft.Row([text(title, weight=ft.FontWeight.W_600), *[caption(i) for i in items]], wrap=True,
                                   spacing=TOKENS.spacing_md, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                            padding=TOKENS.spacing_sm, bgcolor=TOKENS.primary_soft,
                            border_radius=ft.BorderRadius.all(TOKENS.radius_sm))

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        if self.ctx.session.result is None:
            return ft.Column([self.no_result(), self.charts.specs()], spacing=TOKENS.spacing_md)
        banner = self.stale_banner()
        stale = self.ctx.session.freshness == Freshness.STALE
        top = ft.Row([ft.Container(self._matrix(), expand=8),
                      ft.Container(self._side_card(), expand=4, alignment=ft.Alignment.TOP_CENTER)],
                     vertical_alignment=ft.CrossAxisAlignment.START, spacing=TOKENS.spacing_md)
        sections: list[ft.Control] = [self._current_bar(), top]
        if not stale:
            sections += [self.charts.liquid(), self.charts.suction(), self.charts.oil()]
        sections.append(self.charts.specs())
        return ft.Column([*([banner] if banner else []), *sections], spacing=TOKENS.spacing_md,
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


def _side(title: str, tag: str, color: str, soft: str, body: list[ft.Control]) -> ft.Container:
    head = ft.Row([text(title, size=16, weight=ft.FontWeight.W_600),
                   ft.Container(text(tag, size=TOKENS.caption, color=color, weight=ft.FontWeight.W_600, selectable=False),
                                bgcolor=soft, padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                                border_radius=ft.BorderRadius.all(10))], spacing=TOKENS.spacing_sm, wrap=True)
    return ft.Container(ft.Column([head, *body], spacing=TOKENS.spacing_sm), padding=TOKENS.spacing_md,
                        border=ft.Border.all(1, TOKENS.border), border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
                        bgcolor=TOKENS.surface)
