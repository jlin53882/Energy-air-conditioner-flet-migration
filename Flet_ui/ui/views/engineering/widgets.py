"""工程建模與驗證頁的共用 UI 元件：文字、分頁表格、結果失效提示、圖表槽（背景產生＋快取）、完整結果檢視。

元件只呈現資料；圖表由 :meth:`EngineeringSession.figure` 產生並快取，元件不畫圖、不計算。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

import flet as ft

from ...components.engineering_card import EngineeringCard
from ...theme import TOKENS, chip_button_style, secondary_button_style
from .presentation import flatten, fmt
from domain.number_format import display_scientific

if TYPE_CHECKING:
    from .context import TabContext

PAGE_SIZE = 40


def text(value: str, *, size: float | None = None, color: str | None = None, weight: ft.FontWeight | None = None,
         selectable: bool = True, italic: bool = False) -> ft.Text:
    """文字。

參數：
    value: 內容。
    size: 字級。
    color: 顏色。
    weight: 粗細。
    selectable: 可選取。
    italic: 斜體。

回傳：
    ft.Text。"""
    return ft.Text(display_scientific(value), size=size or TOKENS.body, color=color or TOKENS.text_primary, weight=weight, selectable=selectable,
                   italic=italic)


def caption(value: str, color: str | None = None) -> ft.Text:
    """小字說明。

參數：
    value: 內容。
    color: 顏色。

回傳：
    ft.Text。"""
    return text(value, size=TOKENS.caption, color=color or TOKENS.text_secondary)


def card(title: str, *controls: ft.Control, subtitle: str | None = None, icon: ft.IconData | None = None,
         actions: list[ft.Control] | None = None) -> EngineeringCard:
    """共用卡片（重用專案既有的 EngineeringCard）。

參數：
    title: 標題。
    controls: 內容。
    subtitle: 副標。
    icon: 圖示。
    actions: 標題列動作。

回傳：
    EngineeringCard。"""
    return EngineeringCard(title, ft.Column(list(controls), spacing=TOKENS.spacing_sm), subtitle, icon=icon, actions=actions)


def panel(title: str, *controls: ft.Control, note: str = "") -> ft.Container:
    """緊湊面板：單行標題（可附說明），用在首屏要同時看到多個區塊的地方。

參數：
    title: 標題。
    controls: 內容。
    note: 標題旁的說明。

回傳：
    ft.Container。"""
    head = ft.Row([text(title, size=16, weight=ft.FontWeight.W_600), *([caption(note)] if note else [])], wrap=True,
                  spacing=TOKENS.spacing_sm, vertical_alignment=ft.CrossAxisAlignment.CENTER)
    return ft.Container(content=ft.Column([head, *controls], spacing=TOKENS.spacing_xs,
                                          horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                        padding=TOKENS.spacing_md, border=ft.Border.all(1, TOKENS.border),
                        border_radius=ft.BorderRadius.all(TOKENS.radius_sm), bgcolor=TOKENS.surface)


def button(label: str, on_click: Callable[[Any], None], *, icon: ft.IconData | None = None, primary: bool = False,
           disabled: bool = False) -> ft.Button:
    """按鈕。

參數：
    label: 文字。
    on_click: 事件。
    icon: 圖示。
    primary: 主要按鈕樣式。
    disabled: 停用。

回傳：
    ft.Button。"""
    from ...theme import primary_button_style

    return ft.Button(content=label, icon=icon, on_click=on_click, disabled=disabled,
                     style=primary_button_style() if primary else secondary_button_style())


class PagedTable(ft.Column):
    """分頁表格：一次只建立一頁的列（大型表格按需載入）。"""

    def __init__(self, headers: Sequence[str], rows: Sequence[Sequence[str | ft.Control]], widths: Sequence[int] | None = None, *,
                 page_size: int = PAGE_SIZE, on_select: Callable[[int], None] | None = None,
                 row_colors: Sequence[str | None] | None = None, row_bg: Sequence[str | None] | None = None) -> None:
        """建立。

參數：
            headers: 欄名。
            rows: 列（已格式化字串）。
            widths: 欄寬。
            page_size: 每頁列數。
            on_select: 點選列（傳回列索引）。
            row_colors: 每列文字顏色（None = 預設）。
            row_bg: 每列底色（None = 無；用來標示目前選取的列）。

回傳：
            無。"""
        super().__init__(spacing=2)
        self.headers, self.rows = list(headers), [list(r) for r in rows]
        self.widths = list(widths or [140] * len(headers))
        self.page_size, self.page_index = page_size, 0
        self.on_select, self.row_colors = on_select, list(row_colors or [None] * len(rows))
        self.row_bg = list(row_bg or [None] * len(rows))
        self.built_rows = 0
        self._render()

    @property
    def page_count(self) -> int:
        """頁數。

回傳：
            整數。"""
        return max(1, -(-len(self.rows) // self.page_size))

    def _line(self, cells: Sequence[str | ft.Control], *, bold: bool = False, color: str | None = None) -> ft.Row:
        """一列。"""
        return ft.Row([ft.Container(c if isinstance(c, ft.Control) else
                                    text(c, size=TOKENS.caption, weight=ft.FontWeight.W_600 if bold else None, color=color,
                                         selectable=self.on_select is None), width=w)
                       for c, w in zip(cells, self.widths)], spacing=6, vertical_alignment=ft.CrossAxisAlignment.START)

    def _render(self) -> None:
        """建立目前頁。"""
        start = self.page_index * self.page_size
        chunk = self.rows[start:start + self.page_size]
        lines: list[ft.Control] = [self._line(self.headers, bold=True), ft.Divider(height=1)]
        for offset, row in enumerate(chunk):
            line = self._line(row, color=self.row_colors[start + offset])
            background = self.row_bg[start + offset]
            if background is not None:
                line = ft.Container(line, bgcolor=background, padding=ft.Padding.symmetric(horizontal=4, vertical=2),
                                    border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
            if self.on_select is not None:
                index = start + offset
                line = ft.Container(line, on_click=lambda _e, i=index: self.on_select(i), ink=True,
                                    border_radius=ft.BorderRadius.all(TOKENS.radius_sm))
            lines.append(line)
        self.built_rows = len(chunk)
        if not self.rows:
            lines.append(caption("（無資料）"))
        if self.page_count > 1:
            lines.append(ft.Row([
                ft.IconButton(ft.Icons.CHEVRON_LEFT, on_click=lambda _e: self.go(-1), disabled=self.page_index == 0, tooltip="上一頁"),
                caption(f"第 {self.page_index + 1}／{self.page_count} 頁（共 {len(self.rows)} 列）"),
                ft.IconButton(ft.Icons.CHEVRON_RIGHT, on_click=lambda _e: self.go(1), disabled=self.page_index >= self.page_count - 1,
                              tooltip="下一頁")]))
        # 寬表格：捲軸常駐（網頁版滑鼠滾輪不會水平捲動，需可見的捲軸供拖曳）
        self.controls = [ft.Row([ft.Column(lines, spacing=3)], scroll=ft.ScrollMode.ALWAYS)]

    def go(self, step: int) -> None:
        """換頁。

參數：
            step: ±1。

回傳：
            無。"""
        self.page_index = min(max(0, self.page_index + step), self.page_count - 1)
        self._render()
        safe_update(self)


def safe_update(control: ft.Control) -> None:
    """控制項已掛載時更新。

參數：
    control: 控制項。

回傳：
    無。"""
    try:
        if control.page is not None:
            control.update()
    except (RuntimeError, AssertionError):
        pass


def kv_table(rows: Sequence[Sequence[str]], *, widths: Sequence[int] = (210, 140, 80)) -> PagedTable:
    """名稱／值／單位表。

參數：
    rows: quantity_rows 的輸出（第 4 欄欄位名稱不顯示）。
    widths: 欄寬。

回傳：
    PagedTable。"""
    return PagedTable(["項目", "值", "單位"], [r[:3] for r in rows], widths, page_size=60)


def chips(options: Sequence[tuple[str, str]], selected: str, on_change: Callable[[str], None]) -> ft.Row:
    """膠囊選擇列（子分頁、變體選擇）。

參數：
    options: (值, 標籤)。
    selected: 目前值。
    on_change: 變更事件。

回傳：
    ft.Row。"""
    return ft.Row([ft.Button(content=lab, style=chip_button_style(val == selected), on_click=lambda _e, v=val: on_change(v))
                   for val, lab in options], wrap=True, spacing=TOKENS.spacing_xs)


def warnings_block(warnings: Sequence[str], limit: int = 40) -> ft.Control:
    """警示清單。

參數：
    warnings: 警示。
    limit: 最多顯示數。

回傳：
    控制項。"""
    if not warnings:
        return caption("無警示。")
    items = [text(f"⚠ {w}", size=TOKENS.caption, color=TOKENS.warning) for w in warnings[:limit]]
    if len(warnings) > limit:
        items.append(caption(f"…另有 {len(warnings) - limit} 則"))
    return ft.Column(items, spacing=2)


def stale_notice(ctx: TabContext, case_ids: Sequence[str]) -> ft.Control | None:
    """案例未計算或已失效時的提示（附「計算」按鈕）；全部有效時 None。

參數：
    ctx: 分頁共用環境。
    case_ids: 本區塊依賴的案例。

回傳：
    控制項或 None。"""
    from application.engineering.session import STALE, VALID, VALIDITY_LABELS

    bad = [(c, ctx.session.case_validity(c)) for c in case_ids if ctx.session.case_validity(c) != VALID]
    if not bad:
        return None
    stale = any(v == STALE for _c, v in bad)
    msg = "；".join(f"{c} {VALIDITY_LABELS[v]}" for c, v in bad)
    color = TOKENS.warning if stale else TOKENS.text_secondary  # 失效用警示色；紅色只用於失敗
    return ft.Container(
        content=ft.Row([ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED if stale else ft.Icons.INFO_OUTLINE, color=color, size=18),
                        ft.Container(text(msg + ("。失效結果不顯示，請重新計算。" if stale else "。"), size=TOKENS.caption, color=color), expand=True),
                        button(f"計算 {', '.join(c for c, _v in bad)}", lambda _e: ctx.request_run(tuple(case_ids)),
                               icon=ft.Icons.PLAY_ARROW_ROUNDED, disabled=ctx.session.running)],
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
        padding=TOKENS.spacing_sm, border=ft.Border.all(1, color), border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
        bgcolor=TOKENS.warning_soft if stale else TOKENS.surface_variant)


def fit_width(ctx: TabContext, width: int) -> int:
    """圖表顯示寬度：不超過內容區寬度（內容區尚未回報時用設計寬度），下限 200 px。

參數：
    ctx: 分頁共用環境。
    width: 設計寬度。

回傳：
    整數寬度。"""
    avail = getattr(getattr(ctx, "viewport", None), "width", 0) or 0
    return width if avail <= 0 else max(200, min(width, int(avail) - 2 * TOKENS.spacing_md))


class FigureSlot(ft.Container):
    """圖表槽：可見時才請求圖表；已快取直接顯示，否則在背景產生（同一組有效結果只產生一次）。

    寬度隨內容區縮放（:func:`fit_width`），圖片以 CONTAIN 等比縮放，不裁切標題、軸與單位。
    """

    def __init__(self, ctx: TabContext, name: str, *, width: int = 620) -> None:
        """建立。

參數：
            ctx: 分頁共用環境。
            name: 圖名。
            width: 設計寬度（內容區較窄時自動縮小）。

回傳：
            無。"""
        self.img_width = fit_width(ctx, width)
        super().__init__(width=self.img_width, padding=TOKENS.spacing_xs)
        self.ctx, self.name = ctx, name
        self.load()

    def load(self) -> None:
        """依快取狀態顯示或背景產生。

回傳：
            無。"""
        session = self.ctx.session
        deps = session.figure_deps.get(self.name, ())
        if not deps or any(session.case_validity(d) != "valid" for d in deps):
            self.content = caption(f"（{self.name}：依賴案例 {', '.join(deps)} 尚未有有效結果）")
            return
        if session.figure_cached(self.name):
            self._show(session.figure(self.name))
            return
        self.content = ft.Row([ft.ProgressRing(width=16, height=16, stroke_width=2), caption(f"產生圖表 {self.name}…")])
        self.ctx.runner.submit(lambda: session.figure(self.name), self._done)

    def _show(self, png: bytes | None) -> None:
        """顯示 PNG。"""
        inner = self.img_width - 2 * TOKENS.spacing_xs
        self.content = (ft.Image(src=png, width=inner, fit=ft.BoxFit.CONTAIN) if png
                        else caption(f"（{self.name}：資料不足，未產生）"))

    def _done(self, outcome: Any) -> None:
        """背景完成。"""
        if outcome.error is not None:
            self.content = text(f"圖表 {self.name} 產生失敗：{type(outcome.error).__name__}: {outcome.error}", size=TOKENS.caption,
                                color=TOKENS.error)
        else:
            self._show(outcome.value)
        safe_update(self)


class FullResultView(ft.Column):
    """完整結果（攤平成路徑／值）：預設收合，按下才建立表格。"""

    def __init__(self, data: Any, title: str = "完整結果（全部欄位，SI）") -> None:
        """建立。

參數：
            data: JSON 相容結果。
            title: 按鈕文字。

回傳：
            無。"""
        super().__init__(spacing=TOKENS.spacing_xs)
        self.data, self.title, self.expanded = data, title, False
        self.controls = [button(f"展開{title}", self._toggle, icon=ft.Icons.UNFOLD_MORE)]

    def _toggle(self, _e: Any) -> None:
        """展開／收合。"""
        self.expanded = not self.expanded
        if self.expanded:
            rows = [[path, fmt(value, 10)] for path, value in flatten(self.data)]
            self.controls = [button(f"收合{self.title}", self._toggle, icon=ft.Icons.UNFOLD_LESS),
                             PagedTable(["欄位路徑", "值"], rows, [420, 320], page_size=50)]
        else:
            self.controls = [button(f"展開{self.title}", self._toggle, icon=ft.Icons.UNFOLD_MORE)]
        safe_update(self)


def kpi(label_text: str, value: str, unit: str = "", *, note: str = "", tag: str = "") -> ft.Container:
    """小型關鍵數值卡（名稱含符號、數值與單位、來源附註；tag 為必要的狀態標籤，如部分邊界、未知、超出適用範圍）。

參數：
    label_text: 名稱（中文名稱＋符號）。
    value: 顯示值（未知寫「未知」，不寫 0）。
    unit: 單位。
    note: 來源附註。
    tag: 狀態標籤（空字串 = 無）。

回傳：
    ft.Container。"""
    return ft.Container(
        content=ft.Column([caption(label_text), ft.Row([text(value, size=TOKENS.metric, weight=ft.FontWeight.W_600), caption(unit)],
                                                       vertical_alignment=ft.CrossAxisAlignment.END, spacing=4),
                           *([text(tag, size=TOKENS.caption, color=TOKENS.warning, weight=ft.FontWeight.W_600)] if tag else []),
                           *([caption(note)] if note else [])], spacing=2),
        padding=TOKENS.spacing_sm, width=190, border=ft.Border.all(1, TOKENS.border), border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
        bgcolor=TOKENS.surface)
