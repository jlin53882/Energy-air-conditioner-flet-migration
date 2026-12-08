"""分頁共用環境與分頁基底類別。

八個分頁共用同一個 :class:`TabContext`（同一個工程案例 session、背景執行器與主 View 的回呼）。
分頁採按需建立：主 View 第一次切到某分頁時才建立其物件與控制項；之後只在
「輸入版本、結果版本、工作案例或分頁本身狀態」改變時才重建內容，切換分頁不重算、不重建。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import flet as ft

from application.engineering.session import EngineeringSession

from ...calculation_runner import CalculationRunner
from ...theme import TOKENS
from .layout import Viewport


def _noop(*_args: Any) -> None:
    """預設回呼（未連接主頁面時什麼也不做）。"""


@dataclass
class TabContext:
    """分頁共用環境。

    ``edit_parameter(pid)``：切到「試算」並選取參數（記住來源分頁，可 ``go_back``）；``open_section(tab, section)``：切到分頁並開啟
    指定子區段。``flow``：新建／載入／儲存等案例流程（:class:`~.case_flow.CaseFlow`）；``alert``：持續顯示的錯誤與下一步。
    ``viewport``：內容區寬度（決定單欄／雙欄）。
    """

    session: EngineeringSession
    runner: CalculationRunner
    request_run: Callable[..., str]
    notify: Callable[[str], None]
    refresh: Callable[[], None]
    select_tab: Callable[[str], None]
    edit_parameter: Callable[[str], None] = _noop
    open_section: Callable[[str, str], None] = _noop
    # 收合區塊的展開狀態（跨分頁重建保留；鍵以分頁或區塊名稱為前綴，避免衝突）
    open_sections: set[str] = field(default_factory=set)
    viewport: Viewport = field(default_factory=Viewport)
    flow: Any = None
    alert: Callable[[str], None] = _noop
    go_back: Callable[[], None] = _noop
    return_to: str = ""  # 由哪個分頁跳到試算（分頁鍵；空字串表示直接進入）
    draft_changed: Callable[[], None] = _noop  # 未套用的草稿改變：只更新頁首


class EngineeringTab:
    """分頁基底：``render`` 由子類別實作，回傳本分頁內容控制項。"""

    def param_table(self, case_ids: tuple[str, ...], *, show_filters: bool) -> ft.Control:
        """本分頁某案例的參數表；分頁重建時沿用上次的搜尋、篩選、頁碼與選取。

參數：
            case_ids: 只列這些案例使用的參數。
            show_filters: 顯示篩選列。

回傳：
            ParameterTable。"""
        from .parameter_table import ParameterTable  # 避免循環匯入（參數表使用 TabContext）

        tables = self.__dict__.setdefault("_param_tables", {})
        tables[case_ids] = ParameterTable(self.ctx, case_ids, show_filters=show_filters, previous=tables.get(case_ids))
        return tables[case_ids]

    key = ""
    title = ""
    icon: ft.IconData = ft.Icons.DASHBOARD_OUTLINED
    cases: tuple[str, ...] = ()

    def __init__(self, ctx: TabContext) -> None:
        """建立（不建立控制項）。

參數：
            ctx: 分頁共用環境。

回傳：
            無。"""
        self.ctx = ctx
        self.root: ft.Column | None = None
        self.local_version = 0
        self._state: tuple[Any, ...] | None = None
        self.render_count = 0

    @property
    def session(self) -> EngineeringSession:
        """共用工程案例。

回傳：
            EngineeringSession。"""
        return self.ctx.session

    def state_key(self) -> tuple[Any, ...]:
        """內容依賴的狀態（任一改變才重建）。

回傳：
            tuple。"""
        s = self.session
        return (s.workspace_id, s.revision, s.result_version, s.manual_version, s.busy_kind, s.display_mode,
                self.ctx.viewport.narrow, self.local_version)

    @property
    def full(self) -> bool:
        """是否為完整工程模式（基礎解讀模式為預設）。

回傳：
            布林。"""
        return self.session.display_mode == "full"

    def show(self) -> ft.Column:
        """顯示前確保內容為最新（狀態未變時不重建；顯示模式改變只重建畫面，不重新計算）。

回傳：
            根控制項。"""
        key = self.state_key()
        if key != self._state or self.root is None:
            # 重建時換一個新的根控制項：不在已卸載的舊控制項上改內容（Flet 網頁用戶端重新掛載
            # 已卸載且內容被替換的控制項時會拋例外，畫面變成空白）。
            from .explain import guide_card

            guide = guide_card(self.key, full=self.full, open_sections=self.ctx.open_sections)
            self.root = ft.Column(([guide] if guide is not None else []) + self.render(), spacing=TOKENS.spacing_md)
            self._state = key
            self.render_count += 1
        return self.root

    def unsaved_draft(self) -> str:
        """尚未套用、不會寫入案例檔的草稿說明（沒有時空字串）。

回傳：
            字串。"""
        return ""

    def touch(self) -> None:
        """分頁本身的選擇改變（例如切換變體）：只重建本分頁。

回傳：
            無。"""
        self.local_version += 1
        self.ctx.refresh()

    def render(self) -> list[ft.Control]:
        """建立內容。

回傳：
            控制項清單。"""
        raise NotImplementedError
