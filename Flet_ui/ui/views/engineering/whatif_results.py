"""試算的比較面板：暫時試算（未保存）與正式比較分開呈現，數值升降用中性樣式。"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering import exploration
from application.engineering.glossary import BUTTONS

from ...theme import TOKENS
from .comparison_view import baseline_bar, status_line
from .explain import interpretation_view
from .presentation import fmt, to_display, to_display_value
from .whatif_rows import DIFF_NOTE, diff_rows, limit_reasons, metric_rows
from .widgets import PagedTable, button, caption, card, chips, text, warnings_block

WIDTHS = [150, 70, 70, 70, 76]
PIPE_NOTE = "管路壓降尚未耦合至共同運轉點：修改管路尺寸不會改變 C05 的冷量、耗電與 COP。"


def comparison_panel(tab: Any) -> list[ft.Control]:
    """右側「前後比較」。

參數：
    tab: ``WhatIfTab``。

回傳：
    控制項清單。"""
    session = tab.session
    variants = [v["variant_id"] for v in session.cases.get("C05", {}).get("variants", [])] or [tab.variant]
    out: list[ft.Control] = [ft.Column([caption("運轉情境（僅本頁）"), chips([(v, v) for v in variants], tab.variant, tab._set_variant)],
                                       spacing=2)]
    if tab.selected and tab.selected.startswith("C03."):
        out.append(caption(PIPE_NOTE, color=TOKENS.warning))
    tab.trial_box = ft.Column(trial_controls(tab), spacing=TOKENS.spacing_sm, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
    out.append(tab.trial_box)
    cmp = session.comparison()
    rows = diff_rows(cmp, tab.variant)
    body: list[ft.Control] = []
    if cmp.status != "no_baseline":  # 尚無基準時只留 baseline_bar 的一則說明，不重複
        body.append(status_line(cmp))
    body.append(baseline_bar(tab.ctx, tab.touch))
    if rows:
        body.append(PagedTable(["項目", "基準", "修改後", "變化", "比較是否成立"], rows, WIDTHS, page_size=12))
    elif cmp.status != "no_baseline":
        body.append(caption("目前沒有可比較的摘要列。"))
    reasons = limit_reasons(cmp, tab.variant)
    if reasons:
        body.append(caption("比較限制（條件式或受限的列）："))
        body.extend(caption(f"・{r}") for r in reasons)
    body += [caption(DIFF_NOTE),
             ft.Row([button(BUTTONS["compare_full"], lambda _e: tab.ctx.open_section("analysis", "compare"),
                            icon=ft.Icons.ARTICLE_OUTLINED),
                     button("公式與穩態求解", lambda _e: tab.ctx.select_tab("steady"), icon=ft.Icons.FUNCTIONS)], wrap=True)]
    out.append(card("正式比較（已套用的修改）", *body))
    return out


def trial_controls(tab: Any) -> list[ft.Control]:
    """目前參數的暫時試算卡（輸入改變時只重建這一區）。

參數：
    tab: ``WhatIfTab``。

回傳：
    控制項清單（沒有試算時為空）。"""
    trial = tab.trials.get(tab.selected or "")
    return [] if trial is None else [_trial_card(tab, trial)]


def _value_text(tab: Any, value: float | None) -> str:
    """SI 值 → 顯示文字（含單位）。"""
    param = tab._find(tab.selected or "") or {}
    if value is None:
        return "未知"
    _disp, unit = to_display(param)
    return f"{fmt(to_display_value(param, value))}{' ' + unit if unit else ''}"


def _input_changed(tab: Any, trial: Any) -> bool:
    """目前輸入是否已不是這次試算的值（空白或無法解析也算改變）。"""
    try:
        _param, value = tab._input_value()
    except ValueError:
        return True
    return value != trial.value


def _trial_card(tab: Any, trial: Any) -> ft.Control:
    """暫時試算結果；正式輸入改變後只留作廢說明，表單輸入改變後明確標示是舊值的結果。"""
    if not exploration.trial_is_current(tab.session, trial):
        return card("暫時試算（已作廢）", caption("試算之後正式輸入或案例已改變，舊試算值不再顯示。請重新試算。", color=TOKENS.warning))
    cmp = trial.comparison
    rows = diff_rows(cmp, tab.variant) if cmp.status != "no_baseline" else metric_rows(trial.metrics, tab.variant)
    tried = _value_text(tab, trial.value)
    changed = _input_changed(tab, trial)
    body: list[ft.Control] = [caption("探索性結果，未保存；理論模型、非實機驗證。", color=TOKENS.warning),
                              text(f"這次試算的輸入值：{tried}", weight=ft.FontWeight.W_600)]
    if changed:
        body.append(caption(f"表單的輸入已改變，下表仍是 {tried} 的結果；請重新試算。", color=TOKENS.error))
    if rows:
        body.append(PagedTable(["項目", "目前正式值", "試算值", "變化", "比較是否成立"], rows, WIDTHS, page_size=12))
    else:
        body.append(caption("這次試算沒有可列出的 C05 結果。"))
    body.extend(caption(f"・{r}") for r in limit_reasons(cmp, tab.variant))
    body.append(caption(f"本次計算：{'、'.join(trial.computed) or '無需計算'}"))
    if trial.skipped:
        body.append(caption(f"此參數也影響 {'、'.join(trial.skipped)}；暫時試算不重算這些案例，正式套用後才會更新。"))
    if trial.failed:
        body.append(caption(f"計算失敗：{'、'.join(trial.failed)}（失敗的值不顯示）。", color=TOKENS.error))
    if trial.warnings:
        body.append(warnings_block(trial.warnings, limit=5))
    notes = [i for i in cmp.interpretations if i.key == "cmp:actual"]
    if notes:
        body.append(interpretation_view(notes, full=tab.full))
    body.append(caption(DIFF_NOTE))
    return card("暫時試算（輸入已改變）" if changed else "暫時試算（未保存）", *body, icon=ft.Icons.SCIENCE_OUTLINED)
