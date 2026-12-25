"""A/B 案例比較（版面照樣稿 t6.js）：兩個槽位並排保存凍結快照；之後改表單不會默默改寫 A 或 B。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design import ab
from application.engineering.piping_design.presentation import OIL_REFERENCES, size_label, thin_name
from application.engineering.piping_design.services import ExportBlockedError

from application.engineering.piping_design.plain import plain_number
from . import spec as ds
from .kit import W5, box, button, callout, card, hint, rich, seg, txt
from .kit_table import Col, table
from .spec import C
from .units import compact_size

REL_W = 130
TRACK_W = 120
OIL_LABELS = {7.62: "7.62 m/s 主要（Kaisai 手冊）", 6.0: "6.0 m/s（ASHRAE 敏感度對照）", 8.0: "8.0 m/s 延伸情境（Danfoss，頁碼待核對）"}


def _rel_bar(share: float | None) -> ft.Control:
    """±100% 置中的相對改變條（不分好壞顏色，往右＝增加、往左＝減少）。"""
    if share is None:
        return txt("", 12)
    half = REL_W / 2
    width = max(1.0, abs(share) * half)
    return ft.Stack([ft.Container(left=0, top=6, width=REL_W, height=2, bgcolor=C.bd),
                     ft.Container(left=half if share >= 0 else half - width, top=2, width=width, height=10, bgcolor=C.pr,
                                  border_radius=ft.BorderRadius.all(2)),
                     ft.Container(left=half, top=0, width=1, height=14, bgcolor=C.ink2)], width=REL_W, height=14)


def _pill(label: str, highlight: bool) -> ft.Control:
    return box(txt(label, ds.TABLE, C.ink), C.was if highlight else None, C.wa if highlight else None, radius=4, pad=(1, 6))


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
        unavailable = self.ctx.session.result is None
        buttons: list[ft.Control] = [button(f"保存目前結果為 {name}", lambda _e, n=name: self._save(n), "" if slot else "pri", small=True,
                                            disabled=unavailable)]
        if name == "A":
            buttons.append(button("保存無管路基準為 A", lambda _e: self._save("A", "baseline"), small=True, disabled=unavailable))
        buttons.append(button("清除", lambda _e, n=name: self._clear(n), "ghost", small=True, disabled=slot is None))
        badge = box(txt(name, ds.BODY, C.on, W5), C.pr, radius=13, width=26, height=26, alignment=ft.Alignment.CENTER)
        head: list[ft.Control] = [badge, txt("尚未保存" if slot is None else ("無管路基準" if slot.kind == "baseline" else "含管路的目前結果"),
                                             ds.BODY, C.ink, W5)]
        body: list[ft.Control] = []
        if slot is None:
            body.append(hint("按下方按鈕，把目前結果凍結成一份快照。"))
        else:
            head.append(txt(f"指紋 {slot.fingerprint[:8]}", ds.HINT, C.mu, mono=True))
            lines = ab.slot_lines(slot, fmt)
            cond = next((x for x in lines if not x.startswith(("類型：", "管徑：", "版本：", "此案例無效："))), "")
            version = next((x.removeprefix("版本：").split("／指紋")[0] for x in lines if x.startswith("版本：")), "")
            if slot.kind == "baseline":
                pipes: ft.Control = txt("—（管長、彎頭、高差都為零）", ds.TABLE, C.ink)
            else:
                pipes = ft.Row([_pill(f"{thin_name(slot.conditions)} {compact_size(size_label(slot.selection.liquid_size_id))}", liquid_diff),
                                txt("／", ds.TABLE, C.mu),
                                _pill(f"吸氣管 {compact_size(size_label(slot.selection.suction_size_id))}", suction_diff)],
                               spacing=4, tight=True, wrap=True)
            for label, value in (("工況", rich(cond, ds.TABLE, C.ink)), ("管徑", pipes), ("版本", txt(version, ds.HINT, C.mu, mono=True))):
                body.append(ft.Row([ft.Container(hint(label), width=44), ft.Container(value, expand=True)], spacing=6,
                                   vertical_alignment=ft.CrossAxisAlignment.START))
            reason = next((x for x in lines if x.startswith("此案例無效：")), "")
            if reason:
                body.append(txt(reason, ds.TABLE, C.er))
        content = ft.Column([ft.Row(head, spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER), *body,
                             ft.Container(ft.Row(buttons, spacing=6, run_spacing=6, wrap=True), margin=ft.Margin.only(top=6))],
                            spacing=6, tight=True)
        return box(content, C.sf if slot else C.sf2, C.bd, radius=8, pad=(12, 14), expand=1)

    def _hint_bar(self, a, b) -> ft.Control | None:
        text = ab.attribution_hint(a, b)
        if not text:
            return None
        warn = "不是單變因比較" in text
        return callout("w" if warn else "info", "!" if warn else "i", txt(text, 13, C.wa if warn else C.lo))

    # ----- 比較表與長條 -----
    def _table(self, a, b) -> ft.Control:
        rows: list[list] = []
        group = ""
        for r in ab.compare_table(a, b, self.ctx.fmt, self.oil_ref):
            if r.group != group:
                group = r.group
                extra = "　兩案都沒有上升段，所以不適用；切換參考流速不會改變數字" if group == "回油" and r.a == "不適用" and r.b == "不適用" else ""
                rows.append([ft.Row([txt(group, 12, C.mu, W5), hint(extra)], spacing=0), "", "", "", "", ""])
            rows.append([r.label, r.a, r.b, r.delta, r.rel, _rel_bar(r.rel_share)])
        cols = (Col("項目", 2.4, True), Col("A", 1.2), Col("B", 1.2), Col("Δ = B − A", 1.2), Col("相對改變", 1), Col("相對改變（±100%）", 1.6, True))
        note = ("Δ = B − A；相對改變 = (B − A)/A × 100%（A 為 0 或無值時不計）；回油需求比例差以百分點（pp）表示。靜壓帶號、壓降分開列。"
                "增加不一定較差，所以差異條不分好壞顏色，請依工程意義判讀。")
        return ft.Column([table(cols, rows), ft.Container(hint(note), margin=ft.Margin.only(top=6))], spacing=0, tight=True)

    def _bars(self, a, b) -> ft.Control:
        cards = []
        for group in ab.compare_bars(a, b, self.ctx.fmt, self.oil_ref):
            if group.empty:
                body: list[ft.Control] = [hint(group.empty)]
            else:
                body = []
                for e in group.entries:
                    color = C.lo if "液管" in e.label or "細管" in e.label else C.wa if "吸氣管" in e.label else (C.pr if e.label.startswith("A") else C.hi)
                    track = ft.Stack([ft.Container(left=0, top=0, width=TRACK_W, height=10, bgcolor=C.sf2, border_radius=ft.BorderRadius.all(3)),
                                      ft.Container(left=0, top=0, width=max(2.0, e.share * TRACK_W), height=10, bgcolor=color,
                                                   border_radius=ft.BorderRadius.all(3))], width=TRACK_W, height=10)
                    body.append(ft.Row([ft.Container(txt(e.label, ds.HINT, C.ink2), width=70), track, txt(e.value_text, ds.TABLE, C.ink, W5, mono=True)],
                                       spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER))
            cards.append(box(ft.Column([txt(group.title, ds.TABLE, C.ink, W5), *body], spacing=6, tight=True), C.sf, C.bd, radius=8, pad=(10, 12),
                             expand=1))
        return ft.Row(cards, spacing=10, vertical_alignment=ft.CrossAxisAlignment.START, wrap=False)

    def render(self) -> ft.Control:
        """建立面板。

回傳：
    控制項。"""
        a, b = self.slots["A"], self.slots["B"]

        def pick_ref(value: str) -> None:
            self.oil_ref = float(value)
            self.ctx.refresh()

        parts: list[ft.Control] = [
            ft.Row([self._slot_card("A"), txt("vs", ds.TABLE, C.mu), self._slot_card("B")], spacing=12,
                   vertical_alignment=ft.CrossAxisAlignment.START),
            ft.Container(ft.Row([hint("回油參考流速（兩案共用）"),
                                 seg(tuple((plain_number(v, 6), OIL_LABELS.get(v, label)) for v, label in OIL_REFERENCES), plain_number(self.oil_ref, 6), pick_ref, small=True)],
                                spacing=10, wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER), margin=ft.Margin.only(top=10))]
        bar = self._hint_bar(a, b)
        if bar is not None:
            parts.append(ft.Container(bar, margin=ft.Margin.only(top=10)))
        if self.message:
            parts.append(ft.Container(hint(self.message), margin=ft.Margin.only(top=8)))
        if a is not None or b is not None:
            parts.append(ft.Container(self._table(a, b), margin=ft.Margin.only(top=10)))
            if a is not None and b is not None:
                parts.append(ft.Container(self._bars(a, b), margin=ft.Margin.only(top=10)))
            parts.append(ft.Container(ft.Row([button("匯出比較 CSV", self._export), hint("顯示單位與畫面相同；CSV 的欄為已格式化文字")], spacing=10,
                                              vertical_alignment=ft.CrossAxisAlignment.CENTER), margin=ft.Margin.only(top=10)))
        else:
            parts.append(ft.Container(hint("保存 A 或 B 後，這裡會出現比較表與比較圖。"), margin=ft.Margin.only(top=10)))
        return card("A/B 案例比較", *parts, sub="兩份凍結快照並排；改輸入不會改動已保存的 A、B")
