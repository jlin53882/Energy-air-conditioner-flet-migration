"""案例與報告：儲存、載入、與載入前結果比較、匯出（過期結果禁止匯出）。"""

from __future__ import annotations

import flet as ft

from application.engineering.piping_design.cases import (
    CaseExistsError, CaseFormatError, compare_summaries, has_unsaved_changes, snapshot,
)
from application.engineering.piping_design.services import ExportBlockedError
from application.engineering.piping_design.session import Freshness

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, button, caption, panel, text
from .context import PipingTab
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
        self.name_field = ft.TextField(label="案例名稱（英數、底線、連字號）", dense=True, width=300, value="base-case")
        self.previous: dict | None = None
        self.last_files: list[str] = []
        self.message = ""
        self.pending_overwrite: str | None = None
        self.ab = AbPanel(ctx)

    def _save(self, _event=None, overwrite: bool = False) -> None:
        self.pending_overwrite = None
        try:
            name = self.ctx.services.cases.save(self.ctx.session, self.name_field.value or "", overwrite=overwrite)
        except CaseExistsError as error:
            self.pending_overwrite = error.name
            self.message = f"已有同名案例 {error.name}：請選擇覆蓋，或改用其他名稱另存。"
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

        return ft.Row([text(f"覆蓋 {self.pending_overwrite}？舊內容將被取代。", color=TOKENS.warning),
                       button("確認覆蓋", lambda _e: self._save(overwrite=True), icon=ft.Icons.WARNING_AMBER_ROUNDED),
                       button("取消", cancel)], spacing=TOKENS.spacing_sm, wrap=True)

    def _load(self, name: str) -> None:
        try:
            self.previous = self.ctx.services.cases.load(name, self.ctx.session)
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

    def _saved_list(self) -> ft.Control:
        names = self.ctx.services.cases.names()
        if not names:
            return caption("（尚無已儲存案例）")
        return ft.Column([ft.Row([text(n, size=TOKENS.caption), button("載入", lambda _e, x=n: self._load(x))])
                          for n in names], spacing=TOKENS.spacing_xs)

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
        status = ("有未儲存的變更" if unsaved else "已與儲存內容一致") if session.saved_snapshot is not None else "尚未儲存"
        files = [caption(f) for f in self.last_files]
        comparison = self._comparison()
        parts = [
            panel("儲存與載入", self.name_field, ft.Row([button("儲存", self._save, icon=ft.Icons.SAVE_OUTLINED, primary=True)]),
                  *([bar] if (bar := self._overwrite_bar()) is not None else []),
                  caption(status), self._saved_list(),
                  note="案例只存輸入、管徑與結果摘要；載入後需重新計算"),
            panel("匯出", ft.Row([button("匯出 CSV／JSON／PNG", self._export, icon=ft.Icons.DOWNLOAD_OUTLINED, disabled=not can_export)]),
                  caption("只有最新結果可匯出。" if can_export else "結果過期或尚未計算，已停用匯出。"), *files,
                  note="矩陣 CSV、兩管沿程 CSV、結果 JSON 與兩張沿程圖；一律 SI 單位"),
        ]
        if comparison is not None:
            parts.append(comparison)
        parts.append(self.ab.render())
        if self.message:
            parts.insert(0, text(self.message, size=TOKENS.caption, color=TOKENS.primary))
        return ft.Column(parts, spacing=TOKENS.spacing_md, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
