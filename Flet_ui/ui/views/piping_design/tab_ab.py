"""A/B 案例比較：兩個槽位並排保存凍結快照；之後改表單不會默默改寫 A 或 B。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design import ab
from application.engineering.piping_design.presentation import OIL_REFERENCES, size_label
from application.engineering.piping_design.services import ExportBlockedError

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, button, caption, chips, panel, text

REL_W = 130
BAR_W = 190


def _pill(label: str, highlight: bool = False) -> ft.Control:
    return ft.Container(text(label, size=TOKENS.caption, selectable=False), padding=ft.Padding.symmetric(horizontal=6, vertical=1),
                        bgcolor=TOKENS.warning_soft if highlight else None, border_radius=ft.BorderRadius.all(4),
                        border=ft.Border.all(1, TOKENS.warning) if highlight else None)


def _rel_bar(share: float | None) -> ft.Control:
    """±100% 置中的相對改變條（不分好壞顏色，往右＝增加、往左＝減少）。"""
    if share is None:
        return caption("")
    half = REL_W // 2
    width = max(1, round(abs(share) * half))
    left = half if share >= 0 else half - width
    return ft.Stack([ft.Container(left=0, top=6, width=REL_W, height=2, bgcolor=TOKENS.border),
                     ft.Container(left=left, top=2, width=width, height=10, bgcolor=TOKENS.primary,
                                  border_radius=ft.BorderRadius.all(2)),
                     ft.Container(left=half, top=0, width=1, height=14, bgcolor=TOKENS.text_secondary)], width=REL_W, height=14)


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

    # ----- 槽位 -----
    def _slot_card(self, name: str) -> ft.Control:
        slot = self.slots[name]
        fmt = self.ctx.fmt
        other = self.slots["B" if name == "A" else "A"]
        liquid_diff, suction_diff = ab.differing_pipes(slot, other)
        buttons = [button(f"保存目前結果為 {name}", lambda _e, n=name: self._save(n), primary=slot is None)]
        if name == "A":
            buttons.append(button("保存無管路基準為 A", lambda _e: self._save("A", "baseline")))
        buttons.append(button("清除", lambda _e, n=name: self._clear(n), disabled=slot is None))
        if slot is None:
            body: list[ft.Control] = [caption("按下方按鈕，把目前結果凍結成一份快照。")]
            title = "尚未保存"
        else:
            title = "無管路基準" if slot.kind == "baseline" else "含管路的目前結果"
            lines = ab.slot_lines(slot, fmt)
            body = []
            for line in lines:
                if line.startswith("管徑："):
                    pipes: list[ft.Control] = [caption("管徑：")]
                    if slot.kind == "baseline":
                        pipes.append(caption("—（管長、彎頭、高差都為零）"))
                    else:
                        pipes += [_pill(f"液管 {size_label(slot.selection.liquid_size_id)}", liquid_diff), caption("／"),
                                  _pill(f"吸氣管 {size_label(slot.selection.suction_size_id)}", suction_diff)]
                    body.append(ft.Row(pipes, spacing=4, wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER))
                elif not line.startswith("類型："):
                    body.append(caption(line))
        head = ft.Row([ft.Container(text(name, size=TOKENS.body, weight=ft.FontWeight.W_700, color=TOKENS.surface, selectable=False),
                                    width=26, height=26, alignment=ft.Alignment.CENTER, bgcolor=TOKENS.primary,
                                    border_radius=ft.BorderRadius.all(13)),
                       text(title, weight=ft.FontWeight.W_600)], spacing=TOKENS.spacing_sm)
        return ft.Container(ft.Column([head, *body, ft.Row(buttons, wrap=True, spacing=TOKENS.spacing_xs)],
                                      spacing=TOKENS.spacing_xs), expand=1, padding=TOKENS.spacing_sm,
                            bgcolor=TOKENS.surface_variant if slot is None else TOKENS.surface,
                            border=ft.Border.all(1, TOKENS.border), border_radius=ft.BorderRadius.all(TOKENS.radius_sm))

    def _hint(self, a, b) -> ft.Control | None:
        hint = ab.attribution_hint(a, b)
        if not hint:
            return None
        warn = "不是單變因比較" in hint
        return ft.Container(text(("！ " if warn else "ⓘ ") + hint, size=TOKENS.caption, color=TOKENS.warning if warn else TOKENS.info),
                            padding=TOKENS.spacing_sm, bgcolor=TOKENS.warning_soft if warn else TOKENS.info_soft,
                            border_radius=ft.BorderRadius.all(TOKENS.radius_sm))

    # ----- 比較表與長條 -----
    def _table(self, a, b) -> ft.Control:
        rows: list[list] = []
        group = ""
        for r in ab.compare_table(a, b, self.ctx.fmt, self.oil_ref):
            if r.group != group:
                group = r.group
                extra = "　兩案都沒有上升段，所以不適用；切換參考流速不會改變數字" if group == "回油" and r.a == "不適用" and r.b == "不適用" else ""
                rows.append([ft.Row([text(group, weight=ft.FontWeight.W_700), caption(extra)], spacing=4), "", "", "", "", ""])
            rows.append([r.label, r.a, r.b, r.delta, r.rel, _rel_bar(r.rel_share)])
        return PagedTable(["項目", "A", "B", "Δ = B − A", "相對改變", "相對改變（±100%）"], rows, [230, 130, 130, 120, 100, 140],
                          page_size=30)

    def _bars(self, a, b) -> ft.Control:
        cards = []
        for group in ab.compare_bars(a, b, self.ctx.fmt, self.oil_ref):
            if group.empty:
                body: list[ft.Control] = [caption(group.empty)]
            else:
                body = [ft.Row([ft.Container(caption(e.label), width=64),
                                ft.Stack([ft.Container(left=0, top=3, width=max(2, round(e.share * BAR_W)), height=12,
                                                       bgcolor=TOKENS.primary if e.label.startswith("A") else TOKENS.warning,
                                                       border_radius=ft.BorderRadius.all(2))], width=BAR_W, height=18),
                                text(e.value_text, size=TOKENS.caption, weight=ft.FontWeight.W_600)],
                               vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=TOKENS.spacing_sm) for e in group.entries]
            cards.append(ft.Container(ft.Column([text(group.title, weight=ft.FontWeight.W_600), *body], spacing=4), width=360,
                                      padding=TOKENS.spacing_sm, border=ft.Border.all(1, TOKENS.border),
                                      border_radius=ft.BorderRadius.all(TOKENS.radius_sm)))
        return ft.Row(cards, wrap=True, spacing=TOKENS.spacing_md, run_spacing=TOKENS.spacing_md)

    def render(self) -> ft.Control:
        """建立面板。

回傳：
    控制項。"""
        a, b = self.slots["A"], self.slots["B"]

        def pick_ref(value: str) -> None:
            self.oil_ref = float(value)
            self.ctx.refresh()

        parts: list[ft.Control] = [
            ft.Row([self._slot_card("A"), caption("vs"), self._slot_card("B")], spacing=TOKENS.spacing_md,
                   vertical_alignment=ft.CrossAxisAlignment.START),
            ft.Row([caption("回油參考流速（兩案共用）"), chips(tuple((f"{v:g}", label) for v, label in OIL_REFERENCES),
                                                     f"{self.oil_ref:g}", pick_ref)], wrap=True)]
        hint = self._hint(a, b)
        if hint is not None:
            parts.append(hint)
        if self.message:
            parts.append(caption(self.message))
        if a is not None or b is not None:
            parts.append(self._table(a, b))
            parts.append(self._bars(a, b))
            parts.append(ft.Row([button("匯出比較 CSV", self._export, icon=ft.Icons.DOWNLOAD_OUTLINED),
                                 caption("顯示單位與畫面相同；CSV 的欄為已格式化文字")], spacing=TOKENS.spacing_sm))
        else:
            parts.append(caption("保存 A 或 B 後，這裡會出現比較表與比較圖。"))
        return panel("A/B 案例比較", *parts,
                     note="兩份凍結快照並排；改輸入不會改動已保存的 A、B。Δ = B − A；相對改變 = (B − A)/A × 100%（A 為 0 或無值時不計）；"
                          "回油需求比例差以百分點（pp）表示。增加不一定較差，差異條不分好壞顏色，請依工程意義判讀。")
