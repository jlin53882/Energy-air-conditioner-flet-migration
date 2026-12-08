"""工程案例的新建、載入、儲存、另存、撤銷與離開前保護（對話框流程）。

原則：儲存失敗不離開原案例；覆寫本工作階段沒開過的存檔需確認；離開前列出未儲存內容。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import flet as ft

from application.engineering.session_state import CaseExistsError

from ...theme import TOKENS, style_dropdown, style_text_field
from .widgets import caption, safe_update, text

Action = tuple[str, Callable[[], Any] | None]


class CaseFlow:
    """案例管理流程；``view`` 提供 session、page、tabs、notify、alert、refresh。"""

    def __init__(self, view: Any) -> None:
        """建立。

參數：
            view: 工程主頁面。

回傳：
            無。"""
        self.view = view
        self.open_dialog: ft.AlertDialog | None = None
        self.last_error = ""  # 最近一次寫入失敗的訊息（讓另存對話框保留輸入）

    @property
    def session(self) -> Any:
        """共用工程案例。

回傳：
            EngineeringSession。"""
        return self.view.session

    # ------------------------------------------------------------ 對話框
    def show(self, title: str, body: Sequence[ft.Control], actions: Sequence[Action]) -> ft.AlertDialog:
        """開啟對話框。``actions`` 的回呼為 None 表示只關閉；回呼回傳字串表示失敗，對話框保留並顯示該訊息。
        Esc 或點外面等同取消。

參數：
            title: 標題。
            body: 內容。
            actions: (按鈕文字, 回呼)。

回傳：
            AlertDialog。"""
        self.close()
        error = text("", size=12, color=TOKENS.error)
        error.visible = False
        dialog = ft.AlertDialog(title=text(title, weight=ft.FontWeight.W_600),
                                content=ft.Column([*body, error], tight=True, width=420, spacing=8))

        def dismissed(_e: Any) -> None:
            if self.open_dialog is dialog:
                self.open_dialog = None

        def choose(callback: Callable[[], Any] | None) -> None:
            result = callback() if callback is not None else None
            if isinstance(result, str):
                error.value, error.visible = result, True
                safe_update(error)
            elif self.open_dialog is dialog:  # 回呼開了下一個對話框時不能把它關掉
                self.close()

        dialog.actions = [ft.TextButton(content=label, on_click=lambda _e, c=callback: choose(c)) for label, callback in actions]
        dialog.on_dismiss = dismissed
        self.open_dialog = dialog
        page = self.view.mounted_page()
        if page is not None:
            page.show_dialog(dialog)
        return dialog

    def close(self) -> None:
        """關閉目前的對話框。

回傳：
            無。"""
        if self.open_dialog is None:
            return
        self.open_dialog = None
        page = self.view.mounted_page()
        if page is not None:
            page.pop_dialog()

    # ------------------------------------------------------------ 儲存
    def draft_notes(self) -> list[str]:
        """各分頁尚未套用的草稿說明（不會寫入案例檔）。

回傳：
            清單。"""
        return [note for tab in self.view.tabs.values() if (note := tab.unsaved_draft())]

    @property
    def has_unsaved(self) -> bool:
        """是否有未儲存變更或草稿。

回傳：
            布林。"""
        return self.session.dirty or bool(self.draft_notes())

    def save(self, then: Callable[[], None] | None = None) -> bool:
        """儲存目前案例；覆寫他人存檔需確認。成功後呼叫 ``then``。

參數：
            then: 儲存成功後的動作。

回傳：
            是否已寫入（等待確認時為 False）。"""
        return self._write(None, None, then)

    def _write(self, key: str | None, title: str | None, then: Callable[[], None] | None, *, overwrite: bool = False) -> bool:
        s = self.session
        self.last_error = ""
        try:
            name = s.save(key, title, overwrite=overwrite)
        except CaseExistsError as exc:
            self.show("覆寫既有案例？", [text(str(exc))],
                      [("覆寫", lambda: self._write(key, title, then, overwrite=True)), ("取消", None)])
            return False
        except (OSError, ValueError) as exc:
            self.last_error = f"儲存失敗：{exc}。目前案例仍在記憶體中，請檢查存檔位置後再按儲存。"
            self.view.alert(self.last_error)
            self.view.refresh()
            return False
        self.view.alert("")
        drafts = "".join(f"{n}（只在本次工作階段保留，沒有寫入檔案）。" for n in self.draft_notes())
        self.view.notify(f"已寫入檔案：{name}（{s.saved_at}）。{drafts}")
        self.view.refresh()
        if then is not None:
            then()
        return True

    def guard(self, action: str, proceed: Callable[[], None]) -> None:
        """離開目前案例前保護未儲存內容。

參數：
            action: 即將進行的動作（顯示用）。
            proceed: 使用者同意後執行。

回傳：
            無。"""
        if not self.has_unsaved:
            proceed()
            return
        notes = self.draft_notes()
        body: list[ft.Control] = [text(f"{action}前，目前案例有尚未保存的內容：")]
        if self.session.dirty:
            body.append(caption("・案例有未寫入檔案的變更（參數、人工核對或人工驗算草稿）"))
        body += [caption(f"・{n}") for n in notes]
        actions: list[Action] = []
        if self.session.dirty:
            if notes:
                body.append(caption("「儲存」只寫入案例變更；尚未套用的試算草稿不會寫入。"))
            actions.append(("儲存並繼續", lambda: self.save(then=proceed)))
        actions += [("捨棄並繼續", proceed), ("取消", None)]
        self.show("有未儲存內容", body, actions)

    # ------------------------------------------------------------ 新建、載入、另存
    def _fields(self, key: str = "", title: str = "") -> tuple[ft.TextField, ft.TextField]:
        return (style_text_field(ft.TextField(label="案例代號（小寫英數）", value=key, dense=True, autofocus=True), dense=True),
                style_text_field(ft.TextField(label="案例名稱", value=title, dense=True), dense=True))

    def new_case(self) -> None:
        """新建案例（預設輸入）。

回傳：
            無。"""
        key, title = self._fields()

        def create() -> str | None:
            code, name = (key.value or "").strip(), title.value or ""
            try:
                self.session.store_name(code)
            except ValueError as exc:
                return f"建立失敗：{exc}"

            def apply() -> None:
                exists = self.session.case_exists(code)
                self.session.new_case(code, name)
                self.view.case_switched()
                self.view.notify("已建立新工程案例（預設輸入，尚未存檔）。"
                                 + (f"代號 {code} 已有存檔，儲存時會先詢問是否覆寫。" if exists else ""))

            self.guard("新建案例", apply)
            return None

        self.show("新建工程案例", [key, title], [("建立", create), ("取消", None)])

    def load_case(self) -> None:
        """載入已存檔案例。

回傳：
            無。"""
        saved = self.session.saved_cases()
        if not saved:
            self.view.notify("目前沒有已存檔的案例。")
            return
        picker = style_dropdown(ft.Dropdown(label="已存檔案例", width=400, options=[ft.dropdown.Option(k) for k in saved]))

        def load() -> str | None:
            code = picker.value
            if not code:
                return "載入失敗：請選擇案例。"
            if not self.has_unsaved:
                return None if self.load(code) else f"載入失敗：無法讀取案例 {code}（原因見頁面上方）。仍在原案例。"
            self.guard("載入案例", lambda: self.load(code))
            return None

        self.show("載入工程案例", [picker], [("載入", load), ("取消", None)])

    def load(self, code: str) -> bool:
        """載入指定案例；失敗時留在原案例。

參數：
            code: 案例代號。

回傳：
            是否成功。"""
        try:
            ok = self.session.load(code)
        except (OSError, ValueError, KeyError) as exc:
            self.view.alert(f"載入失敗：{exc}。仍在原案例，內容沒有改變。")
            return False
        if not ok:
            self.view.alert(f"載入失敗：找不到案例 {code}。")
            return False
        self.view.case_switched()
        self.view.notify("已載入；結果需重新計算（重算後會與存檔時的結果摘要比對）。")
        return True

    def save_as(self) -> None:
        """另存新檔。

回傳：
            無。"""
        key, title = self._fields(title=self.session.case_title)

        def write() -> str | None:
            self._write((key.value or "").strip(), (title.value or "").strip() or None, None)
            return self.last_error or None

        self.show("另存新檔", [key, title], [("儲存", write), ("取消", None)])

    # ------------------------------------------------------------ 撤銷
    def undo(self) -> None:
        """撤銷最近一筆正式參數修改（需確認）。

回傳：
            無。"""
        edit = self.session.undoable_edit()
        if edit is None:
            self.view.notify("沒有可撤銷的參數修改。")
            return

        def apply() -> None:
            try:
                affected = self.session.undo_last_edit()
            except ValueError as exc:
                self.view.alert(str(exc))
                return
            self.view.notify("已撤銷。" + (f"需重新計算：{', '.join(affected)}。" if affected else ""))
            self.view.refresh()

        self.show("撤銷最近的正式修改？",
                  [text(f"{edit['parameter_id']}：{edit.get('to')} → {edit.get('from')}（SI）"),
                   caption("撤銷會留下紀錄；相關結果需重新計算，舊的人工核對不會自動恢復有效。")],
                  [("撤銷", apply), ("取消", None)])
