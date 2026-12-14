"""Calculation Trace 檢視：依案例與演算群組瀏覽，分頁載入步驟（大型 Trace 不一次建立全部控制項）。

顯示的公式、代入值、單位檢查與中間結果都是模型計算時寫入 Trace 的內容，畫面不重算。
"""

from __future__ import annotations

from typing import Any

import flet as ft

from domain.engineering.trace import StepKind

from ...theme import TOKENS, style_dropdown
from .context import TabContext
from .presentation import fmt_equals
from .widgets import caption, safe_update, text

STEP_PAGE = 30
KIND_FILTERS = (("all", "全部步驟"), ("formula", "只看公式"), ("check", "只看檢查"), ("warning", "只看有警示"), ("property", "只看物性查詢"))


def step_card(s: Any) -> ft.Control:
    """一個步驟（公式、變形、代入、單位檢查、輸入輸出、檢查結果、警示）。

參數：
    s: CalculationStep。

回傳：
    控制項。"""
    lines: list[ft.Control] = []
    if s.purpose:
        lines.append(caption(s.purpose))
    if s.kind is StepKind.FORMULA:
        lines.append(text(f"{s.formula_id} v{s.formula_version}：{s.equation_text}", size=TOKENS.caption))
        if s.rearranged_text:
            lines.append(text(f"變形：{s.rearranged_text}", size=TOKENS.caption))
        if s.substitution_text:
            lines.append(text(f"代入：{s.substitution_text}", size=TOKENS.caption))
        if s.unit_check:
            lines.append(caption(f"量綱：{s.unit_check}"))
    for v in s.inputs[:16]:
        lines.append(text(f"  已知 {v.symbol} {fmt_equals(v.value, 10)} {v.unit}　{v.source or v.description}", size=TOKENS.caption))
    for v in s.outputs[:16]:
        lines.append(text(f"  → {v.symbol} {fmt_equals(v.value, 10)} {v.unit}", size=TOKENS.caption, weight=ft.FontWeight.W_600))
    for a in s.assumptions[:4]:
        lines.append(caption(f"假設：{a}"))
    if s.kind is StepKind.CHECK:
        ok = bool(s.data.get("passed"))
        lines.append(text("檢查通過" if ok else "檢查未通過", size=TOKENS.caption, color=TOKENS.success if ok else TOKENS.error))
    for w in s.warnings:
        lines.append(text(f"⚠ {w}", size=TOKENS.caption, color=TOKENS.warning))
    return ft.Container(content=ft.Column([text(f"{s.step_id}　{s.title}", weight=ft.FontWeight.W_600)] + lines, spacing=2),
                        padding=TOKENS.spacing_sm, border=ft.Border.all(1, TOKENS.border_strong),
                        border_radius=ft.BorderRadius.all(TOKENS.radius_sm))


class TraceViewer(ft.Column):
    """逐步演算檢視。選擇狀態保存在物件內，切換分頁後不遺失。"""

    def __init__(self, ctx: TabContext, case_id: str = "C01") -> None:
        """建立。

參數：
            ctx: 分頁共用環境。
            case_id: 預設案例。

回傳：
            無。"""
        super().__init__(spacing=TOKENS.spacing_sm)
        self.ctx = ctx
        self.case_id, self.group_id, self.kind, self.page_index = case_id, None, "all", 0
        self.built_steps = 0
        self.case_dd = style_dropdown(ft.Dropdown(label="案例", width=120, value=case_id,
                                                  options=[ft.dropdown.Option(c) for c in ctx.session.cases], on_select=self._on_case))
        self.group_dd = style_dropdown(ft.Dropdown(label="演算群組", width=520, on_select=self._on_group))
        self.kind_dd = style_dropdown(ft.Dropdown(label="篩選", width=150, value="all",
                                                  options=[ft.dropdown.Option(k, v) for k, v in KIND_FILTERS], on_select=self._on_kind))
        self.refresh(update=False)

    def _on_case(self, e: Any) -> None:
        self.case_id, self.group_id, self.page_index = e.control.value, None, 0
        self.refresh()

    def _on_group(self, e: Any) -> None:
        self.group_id, self.page_index = e.control.value, 0
        self.refresh()

    def _on_kind(self, e: Any) -> None:
        self.kind, self.page_index = e.control.value, 0
        self.refresh()

    def _steps(self, trace: Any) -> list[Any]:
        """目前群組（含子孫）與篩選後的步驟。"""
        if self.group_id == "__all__":
            steps = [s for s in trace.steps if s.kind is not StepKind.GROUP]
        elif self.group_id == "__top__":
            steps = [s for s in trace.steps if s.parent_id is None and s.kind is not StepKind.GROUP]
        else:
            ids, steps = {self.group_id}, []
            for s in trace.steps:
                if s.parent_id in ids:
                    ids.add(s.step_id)
                    steps.append(s)
        if self.kind == "formula":
            steps = [s for s in steps if s.kind is StepKind.FORMULA]
        elif self.kind == "check":
            steps = [s for s in steps if s.kind is StepKind.CHECK]
        elif self.kind == "warning":
            steps = [s for s in steps if s.warnings]
        elif self.kind == "property":
            steps = [s for s in steps if s.kind.value.startswith("property")]
        return steps

    def refresh(self, update: bool = True) -> None:
        """重建目前頁。

參數：
            update: 是否立即更新。

回傳：
            無。"""
        session = self.ctx.session
        outcome = session.valid_outcome(self.case_id)
        header = ft.Row([self.case_dd, self.group_dd, self.kind_dd], wrap=True)
        if outcome is None:
            self.controls = [header, caption(f"{self.case_id} 沒有有效結果（尚未計算或參數已變更），無演算紀錄可顯示。")]
            self.built_steps = 0
            if update:
                safe_update(self)
            return
        trace = outcome.trace
        groups = [s for s in trace.steps if s.kind is StepKind.GROUP and s.parent_id is None]
        top_steps = [s for s in trace.steps if s.parent_id is None and s.kind is not StepKind.GROUP]
        self.group_dd.options = ([ft.dropdown.Option("__all__", "（全部步驟）")]
                                 + ([ft.dropdown.Option("__top__", "（頂層步驟）")] if top_steps else [])
                                 + [ft.dropdown.Option(g.step_id, f"{g.step_id} {g.title}"[:80]) for g in groups])
        if self.group_id is None:
            self.group_id = groups[0].step_id if groups else "__all__"
        self.group_dd.value = self.group_id
        steps = self._steps(trace)
        pages = max(1, -(-len(steps) // STEP_PAGE))
        self.page_index = min(self.page_index, pages - 1)
        shown = steps[self.page_index * STEP_PAGE:(self.page_index + 1) * STEP_PAGE]
        self.built_steps = len(shown)
        nav = ft.Row([
            ft.IconButton(ft.Icons.CHEVRON_LEFT, on_click=lambda _e: self._go(-1), disabled=self.page_index == 0, tooltip="上一頁"),
            caption(f"第 {self.page_index + 1}／{pages} 頁（本群組 {len(steps)} 步；整個 {self.case_id} Trace {len(trace.steps)} 步）"),
            ft.IconButton(ft.Icons.CHEVRON_RIGHT, on_click=lambda _e: self._go(1), disabled=self.page_index >= pages - 1, tooltip="下一頁")])
        self.controls = [header, caption("Trace 由模型計算時寫入；畫面只呈現，不重算。每頁顯示 30 步。"), nav,
                         *[step_card(s) for s in shown], nav if len(shown) > 8 else ft.Container()]
        if update:
            safe_update(self)

    def _go(self, step: int) -> None:
        """換頁。"""
        self.page_index = max(0, self.page_index + step)
        self.refresh()
