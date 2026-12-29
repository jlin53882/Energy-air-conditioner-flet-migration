"""管路配置與選型：25 組矩陣、目前組合／候選預覽、液管最小不閃蒸尺寸、吸氣管並列比較（版面照樣稿 t2.js，不給「推薦」）。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.presentation import (
    METRIC_GROUPS, OIL_METRICS, OIL_REFERENCES, failure_message, matrix_cells, metric_label, oil_ratio_text, shade_weight,
    route_text, share_change, size_label, thin_check, thin_name,
)
from application.engineering.piping_design.session import Freshness, JobState
from domain.engineering.piping_design.catalog import SIZE_IDS, catalog_entry
from domain.engineering.piping_design.inputs import IndoorPosition, PipeSelection
from domain.engineering.piping_design.results import ValidCombination

from application.engineering.piping_design.auto_liquid import auto_liquid_notice, dt_text
from application.engineering.piping_design.heating_view import heating_warning
from application.engineering.piping_design.plain import plain_number
from . import spec as ds
from .context import PipingTab
from .kit import W5, border, box, button, callout, card, hint, seg, tag, txt
from .spec import C
from .tab_pipe_charts import ChartsSection
from .units import compact_size, split_unit

CELL_H, LABEL_W, INVALID_W, HEAD_H, GAP, SIDE_W = 48, 112, 30, 34, 4, 22
GOOD, BAD = "oil_ok", "oil_below"
BUSY = (JobState.RUNNING, JobState.CANCELLING)


def _pair(liquid_id: str, suction_id: str, thin: str = "液管") -> str:
    """「液管 X／吸氣管 Y」：逐格文字不加（細）（粗），因為某格的液管可能比吸氣管粗；哪排是哪條管由角落與欄列標題說明。"""
    return f"{thin} {_name(liquid_id)}／吸氣管 {_name(suction_id)}"


def _mix(shade: float) -> str:
    """主色與白色依相對大小混合（樣稿 ``color-mix(pr n%, sf)``，n＝8～42）。"""
    share = shade_weight(shade)
    base = [int(C.pr[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(255 + (c - 255) * share):02X}" for c in base)


def _name(size_id: str) -> str:
    return compact_size(size_label(size_id))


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
        if session.job_state in BUSY:
            self.ctx.notify("計算進行中，完成後將重新選擇液管與吸氣管；請等計算完成再套用。")
        elif (preview is not None and preview[2] == (session.result_fingerprint or "") and not session.draft_dirty
                and session.freshness == Freshness.FRESH):
            self.ctx.session.set_selection(PipeSelection(preview[0], preview[1]))
        else:
            self.ctx.notify("結果已更新，候選預覽已失效，請重新選擇。")
        self.ctx.refresh()

    def _cancel(self, _e=None) -> None:
        self.preview = None
        self.ctx.refresh()

    def _valid_preview(self) -> tuple[str, str] | None:
        session = self.ctx.session
        if self.preview is None:
            return None
        liquid_id, suction_id, fingerprint = self.preview
        if fingerprint != (session.result_fingerprint or "") or session.draft_dirty or session.freshness != Freshness.FRESH:
            self.preview = None
            return None
        return liquid_id, suction_id

    @property
    def _thin(self) -> str:
        result = self.ctx.session.result
        return thin_name(result.conditions if result is not None else self.ctx.session.conditions)

    # ----- 目前組合列 -----
    def _current_bar(self) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        combo = session.current_combination()
        c = session.conditions
        above = c.indoor_position == IndoorPosition.ABOVE
        title = "目前組合：" + _pair(session.selection.liquid_size_id, session.selection.suction_size_id, self._thin)
        items: list[ft.Control] = [txt(title, ds.BODY, C.ink, W5)]

        def item(label: str, value: str, tail: str = "") -> ft.Control:
            return ft.Row([ft.Container(txt(label, 12, C.mu), margin=ft.Margin.only(right=4)),
                           txt(value, ds.BODY, C.ink, mono=True), *([txt(tail, ds.BODY, C.ink)] if tail else [])], spacing=0, tight=True,
                          vertical_alignment=ft.CrossAxisAlignment.CENTER)

        if isinstance(combo, ValidCombination):
            items += [item("COP", fmt.number(combo.cycle.performance.cop, 3), f"（ΔCOP {fmt.percent(combo.delta_cop_percent)}）"),
                      item(*thin_check(combo.liquid, fmt)[:2]),
                      item("吸氣管壓差", split_unit(fmt.pressure_difference(combo.suction.dp_total_pa, 2))[0],
                           " " + split_unit(fmt.pressure_difference(combo.suction.dp_total_pa, 2))[1])]
        else:
            items.append(txt("（無效）", ds.BODY, C.er, W5))
        items.append(ft.Container(hint(route_text(c, fmt) if c.route else f"{'室內機在上' if above else '室內機在下'} {fmt.length(c.vertical_length_m)}，"
                                       f"吸氣管為{'下降' if above else '上升'}段"), expand=True, alignment=ft.Alignment.CENTER_RIGHT))
        inner = ft.Container(ft.Row(items, spacing=18, run_spacing=8, wrap=False, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                             bgcolor=C.sf, padding=ft.Padding.symmetric(vertical=10, horizontal=14), expand=True)
        return ft.Container(ft.Row([ft.Container(width=4, bgcolor=C.pr), inner], spacing=0, tight=False),
                            border=border(C.bd), border_radius=ft.BorderRadius.all(8), clip_behavior=ft.ClipBehavior.HARD_EDGE)

    # ----- 矩陣 -----
    def _metric_groups(self) -> ft.Control:
        def pick(metric: str) -> None:
            self.ctx.selected_metric = metric
            self.ctx.refresh()

        def group(name: str, control: ft.Control) -> ft.Control:
            return ft.Row([hint(name), control], spacing=6, tight=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)

        rows = [group(name, seg(tuple((k, metric_label(k, self.ctx.session.result.conditions)) for k in keys), self.ctx.selected_metric, pick, small=True))
                for name, keys in METRIC_GROUPS]
        out: list[ft.Control] = [ft.Row(rows, spacing=14, run_spacing=8, wrap=True)]
        if self.ctx.selected_metric in OIL_METRICS:
            def pick_ref(value: str) -> None:
                self.charts.oil_ref = float(value)
                self.ctx.refresh()

            out.append(ft.Row([group("回油參考流速", seg(tuple((plain_number(v, 6), label) for v, label in OIL_REFERENCES),
                                                          plain_number(self.charts.oil_ref, 6), pick_ref, small=True))]))
        return ft.Column(out, spacing=8, tight=True)

    @staticmethod
    def _value_and_unit(text: str) -> tuple[str, str]:
        if text.endswith("%"):
            return text[:-1], "%"
        return split_unit(text)

    def _cell(self, cell, current: bool, previewed: bool) -> ft.Control:
        if cell.status == "na":
            body: ft.Control = txt("不適用", 12, C.mu)
            bg = C.sf2
        else:
            value, unit = self._value_and_unit(cell.text)
            body = ft.Column([txt(value, 14, C.ink, W5, mono=True, selectable=False),
                              txt(unit or " ", 10.5, C.ink2, selectable=False)], spacing=0, tight=True,
                             horizontal_alignment=ft.CrossAxisAlignment.CENTER)
            bg = (_mix(cell.shade) if cell.shade is not None and cell.status != BAD else
                  C.was if cell.status in (BAD, "stale") else C.ers if cell.status not in ("valid", GOOD) else C.sf2)
        layers: list[ft.Control] = [ft.Container(body, alignment=ft.Alignment.CENTER, expand=True)]
        if current:
            layers.append(ft.Container(txt("目前", 9.5, C.sf, selectable=False), bgcolor=C.ink, left=-1, top=-1,
                                       padding=ft.Padding.symmetric(horizontal=4), border_radius=ft.BorderRadius.only(top_left=5,
                                                                                                                      bottom_right=5)))
        if cell.symbol and cell.symbol != "×":
            layers.append(ft.Container(txt(cell.symbol, 11, C.ok if cell.symbol == "✓" else C.wa, selectable=False), right=4, top=2))
        edge = C.lo if previewed else C.ink if current else ft.Colors.TRANSPARENT
        return ft.Container(ft.Stack(layers, expand=True), height=CELL_H, bgcolor=bg, border_radius=ft.BorderRadius.all(6),
                            border=border(edge, 2 if previewed or current else 1), tooltip=_pair(cell.liquid_id, cell.suction_id, self._thin) + (f"\n{cell.detail}" if cell.detail else ""),
                            on_click=lambda _e, a=cell.liquid_id, b=cell.suction_id: self._select(a, b))

    def _side_label(self) -> ft.Control:
        """列標題左側的「液管（細管）」或「細管（兩相）」直排字（與列對齊：跳過欄標題那一列）。"""
        chars = [txt(ch, 12, C.ink2, W5, selectable=False) for ch in ("細管（兩相）" if self._thin == "細管" else "液管（細管）")]
        span = CELL_H * len(SIZE_IDS) + GAP * (len(SIZE_IDS) - 1)
        return ft.Column([ft.Container(height=HEAD_H + GAP),
                          ft.Container(ft.Column(chars, spacing=1, tight=True, alignment=ft.MainAxisAlignment.CENTER,
                                                 horizontal_alignment=ft.CrossAxisAlignment.CENTER), height=span, width=SIDE_W,
                                       alignment=ft.Alignment.CENTER)], spacing=0, tight=True)

    def _matrix(self) -> ft.Control:
        session, fmt = self.ctx.session, self.ctx.fmt
        grid = matrix_cells(session.result, self.ctx.selected_metric, fmt, session.freshness == Freshness.STALE, self.charts.oil_ref)
        current = (session.selection.liquid_size_id, session.selection.suction_size_id)
        shown = self.preview[:2] if self.preview is not None else None

        def head(sid: str) -> ft.Control:
            entry = catalog_entry(sid)
            return ft.Container(ft.Column([txt(entry.label, 12, C.ink2, W5), txt(entry.nominal_label, 12, C.mu)], spacing=0, tight=True,
                                          horizontal_alignment=ft.CrossAxisAlignment.CENTER), height=HEAD_H, alignment=ft.Alignment.CENTER)

        columns: list[ft.Control] = [ft.Column([
            ft.Container(ft.Column([txt("↓ 細管（兩相）" if self._thin == "細管" else "↓ 液管（細管）", 11, C.mu, no_wrap=True), txt("吸氣管（粗管）→", 11, C.mu, no_wrap=True)], spacing=0, tight=True), height=HEAD_H,
                         alignment=ft.Alignment.CENTER_LEFT),
            *[ft.Container(ft.Column([txt(catalog_entry(sid).label, 12, C.ink2), txt(catalog_entry(sid).nominal_label, 12, C.mu)],
                                     spacing=0, tight=True, alignment=ft.MainAxisAlignment.CENTER), height=CELL_H)
              for sid in SIZE_IDS]], spacing=GAP, tight=True, width=LABEL_W)]
        for index, suction_id in enumerate(SIZE_IDS):
            cells = [row[index] for row in grid]
            if all(c.status == "invalid" for c in cells):  # 整欄物理無效合併成一條窄欄（直排文字）
                label = "× 物理無效（%d 組）" % len(cells)
                chars = [txt(ch, 12, C.er, selectable=False) for ch in label.replace(" ", "")]
                span = CELL_H * len(cells) + GAP * (len(cells) - 1)
                picked = shown is not None and shown[1] == suction_id
                body = ft.Container(ft.Column(chars, spacing=2, tight=True, alignment=ft.MainAxisAlignment.CENTER,
                                              horizontal_alignment=ft.CrossAxisAlignment.CENTER), height=span, bgcolor=C.ers,
                                    alignment=ft.Alignment.CENTER, border_radius=ft.BorderRadius.all(6),
                                    border=border(C.lo if picked else ft.Colors.TRANSPARENT, 2 if picked else 1),
                                    tooltip=f"吸氣管 {_name(suction_id)} 整欄物理無效\n{cells[0].detail}",
                                    on_click=lambda _e, a=cells[0].liquid_id, b=suction_id: self._select(a, b))
                columns.append(ft.Column([head(suction_id), body], spacing=GAP, tight=True, width=INVALID_W))
                continue
            columns.append(ft.Column([head(suction_id), *[self._cell(c, (c.liquid_id, c.suction_id) == current,
                                                                      shown == (c.liquid_id, c.suction_id)) for c in cells]],
                                     spacing=GAP, tight=True, expand=1))
        legend_items: list[ft.Control] = [tag("可計算：底色越深數值越大"), tag("× 物理無效", "er"), tag("✓ 達到參考值", "ok"), tag("! 未達參考值", "w"),
                                          tag("不適用（無吸氣上升段）"), tag("資料不足"), tag("已過期", "w"),
                                          box(txt("目前（已套用）", 11, C.ink2), None, C.ink, radius=4, pad=(1, 7), bd_width=2),
                                          box(txt("預覽中", 11, C.ink2), None, C.lo, radius=4, pad=(1, 7), bd_width=2)]
        oil_metric = self.ctx.selected_metric in OIL_METRICS
        extra: list[ft.Control] = []
        if oil_metric:
            extra.append(ft.Container(callout("info", "i", txt("室內機在上，吸氣管沒有上升段，回油三項全部「不適用」（不是 0）。到分頁 1 改成室內機在下即可比較。"
                                                              if all(c.status in ("na", "invalid") for row in grid for c in row)
                                                              else "回油三項只看吸氣上升段；不適用的格子不是 0，也不是回油失敗。", 13, C.lo)),
                                      margin=ft.Margin.only(bottom=10)))
        return card("25 組管徑矩陣", ft.Container(self._metric_groups(), margin=ft.Margin.only(bottom=10)), *extra,
                    ft.Row([ft.Container(width=SIDE_W + LABEL_W + GAP),
                            ft.Container(txt("吸氣管（粗管）", 12, C.ink2, W5), expand=True, alignment=ft.Alignment.CENTER)], spacing=0),
                    ft.Row([self._side_label(), ft.Row(columns, spacing=GAP, vertical_alignment=ft.CrossAxisAlignment.START, expand=True)],
                           spacing=GAP, vertical_alignment=ft.CrossAxisAlignment.START),
                    ft.Container(ft.Row(legend_items, spacing=6, run_spacing=6, wrap=True), margin=ft.Margin.only(top=10)),
                    sub=f"列＝{self._thin}、欄＝吸氣管。同一吸氣管欄的 COP 相同（{self._thin}不影響 COP，是模型特性）。")

    # ----- 右側：目前組合／候選預覽 -----
    def _facts(self, combo) -> ft.Control:
        fmt, ref = self.ctx.fmt, self.charts.oil_ref
        ratio = oil_ratio_text(combo, ref)
        name, value, note = thin_check(combo.liquid, fmt)
        rows = [("COP", f"{fmt.number(combo.cycle.performance.cop, 3)}（ΔCOP {fmt.percent(combo.delta_cop_percent)}）", True),
                (f"{self._thin}壓差", fmt.pressure_difference(combo.liquid.dp_total_pa, 2), True),
                ("吸氣管壓差", fmt.pressure_difference(combo.suction.dp_total_pa, 2), True),
                *([] if combo.liquid.two_phase else
                  [("液管摩擦等效 ΔTsat", dt_text(combo.liquid.profile[-1].friction_delta_t_k, fmt), True)]),
                ("吸氣管摩擦等效 ΔTsat", dt_text(combo.suction.profile[-1].friction_delta_t_k, fmt), True),
                (name, value + note, True),
                (f"回油需求比例（{plain_number(ref, 6)} m/s）", ratio, ratio != "不適用")]
        return ft.Column([ft.Row([txt(k, ds.TABLE, C.mu), ft.Container(txt(v, ds.TABLE, C.ink, mono=mono), expand=True,
                                                                        alignment=ft.Alignment.CENTER_RIGHT)], spacing=12)
                          for k, v, mono in rows], spacing=4, tight=True)

    def _heating_note(self, liquid_id: str, suction_id: str) -> list[ft.Control]:
        """冷暖機：這組管徑在暖房不合格時的提醒。"""
        text = heating_warning(self.ctx.session.result, liquid_id, suction_id, self.ctx.fmt)
        return [callout("w", "!", txt(text, 12, C.wa))] if text else []

    def _side_card(self) -> ft.Control:
        session = self.ctx.session
        current, preview = session.current_combination(), self._valid_preview()
        heading = lambda text: ft.Container(txt(text, 14, C.ink, W5), margin=ft.Margin.only(bottom=6))  # noqa: E731
        if preview is None:
            body: list[ft.Control] = [heading(_pair(session.selection.liquid_size_id, session.selection.suction_size_id, self._thin))]
            body.append(ft.Container(self._facts(current), margin=ft.Margin.symmetric(vertical=8)) if isinstance(current, ValidCombination)
                        else hint("目前組合無效，沒有 COP、功與下游狀態。"))
            body += self._heating_note(session.selection.liquid_size_id, session.selection.suction_size_id)
            body.append(hint("點矩陣任一格先預覽，按「套用此組合」才會改變目前組合，其他分頁跟著更新。"))
            return card("目前組合", *body, right=tag("已套用", "pr"))
        liquid_id, suction_id = preview
        combo = session.result.combination(liquid_id, suction_id)
        title = heading(_pair(liquid_id, suction_id, self._thin))
        if not isinstance(combo, ValidCombination):
            return card("候選預覽", title,
                        ft.Container(callout("er", "×", txt(failure_message(combo, self.ctx.fmt), 13, C.er)), margin=ft.Margin.symmetric(vertical=8)),
                        hint("此組合沒有 COP、功與下游狀態，也不拿無管路基準的數值補上。"),
                        ft.Container(ft.Row([button("取消", self._cancel)]), margin=ft.Margin.only(top=12)),
                        right=tag("物理無效，不可套用", "er"))
        extra: list[ft.Control] = []
        if isinstance(current, ValidCombination):
            delta = (f"和目前組合比：COP {combo.cycle.performance.cop - current.cycle.performance.cop:+.3f}，"
                     + (f"細管占可用壓差 {share_change(combo.liquid, current.liquid)}。" if combo.liquid.two_phase
                        else f"液管最低 SC {self.ctx.fmt.delta_t(combo.liquid.min_margin_k - current.liquid.min_margin_k)}。"))
            extra.append(callout("info", "i", txt(delta, 12, C.lo)))
        extra += self._heating_note(liquid_id, suction_id)
        return card("候選預覽", title, ft.Container(self._facts(combo), margin=ft.Margin.symmetric(vertical=8)), *extra,
                    ft.Container(ft.Row([button("套用此組合", self._apply, "pri", disabled=self.ctx.session.job_state in BUSY), button("取消", self._cancel)], spacing=8),
                                 margin=ft.Margin.only(top=12)), right=tag("尚未套用", "lo"))

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        if self.ctx.session.result is None:
            return ft.Column([self.no_result(), self.charts.specs()], spacing=ds.VIEW_GAP)
        banner = self.stale_banner()
        stale = self.ctx.session.freshness == Freshness.STALE
        top = ft.Row([ft.Container(self._matrix(), expand=8), ft.Container(self._side_card(), expand=4)], spacing=ds.GRID_GAP,
                     vertical_alignment=ft.CrossAxisAlignment.START)
        notice = auto_liquid_notice(self.ctx.session, self.ctx.fmt)
        sections: list[ft.Control] = [self._current_bar()]
        if notice is not None:
            sections.append(callout("er" if notice[0] == "er" else "w" if notice[0] == "w" else "info",
                                    "×" if notice[0] == "er" else "!" if notice[0] == "w" else "i", txt(notice[1], 13, C.er if notice[0] == "er" else C.lo)))
        sections.append(top)
        if not stale:
            sections += [self.charts.liquid(), self.charts.suction(), self.charts.oil()]
        sections.append(self.charts.specs())
        return ft.Column([*([banner] if banner else []), *sections], spacing=ds.VIEW_GAP,
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
