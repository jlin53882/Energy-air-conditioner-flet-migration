"""人工驗算指南的步驟內容（只呈現）：主題清單項目、步驟 1 已知條件、步驟 2 公式與計算方法、步驟 3 人工計算、步驟 4 結果比對，以及完整 A–I 區塊。

內容全部取自 application 層組裝的主題與比較列，本模組不做工程計算、不改寫公式。獨立驗算模式（reveal 為 False）時不顯示
模型值與參考值；E 步驟的「本次代入」行拿掉結果值。表單欄位與目前狀態由 GuidePanel 傳入（p），本模組不保存狀態。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import flet as ft

from application.engineering.manual_guide import match_rows
from application.engineering.verification import ManualCheckBook

from ...theme import TOKENS
from .collapsible import collapsible_card
from .explain import info_button
from .presentation import fmt, pct
from .widgets import PagedTable, button, text

HIDDEN = "已隱藏（獨立驗算模式）"
ARROW = " → "
STATUS_TEXT = {"stale": "過期（結果已改變或失效，需重新計算或核對）", "questioned": "有疑義", "checked": "已核對", "unchecked": "未核對"}
_FULL_COLUMNS = ("項目", "單位", "模型值", "參考值（程式重算）", "人工值（已記錄）", "模型 vs 參考", "人工 vs 模型", "容許誤差", "程式比對", "人工核對")
_FULL_WIDTHS = (300, 60, 110, 120, 100, 90, 90, 130, 160, 140)
_BLIND_COLUMNS = (0, 1, 4, 7, 9)  # 獨立驗算模式只保留不洩漏模型值與參考值的欄位


def key_of(c: Mapping[str, Any]) -> str:
    """比較列的穩定鍵（驗證編號｜案例｜項目）。

參數：
    c: comparison_rows() 的一列。

回傳：
    字串。"""
    return f"{c['verification_id']}|{c['case_id']}|{c['item']}"


def note(value: str, color: str | None = None) -> ft.Text:
    """小字說明。

參數：
    value: 內容。
    color: 顏色（None = 次要文字色）。

回傳：
    ft.Text。"""
    return text(value, size=TOKENS.caption, color=color or TOKENS.text_secondary)


def heading(value: str) -> ft.Text:
    """段落標題。

參數：
    value: 標題文字。

回傳：
    ft.Text。"""
    return text(value, weight=ft.FontWeight.W_600)


def kv(label: str, value: str, color: str | None = None) -> ft.Control:
    """名稱與內容一列（不使用水平捲動的表格）。

參數：
    label: 名稱。
    value: 內容。
    color: 內容顏色。

回傳：
    控制項。"""
    return ft.Row([ft.Container(note(label), width=190), ft.Container(text(value, color=color), expand=True)],
                  vertical_alignment=ft.CrossAxisAlignment.START)


def masked_lines(lines: Sequence[str], reveal: bool) -> list[str]:
    """E 步驟文字：獨立驗算模式下，「本次代入」行的結果值（→ 之後）以隱藏取代。

參數：
    lines: GuideTopic.step_lines() 的輸出。
    reveal: 是否顯示參考答案。

回傳：
    行清單。"""
    if reveal:
        return list(lines)
    return [line.rsplit(ARROW, 1)[0] + ARROW + "結果已隱藏" if line.startswith("本次代入") and ARROW in line else line
            for line in lines]


def pct_text(ratio: Any) -> str:
    """相對誤差的百分比文字（None 顯示未知）。

參數：
    ratio: 比值或 None。

回傳：
    字串。"""
    return "未知" if not isinstance(ratio, (int, float)) or isinstance(ratio, bool) else f"{pct(ratio)}%"


def rec_text(rec: Any) -> str:
    """舊紀錄摘要（人工值、結論、日期、核對者）。

參數：
    rec: ManualCheckRecord。

回傳：
    字串。"""
    value = "未記錄" if rec.manual_result is None else f"{fmt(rec.manual_result, 7)} {rec.unit}"
    return f"人工值 {value}，結論 {rec.status}，日期 {rec.date}，核對者 {rec.reviewer or '—'}"


def topic_item(tp: Any, status: str, n: str, on_open: Callable[[str], None]) -> ft.Control:
    """主題清單的一列（可點選展開）。

參數：
    tp: Topic。
    status: stale、questioned、checked 或 unchecked。
    n: 可驗算項目數的顯示文字。
    on_open: 點選回呼（傳回主題 ID）。

回傳：
    控制項。"""
    warn = status in ("stale", "questioned")
    return ft.Container(
        content=ft.Column([text(f"{tp.topic_id} {tp.title}", weight=ft.FontWeight.W_600, selectable=False),
                           text(f"對應案例 {'、'.join(tp.cases)}｜可驗算 {n} 項｜{STATUS_TEXT[status]}", size=TOKENS.caption,
                                color=TOKENS.warning if warn else TOKENS.text_secondary, selectable=False)], spacing=2),
        padding=TOKENS.spacing_sm, border=ft.Border.all(1, TOKENS.border), border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
        bgcolor=TOKENS.surface, ink=True, on_click=lambda _e, tid=tp.topic_id: on_open(tid))


def row_picker(items: Sequence[tuple[str, str, str]], chosen: str | None, on_pick: Callable[[str], None]) -> ft.Column:
    """驗證列選擇（垂直清單，不需水平捲動）。

參數：
    items: (列鍵, 標題, 說明) 清單。
    chosen: 目前選取的列鍵。
    on_pick: 點選回呼（傳回列鍵）。

回傳：
    控制項。"""
    return ft.Column([ft.Container(
        content=ft.Column([text(title, selectable=False), text(sub, size=TOKENS.caption, color=TOKENS.text_secondary, selectable=False)],
                          spacing=1),
        padding=TOKENS.spacing_xs, border=ft.Border.all(1, TOKENS.border), border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
        bgcolor=TOKENS.surface_variant if key == chosen else TOKENS.surface, ink=True,
        on_click=lambda _e, k=key: on_pick(k)) for key, title, sub in items], spacing=4)


def step_known(t: Any) -> list[ft.Control]:
    """步驟 1 已知條件：A 目的、C 求解目標、B 本次有效輸入（來源與假設）。

參數：
    t: GuideTopic（available 為 True）。

回傳：
    控制項清單。"""
    tp = t.topic
    out: list[ft.Control] = [note(f"對應案例：{'、'.join(tp.cases)}；驗證列：{'、'.join(sorted({r.verification_id for r in t.rows}))}"),
                             heading("A. 目的"), text(tp.purpose), heading("C. 求解目標"), text(tp.target),
                             heading("B. 已知量（本次有效輸入；數值為 SI 單位，取自本次結果）")]
    for k in t.knowns:
        out += [text(f"{k['name']}　{k['value']}"), note(f"來源：{k['source']}；假設：{k['assumption']}")]
    units = "、".join(sorted({r.unit for r in t.rows if r.unit})) or "—"
    return out + [note(f"本列結果單位：{units}")]


def _formula(r: Mapping[str, Any] | None, fid: str, session: Any) -> list[ft.Control]:
    """單一公式的原文、符號與單位、量綱、假設與出處（取自 Formula Registry，不改寫）。"""
    if r is None:
        return [note(f"找不到公式 {fid}（Formula Registry）", TOKENS.warning)]
    image = session.formula_image(r["latex"]) if session.formula_image_fn else None
    name, unit, desc = r["result"]
    out: list[ft.Control] = [heading(f"{r['formula_id']} v{r['version']}　{r['title']}"),
                             ft.Image(src=image, height=48) if image else note(f"LaTeX 原文：{r['latex']}"),
                             text(f"純文字：{r['text']}"), note(f"結果 {name}（{unit}）：{desc}")]
    out += [note(f"符號 {n}（{u}）：{d}") for n, u, d in r["variables"]]
    out.append(note(f"單位／量綱：{r['dimension_check']}"))
    out.append(note(f"出處：{r['reference']}" + (f"；原文：{r['original_text']}" if r["original_text"] else "")))
    if r["assumptions"]:
        out.append(note("假設：" + "；".join(r["assumptions"])))
    return out


def step_formula(t: Any, formulas: Mapping[str, Mapping[str, Any]], reveal: bool, session: Any) -> list[ft.Control]:
    """步驟 2 公式與計算方法：公式原文（依 formula_ids）、D 適用條件、E 計算步驟、F 人工步驟。

參數：
    t: GuideTopic（available 為 True）。
    formulas: 公式 ID → formula_rows() 的一列。
    reveal: 是否顯示參考答案。
    session: 工程案例（取公式 LaTeX 圖）。

回傳：
    控制項清單。"""
    tp = t.topic
    out: list[ft.Control] = [heading("公式（Formula Registry 原文）")]
    for fid in tp.formula_ids:
        out += _formula(formulas.get(fid), fid, session)
    out += [heading("D. 適用條件"), text(tp.conditions), heading("E. 計算步驟"),
            *[note(f"{i}. {s}") for i, s in enumerate(masked_lines(t.step_lines(), reveal), 1)],
            heading("F. 人工步驟"), *[note(f"{i}. {s}") for i, s in enumerate(tp.manual, 1)]]
    return out


def _notes_block(p: Any, c: Mapping[str, Any]) -> list[ft.Control]:
    """草稿與過期紀錄的說明。

參數：
    p: GuidePanel（取草稿狀態與工程案例）。
    c: 目前選取列的比較資料。

回傳：
    控制項清單。"""
    out: list[ft.Control] = [note("草稿：隨案例存檔保存，但不算已核對（輸入會自動保存為草稿）。")]
    if p.has_draft and p.draft_stale:
        out.append(note("草稿建立後結果或核對紀錄已改變：確認已依目前結果重新核對後才能記錄。", TOKENS.warning))
        newer = p.ctx.session.manual.records.get(ManualCheckBook.key(c["row"]))
        if newer is not None and not c["stale"]:
            out.append(note(f"目前的紀錄（記錄草稿會覆寫它）：{rec_text(newer)}。", TOKENS.warning))
        out.append(button("已依目前結果重新核對", lambda _e: p.confirm_draft(), icon=ft.Icons.FACT_CHECK_OUTLINED))
    if c["stale"]:
        rec = p.ctx.session.manual.records.get(ManualCheckBook.key(c["row"]))
        if rec is not None:
            out.append(note(f"過期的舊紀錄（結果已改變）：{rec_text(rec)}。請重新核對後再記錄。", TOKENS.warning))
    return out


def old_notes(p: Any, tp: Any) -> list[ft.Control]:
    """結果失效時：本主題驗證列的舊紀錄（只供查看，不能記錄為目前核對）。

參數：
    p: GuidePanel。
    tp: Topic。

回傳：
    控制項清單。"""
    s = p.ctx.session
    out: list[ft.Control] = []
    for r in match_rows(tp, s.verification):
        rec = s.manual.records.get(ManualCheckBook.key(r))
        if rec is not None:
            out.append(note(f"{r.verification_id} {r.case_id}：舊紀錄（結果已失效，僅供查看）— {rec_text(rec)}", TOKENS.warning))
    return out or [note("沒有舊的人工核對紀錄。")]


def manual_step(p: Any, t: Any, c: Mapping[str, Any] | None) -> list[ft.Control]:
    """步驟 3 人工計算：先選驗證列，再填人工值、來源、方式、核對者與備註（單位唯讀為本列單位）。

參數：
    p: GuidePanel（表單欄位與選列回呼）。
    t: GuideTopic。
    c: 目前選取列或 None。

回傳：
    控制項清單。"""
    items = [(key_of(x), f"{x['verification_id']} {x['case_id']} {x['item']}", f"單位 {x['unit']}｜{x['manual_status']}")
             for x in t.comparisons]
    out: list[ft.Control] = [heading("3. 人工計算：先選擇驗證列（逐列點選，不需水平捲動）"), row_picker(items, p.row_key, p.select_row)]
    if c is None:
        return out + [note("請先在上方選擇一列。")]
    out.append(ft.Row([p.f_result, p.f_unit, p.f_source, p.f_method, p.f_reviewer, p.f_notes], wrap=True))
    return out + _notes_block(p, c)


def compare_step(p: Any, t: Any, c: Mapping[str, Any] | None, can_record: bool) -> list[ft.Control]:
    """步驟 4 結果比對與記錄；H、I 也在此顯示。

參數：
    p: GuidePanel（表單欄位與記錄回呼）。
    t: GuideTopic。
    c: 目前選取列或 None。
    can_record: 此列結果是否有效（無效時記錄停用）。

回傳：
    控制項清單。"""
    if c is None:
        return [note("尚未選擇驗證列；請先到步驟 3 選擇一列。"),
                button("前往步驟 3", lambda _e: p.goto_step(3), icon=ft.Icons.NAVIGATE_NEXT), *meaning_items(p.ctx, t)]
    out: list[ft.Control] = [heading(f"比較：{c['verification_id']} {c['case_id']} {c['item']}"),
                             *compare_items(c, p.reveal, (p.f_result.value or "").strip()),
                             ft.Row([p.f_status, p.f_comment], wrap=True), *_notes_block(p, c),
                             ft.Row([button("記錄", lambda _e: p.record(False), icon=ft.Icons.TASK_ALT, disabled=not can_record or p.draft_stale),
                                     button("記錄並前往下一項", lambda _e: p.record(True), icon=ft.Icons.SKIP_NEXT,
                                            disabled=not can_record or p.draft_stale)], wrap=True)]
    if not can_record:
        out.append(note("結果已失效（參數已變更，需重新計算）：不能記錄為目前核對；舊紀錄僅供查看。", TOKENS.warning))
    out.append(note("只有按「記錄」才會寫入人工核對（與驗證矩陣共用）；閱讀或程式通過不代表人工已核對。"))
    return out + meaning_items(p.ctx, t)


def compare_items(c: Mapping[str, Any], reveal: bool, typed: str) -> list[ft.Control]:
    """步驟 4：模型值、程式獨立參考值、人工值、誤差、容許誤差、兩種結論分開列。

參數：
    c: comparison_rows() 的一列。
    reveal: 是否顯示參考答案。
    typed: 表單目前輸入的人工值（尚未記錄）。

回傳：
    控制項清單。"""
    unit = c["unit"]

    def shown(value: str) -> str:
        return value if reveal else HIDDEN

    return [
        kv("模型值", shown(f"{fmt(c['model'], 7)} {unit}")),
        kv("程式獨立參考值", shown(f"{fmt(c['reference'], 7)} {unit}")),
        kv("人工值（表單目前輸入）", f"{typed} {unit}" if typed else "尚未填寫（系統不代填）"),
        kv("已記錄的人工值", f"{fmt(c['manual'], 7)} {unit}" if c["manual"] is not None else "未記錄"),
        kv("模型 vs 參考（相對誤差）", shown(pct_text(c["model_ref_rel"]))),
        kv("人工 vs 模型（已記錄，相對誤差）", shown(pct_text(c["manual_model_rel"]))),
        kv("容許誤差", c["tolerance"]),
        kv("程式比對結論", shown(c["auto_conclusion"])),
        kv("人工核對結論", c["manual_status"]),
    ]


def meaning_items(ctx: Any, t: Any) -> list[ft.Control]:
    """H 結果代表什麼與 I 延伸閱讀（術語說明按鈕與文獻、演算紀錄）。

參數：
    ctx: 分頁共用環境。
    t: GuideTopic。

回傳：
    控制項清單。"""
    tp = t.topic
    return [heading("H. 結果代表什麼"), text(tp.meaning), heading("I. 延伸閱讀"),
            ft.Row([info_button(ctx, tid) for tid in tp.terms], wrap=True), *[note(x) for x in t.further_reading()]]


def full_sections(ctx: Any, t: Any, reveal: bool) -> list[ft.Control]:
    """完整工程模式：A–I 全文與完整比較表（獨立驗算模式只保留不洩漏的欄位）。

參數：
    ctx: 分頁共用環境。
    t: GuideTopic。
    reveal: 是否顯示參考答案。

回傳：
    控制項清單。"""
    tp = t.topic
    cols = range(len(_FULL_COLUMNS)) if reveal else _BLIND_COLUMNS
    rows = []
    for c in t.comparisons:
        cells = [f"{c['verification_id']} {c['case_id']} {c['item']}", c["unit"], fmt(c["model"], 7), fmt(c["reference"], 7),
                 fmt(c["manual"], 7) if c["manual"] is not None else "尚未填寫", fmt(c["model_ref_rel"], 3),
                 fmt(c["manual_model_rel"], 3), c["tolerance"], c["auto_conclusion"], c["manual_status"]]
        rows.append([cells[i] for i in cols])
    table = PagedTable([_FULL_COLUMNS[i] for i in cols], rows, [_FULL_WIDTHS[i] for i in cols], page_size=10)
    return [heading("A. 目的"), text(tp.purpose),
            heading("B. 已知量"), *[note(f"{k['name']}　{k['value']}｜來源 {k['source']}｜假設 {k['assumption']}") for k in t.knowns],
            heading("C. 求解目標"), text(tp.target),
            heading("D. 公式與條件"), note("、".join(tp.formula_ids) + "（公式原文見步驟 2）"), note(tp.conditions),
            heading("E. 計算步驟"), *[note(f"{i}. {s}") for i, s in enumerate(masked_lines(t.step_lines(), reveal), 1)],
            heading("F. 人工步驟"), *[note(f"{i}. {s}") for i, s in enumerate(tp.manual, 1)],
            heading("G. 比較表（模型、參考值與人工值）"), table,
            *([] if reveal else [note("獨立驗算模式：模型值與參考值未列出；按「顯示參考答案」才會顯示。")]),
            *meaning_items(ctx, t)]


def full_card(ctx: Any, t: Any, reveal: bool) -> ft.Control:
    """完整工程模式的收合區塊（預設收合）。

參數：
    ctx: 分頁共用環境。
    t: GuideTopic。
    reveal: 是否顯示參考答案。

回傳：
    控制項。"""
    return collapsible_card("完整 A–I 內容與完整比較表", *full_sections(ctx, t, reveal), section_key=f"guide:full:{t.topic.topic_id}",
                            open_sections=ctx.open_sections, icon=ft.Icons.TABLE_CHART)
