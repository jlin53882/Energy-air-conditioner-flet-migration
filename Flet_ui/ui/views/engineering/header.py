"""固定頁首：案例與存檔狀態、顯示模式、任務區、計算狀態、唯一的主要計算按鈕、儲存與更多選單。"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.glossary import BUTTONS
from application.engineering.session_state import CALC_LABELS

from ...theme import TOKENS
from .area_nav import area_controls, bar, group
from .explain import mode_toggle
from .presentation import DISCLAIMER
from .widgets import button, caption, text

CALC_COLORS = {"running": TOKENS.info, "exploring": TOKENS.info, "pending": TOKENS.warning, "cancelled": TOKENS.warning,
               "failed": TOKENS.error, "latest": TOKENS.success}


class HeaderBar:
    """頁首兩列。"""

    def __init__(self, view: Any) -> None:
        """建立控制項。

參數：
            view: 工程主頁面。

回傳：
            無。"""
        self.view = view
        self.status = caption("")
        self.save_state = caption("")
        self.run_state = caption("")
        self.cancel_button = button(BUTTONS["cancel"], view.cancel, icon=ft.Icons.STOP_CIRCLE_OUTLINED)
        self.cancel_button.visible = False
        self.run_button = button(BUTTONS["run_all"], view.perform_calculation, icon=ft.Icons.PLAY_ARROW_ROUNDED, primary=True)
        self.save_button = button(BUTTONS["save"], view.perform_save, icon=ft.Icons.SAVE_OUTLINED)
        self.save_button.tooltip = "寫入案例檔（Ctrl+S）"
        flow = view.flow
        self.more_menu = ft.PopupMenuButton(icon=ft.Icons.MORE_VERT, tooltip="案例與計算選項", items=[
            ft.PopupMenuItem(content=label, icon=icon, on_click=lambda _e, a=action: a()) for label, icon, action in (
                ("新建案例…", ft.Icons.ADD, flow.new_case), ("載入案例…", ft.Icons.FOLDER_OPEN_OUTLINED, flow.load_case),
                (BUTTONS["save_as"] + "…", ft.Icons.SAVE_AS_OUTLINED, flow.save_as),
                ("撤銷最近的參數修改…", ft.Icons.UNDO, flow.undo),
                (BUTTONS["force_all"], ft.Icons.REPLAY, view.force_all))])
        self.mode_row = ft.Row(tight=True)
        self.area_row = ft.Row(tight=True, spacing=TOKENS.spacing_xs)
        tag = ft.Container(content=text("理論模型・非實機驗證", size=TOKENS.caption, color=TOKENS.warning, weight=ft.FontWeight.W_600),
                           tooltip=DISCLAIMER, bgcolor=TOKENS.warning_soft, padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                           border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
        # 自動換行的 Row 內不可放 expand 的佔位（Flet 會整塊畫成灰色錯誤框）：左右兩組用 SPACE_BETWEEN 分開
        self.units_note = caption("本頁固定 SI 單位")
        # 一個可換行的列：窄視窗時存檔狀態與模式併到下一行，不會被擠出畫面，固定區也只佔兩行
        self.status_row = ft.Row([tag, self.status, self.save_state, self.mode_row, self.units_note], wrap=True,
                                 spacing=TOKENS.spacing_sm, run_spacing=2, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        self.nav_row = bar(self.area_row, group(self.run_state, self.run_button, self.cancel_button, self.save_button, self.more_menu))

    def update(self, area: str) -> None:
        """依目前狀態更新。

參數：
            area: 目前任務區。

回傳：
            無。"""
        s = self.view.session
        valid = sum(1 for c in s.cases if s.case_validity(c) == "valid")
        stale = s.stale_cases()
        narrow = self.view.ctx.viewport.narrow
        self.units_note.visible = not narrow  # 窄視窗壓縮固定區的高度
        self.status.value = ((f"{s.case_title}（{s.case_key}）｜有效 {valid}/{len(s.cases)}" if narrow else
                              f"工作案例：{s.case_title}（{s.case_key}）｜有效結果 {valid}/{len(s.cases)}")
                             + (f"｜參數已變更、需重新計算：{', '.join(stale)}" if stale else ""))
        self.status.color = TOKENS.warning if stale else TOKENS.text_secondary
        self.update_save_state()
        self.mode_row.controls = [mode_toggle(s.display_mode, self.view.set_mode)]
        self.area_row.controls = area_controls(area, self.view.is_stale, self.view.select_area)
        self._calc()

    def update_save_state(self) -> None:
        """存檔狀態；有未套用的試算草稿時一併標示（草稿不寫入案例檔）。"""
        s = self.view.session
        drafts = bool(self.view.flow.draft_notes())
        self.save_state.value = s.save_status_text() + ("｜試算草稿未寫入檔案" if drafts else "")
        self.save_state.color = TOKENS.warning if s.dirty or drafts else TOKENS.text_secondary

    def _calc(self) -> None:
        """計算狀態與主按鈕：尚未計算／待更新 N／計算中／已最新／失敗／取消。"""
        s = self.view.session
        code, pending = s.calc_status()
        label = CALC_LABELS[code]
        if code == "running":
            label += f"：{s.progress_case or '…'}"
        elif code == "pending":
            label += f" {len(pending)} 項"
        self.run_state.value, self.run_state.color = label, CALC_COLORS.get(code, TOKENS.text_secondary)
        busy = code in ("running", "exploring")
        self.cancel_button.visible = busy
        self.run_button.visible = code != "running"
        if busy:
            self.run_button.content, self.run_button.disabled = "計算中…", True
        elif pending:
            name = {"failed": "重試計算", "cancelled": "繼續計算"}.get(code, BUTTONS["run_all"])
            self.run_button.content, self.run_button.disabled = f"{name}（{len(pending)}）", False
        elif code == "failed":
            self.run_button.content, self.run_button.disabled = "重算失敗案例", False
        else:
            self.run_button.content, self.run_button.disabled = "結果為最新", True
