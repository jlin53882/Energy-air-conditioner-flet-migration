"""多段管路的輸入：每段長度、高差、彎頭數與其他零件，加上側視示意。草稿由「冷凍循環模型」分頁一起提交。"""

from __future__ import annotations

from dataclasses import replace

import flet as ft

from application.engineering.piping_design.input_form import (
    ROUTE_COLUMNS, convert_route_rows, convert_value, geometry_preview, parse_route, route_preview, route_rows,
)
from application.engineering.piping_design.loop_scene import route_scene

from domain.engineering.piping_design.inputs import with_route

from ..engineering.widgets import safe_update
from . import spec as ds
from .kit import W5, border, button, hint, seg, txt
from .scene_view import render_scene
from .spec import C

MODES = (("simple", "水平＋垂直"), ("route", "多段"))
NEW_ROW = {"length": "1", "dz": "0", "elbows": "0", "loss_k": "0"}


class RouteEditor:
    """多段管路草稿（屬於 CycleTab；切頁、切單位都保留）。"""

    def __init__(self, tab) -> None:
        """建立。

參數：
    tab: 所屬的「冷凍循環模型」分頁。

回傳：
    無。"""
        self.tab = tab
        self.summary, self.drawing = ft.Container(), ft.Container()
        self.reset()

    def reset(self) -> None:
        """還原為已提交的條件。"""
        conditions = self.tab.ctx.session.conditions
        self.active = bool(conditions.route)
        self.rows = route_rows(conditions, self.tab.ctx.fmt.system) if self.active else []
        self._source = self._shape()
        """路徑列對應的兩段式草稿；切換到多段時不同就重新展開。比內容，不靠各控制項通報。"""

    def _shape(self) -> tuple:
        values = self.tab.values
        return values.get("length"), values.get("vertical"), self.tab.position

    def convert(self, old, new) -> None:
        """切換顯示單位時換算草稿。"""
        self.rows = convert_route_rows(self.rows, old, new)
        *texts, position = self._source
        self._source = *(t and (convert_value("length", t, old, new) or t) for t in texts), position

    def parse(self) -> tuple[tuple, str]:
        """草稿 → (各段, 錯誤)；兩段式時各段為空。"""
        return parse_route(self.rows, self.tab.ctx.fmt.system) if self.active else ((), "")

    def _changed(self, rebuild: bool = True) -> None:
        self.tab.errors.pop("route", None)
        self.tab._mark()
        if rebuild:
            self.tab.ctx.refresh()

    def _pick(self, mode: str) -> None:
        if self.active == (mode == "route"):  # 重按已選的模式不可動到草稿
            return
        tab = self.tab
        if mode == "route" and (self._shape() != self._source or not self.rows):  # 由目前的水平＋垂直展開，再讓使用者細分
            shape = geometry_preview(tab.values, tab.ctx.fmt.system, tab.position)  # 用畫面上的草稿，不是上次提交的條件
            if shape is None:
                tab.errors["length"] = "請先填有效的總長與垂直長度，再切換多段"
                tab.ctx.refresh()
                return
            draft = replace(with_route(tab.ctx.session.conditions, ()), vertical_length_m=shape["vertical_m"],
                            total_length_m=shape["horizontal_m"] + shape["vertical_m"], indoor_position=tab.position)
            self.rows = route_rows(draft, tab.ctx.fmt.system)
            self._source = self._shape()
        self.active = mode == "route"
        tab.errors.pop("length", None)
        self._changed()

    def _set(self, index: int, key: str, value: str) -> None:
        """改一格：只更新合計與示意圖。重建整頁會讓下一格失去游標，打的字就不見了。"""
        self.rows[index][key] = value
        self._changed(rebuild=False)
        self._preview()
        safe_update(self.summary)
        safe_update(self.drawing)

    def _preview(self) -> None:
        fmt, error = self.tab.ctx.fmt, self.tab.errors.get("route")
        preview = route_preview(self.rows, fmt.system)
        self.summary.content = txt(error or (preview.text(fmt) if preview else "各段需為有效數值，且高差不超過該段長度。"), 12.5,
                                   C.er if error else C.ink2)
        self.drawing.content = render_scene(route_scene(preview.points)) if preview else None

    def _add(self, _event=None) -> None:
        self.rows.append(dict(NEW_ROW))
        self._changed()

    def _remove(self, index: int) -> None:
        del self.rows[index]
        self._changed()

    def switch(self) -> ft.Control:
        """路徑型式切換。"""
        return ft.Row([txt("管路幾何（細管與粗管同一路徑）", 12, C.ink2, W5), seg(MODES, "route" if self.active else "simple", self._pick)],
                      spacing=10, wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def _cell(self, index: int, key: str) -> ft.Control:
        entry = ft.TextField(value=self.rows[index][key], dense=True, border=ft.InputBorder.NONE, text_size=13,
                             content_padding=ft.Padding.symmetric(vertical=0, horizontal=0), cursor_color=C.pr,
                             text_style=ft.TextStyle(font_family=ds.MONO, size=13, color=C.ink),
                             on_change=lambda e: self._set(index, key, e.control.value), on_submit=self.tab.calculate)
        return ft.Container(entry, height=32, padding=ft.Padding.symmetric(horizontal=8), bgcolor=C.sf, border=border(C.bd2),
                            border_radius=ft.BorderRadius.all(6), alignment=ft.Alignment.CENTER_LEFT, expand=1)

    def controls(self, width: float) -> list[ft.Control]:
        """路徑表與示意圖；兩段式時為空。

參數：
    width: 可用寬度。

回傳：
    控制項清單。"""
        if not self.active:
            return []
        fmt = self.tab.ctx.fmt
        unit = fmt.length_unit()
        head = ft.Row([ft.Container(hint("段"), width=22),
                       *[ft.Container(hint(f"{label} {unit}" if key in ("length", "dz") else label), expand=1) for key, label in ROUTE_COLUMNS],
                       ft.Container(width=60)], spacing=6, vertical_alignment=ft.CrossAxisAlignment.END)
        lines = [ft.Row([ft.Container(txt(str(i + 1), 12, C.mu, mono=True), width=22), *[self._cell(i, key) for key, _label in ROUTE_COLUMNS],
                         ft.Container(button("刪除", lambda _e, n=i: self._remove(n), "ghost", len(self.rows) < 2), width=60)], spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER) for i in range(len(self.rows))]
        self._preview()
        foot = ft.Row([button("＋ 加一段", self._add), self.summary], spacing=10, wrap=True,
                      vertical_alignment=ft.CrossAxisAlignment.CENTER)
        note = hint("第 1 段接室外機，最後一段接室內機。ΣK 是該段閥件、接頭等零件的局部損失係數合計，請依零件型錄填；沒有就填 0。")
        return [ft.Container(ft.Column([head, *lines, foot, note, self.drawing],
                                       spacing=6, tight=True), width=width)]
