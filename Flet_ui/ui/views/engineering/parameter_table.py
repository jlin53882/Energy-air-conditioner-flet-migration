"""唯讀參數表（設備參數、設備模型、管路設計、冷媒存量、穩態求解等分頁共用）。

修改只在「試算」分頁進行：點選一列會經 :attr:`TabContext.edit_parameter` 切到試算並選取該參數。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import flet as ft

from application.engineering.glossary import terms_for_parameter
from domain.engineering.parameters import STATUS_LABELS as PARAM_STATUS_LABELS

from ...theme import TOKENS, style_dropdown, style_text_field
from .context import TabContext
from .presentation import SOURCE_LABELS, fmt
from .widgets import PagedTable, button, caption, safe_update

SOURCE_FILTERS = (("all", "全部來源"), *SOURCE_LABELS.items())
# 依參數 ID 前綴分組（參數表與試算頁共用；搜尋與分類都比對 ID 字串）
GROUPS = (("all", "全部"), ("P.CMP", "壓縮機"), ("P.EVAP", "蒸發器"), ("P.COND", "冷凝器"), ("P.OUT", "室外側"), ("PUMP", "水泵"),
          ("P.FCU", "FCU"), ("P.T811", "表 8.1.1"), ("P.CW", "冰水"), ("P.HW", "熱水"), ("P.TANK", "水桶"), ("P.CYC", "循環／歷史"),
          ("C03.", "管路（C03）"), ("C04.", "存量（C04）"))


class ParameterTable(ft.Column):
    """唯讀參數表（可篩選；點選一列到試算修改）。"""

    def __init__(self, ctx: TabContext, case_ids: Sequence[str] | None = None, *, show_filters: bool = True) -> None:
        """建立。

參數：
            ctx: 分頁共用環境。
            case_ids: 只列出這些案例使用的參數（None = 全部參數）。
            show_filters: 顯示篩選列。

回傳：
            無。"""
        super().__init__(spacing=TOKENS.spacing_sm)
        self.ctx, self.case_ids, self.show_filters = ctx, tuple(case_ids or ()), show_filters
        self.query = style_text_field(ft.TextField(label="搜尋 ID／名稱", dense=True, width=220, on_submit=lambda _e: self.refresh()),
                                      dense=True)
        self.source = style_dropdown(ft.Dropdown(label="來源", value="all", width=150,
                                                 options=[ft.dropdown.Option(k, v) for k, v in SOURCE_FILTERS],
                                                 on_select=lambda _e: self.refresh()))
        self.unknown_only = ft.Checkbox(label="只看未知（F）", value=False, on_change=lambda _e: self.refresh())
        self.table: PagedTable | None = None
        self.refresh(update=False)

    def rows(self) -> list[dict[str, Any]]:
        """目前篩選後的參數（同一參數 ID 只列一次）。

回傳：
            清單。"""
        s = self.ctx.session
        if self.case_ids:
            seen: dict[str, dict[str, Any]] = {}
            for cid in self.case_ids:
                for p in s.case_parameters(cid):
                    used = seen.setdefault(p["parameter_id"], {**p, "cases": []})["cases"]
                    if cid not in used:  # 同一參數可能以多個綁定名稱出現
                        used.append(cid)
            items = list(seen.values())
        else:
            items = s.all_parameters()
        q = (self.query.value or "").strip().lower()
        src = self.source.value or "all"
        out = []
        for p in items:
            if q and q not in p["parameter_id"].lower() and q not in str(p.get("name", "")).lower():
                continue
            if src != "all" and p["source_type"] != src:
                continue
            if self.unknown_only.value and p["si_value"] is not None:
                continue
            out.append(p)
        return out

    def refresh(self, update: bool = True) -> None:
        """重建表格。

參數：
            update: 是否立即更新畫面。

回傳：
            無。"""
        shown = self.rows()
        self.table = PagedTable(
            ["參數 ID", "名稱", "相關術語（用途）", "值（SI）", "單位", "來源", "驗證狀態", "適用工況", "範圍", "使用案例", "出處／說明"],
            [[p["parameter_id"], str(p.get("name", "")), "、".join(t.zh for t in terms_for_parameter(p["parameter_id"])[:2]) or "—", fmt(p["si_value"]), p.get("si_unit", ""), SOURCE_LABELS.get(p["source_type"], p["source_type"]),
              PARAM_STATUS_LABELS.get(p.get("status", ""), str(p.get("status", ""))), str(p.get("applicable_condition", "")) or "—",
              "—" if p.get("lower") is None and p.get("upper") is None else f"{fmt(p.get('lower'))}–{fmt(p.get('upper'))}",
              ", ".join(p.get("cases", [])) or "—", str(p.get("source_locator", ""))] for p in shown],
            [170, 150, 150, 90, 60, 80, 90, 130, 110, 90, 330], page_size=25,
            row_colors=[TOKENS.warning if p["si_value"] is None else None for p in shown],
            on_select=lambda i, rows=shown: self.ctx.edit_parameter(rows[i]["parameter_id"]))
        filters = [ft.Row([self.query, self.source, self.unknown_only, button("篩選", lambda _e: self.refresh(), icon=ft.Icons.FILTER_LIST)],
                          wrap=True)] if self.show_filters else []
        unknown = sum(1 for p in shown if p["si_value"] is None)
        self.controls = [
            *filters,
            caption("點選一列到『試算』修改（參數表為唯讀）。"),
            caption(f"共 {len(shown)} 個參數；未知 {unknown} 個（未知不補值，以橘色標示）。來源：A 實測、B 原廠、C 歷史設計、L 文獻推估、D 理論推算、E 研究假設、F 未知。"),
            self.table,
        ]
        if update:
            safe_update(self)
