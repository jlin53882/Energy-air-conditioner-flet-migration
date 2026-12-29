"""各任務區共用的環境與基底類別。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import flet as ft

from application.engineering.piping_design.presentation import Fmt
from application.engineering.piping_design.session import PipingDesignSession

from ...calculation_runner import CalculationRunner
from ...theme import TOKENS
from ..engineering.widgets import caption, text


@dataclass
class PipingContext:
    """共用環境：研究、背景執行器、單位與主頁面回呼；``services`` 由組合根提供（匯出、驗算、案例）。"""

    session: PipingDesignSession
    runner: CalculationRunner
    services: Any
    fmt_getter: Callable[[], Fmt]
    refresh: Callable[[], None]
    notify: Callable[[str], None]
    request_run: Callable[[], None]
    request_cancel: Callable[[], None]
    select_tab: Callable[[str], None]
    form_dirty: set[str] = field(default_factory=set)
    selected_metric: str = "cop"
    pressure_unit: str = "auto"
    open_sections: set[str] = field(default_factory=set)
    mode: str = "cooling"
    """要看冷房還是暖房（純檢視，不影響計算）；冷專案例一律看冷房，請用 ``heating_on`` 判斷。"""
    refresh_status: Callable[[], None] = lambda: None
    calculate: Callable[[], None] = lambda: None
    """套用草稿並計算（與 Ctrl+Enter 相同）；過期提示的「重新計算」用它，才不會略過未提交的輸入。"""
    content_width: Callable[[], float] = lambda: 1360.0
    """內容區寬（px）；畫布圖需要確定寬度。"""

    @property
    def fmt(self) -> Fmt:
        """目前單位的格式化器。

回傳：
    Fmt。"""
        return self.fmt_getter()

    @property
    def heating_on(self) -> bool:
        """目前畫面是否顯示暖房。"""
        return self.mode == "heating" and self.session.conditions.heating is not None

    def kpi(self, label: str, value: str, note: str = "", fill: bool = False) -> ft.Control:
        """固定尺寸的數值卡（同一列高度一致）。

參數：
    label: 名稱。
    value: 數值字串。
    note: 附註。
    fill: True 時填滿一列的等分寬度（同列多張卡）；否則固定寬度。

回傳：
    控制項。"""
        return ft.Container(
            ft.Column([caption(label), text(value, size=TOKENS.metric, weight=ft.FontWeight.W_600), caption(note or " ")],
                      spacing=2, alignment=ft.MainAxisAlignment.START),
            width=None if fill else 210, expand=1 if fill else None, height=96, padding=TOKENS.spacing_sm, bgcolor=TOKENS.surface,
            border=ft.Border.all(1, TOKENS.border), border_radius=ft.BorderRadius.all(TOKENS.radius_sm))


class PipingTab:
    """任務區基底：``render`` 由子類別實作；內容隨狀態改變時由主 View 重新呼叫。"""

    key = ""
    label = ""

    def __init__(self, ctx: PipingContext) -> None:
        """建立。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        self.ctx = ctx

    def render(self) -> ft.Control:
        """建立本任務區內容。

回傳：
    控制項。"""
        raise NotImplementedError

    def no_result(self) -> ft.Control:
        """尚無結果時的提示（樣稿 ``H.noResult``）。

回傳：
    控制項。"""
        from .kit import button, card, hint

        return card("尚無結果", hint("請先到「冷凍循環模型」確認輸入並按「計算」（Ctrl+Enter）。"),
                    ft.Container(button("到冷凍循環模型", lambda _e: self.ctx.select_tab("cycle"), "pri"),
                                 margin=ft.Margin.only(top=12), alignment=ft.Alignment.CENTER_LEFT))

    def stale_banner(self) -> ft.Control | None:
        """結果過期時的提示條（只提示，不隱藏舊結果；樣稿 ``H.staleBanner``）。

回傳：
    控制項或 None。"""
        from application.engineering.piping_design.session import Freshness

        from .kit import button, callout, rich

        if self.ctx.session.freshness != Freshness.STALE:
            return None
        body = ft.Row([rich("輸入已變更，下列結果是上一次計算的內容，已過期。", 13, "#8F5206", 500),
                       rich("請重新計算；過期結果不能匯出或套用。", 13, "#8F5206")], spacing=0, wrap=True)
        return callout("w", "!", ft.Row([ft.Container(body, expand=True),
                                         button("重新計算", lambda _e: self.ctx.calculate())], spacing=10))
