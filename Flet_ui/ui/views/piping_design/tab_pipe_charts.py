"""管路配置與選型的圖表區：液管最低過冷度、吸氣管並列比較、回油專項、管規與銅管剖面（版面照樣稿 t2.js）。

資料都來自應用層的 ``comparison``（全精度結果、已換算單位）；圖用原生畫布畫成向量（見 ``chart_scene``）。
"""

from __future__ import annotations

from dataclasses import replace

import flet as ft

from application.engineering.piping_design import comparison
from application.engineering.piping_design.auto_liquid import dt_text, sizing_status
from application.engineering.piping_design.chart_scene import tube_scene, vbars_scene
from application.engineering.piping_design.presentation import (
    OIL_REFERENCES, failure_message, is_outdoor, minimum_liquid_size, share_of, size_label, thin_check, thin_name,
)
from domain.engineering.piping_design.catalog import SIZE_IDS
from domain.engineering.piping_design.results import LineSolution, ValidCombination, design_issues, max_thin_dp_share

from application.engineering.piping_design.plain import plain_number
from . import spec as ds
from .kit import W5, button, callout, card, hint, num, rich, seg, tag, txt
from .kit_table import Col, legend_item, scroll_table, table
from .scene_view import render_scene
from .spec import C
from .units import compact_size, split_unit

CHART_HEIGHT = 200
COLUMN_GAP = 18
BAR_LIMIT = 90  # 資料長條最長像素


def _title(value: str) -> ft.Control:
    return txt(value, 13, C.ink, W5)


def _name(sid: str) -> str:
    return compact_size(size_label(sid))


class ChartsSection:
    """圖表區（由 PipeTab 持有；狀態：壓差管別、回油參考流速、銅管剖面）。"""

    def __init__(self, ctx) -> None:
        """建立。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        self.ctx = ctx
        self.dp_role = "suction"
        self.oil_ref = 7.62
        self.specs_open = False

    @property
    def _tag(self) -> str:
        return self.ctx.session.result_fingerprint or ""

    def _half(self) -> float:
        return (self.ctx.content_width() - COLUMN_GAP) / 2

    @staticmethod
    def _pair(left: ft.Control, right: ft.Control) -> ft.Control:
        return ft.Row([ft.Container(left, expand=1), ft.Container(right, expand=1)], spacing=COLUMN_GAP,
                      vertical_alignment=ft.CrossAxisAlignment.START)

    def _bars(self, spec, colors, **kw) -> ft.Control:
        return render_scene(vbars_scene(spec, self._half(), CHART_HEIGHT, colors, **kw))

    # ----- 液管 -----
    def liquid(self) -> ft.Control:
        """液管檢查：結論句與含資料長條的表（一份就夠，不另畫長條圖）。"""
        session, fmt = self.ctx.session, self.ctx.fmt
        result = session.result
        if is_outdoor(result.conditions):
            return self._thin()
        smallest = minimum_liquid_size(result)
        if smallest is None:
            head = "目前沒有液管尺寸能在整段維持過冷（或缺資料）；各尺寸原因見下表。"
        else:
            line = result.liquid_lines[smallest]
            head = (f"整段不閃蒸的最小液管尺寸：{_name(smallest)}（沿程最低 SC {fmt.delta_t(line.min_margin_k)}，"
                    f"位置 {fmt.length(line.min_margin_position_m)}）")
        values = [x.min_margin_k for x in result.liquid_lines.values() if isinstance(x, LineSolution)]
        top = max(values) if values else 1.0
        rows: list[list] = []
        previous = None
        for sid in SIZE_IDS:
            line = result.liquid_lines[sid]
            name: ft.Control = ft.Row([rich(_name(sid), ds.TABLE, C.ink), *([tag("最小不閃蒸", "ok")] if sid == smallest else [])],
                                      spacing=6, tight=True)
            if isinstance(line, LineSolution):
                bar = ft.Row([ft.Container(width=max(2.0, share_of(line.min_margin_k, top) * BAR_LIMIT), height=8, bgcolor=C.pr, opacity=0.75,
                                           border_radius=ft.BorderRadius.all(2)),
                              txt(fmt.delta_t(line.min_margin_k), ds.TABLE, C.ink, mono=True)], spacing=8, tight=True,
                             alignment=ft.MainAxisAlignment.END, vertical_alignment=ft.CrossAxisAlignment.CENTER)
                gain = "—" if previous is None else fmt.delta_t(line.min_margin_k - previous)
                rows.append([name, bar, fmt.length(line.min_margin_position_m), fmt.pressure_difference(line.dp_total_pa, 2),
                             fmt.pressure_difference(line.dp_friction_with_elbows_pa, 2), dt_text(line.profile[-1].friction_delta_t_k, fmt),
                             tag(*sizing_status(session, line, result.liquid_reference_pa)), gain])
                previous = line.min_margin_k
            else:
                rows.append([name, "—", "—", "—", "—", "—", hint(failure_message(line, fmt), C.er), "—"])
        on = {i for i, sid in enumerate(SIZE_IDS) if sid == session.selection.liquid_size_id}
        cols = (Col("液管", 1.6, True), Col("沿程最低 SC", 2.2), Col("最低位置", 1.2), Col("總壓差", 1.4), Col("摩擦含彎頭", 1.6), Col("等效 ΔTsat", 1.5), Col("設計狀態", 2.6, True),
                Col("SC 增量", 1.3))
        return card("液管檢查：沿程最低過冷度", ft.Container(txt(head, ds.BODY, C.ink, W5), margin=ft.Margin.only(bottom=8)),
                    scroll_table(cols, rows, self.ctx.content_width() - 36, 1380 if fmt.ip else 1220, on=on),
                    sub="只看液管本身是否全程維持過冷，依研究單相條件，不代表實機管路合規；自動選型另檢查過冷裕量與吸氣管摩擦壓降。")

    def _thin(self) -> ft.Control:
        """室外節流的細管檢查：各尺寸壓降占用多少膨脹閥壓差。"""
        session, fmt = self.ctx.session, self.ctx.fmt
        rows: list[list] = []
        for sid in SIZE_IDS:
            line = session.result.liquid_lines[sid]
            name = rich(_name(sid), ds.TABLE, C.ink)
            if not isinstance(line, LineSolution):
                rows.append([name, "—", "—", "—", "—", "—", hint(failure_message(line, fmt), C.er)])
                continue
            bar = ft.Row([ft.Container(width=max(2.0, min(1.0, line.dp_share) * BAR_LIMIT), height=8, opacity=0.75,
                                       bgcolor=C.pr if not design_issues(line, None) else C.hi, border_radius=ft.BorderRadius.all(2)),
                          txt(thin_check(line, fmt)[1], ds.TABLE, C.ink, mono=True)], spacing=8, tight=True,
                         alignment=ft.MainAxisAlignment.END, vertical_alignment=ft.CrossAxisAlignment.CENTER)
            rows.append([name, bar, fmt.pressure_difference(line.dp_total_pa, 2),
                         fmt.pressure_difference(line.available_dp_pa - line.dp_total_pa, 2),
                         f"{line.profile[0].quality:.3f} → {line.profile[-1].quality:.3f}", fmt.velocity(line.max_velocity_m_s),
                         tag(*sizing_status(session, line, None))])
        on = {i for i, sid in enumerate(SIZE_IDS) if sid == session.selection.liquid_size_id}
        cols = (Col("細管", 1.4, True), Col("占可用壓差", 2.2), Col("總壓降", 1.4), Col("膨脹閥剩餘壓差", 1.6), Col("乾度 入口→出口", 1.8),
                Col("最大流速", 1.2), Col("設計狀態", 2, True))
        head = f"細管壓降最多占冷凝與蒸發壓差的 {max_thin_dp_share(session.result.conditions.fluid):.0%}，其餘留給膨脹閥；取符合的最小管徑。"
        return card("細管檢查：膨脹閥後的兩相壓降", ft.Container(txt(head, ds.BODY, C.ink, W5), margin=ft.Margin.only(bottom=8)),
                    scroll_table(cols, rows, self.ctx.content_width() - 36, 1220, on=on),
                    sub="上限參考原廠機型的實際管徑，是專案設定，不是標準規定。兩相壓降為均相流估算；實際管徑仍以原廠為準。")

    # ----- 吸氣管 -----
    def suction(self) -> ft.Control:
        """吸氣管並列比較四張小圖（壓差分解可切吸氣管／液管）＋邊際效益表。"""
        session, fmt = self.ctx.session, self.ctx.fmt
        liquid_id = session.selection.liquid_size_id
        outdoor, thin = is_outdoor(session.result.conditions), thin_name(session.result.conditions)
        two_phase = outdoor and self.dp_role == "liquid"
        mark = SIZE_IDS.index(session.selection.suction_size_id)
        specs = comparison.suction_charts(session.result, liquid_id, fmt, self._tag)
        baseline = session.result.baseline.cycle.performance.cop
        cop = replace(specs[0], ref_lines=((f"無管路基準 {baseline:.3f}", baseline),), ylabel="COP")
        delta = replace(specs[1], ref_lines=(), ylabel="ΔCOP（%）")
        speed = replace(specs[3], series=specs[3].series[:1])
        dp = replace(comparison.pressure_chart(session.result, self.dp_role, fmt, self._tag), ref_lines=())
        dp_mark = mark if self.dp_role == "suction" else SIZE_IDS.index(session.selection.liquid_size_id)

        def pick(role: str) -> None:
            self.dp_role = role
            self.ctx.refresh()

        dp_cell = ft.Column([
            ft.Row([ft.Container(rich("壓差分解（帶號，ΔP = P<sub>in</sub> − P<sub>out</sub>）", 13, C.ink, W5), expand=True),
                    seg((("suction", "吸氣管"), ("liquid", thin)), self.dp_role, pick, small=True)], spacing=8),
            self._bars(dp, ("pr", "lo", "wa", "ok") if two_phase else ("pr", "lo", "wa"), mark=dp_mark, labels=False, totals_last=True),
            ft.Row([legend_item("直管摩擦", C.pr), legend_item("彎頭", C.lo), legend_item("靜壓（負＝回升）", C.wa),
                    *([legend_item("加速", C.ok)] if two_phase else []),
                    legend_item("總壓差", C.ink)], spacing=14, run_spacing=6, wrap=True)], spacing=4, tight=True)
        dt = comparison.friction_chart(session.result, self.dp_role, fmt)
        dt_cell = ft.Column([_title(dt.title + ("（%）" if two_phase else "（含彎頭，不含高差）")),
                             self._bars(dt, ("ok",), mark=dp_mark, ref_colors=("wa", "hi"),
                                        color_of=lambda v: comparison.friction_grade(v, dt.ref_lines),
                                        label_fmt=lambda v: f"{v:.1f}" if two_phase else f"{v:.3f}")], spacing=4, tight=True)
        grid = ft.Column([
            self._pair(ft.Column([_title("理論 COP"), self._bars(cop, ("pr",), mark=mark, label_fmt=lambda v: f"{v:.3f}",
                                                                 ref_colors=("hi",))], spacing=4, tight=True),
                       ft.Column([_title("ΔCOP（相對無管路）"), self._bars(delta, ("hi",), mark=mark)], spacing=4, tight=True)),
            self._pair(dp_cell, dt_cell),
            self._pair(ft.Column([_title("吸氣管最大流速"), self._bars(speed, ("lo",), mark=mark)], spacing=4, tight=True),
                       ft.Column([_title("如何看選型與效率"), tag("自動選型", "ok"), hint(f"有效循環中，先{thin}再吸氣管，由小到大取第一組達標尺寸。"),
                                  tag("最高 COP", "lo"), hint(f"固定{thin}比較可計算組合，未必符合設計限制。"),
                                  hint("上方兩張圖共用管別切換。吸氣管檢查只計摩擦與彎頭" + ("，細管看總壓降。" if outdoor else "。"))])),
        ], spacing=10, tight=True)
        marginal = comparison.marginal_rows(session.result, liquid_id, fmt)
        rows = []
        for sid, row in zip(SIZE_IDS, marginal, strict=True):
            name, _, best = row[0].partition("（")
            pair = session.result.combination(liquid_id, sid)
            line = session.result.suction_lines[sid]
            valid = isinstance(pair, ValidCombination)
            status = tag(*sizing_status(session, line, session.result.suction_limit_pa)) if valid else hint(row[1], C.er)
            friction, equivalent = "—", "—"
            if isinstance(line, LineSolution):
                friction = fmt.pressure_difference(line.dp_friction_with_elbows_pa, 2)
                equivalent = dt_text(line.profile[-1].friction_delta_t_k, fmt)
            rows.append([ft.Row([rich(name.strip(), ds.TABLE, C.ink), *([tag("最高 COP", "lo")] if best else [])],
                                spacing=6, wrap=True), friction, equivalent, fmt.number(pair.cycle.performance.cop, 4) if valid else "—",
                         status, row[1] if valid else "—", row[2], row[3]])
        cols = (Col("吸氣管", 2, True), Col("摩擦含彎頭", 1.6), Col("等效 ΔTsat", 1.5), Col("COP", 1),
                Col("吸氣管判定", 1.5, True), Col("比較基準", 2, True), Col("COP 差", 1), Col("相對改善", 1))
        return card("吸氣管並列比較", grid,
                    ft.Container(txt("邊際效益（相鄰有效尺寸）", 13, C.ink, W5), margin=ft.Margin.only(top=14, bottom=4)),
                    scroll_table(cols, rows, self.ctx.content_width() - 36, 1300 if fmt.ip else 1120, on={mark}),
                    sub=f"{thin}固定 {_name(liquid_id)}，吸氣管 5 個尺寸並列；自動選型以有效循環及兩管設計條件為準。")

    # ----- 回油 -----
    def oil(self) -> ft.Control:
        """回油專項：兩張圖共用管徑軸，參考流速可切換（只換參考值，不重算）。"""
        session, fmt = self.ctx.session, self.ctx.fmt
        mark = SIZE_IDS.index(session.selection.suction_size_id)

        def pick(value: str) -> None:
            self.oil_ref = float(value)
            self.ctx.refresh()

        specs = comparison.oil_charts(session.result, session.selection.liquid_size_id, self.oil_ref, fmt, self._tag)
        vmin, ratio = specs[1], replace(specs[2], ylabel="需求比例（%）", ref_lines=(("100%（目前研究流率）", 100.0),))
        applicable = any(v is not None for v in vmin.series[0].values)
        reference = fmt.velocity_value(self.oil_ref)[0]
        body: list[ft.Control] = []
        if not applicable:
            body.append(ft.Container(callout("info", "i", txt(("目前的管路" if session.result.conditions.route else "目前室內機在上，") + "吸氣管垂直段為下降，回油篩查不適用；圖上直接寫「不適用」，不畫空圖。",
                                                              13, C.lo)), margin=ft.Margin.only(bottom=8)))
        left = ft.Column([_title("吸氣上升段最低流速"),
                          self._bars(vmin, ("ok",), mark=mark, y_range=(0, 18) if not applicable else None,
                                     color_of=lambda v: "ok" if v >= reference else "wa",
                                     ref_colors=("wa",))], spacing=4, tight=True)
        right = ft.Column([_title("回油需求比例"),
                           self._bars(ratio, ("ok",), mark=mark, y_range=(0, 250) if not applicable else None,
                                      color_of=lambda v: "ok" if v <= 100 else "wa",
                                      label_fmt=lambda v: f"{v:.1f}%", ref_colors=("wa",))], spacing=4, tight=True)
        body += [self._pair(left, right),
                 ft.Container(hint("理論 COP 與上方「吸氣管並列比較」是同一組數字，這裡不再重畫。"), margin=ft.Margin.only(top=8))]
        selector = seg(tuple((plain_number(v, 6), f"{plain_number(v, 6)} m/s") for v, _label in OIL_REFERENCES), plain_number(self.oil_ref, 6), pick, small=True)
        return card("回油專項：吸氣上升段流速篩查", *body, right=selector,
                    sub="需求比例＝上升管最低參考質量流率 ÷ 目前研究質量流率；只是流速篩查，不代表實際最低壓縮機負載，也不是回油保證。")

    # ----- 管規 -----
    def specs(self) -> ft.Control:
        """管規表與同比例銅管剖面（可收合）。"""
        fmt = self.ctx.fmt

        def toggle(_e) -> None:
            self.specs_open = not self.specs_open
            self.ctx.refresh()

        def with_unit(value: str) -> ft.Control:
            head, unit = split_unit(value)
            return num(head, unit, ds.TABLE, C.ink)

        rows = []
        for r in comparison.spec_rows(fmt):
            status = tag("已核對", "ok") if r[6] == "已核對" else tag(r[6], "w")
            rows.append([r[0], r[1], *(with_unit(v) if " " in v else v for v in r[2:6]), status, r[7], r[8]])
        cols = (Col("尺寸", 0.8, True), Col("標稱外徑", 1, True), Col("外徑", 1), Col("壁厚", 1), Col("內徑", 1), Col("流通截面積", 1.4),
                Col("狀態", 1.2, True), Col("管材", 2, True), Col("來源", 2.4, True))
        body: list[ft.Control] = []
        if self.specs_open:
            body.append(ft.Container(render_scene(tube_scene(self.ctx.content_width())), margin=ft.Margin.only(bottom=8)))
        body.append(table(cols, rows))
        return card("管規（ASTM B280-23 Table 2 軟質盤管）", *body,
                    right=button("隱藏銅管剖面" if self.specs_open else "顯示銅管剖面", toggle),
                    sub="內徑 = 外徑 − 2×壁厚，為研究採用的標稱尺寸；不是耐壓或施工核准。")
