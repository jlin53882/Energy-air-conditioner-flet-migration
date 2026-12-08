"""試算：左側找參數、改數值（暫時試算或正式套用），右側看前後比較或單參數掃描。

寬版兩欄、窄版單欄。草稿以參數 ID 為鍵保留（切換參數不丟失；切換案例時整個分頁重建）。
表單與套用流程在 :mod:`.whatif_form`，比較面板在 :mod:`.whatif_results`，掃描在 :mod:`.scan_view`。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import flet as ft

from application.engineering.param_tools import filter_parameters, parameter_rows_for_search

from ...theme import TOKENS, style_dropdown
from .context import EngineeringTab
from .layout import columns
from .parameter_table import GROUPS
from .presentation import SOURCE_LABELS, fmt, to_display
from .scan_view import ScanPanel
from .search_box import SearchBox
from .whatif_form import FormMixin
from .whatif_results import comparison_panel
from .widgets import PagedTable, button, caption, card, chips, safe_update

SECTIONS = (("compare", "前後比較"), ("scan", "單參數掃描"))
SOURCE_LABEL_TITLES = {"parameters": "設備參數", "overview": "總覽", "equipment": "設備模型", "piping": "管路設計",
                       "charge": "冷媒存量", "steady": "穩態求解", "verification": "驗證", "analysis": "研究分析"}


@dataclass
class Draft:
    """某參數尚未套用的輸入。"""

    value: str = ""
    unknown: bool = False  # 改為未知必須明確勾選，空白新值不會被當成未知
    reason: str = ""


class WhatIfTab(FormMixin, EngineeringTab):
    """參數試算。"""

    key, title, icon = "whatif", "試算", ft.Icons.CALCULATE_OUTLINED
    cases = ("C05",)

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self.group = "all"
        self.selected: str | None = None
        self.variant = "C05-WQ"
        self.section = "compare"
        self.drafts: dict[str, Draft] = {}
        self.trials: dict[str, Any] = {}  # 參數 ID → TrialResult（未保存）
        self.feedback = ""
        self.feedback_ok = True
        self.page_index = 0
        self.locate = False
        self.picking = True  # 選定參數後清單收合，讓表單直接可見
        self.trial_box: ft.Column | None = None  # 試算卡的容器（輸入改變時就地更新）
        self.workspace_id = self.session.workspace_id  # 選取與草稿所屬的工程案例
        self.search = SearchBox("搜尋名稱、英文、符號或 ID", self._on_query, hint="例如：效率、superheat、UA")
        self.results = ft.Column(spacing=TOKENS.spacing_xs)
        self.scan = ScanPanel(self)

    # ------------------------------------------------------------ 草稿
    def _draft(self) -> Draft:
        return self.drafts.setdefault(self.selected, Draft()) if self.selected else Draft()

    @property
    def draft_value(self) -> str:
        """目前參數的新值草稿。

回傳：
            字串。"""
        return self._draft().value

    @draft_value.setter
    def draft_value(self, value: str) -> None:
        self._draft().value = value or ""

    @property
    def draft_unknown(self) -> bool:
        """是否勾選改為未知。

回傳：
            布林。"""
        return self._draft().unknown

    @draft_unknown.setter
    def draft_unknown(self, value: bool) -> None:
        self._draft().unknown = bool(value)

    @property
    def draft_reason(self) -> str:
        """修改理由草稿。

回傳：
            字串。"""
        return self._draft().reason

    @draft_reason.setter
    def draft_reason(self, value: str) -> None:
        self._draft().reason = value or ""

    def unsaved_draft(self) -> str:
        pending = [pid for pid, d in self.drafts.items() if d.value.strip() or d.unknown or d.reason.strip()]
        return f"試算頁尚未套用的草稿：{', '.join(pending)}" if pending else ""

    # ------------------------------------------------------------ 分頁狀態
    def _sync_workspace(self) -> None:
        """工程案例已切換（新建／載入）時清除選取、草稿與回饋，避免套用到另一個案例。

回傳：
            無。"""
        if self.workspace_id == self.session.workspace_id:
            return
        self.workspace_id = self.session.workspace_id
        self.selected, self.feedback = None, ""
        self.drafts, self.trials = {}, {}
        self.scan = ScanPanel(self)

    def select_parameter(self, pid: str) -> None:
        """選取參數（保留各參數的草稿；只標記改變，畫面由呼叫端重建）。

參數：
            pid: 參數 ID。

回傳：
            無。"""
        self._sync_workspace()
        if pid != self.selected:
            self.feedback = ""
        self.selected = pid
        self.locate = True
        self.picking = False
        self.local_version += 1

    def _pick(self, pid: str) -> None:
        """清單點選一列。"""
        self.select_parameter(pid)
        self.locate = False
        self.touch()

    def _set_variant(self, variant: str) -> None:
        self.variant = variant
        self.touch()

    def _set_section(self, section: str) -> None:
        self.section = section
        self.touch()

    def _params(self) -> list[dict[str, Any]]:
        """全部參數（同一參數 ID 只列一次）。

回傳：
            清單。"""
        return [dict(r.data) for r in parameter_rows_for_search(self.session)]

    def _find(self, pid: str) -> dict[str, Any] | None:
        """依 ID 取參數。

參數：
            pid: 參數 ID。

回傳：
            參數欄位或 None。"""
        return next((p for p in self._params() if p["parameter_id"] == pid), None)

    # ------------------------------------------------------------ 畫面
    def render(self) -> list[ft.Control]:
        self._sync_workspace()
        self.results = ft.Column(spacing=TOKENS.spacing_xs)
        self.results.controls = self._list()
        group = style_dropdown(ft.Dropdown(label="分類", value=self.group, width=240, menu_height=360,
                                           options=[ft.dropdown.Option(k, v) for k, v in GROUPS],
                                           on_select=lambda e: self._on_group(e.control.value)))
        if self.picking or self.selected is None:
            picker = card("1 選參數", self.search.field, ft.Row([group, button("清除篩選", self._clear_filters,
                                                                           icon=ft.Icons.FILTER_ALT_OFF_OUTLINED)], wrap=True),
                          self.results)
        else:
            picker = ft.Row([button("更換參數（搜尋／清單）", self._reopen_picker, icon=ft.Icons.SEARCH)])
        left = ft.Column([picker, self._form_card()], spacing=TOKENS.spacing_md, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        body = comparison_panel(self) if self.section == "compare" else self.scan.render()
        right = ft.Column([chips(SECTIONS, self.section, self._set_section), *body], spacing=TOKENS.spacing_md,
                          horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        out: list[ft.Control] = []
        if self.ctx.return_to:
            name = SOURCE_LABEL_TITLES.get(self.ctx.return_to, "上一頁")
            out.append(ft.Row([button(f"返回{name}", lambda _e: self.ctx.go_back(), icon=ft.Icons.ARROW_BACK)]))
        out.append(columns(self.ctx.viewport, left, right, flex=(2, 3)))
        return out

    def _reopen_picker(self, _e: Any = None) -> None:
        self.picking, self.locate = True, True
        self.touch()

    # ------------------------------------------------------------ 清單
    def _list(self) -> list[ft.Control]:
        """篩選結果表（只重建這一區，不重建搜尋欄）。"""
        rows = parameter_rows_for_search(self.session)
        shown = filter_parameters(rows, query=self.search.applied, group=self.group)
        page_size = 8 if self.ctx.viewport.narrow else 12
        pids = [r.parameter_id for r in shown]
        if self.locate and self.selected:
            if self.selected not in pids:  # 直接跳到指定參數時，清除會把它藏起來的篩選
                self.group, self.search.applied, self.search.field.value = "all", "", ""
                shown, pids = rows, [r.parameter_id for r in rows]
            if self.selected in pids:
                self.page_index = pids.index(self.selected) // page_size
            self.locate = False
        cells = []
        for r in shown:
            p = r.data
            disp, unit = to_display(p)
            mark = "▶ " if r.parameter_id == self.selected else ""
            cells.append([mark + str(p.get("name") or r.parameter_id), fmt(disp) + (f" {unit}" if disp is not None and unit else ""),
                          SOURCE_LABELS.get(p["source_type"], p["source_type"])])
        out: list[ft.Control] = [caption(f"共 {len(shown)} 個參數；未知 {sum(1 for r in shown if r.unknown)} 個。")]
        if not shown:
            return [*out, caption("找不到符合的參數。請改用其他關鍵字，或按「清除篩選」。")]
        if self.selected and self.selected not in pids:
            out.append(caption(f"目前選取的 {self.selected} 不在篩選結果中（表單仍是這個參數）。", color=TOKENS.warning))
        table = PagedTable(["名稱", "目前值", "來源"], cells, [140, 90, 80], page_size=page_size,
                           on_select=lambda i: self._pick(pids[i]))
        table.page_index = min(self.page_index, table.page_count - 1)
        table._render()
        turn = table.go

        def go(step: int) -> None:
            turn(step)
            self.page_index = table.page_index

        table.go = go
        return [*out, table]

    def _refresh_list(self) -> None:
        self.results.controls = self._list()
        safe_update(self.results)

    def _on_query(self, _query: str) -> None:
        self.page_index = 0
        self._refresh_list()

    def _on_group(self, value: str) -> None:
        self.group, self.page_index = value, 0
        self.touch()

    def _clear_filters(self, _e: Any = None) -> None:
        self.group, self.page_index = "all", 0
        self.search.applied, self.search.field.value = "", ""
        self.touch()
