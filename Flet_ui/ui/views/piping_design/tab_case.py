"""案例與報告（版面照樣稿 t6.js）：儲存、載入、與載入前結果比較、匯出（過期結果禁止匯出）。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.cases import (
    CaseExistsError, CaseFormatError, compare_summaries, document_name, export_files, has_unsaved_changes, name_problem, snapshot,
)
from application.engineering.piping_design.services import ExportBlockedError
from application.engineering.piping_design.session import Freshness

from ..engineering.widgets import safe_update
from application.engineering.piping_design.plain import plain_number
from . import spec as ds
from .context import PipingTab
from .kit import W5, button, callout, card, hint, rich, tag, txt
from .kit_table import Col, table
from .spec import C
from .tab_ab import AbPanel


class CaseTab(PipingTab):
    """案例與報告任務區。"""

    key = "case"
    label = "案例與報告"

    def __init__(self, ctx) -> None:
        """建立。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        super().__init__(ctx)
        self.name_field = ft.TextField(value="base-case", dense=True, height=36, text_size=ds.BODY, content_padding=ft.Padding.symmetric(horizontal=10),
                                       border_color=C.bd2, focused_border_color=C.pr, border_radius=ft.BorderRadius.all(8),
                                       on_change=self._on_name, on_submit=self._save, expand=True)
        self.save_button = button("儲存", self._save, "pri")
        self.loaded: str | None = None
        self.previous: dict | None = None
        self.last_files: list[str] = []
        self.exported: tuple = (None,)
        self.chart_message = ""
        self.message = ""
        self.pending_overwrite: str | None = None
        self.ab = AbPanel(ctx)

    def _on_name(self, _event=None) -> None:
        """即時檢查名稱：錯誤顯示在欄位下方，儲存鈕同步停用（不重建整頁）。"""
        problem = name_problem(self.name_field.value or "")
        changed = bool(problem) != bool(self.save_button.disabled)
        self.save_button.disabled = bool(problem)
        self.save_button.opacity = 0.45 if problem else 1
        self.save_button.on_click = None if problem else self._save
        safe_update(self.save_button)
        if changed:
            self.ctx.refresh()  # 只有「可否儲存」改變時才重建（說明文字要換）

    def _save(self, _event=None, overwrite: bool = False) -> None:
        if name_problem(self.name_field.value or ""):
            return
        self.pending_overwrite = None
        try:
            name = self.ctx.services.cases.save(self.ctx.session, self.name_field.value or "", overwrite=overwrite)
        except CaseExistsError as error:
            self.pending_overwrite = error.name
            self.message = ""  # 覆蓋確認列已說明
        except (CaseFormatError, ValueError) as error:
            self.message = f"無法儲存：{error}"
        else:
            self.message = f"已儲存 {name}"
        self.ctx.refresh()

    def _overwrite_bar(self) -> ft.Control | None:
        if self.pending_overwrite is None:
            return None

        def cancel(_e) -> None:
            self.pending_overwrite = None
            self.message = "已取消，沒有覆蓋。"
            self.ctx.refresh()

        actions = ft.Row([button("確認覆蓋", lambda _e: self._save(overwrite=True), small=True), button("取消", cancel, small=True)], spacing=6,
                         tight=True)
        return callout("w", "!", ft.Row([rich(f"已有同名案例 <b>{self.pending_overwrite}</b>。覆蓋後舊內容會被取代。".replace("<b>", "").replace("</b>", ""),
                                               13, C.wa), ft.Container(expand=True), actions], spacing=8))

    def _load(self, name: str) -> None:
        try:
            self.previous = self.ctx.services.cases.load(name, self.ctx.session)
            self.loaded = name
        except (CaseFormatError, ValueError) as error:
            self.message = f"無法載入：{error}"
        else:
            self.message = f"已載入 {name}；輸入已還原，結果需要重新計算。"
            self.ctx.form_dirty.clear()
            self.ctx.notify(self.message)  # 同步全域狀態列（否則舊的「計算中」會一直留著）
        self.ctx.refresh()

    def _charts(self, _event=None):
        try:
            files = self.ctx.services.export(self.ctx.session, charts_only=True)
            self.chart_message = f"已匯出 {len(files)} 張 SI 圖表至 {files[0].parent}"
        except (ExportBlockedError, OSError) as error:
            self.chart_message = f"圖表匯出失敗：{error}"
        self.ctx.refresh()

    def _inputs(self) -> tuple:
        session = self.ctx.session
        return session.result, session.selection, session.charge

    def _matches(self) -> bool:
        """上次匯出的是不是目前這份結果。"""
        now, then = self._inputs(), self.exported
        return now[0] is then[0] and now[1:] == then[1:]

    def _export(self, _event=None) -> None:
        try:
            files = self.ctx.services.export(self.ctx.session, self.name_field.value or "")
        except ExportBlockedError as error:
            self.message = str(error)
        except OSError as error:
            self.message = f"匯出失敗：{error}"
        else:
            self.last_files = [str(f) for f in files]
            self.exported = self._inputs()
            self.message = f"已匯出 {len(files)} 個檔案（SI 單位，與畫面顯示單位無關）"
        self.ctx.refresh()

    # ----- 儲存與載入、匯出（左右兩張卡）-----
    def _saved_list(self) -> ft.Control:
        names = self.ctx.services.cases.names()
        head = ft.Container(hint("已儲存案例"), margin=ft.Margin.only(top=12, bottom=2))
        if not names:
            return ft.Column([head, ft.Container(hint("還沒有儲存的案例。"), padding=ft.Padding.symmetric(vertical=6))], spacing=0, tight=True)
        rows = [ft.Container(ft.Row([txt(n, ds.TABLE, C.ink, mono=True), *([tag("已載入", "pr")] if self.loaded == n else []),
                                     ft.Container(expand=True), button("載入", lambda _e, x=n: self._load(x), small=True)], spacing=8,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                             padding=ft.Padding.symmetric(vertical=6), border=ft.Border.only(top=ft.BorderSide(1, C.bd))) for n in names]
        return ft.Column([head, *rows], spacing=0, tight=True)

    def _save_card(self, status: tuple[str, str]) -> ft.Control:
        problem = name_problem(self.name_field.value or "")
        self.name_field.error_text = None
        self.save_button.disabled = bool(problem)
        self.save_button.opacity = 0.45 if problem else 1
        self.save_button.on_click = None if problem else self._save
        label = ft.Column([txt("案例名稱", 12, C.ink2, W5), txt("英數、底線、連字號", 11, C.mu)], spacing=0, tight=True)
        bar = ft.Row([ft.Container(label, width=110), self.name_field, self.save_button], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        info = (txt(problem, ds.HINT, C.er) if problem else
                txt(f"檔名 {document_name(self.name_field.value or '')}；只存輸入、管徑與結果摘要，載入後需要重新計算。", ds.HINT, C.mu))
        overwrite = self._overwrite_bar()
        parts: list[ft.Control] = [bar, ft.Container(info, margin=ft.Margin.only(top=6))]
        if overwrite is not None:
            parts.append(ft.Container(overwrite, margin=ft.Margin.only(top=8)))
        if self.message:
            parts.append(ft.Container(txt(self.message, ds.TABLE, C.ok), margin=ft.Margin.only(top=8)))
        parts.append(self._saved_list())
        return card("儲存與載入", *parts, right=tag(status[1], status[0]))

    def _export_card(self, can_export: bool) -> ft.Control:
        done, files = bool(self.last_files) and can_export and self._matches(), export_files(self.ctx.session)
        items = [ft.Container(ft.Row([ft.Container(txt("✓" if done else "", 12, C.ok, W5), width=16),
                                      txt(name, ds.TABLE, C.ink), *([txt(sub, 11, C.mu)] if sub else [])], spacing=6),
                              padding=ft.Padding.symmetric(vertical=4)) for name, sub in files]
        why = "只有最新結果可匯出。" if can_export else "結果過期、尚未計算或目前組合無效，已停用匯出。"
        run = ft.Row([button(f"匯出 {len(files)} 個檔案", self._export, "pri" if can_export else "", disabled=not can_export),
                      button("另存分析圖 PNG", self._charts, disabled=not can_export),
                      hint(why if not done else f"已匯出 {len(files)} 個檔案（SI 單位，與畫面顯示單位無關）")], spacing=10, wrap=True,
                     vertical_alignment=ft.CrossAxisAlignment.CENTER)
        return card("匯出", *items, ft.Container(run, margin=ft.Margin.only(top=8)), *[hint(f) for f in self.last_files],
                    *([hint(self.chart_message)] if self.chart_message else []),
                    sub="一律 SI 單位，和畫面顯示單位無關")

    def _comparison(self) -> ft.Control | None:
        session = self.ctx.session
        if self.previous is None or session.result is None:
            return None
        current = snapshot(session, "")["summary"]
        rows = [[d.label, "—" if d.old is None else plain_number(d.old, 5), "—" if d.new is None else plain_number(d.new, 5),
                 "—" if d.delta is None else ("+" if d.delta >= 0 else "") + plain_number(d.delta, 5)] for d in compare_summaries(self.previous, current)]
        cols = (Col("項目", 2, True), Col("載入的案例", 1), Col("目前結果", 1), Col("差", 1))
        body = ft.Row([ft.Container(table(cols, rows), width=640)])
        return card("與載入前結果比較", body, sub=f"載入的案例 {self.loaded or ''} 對上一次計算的結果；目前結果需為最新才會顯示摘要")

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        session = self.ctx.session
        can_export = session.freshness == Freshness.FRESH
        if session.saved_snapshot is None:
            status = ("", "尚未儲存")
        else:
            status = ("w", "有未儲存的變更") if has_unsaved_changes(session) else ("ok", "已與儲存內容一致")
        banner = self.stale_banner()
        comparison = self._comparison()
        parts: list[ft.Control] = [
            *([banner] if banner else []),
            ft.Row([ft.Container(self._save_card(status), expand=1), ft.Container(self._export_card(can_export), expand=1)], spacing=ds.GRID_GAP,
                   vertical_alignment=ft.CrossAxisAlignment.START),
            *([comparison] if comparison is not None else []), self.ab.render()]
        return ft.Column(parts, spacing=ds.VIEW_GAP, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
