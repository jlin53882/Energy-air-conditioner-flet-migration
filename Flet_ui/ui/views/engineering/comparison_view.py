"""參數修改前後比較的共用呈現元件（02 設備參數、06 穩態求解、08 研究分析共用；比較邏輯在 application.engineering.comparison）。"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import flet as ft

from application.engineering.glossary import BUTTONS

from ...theme import TOKENS
from .context import TabContext
from .explain import interpretation_view
from .presentation import fmt
from .widgets import PagedTable, button, caption, card, text

_LEVEL_COLOR = {"direct": "text_secondary", "conditional": "text_secondary", "limited": "warning", "blocked": "warning",
                "pending": "warning", "missing": "text_secondary", "unknown": "text_secondary"}


def _pct(x: Any) -> str:
    return "不適用" if x is None else f"{x:+.2f} %"


def baseline_bar(ctx: TabContext, on_changed: Callable[[], None]) -> ft.Control:
    """比較基準管理（設為／重新設定／清除／基準資訊）。

參數：
    ctx: 分頁共用環境。
    on_changed: 改變後重建分頁。

回傳：
    控制項。"""
    s = ctx.session

    def set_base(_e: Any) -> None:
        try:
            s.set_manual_baseline()
            ctx.notify("已把目前有效結果設為研究比較基準。")
        except ValueError as exc:
            ctx.notify(str(exc))
        on_changed()

    def clear(_e: Any) -> None:
        s.clear_baseline("all")
        ctx.notify("已清除比較基準。")
        on_changed()

    base = s.active_baseline
    label = BUTTONS["reset_baseline"] if s.baseline_manual is not None else BUTTONS["set_baseline"]
    info = [caption("；".join(f"{k}：{v}" for k, v in base.info().items()))] if base is not None else \
        [caption("尚未建立比較基準：修改參數時會自動保留修改前最後一次有效結果。")]
    return ft.Column([ft.Row([button(label, set_base, icon=ft.Icons.BOOKMARK_ADD_OUTLINED, disabled=s.running or not s.outcomes),
                              button(BUTTONS["clear_baseline"], clear, icon=ft.Icons.BOOKMARK_REMOVE_OUTLINED, disabled=base is None)],
                             wrap=True), *info], spacing=4)


def parameter_table(cmp: Any) -> ft.Control:
    """參數差異表。

參數：
    cmp: Comparison。

回傳：
    控制項。"""
    if not cmp.parameters:
        return caption("與比較基準相比沒有參數變更。" if cmp.status != "no_baseline" else cmp.message)
    rows = [[f"{p['name']}（{p['parameter_id']}）", p["symbol"], fmt(p["before"], 5), fmt(p["after"], 5), fmt(p["abs"], 4),
             p["note"] or _pct(p["rel_pct"]), p["unit"], f"{p['source_before']} → {p['source_after']}", p["recompute"]]
            for p in cmp.parameters]
    return PagedTable(["參數", "符號", "修改前", "修改後", "絕對變化", "相對變化", "單位", "資料來源（前 → 後）", "影響案例與重算狀態"], rows,
                      [230, 60, 80, 80, 80, 110, 90, 300, 260], page_size=15)


def result_table(cmp: Any, *, keys: Sequence[str] | None = None, groups: Sequence[str] | None = None, page_size: int = 25) -> ft.Control:
    """結果差異表。

參數：
    cmp: Comparison。
    keys: 只列這些比較鍵（None = 全部）。
    groups: 只列這些分組。
    page_size: 每頁列數。

回傳：
    控制項。"""
    rows = []
    for r in cmp.results:
        if (keys is not None and r["key"] not in keys) or (groups is not None and r["group"] not in groups):
            continue
        before = r.get("before_text") if r.get("before_text") is not None else fmt(r["before"], 5)
        after = r.get("after_text") if r.get("after_text") is not None else fmt(r["after"], 5)
        rows.append([r["label"], before, after, fmt(r["abs"], 4), _pct(r["rel_pct"]), r["unit"], r["level_label"], r["reason"]])
    if not rows:
        return caption("目前沒有可列出的比較項目。")
    return PagedTable(["項目", "修改前", "修改後", "絕對變化", "相對變化", "單位", "比較是否成立", "說明"], rows,
                      [240, 110, 110, 90, 90, 60, 110, 420], page_size=page_size)


def change_bars(cmp: Any, limit: int = 12) -> ft.Control:
    """修改前後相對變化圖（可比較且有相對變化的項目；增減都用同一中性色，不暗示好壞）。

參數：
    cmp: Comparison。
    limit: 最多列數。

回傳：
    控制項。"""
    rows = [r for r in cmp.results if r["level"] in ("direct", "conditional", "limited") and r.get("rel_pct") is not None
            and abs(r["rel_pct"]) > 1e-6]
    rows.sort(key=lambda r: -abs(r["rel_pct"]))
    rows = rows[:limit]
    if not rows:
        return caption("沒有可畫的相對變化（未修改、尚未重算，或變化只有溫差／不適用百分比）。")
    span = max(abs(r["rel_pct"]) for r in rows)
    half = 220
    items: list[ft.Control] = []
    for r in rows:
        w = max(2.0, half * abs(r["rel_pct"]) / span)
        bar = ft.Container(width=w, height=14, bgcolor=TOKENS.primary, border_radius=ft.BorderRadius.all(2))
        left = ft.Row([bar] if r["rel_pct"] < 0 else [], alignment=ft.MainAxisAlignment.END, width=half, spacing=0)
        right = ft.Row([bar] if r["rel_pct"] > 0 else [], width=half, spacing=0)
        items.append(ft.Row([ft.Container(caption(r["label"]), width=260), left,
                             ft.Container(width=1, height=18, bgcolor=TOKENS.text_secondary), right,
                             caption(f"{r['rel_pct']:+.2f} %（{r['level_label']}）")], spacing=4,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER))
    return ft.Column([caption("相對變化 = (修改後 − 修改前) ÷ |修改前|；左側減少、右側增加，顏色相同，不代表好壞。"), *items], spacing=3)


def status_line(cmp: Any) -> ft.Control:
    """比較狀態一行說明。

參數：
    cmp: Comparison。

回傳：
    控制項。"""
    color = TOKENS.warning if cmp.status in ("pending", "blocked") else TOKENS.text_secondary
    return caption(f"比較狀態：{cmp.message}", color=color)


def steady_summary(ctx: TabContext, variant: str, on_changed: Callable[[], None]) -> ft.Control:
    """06 穩態求解的「修改前後比較」摘要。

參數：
    ctx: 分頁共用環境。
    variant: 變體 ID。
    on_changed: 改變後重建分頁。

回傳：
    控制項。"""
    cmp = ctx.session.comparison()
    body: list[ft.Control] = [status_line(cmp), baseline_bar(ctx, on_changed)]
    if cmp.status in ("ready", "pending") and cmp.parameters:
        keys = [r["key"] for r in cmp.summary_rows(variant)]
        body += [caption("已修改參數：" + "、".join(f"{p['name']} {fmt(p['before'], 4)} → {fmt(p['after'], 4)}" for p in cmp.parameters[:6])),
                 result_table(cmp, keys=keys, page_size=10),
                 interpretation_view([i for i in cmp.interpretations if i.key != "cmp:theory"], full=ctx.session.display_mode == "full"),
                 caption("完整參數與結果差異、圖表與比較報告匯出見「08 研究分析 → 參數與結果比較」。")]
    return card("修改前後比較", *body, icon=ft.Icons.COMPARE_ARROWS)


def full_section(ctx: TabContext, on_changed: Callable[[], None]) -> list[ft.Control]:
    """08 研究分析的完整「參數與結果比較」區塊。

參數：
    ctx: 分頁共用環境。
    on_changed: 改變後重建分頁。

回傳：
    控制項清單。"""
    s = ctx.session
    cmp = s.comparison()

    def export(_e: Any) -> None:
        try:
            out = s.export_comparison()
            ctx.notify("比較報告已匯出：" + "；".join(out.values()))
        except Exception as exc:  # noqa: BLE001 - 匯出失敗直接回報
            ctx.notify(f"比較報告匯出失敗：{exc}")

    blocks = [card("比較基準", status_line(cmp), baseline_bar(ctx, on_changed),
                   caption("自動基準：修改參數時保留修改前最後一次有效結果；連續修改但尚未重算時沿用同一份。"
                           "手動基準：可連續修改不同參數並與同一基準比較。基準是不可變快照，切換工程案例不混用。"),
                   icon=ft.Icons.BOOKMARK_OUTLINE)]
    if cmp.status == "no_baseline":
        return blocks
    blocks += [card("參數差異", parameter_table(cmp), icon=ft.Icons.TUNE),
               card("修改前後相對變化", change_bars(cmp), icon=ft.Icons.BAR_CHART),
               card("工程結果差異（冷凍循環與設備）", result_table(cmp, groups=("冷凍循環與設備",)), icon=ft.Icons.AC_UNIT),
               card("工程結果差異（系統性能）", result_table(cmp, groups=("系統性能",)), icon=ft.Icons.SPEED),
               card("工程結果差異（管路及冷媒存量）", result_table(cmp, groups=("管路及冷媒存量",)),
                    caption("管路結果以 C01 指定設計點計算，尚未耦合至共同運轉點：管路尺寸修改不會改變 C05 的 COP。"),
                    icon=ft.Icons.LINEAR_SCALE),
               card("工程解讀（確定性規則，不使用 AI 服務）", interpretation_view(cmp.interpretations, full=True),
                    icon=ft.Icons.PSYCHOLOGY_ALT_OUTLINED),
               card("人工驗證", *([text(f"需要重新人工核對：{x}") for x in cmp.manual_recheck] or
                                 [caption("沒有因修改而過期的人工核對紀錄；尚未核對的項目仍待人工核對。")]), icon=ft.Icons.FACT_CHECK_OUTLINED),
               card("比較報告", button(BUTTONS["export_comparison"], export, icon=ft.Icons.PICTURE_AS_PDF_OUTLINED,
                                      disabled=cmp.status == "no_baseline"),
                    caption("匯出 Markdown＋PDF（只排版目前比較結果，不重新計算）。"), icon=ft.Icons.DESCRIPTION_OUTLINED)]
    return blocks
