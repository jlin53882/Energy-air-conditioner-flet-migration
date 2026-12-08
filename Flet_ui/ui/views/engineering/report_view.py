"""研究分析的報告匯出區：目前案例、資料狀態、輸出位置與成功或失敗訊息。

匯出一律經由工作階段的 ``export``（同一份有效結果）。任何案例未計算、已失效或仍在計算時拒絕，並以 ``ctx.alert`` 顯示原因與下一步；
不會靜默匯出。成功時在本區顯示實際輸出路徑。
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import flet as ft

from application.engineering.glossary import BUTTONS
from application.engineering.session import VALID, VALIDITY_LABELS

from ...theme import TOKENS
from .widgets import FigureSlot, button, caption, card, text

if TYPE_CHECKING:
    from .tab_analysis import AnalysisTab

FIGURE_NAMES = ("C01_ph", "C01_ts", "C03_scan", "C04_inventory", "C05_cop", "C06_tank", "C07_tornado", "C07_design")
NEXT_STEP = "按頁首的「計算待更新案例」，全部案例有效後再匯出"


def export_blocker(session: Any) -> str:
    """不能匯出的原因（可匯出時回傳空字串）。

參數：
    session: 工程案例。

回傳：
    字串。"""
    if session.running:
        return "計算進行中，請等待計算完成"
    bad = [c for c in session.cases if session.case_validity(c) != VALID]
    if bad:
        return "以下案例未計算或參數已變更，需重新計算後才能匯出：" + "、".join(f"{c}（{VALIDITY_LABELS[session.case_validity(c)]}）" for c in bad)
    return ""


def start_export(tab: AnalysisTab) -> None:
    """開始匯出（背景執行）；不能匯出時顯示原因與下一步。

參數：
    tab: 研究分析分頁。

回傳：
    無。"""
    s = tab.session
    reason = export_blocker(s)
    if reason:
        tab.ctx.alert(f"無法匯出：{reason}。下一步：{NEXT_STEP}。")
        return
    note = "" if s.uncertainty_valid else "（不確定參數敏感度未計算或已過期，報告 05 第 6、7 節將註明需要重新計算）"
    tab.ctx.alert("")
    tab.ctx.notify(f"匯出中：圖表、五份報告（Markdown + PDF），約 30 秒…{note}")
    try:
        work = s.prepare_export()  # 按下按鈕當下的快照；之後的修改不進入這份報告
    except ValueError as exc:
        tab.ctx.alert(f"無法匯出：{exc}。下一步：{NEXT_STEP}。")
        return
    started = _stamp(s)
    tab.ctx.runner.submit(work, lambda outcome: export_done(tab, outcome, started))


def _stamp(session: Any) -> tuple[Any, ...]:
    """報告內容的版本：(工作區, 輸入指紋, 結果版本, 人工紀錄版本)。"""
    return (session.workspace_id, session.fingerprint, session.result_version, session.manual_version)


def export_done(tab: AnalysisTab, outcome: Any, started: tuple[Any, ...]) -> None:
    """匯出完成：成功顯示實際路徑；失敗顯示錯誤與下一步。

參數：
    tab: 研究分析分頁。
    outcome: 背景執行結果（value 或 error）。
    started: 開始匯出時的 :func:`_stamp`。

回傳：
    無。"""
    if started[0] != tab.session.workspace_id:  # 案例已切換：不把先前案例的結果掛在目前案例上
        if outcome.error is not None:
            tab.ctx.alert(f"切換案例前開始的匯出失敗：{type(outcome.error).__name__}: {outcome.error}")
        else:
            tab.ctx.notify(f"切換案例前開始的匯出已完成（不屬於目前案例）：{outcome.value['run_dir']}")
        return
    if outcome.error is not None:
        tab.ctx.alert(f"匯出失敗：{type(outcome.error).__name__}: {outcome.error}。下一步：確認輸出位置可寫入後再按匯出；"
                      "案例內容沒有改變。")
    else:
        tab.export_result, tab.export_stamp = outcome.value, started
        tab.ctx.alert("")
        changed = "（內容是開始匯出當時的快照；之後案例內容已改變）" if started != _stamp(tab.session) else ""
        tab.ctx.notify(f"已匯出至 {outcome.value['run_dir']}{changed}")
    tab.touch()


def _status_lines(session: Any) -> list[ft.Control]:
    """資料狀態：各案例有效性、部分有效案例（沿用原限制文字）。"""
    states = "、".join(f"{c} {VALIDITY_LABELS[session.case_validity(c)]}" for c in session.cases)
    partial = [c for c in session.cases if session.case_validity(c) == VALID and getattr(session.outcomes.get(c), "status", None) == "partial"]
    lines = [caption(f"資料狀態：{states}")]
    if partial:
        lines.append(caption(f"部分有效（含未知項，不是完整結果）：{'、'.join(partial)}"))
    if not session.uncertainty_valid:
        lines.append(caption("不確定參數敏感度未計算或已過期，報告 05 第 6、7 節將註明需要重新計算。"))
    return lines


def report_section(tab: AnalysisTab) -> list[ft.Control]:
    """報告匯出區（目前案例、資料狀態、匯出按鈕、輸出位置與結果訊息、圖表）。

參數：
    tab: 研究分析分頁。

回傳：
    控制項清單。"""
    s = tab.session
    reason = export_blocker(s)
    res = tab.export_result
    files: list[ft.Control] = []
    if res is not None:
        if tab.export_stamp != _stamp(s):
            files.append(caption("以下是先前匯出的舊快照：之後輸入、結果或人工核對紀錄已改變，需重新匯出。", TOKENS.warning))
        files += [text(f"輸出目錄：{res['run_dir']}", size=TOKENS.caption),
                 *[caption(f"{stem}：{Path(p.get('pdf', '')).name or '—'}；{Path(p.get('md', '')).name if p.get('md') else ''}")
                   for stem, p in res.get("reports", {}).items()],
                 *[text(f"⚠ {w}", size=TOKENS.caption, color=TOKENS.warning) for w in res.get("warnings", [])]]
    check = (caption(f"目前不能匯出：{reason}。下一步：{NEXT_STEP}。", color=TOKENS.warning) if reason
             else caption("全部案例有效，可匯出；報告、圖表與畫面引用同一份有效結果（同一個工作階段）。"))
    return [
        card("匯出前檢查", text(f"目前案例：{s.case_title}（代號 {s.case_key}）", weight=ft.FontWeight.W_600), *_status_lines(s), check,
             icon=ft.Icons.FACT_CHECK_OUTLINED),
        card("匯出報告", button(BUTTONS["export"], tab._export, icon=ft.Icons.PICTURE_AS_PDF_OUTLINED, primary=True, disabled=s.running),
             caption(f"輸出位置：{res['run_dir']}" if res is not None else "尚未匯出；匯出成功後會在此顯示實際路徑。"),
             *files, icon=ft.Icons.DESCRIPTION_OUTLINED),
        card("圖表（按需產生並快取）", ft.Row([FigureSlot(tab.ctx, n, width=460) for n in FIGURE_NAMES], wrap=True), icon=ft.Icons.INSIGHTS),
    ]
