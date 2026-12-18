"""A/B 案例比較：兩個槽位保存凍結快照；之後改表單不會默默改寫 A 或 B。"""

from __future__ import annotations

import base64

import flet as ft

from application.engineering.piping_design import ab
from application.engineering.piping_design.presentation import OIL_REFERENCES
from application.engineering.piping_design.services import ExportBlockedError

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, button, caption, chips, panel, text


class AbPanel:
    """A/B 比較面板（由 CaseTab 持有；槽位只存在於工作階段）。"""

    def __init__(self, ctx) -> None:
        """建立。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        self.ctx = ctx
        self.slots: dict[str, ab.CaseSlot | None] = {"A": None, "B": None}
        self.oil_ref = 7.62
        self.message = ""

    def _save(self, name: str, kind: str = "current") -> None:
        try:
            self.slots[name] = ab.make_slot(self.ctx.session, name, kind)
            what = "無管路基準" if kind == "baseline" else "目前結果"
            self.message = f"已把{what}保存為 {name}（凍結快照）。"
        except ab.SlotError as error:
            self.message = f"無法保存：{error}"
        self.ctx.refresh()

    def _clear(self, name: str) -> None:
        self.slots[name] = None
        self.message = f"已清除 {name}。"
        self.ctx.refresh()

    def _export(self, _e=None) -> None:
        a, b = self.slots["A"], self.slots["B"]
        rows = ab.compare_rows(a, b, self.ctx.fmt, self.oil_ref)
        try:
            path = self.ctx.services.export_table(["項目", "A", "B", "Δ=B−A", "相對改變"], rows, "ab-compare")
        except (ExportBlockedError, OSError) as error:
            self.message = f"匯出失敗：{error}"
        else:
            self.message = f"已匯出 {path}（顯示單位與畫面相同；CSV 的欄為已格式化文字）"
        self.ctx.refresh()

    def _column(self, name: str) -> ft.Control:
        slot = self.slots[name]
        fmt = self.ctx.fmt
        buttons = [button(f"保存目前結果為 {name}", lambda _e, n=name: self._save(n), primary=slot is None)]
        if name == "A":
            buttons.append(button("保存無管路基準為 A", lambda _e: self._save("A", "baseline")))
        buttons.append(button("清除", lambda _e, n=name: self._clear(n), disabled=slot is None))
        return ft.Container(ft.Column([text(f"案例 {name}", weight=ft.FontWeight.W_600),
                                       *[caption(line) for line in ab.slot_lines(slot, fmt)],
                                       ft.Row(buttons, wrap=True, spacing=TOKENS.spacing_xs)], spacing=TOKENS.spacing_xs),
                            width=430, padding=TOKENS.spacing_sm, bgcolor=TOKENS.surface_muted,
                            border_radius=ft.BorderRadius.all(TOKENS.radius_sm))

    def render(self) -> ft.Control:
        """建立面板。

回傳：
    控制項。"""
        a, b = self.slots["A"], self.slots["B"]
        fmt = self.ctx.fmt

        def pick_ref(value: str) -> None:
            self.oil_ref = float(value)
            self.ctx.refresh()

        parts: list[ft.Control] = [
            ft.Row([self._column("A"), self._column("B")], wrap=True, spacing=TOKENS.spacing_md, run_spacing=TOKENS.spacing_md),
            ft.Row([caption("回油參考流速（兩案共用）"), chips(tuple((f"{v:g}", label) for v, label in OIL_REFERENCES),
                                                     f"{self.oil_ref:g}", pick_ref)], wrap=True)]
        hint = ab.attribution_hint(a, b)
        if hint:
            parts.append(text(hint, size=TOKENS.caption, color=TOKENS.warning))
        if self.message:
            parts.append(caption(self.message))
        if a is not None or b is not None:
            rows = ab.compare_rows(a, b, fmt, self.oil_ref)
            parts.append(PagedTable(["項目", "A", "B", "Δ = B − A", "相對改變"], rows, [250, 150, 150, 150, 120], page_size=20))
            images = []
            for spec in ab.compare_chart_specs(a, b, fmt, self.oil_ref):
                png = self.ctx.services.chart_png(spec)
                if png is not None:
                    images.append(ft.Image(src=base64.b64encode(png).decode("ascii"), width=470, height=294, fit=ft.BoxFit.CONTAIN))
            parts.append(ft.Row(images, wrap=True, spacing=TOKENS.spacing_md, run_spacing=TOKENS.spacing_md))
            parts.append(button("匯出比較 CSV", self._export, icon=ft.Icons.DOWNLOAD_OUTLINED))
        return panel("A/B 案例比較", *parts,
                     note="Δ = B − A；相對改變 = (B − A)/A × 100%（A 為 0 或無值時不計）；回油需求比例差以百分點（pp）表示。"
                          "靜壓帶號、壓降分開列；增加不一定較差，請依工程意義判讀。")
