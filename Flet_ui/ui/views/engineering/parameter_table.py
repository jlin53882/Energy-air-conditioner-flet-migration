"""參數表（設備參數、設備模型、管路設計、冷媒存量、穩態求解共用）：搜尋、分類與來源篩選、基礎／完整欄位、點選列看詳情。

本表只讀：點選列只顯示詳情；按詳情中的「編輯／試算」才經 :attr:`TabContext.edit_parameter` 切到試算修改。
搜尋與篩選只重建結果區（不重建輸入欄、不呼叫 ``refresh``），也不觸發計算。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import flet as ft

from application.engineering.glossary import terms_for_parameter
from application.engineering.param_tools import ParameterRow, filter_parameters, limits, parameter_rows_for_search
from domain.engineering.parameters import STATUS_LABELS as PARAM_STATUS_LABELS

from ...theme import TOKENS, style_dropdown
from .context import TabContext
from .layout import columns
from .presentation import SOURCE_LABELS, fmt, to_display, to_display_value
from .search_box import SearchBox
from .widgets import PagedTable, button, caption, chips, safe_update, text

SOURCE_FILTERS = (("all", "全部來源"), *SOURCE_LABELS.items())
# 依參數 ID 前綴分組（參數表與試算頁共用；搜尋與分類都比對 ID 字串）
GROUPS = (("all", "全部"), ("P.CMP", "壓縮機"), ("P.EVAP", "蒸發器"), ("P.COND", "冷凝器"), ("P.OUT", "室外側"), ("PUMP", "水泵"),
          ("P.FCU", "FCU"), ("P.T811", "表 8.1.1"), ("P.CW", "冰水"), ("P.HW", "熱水"), ("P.TANK", "水桶"), ("P.CYC", "循環／歷史"),
          ("C03.", "管路（C03）"), ("C04.", "存量（C04）"))
BASIC_HEADERS = ["名稱", "目前值", "單位", "來源"]
BASIC_WIDTHS = [240, 110, 80, 110]
FULL_HEADERS = ["參數 ID", "名稱", "相關術語（用途）", "值（SI）", "單位", "來源", "驗證狀態", "適用工況", "範圍", "使用案例", "出處／說明"]
FULL_WIDTHS = [170, 150, 150, 90, 60, 80, 90, 130, 110, 90, 330]
PAGE_SIZE = 25
LEGEND = "來源：A 實測、B 原廠、C 歷史設計、L 文獻推估、D 理論推算、E 研究假設、F 未知。"


def _with_unit(value: str, unit: str) -> str:
    """數值加上單位（未知與無單位不加）。

參數：
    value: 已格式化的數值。
    unit: 單位。

回傳：
    字串。"""
    return f"{value} {unit}" if unit and value != "未知" else value


def _range_text(param: dict[str, Any], low: float | None, high: float | None, unit: str) -> str:
    """SI 上下限 → 顯示單位的範圍文字（None 顯示為「不限」）。

參數：
    param: 參數欄位（決定絕對溫度換算）。
    low: 下限（SI）。
    high: 上限（SI）。
    unit: 顯示單位。

回傳：
    字串。"""
    lo = "不限" if low is None else fmt(to_display_value(param, low))
    hi = "不限" if high is None else fmt(to_display_value(param, high))
    return _with_unit(f"{lo} 至 {hi}", unit)


def _basic_row(p: dict[str, Any]) -> list[str]:
    """基礎模式列：名稱、目前值（顯示單位）、單位、來源。

參數：
    p: 參數欄位。

回傳：
    字串清單。"""
    value, unit = to_display(p)
    return [str(p.get("name") or p["parameter_id"]), fmt(value), unit or "—", SOURCE_LABELS.get(p["source_type"], p["source_type"])]


def _full_row(p: dict[str, Any]) -> list[str]:
    """完整模式列：保留全部欄位（SI 值、術語、狀態、適用工況、範圍、使用案例、出處）。

參數：
    p: 參數欄位。

回傳：
    字串清單。"""
    terms = "、".join(t.zh for t in terms_for_parameter(p["parameter_id"])[:2]) or "—"
    span = "—" if p.get("lower") is None and p.get("upper") is None else f"{fmt(p.get('lower'))}–{fmt(p.get('upper'))}"
    return [p["parameter_id"], str(p.get("name", "")), terms, fmt(p["si_value"]), p.get("si_unit", ""),
            SOURCE_LABELS.get(p["source_type"], p["source_type"]), PARAM_STATUS_LABELS.get(p.get("status", ""), str(p.get("status", ""))),
            str(p.get("applicable_condition", "")) or "—", span, ", ".join(p.get("cases", [])) or "—", str(p.get("source_locator", ""))]


def _pair(label: str, value: str) -> ft.Control:
    """詳情的一組「標題／內容」。

參數：
    label: 標題。
    value: 內容。

回傳：
    控制項。"""
    return ft.Column([caption(label), text(value)], spacing=0)


class _PageTable(PagedTable):
    """分頁表格：換頁時通知父層記下頁碼（重建後頁碼保留）。"""

    on_page: Callable[[int], None] | None = None

    def go(self, step: int) -> None:
        """換頁並通知父層。

參數：
            step: ±1。

回傳：
            無。"""
        super().go(step)
        if self.on_page is not None:
            self.on_page(self.page_index)


class ParameterTable(ft.Column):
    """唯讀參數表（可搜尋、篩選；點選一列看詳情，詳情內的按鈕才切到試算修改）。"""

    def __init__(self, ctx: TabContext, case_ids: Sequence[str] | None = None, *, show_filters: bool = True,
                 previous: ParameterTable | None = None) -> None:
        """建立。

參數：
            ctx: 分頁共用環境。
            case_ids: 只列出這些案例使用的參數（None = 全部參數）。
            show_filters: 顯示篩選列。
            previous: 同一位置的上一個參數表；沿用其搜尋、篩選、頁碼與選取。

回傳：
            無。"""
        super().__init__(spacing=TOKENS.spacing_sm)
        self.ctx, self.case_ids, self.show_filters = ctx, tuple(case_ids or ()), show_filters
        self.group, self.source, self.unknown_only = "all", "all", False
        self.selected: str | None = None  # 選取的參數 ID（以 ID 對應資料，不用畫面索引）
        self.page_no = 0
        self._rows: list[ParameterRow] = []
        self.search = SearchBox("搜尋 ID／名稱／符號／術語", self._on_query, hint="例如：蒸發器、P.EVAP.UA、UA")
        self.search.field.width = 240
        self.source_dd = style_dropdown(ft.Dropdown(label="來源", value="all", width=150,
                                                    options=[ft.dropdown.Option(k, v) for k, v in SOURCE_FILTERS],
                                                    on_select=self._on_source))
        self.unknown_box = ft.Checkbox(label="只看未知（F）", value=False, on_change=self._on_unknown)
        self.group_box = ft.Container()  # 分類膠囊列（切換時只換內容）
        self.results = ft.Column(spacing=TOKENS.spacing_xs)
        self.detail = ft.Column(spacing=TOKENS.spacing_sm)
        self.table: _PageTable | None = None  # 目前的分頁表格（無結果時為 None）
        if previous is not None:
            self.group, self.source, self.unknown_only = previous.group, previous.source, previous.unknown_only
            self.selected, self.page_no = previous.selected, previous.page_no
            self.search.applied, self.search.field.value = previous.search.applied, previous.search.field.value
            self.source_dd.value, self.unknown_box.value = previous.source, previous.unknown_only
        self.refresh(update=False)

    @property
    def query(self) -> str:
        """目前套用的搜尋關鍵字。

回傳：
            字串。"""
        return self.search.applied

    def _load(self) -> list[ParameterRow]:
        """可搜尋的參數列（同一 ID 一列；指定案例時只含這些案例使用的參數，並附使用案例）。

回傳：
            清單。"""
        s = self.ctx.session
        rows = parameter_rows_for_search(s)
        if not self.case_ids:
            return rows
        merged: dict[str, dict[str, Any]] = {}
        for cid in self.case_ids:
            for p in s.case_parameters(cid):
                used = merged.setdefault(p["parameter_id"], {**p, "cases": []})["cases"]
                if cid not in used:  # 同一參數可能以多個綁定名稱出現
                    used.append(cid)
        return [ParameterRow(r.parameter_id, merged[r.parameter_id], r.haystack) for r in rows if r.parameter_id in merged]

    def refresh(self, update: bool = True) -> None:
        """重建整個參數表（輸入欄與篩選列一併重建；只在分頁狀態改變時呼叫，搜尋與篩選不走這裡）。

參數：
            update: 是否立即更新畫面。

回傳：
            無。"""
        self._rows = self._load()
        filters = ft.Row([self.search.field, self.source_dd, self.unknown_box,
                          button("清除篩選", self._clear, icon=ft.Icons.FILTER_ALT_OFF)],
                         wrap=True, spacing=TOKENS.spacing_sm, run_spacing=TOKENS.spacing_sm)
        self.controls = [
            *([filters, self.group_box] if self.show_filters else []),
            caption("點選一列只顯示詳情；按詳情中的「編輯／試算」才會切到試算修改（本表不修改任何資料）。"),
            caption(LEGEND),
            # 完整模式的寬表格不再被詳情欄擠壓：詳情放在表格上方
            ft.Column([self.detail, self.results], spacing=TOKENS.spacing_md,
                      horizontal_alignment=ft.CrossAxisAlignment.STRETCH) if self.ctx.session.display_mode == "full"
            else columns(self.ctx.viewport, self.results, self.detail, flex=(3, 2)),
        ]
        self._sync_group()
        self._refresh_results()
        if update:
            safe_update(self)

    # ------------------------------------------------------------ 篩選與結果區（只重建結果區）
    def _sync_group(self) -> None:
        """重建分類膠囊列（只換內容）。

回傳：
            無。"""
        self.group_box.content = chips(GROUPS, self.group, self._on_group)
        safe_update(self.group_box)

    def _on_query(self, _value: str) -> None:
        """搜尋套用（SearchBox 已套用文字）：只重建結果區。

參數：
            _value: 套用的文字（已存於 SearchBox）。

回傳：
            無。"""
        self._after_filter()

    def _on_group(self, value: str) -> None:
        """切換設備分類。

參數：
            value: 分類鍵。

回傳：
            無。"""
        self.group = value
        self._sync_group()
        self._after_filter()

    def _on_source(self, _e: Any) -> None:
        """切換來源。

參數：
            _e: 事件。

回傳：
            無。"""
        self.source = self.source_dd.value or "all"
        self._after_filter()

    def _on_unknown(self, _e: Any) -> None:
        """切換「只看未知」。

參數：
            _e: 事件。

回傳：
            無。"""
        self.unknown_only = bool(self.unknown_box.value)
        self._after_filter()

    def _clear(self, _e: Any = None) -> None:
        """清除搜尋與所有篩選（輸入欄與篩選控制項的值一併復原）。

參數：
            _e: 事件。

回傳：
            無。"""
        self.search.clear()
        self.group, self.source, self.unknown_only = "all", "all", False
        self.source_dd.value, self.unknown_box.value = "all", False
        safe_update(self.search.field)
        safe_update(self.source_dd)
        safe_update(self.unknown_box)
        self._sync_group()
        self._after_filter()

    def _after_filter(self) -> None:
        """篩選條件改變：回到第一頁並重建結果區。

回傳：
            無。"""
        self.page_no = 0
        self._refresh_results()

    def _select(self, pid: str) -> None:
        """點選一列：只顯示詳情，不跳頁、不改資料。

參數：
            pid: 參數 ID。

回傳：
            無。"""
        self.selected = pid
        self._refresh_results()

    def _set_page(self, index: int) -> None:
        """記下目前頁碼。

參數：
            index: 頁碼（從 0 起算）。

回傳：
            無。"""
        self.page_no = index

    def _refresh_results(self) -> None:
        """依目前條件重建結果區與詳情（不呼叫 refresh、不碰輸入欄）。

回傳：
            無。"""
        shown = [r.data for r in filter_parameters(self._rows, query=self.query, group=self.group, source=self.source,
                                                   unknown_only=self.unknown_only)]
        if self.selected not in {p["parameter_id"] for p in shown}:
            self.selected = None  # 篩掉選取列：清除選取，詳情不停在看不到的列上（避免誤編輯）
        self.results.controls = self._result_controls(shown)
        chosen = next((p for p in shown if p["parameter_id"] == self.selected), None)
        self.detail.controls = self._detail(chosen)
        safe_update(self.results)
        safe_update(self.detail)

    def _result_controls(self, shown: list[dict[str, Any]]) -> list[ft.Control]:
        """結果區：數量、無結果提示與分頁表格。

參數：
            shown: 篩選後的參數欄位。

回傳：
            控制項清單。"""
        unknown = sum(1 for p in shown if p["si_value"] is None)
        count = caption(f"共 {len(shown)} 個參數；未知 {unknown} 個（未知不補值，目前值顯示「未知」）。")
        self.table = None
        if not shown:
            return [count, caption("沒有符合目前搜尋與篩選條件的參數。請換個關鍵字，或按上方「清除篩選」。")]
        full = self.ctx.session.display_mode == "full"
        ids = [p["parameter_id"] for p in shown]
        table = _PageTable(FULL_HEADERS if full else BASIC_HEADERS, [_full_row(p) if full else _basic_row(p) for p in shown],
                           FULL_WIDTHS if full else BASIC_WIDTHS, page_size=PAGE_SIZE,
                           on_select=lambda i: self._select(ids[i]),
                           row_colors=[TOKENS.primary if pid == self.selected else (TOKENS.warning if p["si_value"] is None else None)
                                       for pid, p in zip(ids, shown)])
        table.on_page = self._set_page
        table.page_index = min(self.page_no, table.page_count - 1)  # 從試算返回時保留頁碼
        table._render()
        self.page_no = table.page_index
        self.table = table
        return [count, table]

    # ------------------------------------------------------------ 詳情
    def _detail(self, p: dict[str, Any] | None) -> list[ft.Control]:
        """所選參數的詳情（只顯示；唯一的動作是「編輯／試算」）。

參數：
            p: 所選參數欄位（None = 未選取）。

回傳：
            控制項清單。"""
        if p is None:
            return [caption("點選左側一列查看詳情。詳情只顯示資料，修改要按詳情中的「編輯／試算」。")]
        s = self.ctx.session
        pid = p["parameter_id"]
        terms = terms_for_parameter(pid)
        value, unit = to_display(p)
        original = s.original_parameter(pid)
        original_text = _with_unit(fmt(to_display_value(p, original.get("si_value"))), unit) if original else "無原值紀錄"
        hard, research = limits(s, pid)
        hard_text = f"{_range_text(p, hard.low, hard.high, unit)}（{hard.basis}）" if hard else "無（沒有物理硬限制）"
        research_text = "；".join(_range_text(p, r.low, r.high, unit) + (f"（{r.basis}）" if r.basis else "") for r in research) \
            or "無（沒有來源的範圍不會被補上）"
        purpose = "；".join(f"{t.zh}：{t.purpose}" for t in terms if t.purpose) or "術語表未登錄此參數的用途說明。"
        increase = "；".join(f"{t.zh}：{t.increase}" for t in terms if t.increase) or "術語表未登錄此參數的影響說明。"
        decrease = "；".join(f"{t.zh}：{t.decrease}" for t in terms if t.decrease) or "術語表未登錄此參數的影響說明。"
        source = f"{SOURCE_LABELS.get(p['source_type'], p['source_type'])}；出處：{p.get('source_locator') or '—'}"
        status = PARAM_STATUS_LABELS.get(p.get("status", ""), str(p.get("status") or "—"))
        return [
            text(str(p.get("name") or pid), weight=ft.FontWeight.W_600),
            caption(f"參數 ID：{pid}　符號：{p.get('symbol') or '—'}"),
            _pair("目前值與單位", _with_unit(fmt(value), unit)),
            _pair("專案原值", original_text),
            _pair("用途", purpose),
            _pair("硬限制（物理，超出即拒絕）", hard_text),
            _pair("研究建議範圍（不是安全界線，超出只提醒，結果屬外推）", research_text),
            _pair("適用工況", str(p.get("applicable_condition") or "—")),
            _pair("資料來源", source),
            _pair("驗證狀態", status),
            _pair("使用案例", ", ".join(p.get("cases", [])) or "—"),
            _pair("數值變大時的影響", increase),
            _pair("數值變小時的影響", decrease),
            button("編輯／試算", lambda _e, pid=pid: self.ctx.edit_parameter(pid), icon=ft.Icons.TUNE, primary=True),
        ]
