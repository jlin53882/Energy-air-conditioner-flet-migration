"""工程假設與文獻依據面板（放在「02 設備參數」分頁內，不另設側欄入口）。

資料全部來自 session 的 AssumptionBook；本元件只呈現與呼叫 session 方法，不做工程計算。
數值修改走參數修改流程（結果依依賴追蹤失效）；文字欄位（查證狀態、未來驗證方法、備註）只改紀錄。
"""

from __future__ import annotations

from typing import Any

import flet as ft

from domain.engineering.assumptions import BASIS_LABELS, LITERATURE_STATUS_LABELS, BasisKind, LiteratureStatus

from ...theme import TOKENS, style_dropdown, style_text_field
from .context import TabContext
from .presentation import fmt
from .widgets import PagedTable, button, caption, safe_update, text

BASIS_FILTERS = (("all", "全部依據"), *((k.value, v) for k, v in BASIS_LABELS.items()))


def _value(r: Any) -> str:
    if r.value is None:
        return r.value_text or "未知"
    return f"{fmt(r.value)} {r.unit}"


def _range(r: Any) -> str:
    return "—" if r.range_low is None else f"{fmt(r.range_low)}–{fmt(r.range_high)}"


class AssumptionPanel(ft.Column):
    """工程假設清單、明細與編輯。"""

    def __init__(self, ctx: TabContext) -> None:
        """建立。

參數：
            ctx: 分頁共用環境。

回傳：
            無。"""
        super().__init__(spacing=TOKENS.spacing_sm)
        self.ctx = ctx
        self.basis = style_dropdown(ft.Dropdown(label="依據分類", value="all", width=260,
                                                options=[ft.dropdown.Option(k, v) for k, v in BASIS_FILTERS],
                                                on_select=lambda _e: self.refresh()))
        self.selected = style_dropdown(ft.Dropdown(label="查看／編輯假設", width=360, editable=True, enable_filter=True, menu_height=360,
                                                   on_select=lambda _e: self.refresh()))
        self.status = style_dropdown(ft.Dropdown(label="查證狀態", width=300,
                                                 options=[ft.dropdown.Option(k.value, v) for k, v in LITERATURE_STATUS_LABELS.items()]))
        self.future = style_text_field(ft.TextField(label="未來驗證方法", dense=True, width=420, multiline=True, max_lines=3), dense=True)
        self.notes = style_text_field(ft.TextField(label="備註", dense=True, width=420, multiline=True, max_lines=3), dense=True)
        self.reason = style_text_field(ft.TextField(label="修改理由（必填）", dense=True, width=300), dense=True)
        self._loaded_for: str | None = None
        self.refresh(update=False)

    def refresh(self, update: bool = True) -> None:
        """重建內容。

參數：
            update: 是否立即更新畫面。

回傳：
            無。"""
        s = self.ctx.session
        book = s.assumption_book
        if not book.records:
            self.controls = [caption("本工作案例沒有工程假設資料（舊存檔或未載入文獻檔）。")]
            if update:
                safe_update(self)
            return
        state = book.consistency(s.parameter_index())
        basis = self.basis.value or "all"
        records = [r for r in book.records.values() if basis == "all" or r.basis.value == basis]
        counts: dict[str, int] = {}
        for r in book.records.values():
            counts[r.basis.value] = counts.get(r.basis.value, 0) + 1
        table = PagedTable(
            ["假設 ID", "名稱", "依據", "資料類別", "數值", "範圍（非信賴區間）", "對應參數", "與目前參數", "查證狀態"],
            [[r.assumption_id, r.name, r.basis_label, r.category_label, _value(r), _range(r), "、".join(r.parameter_ids) or "—（模型假設）",
              state[r.assumption_id], r.status_label] for r in records],
            [130, 170, 170, 90, 110, 130, 190, 220, 200], page_size=12,
            row_colors=[TOKENS.warning if r.basis in (BasisKind.EXPLORATORY, BasisKind.UNKNOWN) else None for r in records])
        self.selected.options = [ft.dropdown.Option(r.assumption_id, f"{r.assumption_id}  {r.name}"[:60]) for r in book.records.values()]
        detail = self._detail(book, state)
        self.controls = [
            caption("；".join(f"{BASIS_LABELS[BasisKind(k)]}：{v}" for k, v in sorted(counts.items()))
                    + f"；文獻 {len(book.references)} 筆。類比推估只代表相似設備；橘色為探索情境或保留未知。"),
            ft.Row([self.basis], wrap=True), table, ft.Divider(height=1), self.selected, *detail,
        ]
        if update:
            safe_update(self)

    def _detail(self, book: Any, state: dict[str, str]) -> list[ft.Control]:
        aid = self.selected.value
        record = book.records.get(aid) if aid else None
        if record is None:
            return [caption("選擇一筆假設以查看完整依據（文獻、頁碼／表號、適用條件、與本機差異、可能誤差、未來驗證方法）。")]
        if self._loaded_for != aid:
            self.status.value = record.status.value
            self.future.value = record.future_verification
            self.notes.value = record.notes
            self._loaded_for = aid
        refs = [book.references[x] for x in record.reference_ids]
        fields = [("符號／單位", f"{record.symbol} [{record.unit}]"), ("數值", _value(record)), ("合理範圍", _range(record)),
                  ("範圍依據", record.range_basis or "—"), ("依據分類", record.basis_label), ("資料類別", record.category_label),
                  ("章節／頁碼／表號", record.locator or "—"), ("適用條件", record.applicable_conditions or "—"),
                  ("工程理由", record.rationale or "—"), ("與本機條件的差異", record.condition_difference or "—"),
                  ("可能的模型誤差", record.possible_error or "—"), ("與目前參數", state[record.assumption_id])]
        lines = [ft.Row([ft.Container(text(k, weight=ft.FontWeight.W_600), width=150), ft.Text(v, selectable=True, expand=True)],
                        vertical_alignment=ft.CrossAxisAlignment.START) for k, v in fields]
        lines += [ft.Row([ft.Container(text("文獻", weight=ft.FontWeight.W_600), width=150),
                          ft.Column([ft.Text(r.citation, selectable=True) for r in refs] or [ft.Text("無（未找到可靠來源）")], expand=True)],
                         vertical_alignment=ft.CrossAxisAlignment.START)]
        can_apply = record.value is not None and len(record.parameter_ids) == 1
        return [
            ft.Column(lines, spacing=4),
            ft.Row([self.status, self.reason], wrap=True), ft.Row([self.future, self.notes], wrap=True),
            ft.Row([button("儲存假設紀錄", self._save, icon=ft.Icons.SAVE_OUTLINED),
                    button(f"把參數恢復為假設值（{_value(record)}）", self._apply, icon=ft.Icons.RESTORE, disabled=not can_apply)], wrap=True),
            caption("儲存假設紀錄只改查證狀態與文字，不影響計算結果；恢復假設值會修改參數，受影響的結果標示「參數已變更，需重新計算」。"
                    "要以其他數值做情境研究，請用下方「修改參數」。"),
        ]

    def _save(self, _e: Any) -> None:
        aid = self.selected.value or ""
        try:
            self.ctx.session.update_assumption(aid, self.reason.value or "", status=LiteratureStatus(self.status.value).value,
                                               future_verification=(self.future.value or "").strip(), notes=(self.notes.value or "").strip())
            self.reason.value = ""
            self.ctx.notify(f"已更新工程假設 {aid}（不影響計算結果）。")
        except ValueError as exc:
            self.ctx.notify(f"更新失敗：{exc}")
        self.ctx.refresh()

    def _apply(self, _e: Any) -> None:
        aid = self.selected.value or ""
        try:
            affected = self.ctx.session.apply_assumption_value(aid, self.reason.value or "")
            self.reason.value = ""
            self.ctx.notify(f"已把參數恢復為假設 {aid} 的數值。" + (f"失效：{', '.join(affected)}，需重新計算。" if affected else "沒有有效結果受影響。"))
        except ValueError as exc:
            self.ctx.notify(f"套用失敗：{exc}")
        self.ctx.refresh()
