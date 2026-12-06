"""參數表與修改表單（設備參數、管路設計、冷媒存量等分頁共用）。

修改經 :meth:`EngineeringSession.set_parameter`：來源改為「研究假設」並記錄理由與原值；
套用前先顯示會失效的案例（由 session 依依賴追蹤判斷）。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import flet as ft

from application.engineering.glossary import BUTTONS, terms_for_parameter

from ...theme import TOKENS, style_dropdown, style_text_field
from .context import TabContext
from .presentation import SOURCE_LABELS, fmt
from .widgets import PagedTable, button, caption, safe_update, text

SOURCE_FILTERS = (("all", "全部來源"), *SOURCE_LABELS.items())


class ParameterEditor(ft.Column):
    """參數表（可篩選）＋修改表單。"""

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
        self.edit_id = style_dropdown(ft.Dropdown(label="要修改的參數", width=330, editable=True, enable_filter=True, menu_height=360, on_select=self._preview))
        self.edit_value = style_text_field(ft.TextField(label="新 SI 值（空白 = 未知）", dense=True, width=230), dense=True)
        self.edit_reason = style_text_field(ft.TextField(label="修改理由（必填）", dense=True, width=300), dense=True)
        self.preview = caption("")
        self.explain_box = ft.Column(spacing=2)
        self.table_holder = ft.Column()
        self.refresh(update=False)

    def rows(self) -> list[dict[str, Any]]:
        """目前篩選後的參數。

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
        rows = self.rows()
        table = PagedTable(
            ["參數 ID", "名稱", "相關術語（用途）", "值（SI）", "單位", "來源", "驗證狀態", "適用工況", "範圍", "使用案例", "出處／說明"],
            [[p["parameter_id"], str(p.get("name", "")), "、".join(t.zh for t in terms_for_parameter(p["parameter_id"])[:2]) or "—", fmt(p["si_value"]), p.get("si_unit", ""), SOURCE_LABELS.get(p["source_type"], p["source_type"]),
              str(p.get("status", "")), str(p.get("applicable_condition", "")) or "—",
              "—" if p.get("lower") is None and p.get("upper") is None else f"{fmt(p.get('lower'))}–{fmt(p.get('upper'))}",
              ", ".join(p.get("cases", [])) or "—", str(p.get("source_locator", ""))] for p in rows],
            [170, 150, 150, 90, 60, 80, 90, 130, 110, 90, 330], page_size=25,
            row_colors=[TOKENS.warning if p["si_value"] is None else None for p in rows])
        self.edit_id.options = [ft.dropdown.Option(p["parameter_id"], f"{p['parameter_id']}  {p.get('name', '')}"[:60]) for p in rows]
        filters = [ft.Row([self.query, self.source, self.unknown_only, button("篩選", lambda _e: self.refresh(), icon=ft.Icons.FILTER_LIST)],
                          wrap=True)] if self.show_filters else []
        unknown = sum(1 for p in rows if p["si_value"] is None)
        self.controls = [
            *filters,
            caption(f"共 {len(rows)} 個參數；未知 {unknown} 個（未知不補值，以橘色標示）。來源：A 實測、B 原廠、C 歷史設計、L 文獻推估、D 理論推算、E 研究假設、F 未知。"),
            table,
            ft.Divider(height=1),
            text("修改參數（研究情境）", weight=ft.FontWeight.W_600),
            ft.Row([self.edit_id, self.edit_value, self.edit_reason, button(BUTTONS["apply_param"], self._apply, icon=ft.Icons.EDIT_NOTE)], wrap=True),
            self.preview,
            self.explain_box,
            caption("修改後來源一律標為 E 研究假設並保留原值與理由；受影響的結果會標示「參數已變更，需重新計算」。"),
        ]
        if update:
            safe_update(self)

    def _preview(self, _e: Any) -> None:
        """顯示將失效的案例。"""
        pid = self.edit_id.value
        if pid:
            s = self.ctx.session
            hit = s.affected_by(pid, presence_change=False)
            extra = [c for c in s.affected_by(pid) if c not in hit]  # 只讀取「是否已知」的案例
            self.preview.value = (f"修改 {pid} 的數值會使下列有效結果失效：{', '.join(hit) if hit else '（目前沒有依賴此參數數值的有效結果）'}"
                                  + (f"；若改為未知（或由未知改為已知）另使 {', '.join(extra)} 失效" if extra else ""))
            safe_update(self.preview)
            self.explain_box.controls = self.explain(pid)
            safe_update(self.explain_box)

    def explain(self, pid: str) -> list[ft.Control]:
        """參數的用途與增減影響（取自術語登錄表；未連結術語時明確說明）。

參數：
            pid: 參數 ID。

回傳：
            控制項清單。"""
        from .explain import info_button

        terms = terms_for_parameter(pid)
        if not terms:
            return [caption(f"{pid}：術語表尚未連結此參數的用途說明；請參考「出處／說明」欄與工程假設紀錄。")]
        out: list[ft.Control] = []
        for t in terms[:3]:
            out.append(ft.Row([text(f"{t.title}：{t.purpose}", size=TOKENS.caption), info_button(self.ctx, t.term_id)], spacing=2, wrap=True))
            if t.increase:
                out.append(caption(f"　數值變大：{t.increase}"))
            if t.decrease:
                out.append(caption(f"　數值變小：{t.decrease}"))
        return out

    def _apply(self, _e: Any) -> None:
        """套用修改。"""
        pid = self.edit_id.value or ""
        raw = (self.edit_value.value or "").strip()
        try:
            if not pid:
                raise ValueError("請先選擇參數")
            value = None if raw == "" else float(raw)
            if value is not None and not math.isfinite(value):
                raise ValueError("數值必須有限")
            affected = self.ctx.session.set_parameter(pid, value, self.edit_reason.value or "")
            self.edit_reason.value = ""
            self.ctx.notify(f"已修改 {pid} → {fmt(value)}（來源改為研究假設）。"
                            + (f"失效：{', '.join(affected)}，需重新計算。" if affected else "沒有有效結果受影響。"))
        except ValueError as exc:
            self.ctx.notify(f"修改失敗：{exc}")
        self.ctx.refresh()
