"""案例與報告：儲存、載入、與載入前結果比較、匯出（過期結果禁止匯出）。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.cases import (
    EXPORT_FILES, CaseExistsError, CaseFormatError, compare_summaries, document_name, has_unsaved_changes, name_problem, snapshot,
)
from application.engineering.piping_design.services import ExportBlockedError
from application.engineering.piping_design.session import Freshness

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, button, caption, panel, safe_update, text
from .context import PipingTab
from .tab_ab import AbPanel


def _tag(label: str, color: str) -> ft.Control:
    return ft.Container(text(label, size=TOKENS.caption, color=color, weight=ft.FontWeight.W_600, selectable=False),
                        padding=ft.Padding.symmetric(horizontal=8, vertical=2), border=ft.Border.all(1, color),
                        border_radius=ft.BorderRadius.all(10))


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
        self.name_field = ft.TextField(label="案例名稱（英數、底線、連字號）", dense=True, width=300, value="base-case",
                                       on_change=self._on_name, on_submit=self._save)
        self.save_button = button("儲存", self._save, icon=ft.Icons.SAVE_OUTLINED, primary=True)
        self.loaded: str | None = None
        self.previous: dict | None = None
        self.last_files: list[str] = []
        self.message = ""
        self.pending_overwrite: str | None = None
        self.ab = AbPanel(ctx)

    def _on_name(self, _event=None) -> None:
        """即時檢查名稱：錯誤顯示在欄位下方，儲存鈕同步停用（不重建整頁）。"""
        problem = name_problem(self.name_field.value or "")
        self.name_field.error_text = problem or None
        self.save_button.disabled = bool(problem)
        safe_update(self.name_field)
        safe_update(self.save_button)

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

        return ft.Container(ft.Column([
            text(f"已有同名案例 {self.pending_overwrite}。覆蓋後舊內容會被取代。", size=TOKENS.caption, color=TOKENS.warning),
            ft.Row([button("確認覆蓋", lambda _e: self._save(overwrite=True), icon=ft.Icons.WARNING_AMBER_ROUNDED),
                    button("取消", cancel)], spacing=TOKENS.spacing_sm)], spacing=TOKENS.spacing_xs),
            padding=TOKENS.spacing_sm, bgcolor=TOKENS.warning_soft, border_radius=ft.BorderRadius.all(TOKENS.radius_sm))

    def _load(self, name: str) -> None:
        try:
            self.previous = self.ctx.services.cases.load(name, self.ctx.session)
            self.loaded = name
        except (CaseFormatError, ValueError) as error:
            self.message = f"無法載入：{error}"
        else:
            self.message = f"已載入 {name}；輸入已還原，結果需要重新計算。"
            self.ctx.form_dirty.clear()
        self.ctx.refresh()

    def _export(self, _event=None) -> None:
        try:
            files = self.ctx.services.export(self.ctx.session, self.name_field.value or "")
        except ExportBlockedError as error:
            self.message = str(error)
        except OSError as error:
            self.message = f"匯出失敗：{error}"
        else:
            self.last_files = [str(f) for f in files]
            self.message = f"已匯出 {len(files)} 個檔案（SI 單位，與畫面顯示單位無關）"
        self.ctx.refresh()

    # ----- 儲存與載入、匯出（左右兩張卡）-----
    def _saved_list(self) -> ft.Control:
        names = self.ctx.services.cases.names()
        if not names:
            return caption("還沒有儲存的案例。")
        return ft.Column([ft.Row([text(n, size=TOKENS.caption),
                                  *([_tag("已載入", TOKENS.primary)] if self.loaded == n else []),
                                  button("載入", lambda _e, x=n: self._load(x))], spacing=TOKENS.spacing_sm,
                                 vertical_alignment=ft.CrossAxisAlignment.CENTER) for n in names], spacing=TOKENS.spacing_xs)

    def _save_card(self, status: str, status_color: str) -> ft.Control:
        problem = name_problem(self.name_field.value or "")
        self.name_field.error_text = problem or None
        self.save_button.disabled = bool(problem)
        hint = ("" if problem else f"文件名稱 {document_name(self.name_field.value or '')}；只存輸入、管徑與結果摘要，載入後需要重新計算。")
        overwrite = self._overwrite_bar()
        return panel("儲存與載入", ft.Row([_tag(status, status_color)]),
                     ft.Row([self.name_field, self.save_button], wrap=True, spacing=TOKENS.spacing_sm,
                            vertical_alignment=ft.CrossAxisAlignment.START),
                     *([caption(hint)] if hint else []), *([overwrite] if overwrite is not None else []),
                     *([text(self.message, size=TOKENS.caption, color=TOKENS.primary)] if self.message else []),
                     caption("已儲存案例"), self._saved_list())

    def _export_card(self, can_export: bool) -> ft.Control:
        done = bool(self.last_files) and can_export
        items = [ft.Row([text("✓" if done else "○", size=TOKENS.caption, color=TOKENS.success if done else TOKENS.text_muted,
                              selectable=False), text(name, size=TOKENS.caption), *([caption(sub)] if sub else [])], spacing=6)
                 for name, sub in EXPORT_FILES]
        why = "只有最新結果可匯出。" if can_export else "結果過期、尚未計算或目前組合無效，已停用匯出。"
        return panel("匯出", caption("一律 SI 單位，和畫面顯示單位無關"), *items,
                     ft.Row([button(f"匯出 {len(EXPORT_FILES)} 個檔案", self._export, icon=ft.Icons.DOWNLOAD_OUTLINED,
                                    primary=can_export, disabled=not can_export), caption(why if not done else "已匯出")],
                            spacing=TOKENS.spacing_sm, wrap=True),
                     *[caption(f) for f in self.last_files])

    def _comparison(self) -> ft.Control | None:
        session = self.ctx.session
        if self.previous is None or session.result is None:
            return None
        current = snapshot(session, "")["summary"]
        rows = []
        for delta in compare_summaries(self.previous, current):
            rows.append([delta.label, "—" if delta.old is None else f"{delta.old:.5g}",
                         "—" if delta.new is None else f"{delta.new:.5g}",
                         "—" if delta.delta is None else f"{delta.delta:+.5g}"])
        return panel("與載入前結果比較", PagedTable(["項目", "載入的案例", "目前結果", "差"], rows, [220, 130, 130, 130]),
                     note="目前結果需為最新才會顯示摘要")

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        session = self.ctx.session
        can_export = session.freshness == Freshness.FRESH
        unsaved = has_unsaved_changes(session)
        if session.saved_snapshot is None:
            status, color = "尚未儲存", TOKENS.text_muted
        else:
            status, color = ("有未儲存的變更", TOKENS.warning) if unsaved else ("已與儲存內容一致", TOKENS.success)
        banner = self.stale_banner()
        comparison = self._comparison()
        parts: list[ft.Control] = [
            *([banner] if banner else []),
            ft.Row([ft.Container(self._save_card(status, color), expand=1), ft.Container(self._export_card(can_export), expand=1)],
                   vertical_alignment=ft.CrossAxisAlignment.START, spacing=TOKENS.spacing_md),
            *([comparison] if comparison is not None else []), self.ab.render()]
        return ft.Column(parts, spacing=TOKENS.spacing_md, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
