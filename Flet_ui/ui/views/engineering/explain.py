"""工程說明與學習輔助元件：術語說明按鈕／對話框、分頁導覽、結果解讀區塊、顯示模式切換、術語瀏覽。

- 說明文字全部來自 :mod:`application.engineering.glossary`（術語登錄表）與
  :mod:`application.engineering.interpretation`（確定性解讀）；本模組只排版，不寫第二份說明、不做工程計算。
- 對話框按需建立：按下說明按鈕時才組裝內容，頁面載入時只建立一個小圖示按鈕。
"""

from __future__ import annotations

from domain.number_format import display_number

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

import flet as ft

from application.engineering.glossary import (
    CATEGORIES,
    TAB_GUIDES,
    TERMS,
    completeness_markdown,
    entry_document,
    search,
    term_for_field,
)

from ...theme import TOKENS
from .collapsible import Collapsible, collapsible_card
from .widgets import button, caption, chips, safe_update, text

if TYPE_CHECKING:
    from .context import TabContext

MODE_OPTIONS = (("basic", "基礎解讀"), ("full", "完整工程"))
_SEVERITY = {
    "info": (ft.Icons.CHECK_CIRCLE_OUTLINE, "success", "success_soft"),
    "notice": (ft.Icons.INFO_OUTLINE, "info", "surface_variant"),
    "warning": (ft.Icons.WARNING_AMBER_ROUNDED, "warning", "warning_soft"),
    "error": (ft.Icons.ERROR_OUTLINE, "error", "error_soft"),
}


def _section(title: str, lines: Sequence[str] | str) -> list[ft.Control]:
    items = [lines] if isinstance(lines, str) else list(lines)
    items = [x for x in items if x]
    if not items:
        return []
    return [text(title, weight=ft.FontWeight.W_600, size=TOKENS.caption), *[text(("• " if len(items) > 1 else "") + x) for x in items]]


def term_content(term_id: str, book: Any = None, *, full: bool = True) -> list[ft.Control]:
    """術語說明內容（基礎模式：定義、用途、增減影響、常見誤解、相關設備；完整模式另含公式、輸入輸出、條件、範圍、文獻、人工驗證、限制）。

參數：
    term_id: 術語 ID。
    book: AssumptionBook（取合理範圍與依據）。
    full: 完整工程模式。

回傳：
    控制項清單。"""
    entry = TERMS[term_id]
    d = entry_document(entry, book)
    head = f"{d['en']}｜符號 {d['symbol'] or '—'}｜單位 {d['unit'] or '—'}｜分類 {d['category']}"
    out: list[ft.Control] = [caption(head)]
    out += _section("物理意義", d["definition"]) + _section("為什麼要計算", d["purpose"])
    na = d["not_applicable"]
    out += _section("數值變大時", d["increase"] or (f"不適用：{na['increase']}" if "increase" in na else ""))
    out += _section("數值變小時", d["decrease"] or (f"不適用：{na['decrease']}" if "decrease" in na else ""))
    out += _section("常見誤解", d["misconceptions"]) + _section("相關設備", d["equipment"])
    if full:
        if d["formulas"]:
            out += _section("相關公式（取自 Formula Registry）", [f"{fid} {title}：{latex}" for fid, title, latex in d["formulas"]])
        out += _section("計算式說明", d["formula_text"])
        out += _section("主要輸入", d["inputs"]) + _section("主要輸出", d["outputs"]) + _section("適用條件", d["conditions"])
        ranges = []
        for r in d["ranges"]:
            span = "—" if r["range"] is None else f"{display_number(r['range'][0], 'g')}–{display_number(r['range'][1], 'g')}"
            ranges.append(f"{r['assumption_id']} {r['name']}：{r['value_text'] or r['value']}；範圍 {span}"
                          f"（依據：{r['range_basis']}；{r['basis']}；{r['status']}）")
        out += _section("目前採用值與合理範圍（取自工程假設紀錄）", ranges)
        out += _section("文獻", d["references"]) + _section("人工驗證建議", d["verification"]) + _section("限制", d["limits"])
        out += _section("對應結果欄位", ", ".join(d["fields"])) + _section("連結參數", ", ".join(d["parameter_ids"]))
    return out


def open_term_dialog(page: Any, term_id: str, book: Any = None, *, full: bool = True) -> ft.AlertDialog | None:
    """開啟術語說明對話框（按需建立）。

參數：
    page: Flet Page（None 時只回傳不開啟）。
    term_id: 術語 ID。
    book: AssumptionBook。
    full: 完整工程模式。

回傳：
    AlertDialog 或 None（術語不存在）。"""
    if term_id not in TERMS:
        return None
    dialog = ft.AlertDialog(
        title=text(TERMS[term_id].title, weight=ft.FontWeight.W_600),
        content=ft.Container(ft.Column(term_content(term_id, book, full=full), spacing=4, scroll=ft.ScrollMode.AUTO, tight=True),
                             width=560, height=460),
        scrollable=False,
    )

    def close(_e: Any) -> None:
        try:
            page.pop_dialog()
        except (RuntimeError, AttributeError):
            pass

    dialog.actions = [ft.TextButton("關閉", on_click=close)]
    if page is not None:
        page.show_dialog(dialog)
    return dialog


def info_button(ctx: TabContext, term_id: str | None) -> ft.Control:
    """術語說明按鈕（小圖示；按下才建立對話框）。

參數：
    ctx: 分頁共用環境。
    term_id: 術語 ID（None 或不存在時回傳空容器）。

回傳：
    控制項。"""
    if not term_id or term_id not in TERMS:
        return ft.Container(width=0)

    def click(e: Any) -> None:
        control = getattr(e, "control", None)
        page = getattr(control, "page", None) if control is not None else None
        if page is None:
            ctx.notify("無法開啟說明視窗（頁面尚未就緒）。")
            return
        open_term_dialog(page, term_id, ctx.session.assumption_book, full=ctx.session.display_mode == "full")

    return ft.IconButton(ft.Icons.HELP_OUTLINE, icon_size=16, tooltip=f"說明：{TERMS[term_id].title}", on_click=click,
                         style=ft.ButtonStyle(padding=ft.Padding.all(2)), data=term_id)


def field_info(ctx: TabContext, key: str) -> ft.Control:
    """結果欄位的說明按鈕。

參數：
    ctx: 分頁共用環境。
    key: 結果欄位鍵。

回傳：
    控制項。"""
    entry = term_for_field(key)
    return info_button(ctx, entry.term_id if entry else None)


def guide_card(tab_key: str, *, full: bool, open_sections: set[str] | None = None) -> ft.Control | None:
    """分頁頂端導覽（基礎模式：「這頁怎麼看」收合區塊；限制揭露「注意」常駐可見）。

參數：
    tab_key: 分頁鍵。
    full: 完整工程模式（完整模式只顯示一行用途，避免占版面）。
    open_sections: 記住展開狀態的集合（None 時每次都收合）。

回傳：
    控制項或 None。"""
    g = TAB_GUIDES.get(tab_key)
    if g is None:
        return None
    if full:
        return caption(f"本頁用途：{g.purpose}")
    rows = [("這頁可以做什麼", g.purpose), ("第一次使用先看", g.first), ("最重要的數值", g.key_values), ("下一步", g.next_tab)]
    controls: list[ft.Control] = [ft.Row([text(k, weight=ft.FontWeight.W_600, size=TOKENS.caption), ft.Container(caption(v), expand=True)],
                                          vertical_alignment=ft.CrossAxisAlignment.START) for k, v in rows]
    # 限制揭露（注意）不收合，避免使用者看不到
    notes: list[ft.Control] = [caption(f"注意：{x}", color=TOKENS.info) for x in g.extra]
    guide = Collapsible("這頁怎麼看", *controls, section_key=f"guide:{tab_key}",
                        open_sections=set() if open_sections is None else open_sections)
    return ft.Container(ft.Column([guide, *notes], spacing=2), padding=TOKENS.spacing_sm, bgcolor=TOKENS.surface_variant,
                        border_radius=ft.BorderRadius.all(TOKENS.radius_sm))


def interpretation_view(items: Sequence[Any], *, full: bool) -> ft.Control:
    """結果解讀區塊（基礎：摘要、意義、適用性、資料來源與假設、下一步；完整：另含關係、已知、假設、問題、未確認、人工核對）。

參數：
    items: Interpretation 清單。
    full: 完整工程模式。

回傳：
    控制項。"""
    blocks: list[ft.Control] = []
    for it in items:
        icon, color_key, bg_key = _SEVERITY.get(it.severity, _SEVERITY["notice"])
        color = getattr(TOKENS, color_key)
        body: list[ft.Control] = [
            ft.Row([ft.Icon(icon, color=color, size=18), text(it.title, weight=ft.FontWeight.W_600),
                    caption(f"狀態：{it.status_label}", color=color)], spacing=6, wrap=True),
            text(it.summary),
        ]
        body += _section("代表什麼", it.meaning) + _section("適用性", it.applicability) + _section("資料來源與假設", it.assumed)
        if full:
            body += _section("數值關係", it.relations) + _section("已知條件", it.known)
            body += _section("可能問題", it.issues) + _section("尚未確認", it.unconfirmed) + _section("人工核對", it.manual_checks)
        body += _section("建議下一步", it.next_steps)
        blocks.append(ft.Container(ft.Column(body, spacing=3), padding=TOKENS.spacing_sm, bgcolor=getattr(TOKENS, bg_key),
                                   border_radius=ft.BorderRadius.all(TOKENS.radius_sm)))
    return ft.Column(blocks, spacing=TOKENS.spacing_sm) if blocks else caption("目前資料不足，無法判定。")


def mode_toggle(current: str, on_change: Callable[[str], None]) -> ft.Row:
    """全域顯示模式切換（只改顯示，不重新計算）。

參數：
    current: 目前模式。
    on_change: 變更事件。

回傳：
    ft.Row。"""
    return ft.Row([caption("顯示模式"), chips(MODE_OPTIONS, current, on_change)], spacing=TOKENS.spacing_xs,
                  vertical_alignment=ft.CrossAxisAlignment.CENTER)


class GlossaryBrowser(ft.Column):
    """術語瀏覽（分類篩選＋關鍵字搜尋；結果分頁；點選開啟說明）。按「顯示術語表」才建立列表。"""

    PAGE = 30

    def __init__(self, ctx: TabContext) -> None:
        """建立（只建立開關按鈕）。

參數：
            ctx: 分頁共用環境。

回傳：
            無。"""
        super().__init__(spacing=TOKENS.spacing_xs)
        self.ctx = ctx
        self.opened = False
        self.category = ""
        self.query = ft.TextField(label="搜尋（中文、英文或符號）", dense=True, width=260, on_submit=lambda _e: self._render())
        self.controls = [button("顯示術語表", self._toggle, icon=ft.Icons.MENU_BOOK_OUTLINED)]

    def _toggle(self, _e: Any) -> None:
        self.opened = not self.opened
        self._render()

    def _set_category(self, value: str) -> None:
        self.category = "" if value == "all" else value
        self._render()

    def _render(self) -> None:
        if not self.opened:
            self.controls = [button("顯示術語表", self._toggle, icon=ft.Icons.MENU_BOOK_OUTLINED)]
            safe_update(self)
            return
        full = self.ctx.session.display_mode == "full"
        found = search(self.query.value or "", self.category, include_advanced=full)
        rows = []
        for e in found[: self.PAGE]:
            rows.append(ft.Row([ft.Container(text(e.title), width=260), ft.Container(caption(e.unit or "—"), width=80),
                                ft.Container(caption(e.definition[:60] + ("…" if len(e.definition) > 60 else "")), expand=True),
                                info_button(self.ctx, e.term_id)], vertical_alignment=ft.CrossAxisAlignment.CENTER))
        opts = [("all", "全部"), *[(c, c) for c in CATEGORIES]]
        self.controls = [
            ft.Row([button("隱藏術語表", self._toggle, icon=ft.Icons.MENU_BOOK_OUTLINED), self.query,
                    button("搜尋", lambda _e: self._render(), icon=ft.Icons.SEARCH)], wrap=True),
            chips(opts, self.category or "all", self._set_category),
            caption(f"共 {len(found)} 個術語" + (f"，顯示前 {self.PAGE} 個；請用搜尋或分類縮小範圍" if len(found) > self.PAGE else "")
                    + ("" if full else "（基礎模式隱藏進階數值方法術語）")),
            *rows,
        ]
        if full:
            rep = self.ctx.session.glossary_completeness()
            self.controls.append(ft.Column([text("術語完整性檢查", weight=ft.FontWeight.W_600),
                                            *[caption(line.lstrip("- ")) for line in completeness_markdown(rep)]], spacing=2))
        safe_update(self)


def explanation_card(title: str, paragraphs: Sequence[str], *, icon: ft.IconData | None = None, terms: Sequence[str] = (),
                     ctx: TabContext | None = None) -> ft.Control:
    """原理說明卡（段落＋相關術語說明按鈕；預設收合）。

參數：
    title: 標題。
    paragraphs: 段落。
    icon: 圖示。
    terms: 相關術語 ID。
    ctx: 分頁共用環境（取得展開狀態集合；有 terms 時需要）。

回傳：
    控制項。"""
    body: list[ft.Control] = [text(p) for p in paragraphs]
    if terms and ctx is not None:
        body.append(ft.Row([caption("相關術語："), *[ft.Row([caption(TERMS[t].zh), info_button(ctx, t)], spacing=0)
                                                  for t in terms if t in TERMS]], wrap=True, spacing=6))
    return collapsible_card(title, *body, section_key=f"explain:{title}", open_sections=ctx.open_sections if ctx else set(),
                            icon=icon or ft.Icons.LIGHTBULB_OUTLINE)
