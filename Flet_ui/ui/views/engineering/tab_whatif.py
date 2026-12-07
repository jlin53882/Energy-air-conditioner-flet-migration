"""試算：選參數、改數值（必填理由）、套用並重算 C05，並在同一畫面看修改前後差異。

三欄：左「選參數」、中「改數值」、右「看差異」。修改經 :meth:`EngineeringSession.set_parameter`（來源改為研究假設，
保留原值與理由）；差異只讀比較結果，待重算的列「修改後」顯示待重算，不顯示舊值。
"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.glossary import BUTTONS, terms_for_parameter

from ...theme import TOKENS, chip_button_style, style_dropdown, style_text_field
from .comparison_view import baseline_bar, status_line
from .context import EngineeringTab
from .explain import info_button
from .parameter_table import GROUPS
from .presentation import SOURCE_LABELS, fmt, is_absolute_temperature, to_display, to_display_value, to_si
from .whatif_rows import DIFF_NOTE, diff_rows, limit_reasons, parse_number
from .widgets import PagedTable, button, caption, card, chips, text

REASON_CHIPS = ("情境試算", "依新資料更新", "敏感度檢查")
WIDTHS = (330, 290, 430)  # 三欄寬度（含 16px 間距約 1082px，1440 視窗的可用寬度約 1115px 可並排）


def _column(width: int, title: str, *controls: ft.Control) -> ft.Container:
    """固定寬度的欄（自動換行的 Row 內不放 expand 子控制項）。

參數：
    width: 欄寬。
    title: 卡片標題。
    controls: 內容。

回傳：
    ft.Container。"""
    return ft.Container(card(title, *controls), width=width)


class WhatIfTab(EngineeringTab):
    """參數試算。"""

    key, title, icon = "whatif", "試算", ft.Icons.CALCULATE_OUTLINED
    cases = ("C05",)

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self.query = ""
        self.group = "all"
        self.selected: str | None = None
        self.variant = "C05-WQ"
        self.draft_value = ""
        self.draft_unknown = False  # 改為未知必須明確勾選，空白新值不會被當成未知
        self.draft_reason = ""
        self.feedback = ""
        self.feedback_ok = True
        self.workspace_id = self.session.workspace_id  # 選取與草稿所屬的工程案例

    # ------------------------------------------------------------ 分頁狀態
    def _sync_workspace(self) -> None:
        """工程案例已切換（新建／載入）時清除選取、草稿與回饋，避免套用到另一個案例。

回傳：
            無。"""
        if self.workspace_id == self.session.workspace_id:
            return
        self.workspace_id = self.session.workspace_id
        self.selected = None
        self.draft_value = self.draft_reason = self.feedback = ""
        self.draft_unknown = False

    def select_parameter(self, pid: str) -> None:
        """選取參數並清空輸入與回饋（只標記改變；畫面由呼叫端切換分頁時重建）。

參數：
            pid: 參數 ID。

回傳：
            無。"""
        self._sync_workspace()
        self.selected = pid
        self.draft_value = self.draft_reason = self.feedback = ""
        self.draft_unknown = False
        self.local_version += 1

    def _pick(self, pid: str) -> None:
        """左側點選一列。

參數：
            pid: 參數 ID。

回傳：
            無。"""
        self.select_parameter(pid)
        self.touch()

    def _on_group(self, value: str) -> None:
        """分類下拉。

參數：
            value: 分類鍵。

回傳：
            無。"""
        self.group = value
        self.touch()

    def _set_draft(self, attr: str, value: str | None) -> None:
        """記住輸入中的文字（不重建畫面，避免輸入時失去焦點）。

參數：
            attr: 屬性名稱。
            value: 文字。

回傳：
            無。"""
        setattr(self, attr, value or "")

    def _set_variant(self, variant: str) -> None:
        """切換變體。

參數：
            variant: 變體 ID。

回傳：
            無。"""
        self.variant = variant
        self.touch()

    def _params(self) -> list[dict[str, Any]]:
        """全部參數（同一參數 ID 只列一次）。

回傳：
            清單。"""
        seen: set[str] = set()
        out: list[dict[str, Any]] = []
        for p in self.session.all_parameters():
            if p["parameter_id"] not in seen:
                seen.add(p["parameter_id"])
                out.append(p)
        return out

    def _find(self, pid: str) -> dict[str, Any] | None:
        """依 ID 取參數。

參數：
            pid: 參數 ID。

回傳：
            參數欄位或 None。"""
        return next((p for p in self._params() if p["parameter_id"] == pid), None)

    # ------------------------------------------------------------ 畫面
    def render(self) -> list[ft.Control]:
        self._sync_workspace()
        s = self.session
        cmp = s.comparison()
        cols = ft.Row([self._left(self._params()), self._middle(), self._right(cmp)], wrap=True, spacing=TOKENS.spacing_md,
                      vertical_alignment=ft.CrossAxisAlignment.START)
        return [cols]

    def _left(self, params: list[dict[str, Any]]) -> ft.Container:
        """左欄：搜尋（ID 與名稱）、分類、參數表。

參數：
            params: 全部參數。

回傳：
            ft.Container。"""
        q = self.query.strip().lower()
        shown = [p for p in params
                 if (not q or q in p["parameter_id"].lower() or q in str(p.get("name", "")).lower())
                 and (self.group == "all" or self.group.lower() in p["parameter_id"].lower())]
        rows, pids = [], []
        for p in shown:
            disp, unit = to_display(p)
            value = fmt(disp) + (f" {unit}" if disp is not None and unit else "")
            name = str(p.get("name") or p["parameter_id"])
            rows.append([("▶ " if p["parameter_id"] == self.selected else "") + name, value,
                         SOURCE_LABELS.get(p["source_type"], p["source_type"])])
            pids.append(p["parameter_id"])
        search = style_text_field(ft.TextField(label="搜尋名稱或 ID", hint_text="例如：效率、過熱度", value=self.query, dense=True, width=210,
                                               on_change=lambda e: self._set_draft("query", e.control.value),
                                               on_submit=lambda _e: self.touch()), dense=True)
        table = PagedTable(["名稱", "目前值", "來源"], rows, [120, 75, 75], page_size=12, on_select=lambda i: self._pick(pids[i]),
                           row_colors=[TOKENS.warning if p.get("si_value") is None else None for p in shown])
        group = style_dropdown(ft.Dropdown(label="分類", value=self.group, width=260, menu_height=360,
                                           options=[ft.dropdown.Option(k, v) for k, v in GROUPS],
                                           on_select=lambda e: self._on_group(e.control.value)))
        unknown = sum(1 for p in shown if p.get("si_value") is None)
        search_row = ft.Row([search, ft.IconButton(ft.Icons.SEARCH, tooltip="搜尋", on_click=lambda _e: self.touch())], spacing=TOKENS.spacing_xs)
        return _column(WIDTHS[0], "1 選參數", search_row, group,
                       caption(f"共 {len(shown)} 個參數；未知 {unknown} 個（橘色）。"), table,
                       caption("參數 ID、出處與驗證狀態在「設備參數」表內。"))

    def _middle(self) -> ft.Container:
        """中欄：新值、理由、影響預覽、套用按鈕與回饋。

回傳：
            ft.Container。"""
        p = self._find(self.selected) if self.selected else None
        if p is None:
            return _column(WIDTHS[1], "2 改數值", caption("請先在左側選一個參數。"))
        pid = str(p["parameter_id"])
        disp, unit = to_display(p)
        suffix = f" {unit}" if unit else ""
        lo, hi = p.get("lower"), p.get("upper")
        info: list[ft.Control] = [caption(f"原值：{fmt(disp)}{suffix}" if disp is not None else "原值：未知（未知參數不補值）")]
        if lo is not None or hi is not None:  # 範圍只在有依據時顯示
            info.append(caption(f"範圍：{fmt(to_display_value(p, lo))}–{fmt(to_display_value(p, hi))}{suffix}"))
        value = style_text_field(ft.TextField(label=f"新值（{unit}）" if unit else "新值", value=self.draft_value, dense=True, width=240,
                                              disabled=self.draft_unknown,
                                              on_change=lambda e: self._set_draft("draft_value", e.control.value)), dense=True)
        unknown_box = ft.Checkbox(label="改為未知（不補值）", value=self.draft_unknown, on_change=self._on_unknown)
        reason = style_text_field(ft.TextField(label="修改理由（必填）", value=self.draft_reason, dense=True, width=240,
                                               on_change=lambda e: self._set_draft("draft_reason", e.control.value)), dense=True)
        reason_chips = ft.Row([ft.Button(content=r, style=chip_button_style(False), on_click=lambda _e, r=r: self._fill_reason(r))
                               for r in REASON_CHIPS], wrap=True, spacing=TOKENS.spacing_xs)
        feedback = text(self.feedback, size=TOKENS.caption, color=TOKENS.success if self.feedback_ok else TOKENS.error) \
            if self.feedback else caption("")
        buttons = ft.Row([button(BUTTONS["apply_run"], self._apply_run, icon=ft.Icons.PLAY_ARROW_ROUNDED, primary=True,
                                 disabled=self.session.running),
                          button(BUTTONS["apply_param"], self._apply_only, icon=ft.Icons.EDIT_NOTE)], wrap=True)
        notes = [caption("新值以目前單位輸入；絕對溫度以 °C 輸入，儲存為 K。" if is_absolute_temperature(p) else (f"新值以 {unit} 輸入。" if unit else "此參數無單位（無因次）。")),
                 caption("修改後來源改為 E 研究假設，保留原值與理由；只改這一個參數。")]
        return _column(WIDTHS[1], "2 改數值", text(str(p.get("name") or pid), weight=ft.FontWeight.W_600),
                       caption(f"參數 ID：{pid}"), *info, value, unknown_box, reason, reason_chips, self._preview(pid), buttons, feedback,
                       *notes, *self._explain(pid))

    def _right(self, cmp: Any) -> ft.Container:
        """右欄：變體、比較狀態、基準、差異表、限制原因與完整比較入口。

參數：
            cmp: Comparison。

回傳：
            ft.Container。"""
        variants = [v["variant_id"] for v in self.session.cases.get("C05", {}).get("variants", [])] or [self.variant]
        rows = diff_rows(cmp, self.variant)
        body: list[ft.Control] = [chips([(v, v) for v in variants], self.variant, self._set_variant)]
        if cmp.status != "no_baseline":  # 尚無基準時只留 baseline_bar 的一則說明，不重複
            body.append(status_line(cmp))
        body.append(baseline_bar(self.ctx, self.touch))
        if rows:
            body.append(PagedTable(["項目", "基準", "修改後", "變化", "比較是否成立"], rows, [118, 52, 52, 58, 68], page_size=12))
        elif cmp.status != "no_baseline":
            body.append(caption("目前沒有可比較的摘要列。"))
        reasons = limit_reasons(cmp, self.variant)
        if reasons:
            body.append(caption("比較限制（條件式或受限的列）："))
            body.extend(caption(f"・{r}") for r in reasons)
        body += [caption(DIFF_NOTE),
                 button(BUTTONS["compare_full"], lambda _e: self.ctx.open_section("analysis", "compare"), icon=ft.Icons.ARTICLE_OUTLINED)]
        return _column(WIDTHS[2], "3 看差異", *body)

    # ------------------------------------------------------------ 說明與預覽
    def _preview(self, pid: str) -> ft.Control:
        """套用前預覽會失效的有效結果（與 session.affected_by 一致）。

參數：
            pid: 參數 ID。

回傳：
            控制項。"""
        s = self.session
        hit = s.affected_by(pid, presence_change=False)
        extra = [c for c in s.affected_by(pid) if c not in hit]  # 只讀取「是否已知」的案例
        msg = f"修改 {pid} 的數值會使下列有效結果失效：{', '.join(hit) if hit else '（目前沒有依賴此參數數值的有效結果）'}"
        if extra:
            msg += f"；若改為未知（或由未知改為已知）另使 {', '.join(extra)} 失效"
        return caption(msg)

    def _explain(self, pid: str) -> list[ft.Control]:
        """參數的用途與增減影響（取自術語登錄表；未連結術語時明確說明）。

參數：
            pid: 參數 ID。

回傳：
            控制項清單。"""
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

    # ------------------------------------------------------------ 套用
    def _fill_reason(self, reason: str) -> None:
        """常用理由膠囊：填入理由欄。

參數：
            reason: 理由文字。

回傳：
            無。"""
        self.draft_reason = reason
        self.touch()

    def _on_unknown(self, e: Any) -> None:
        """勾選「改為未知」：停用新值欄。

參數：
            e: 事件。

回傳：
            無。"""
        self.draft_unknown = bool(e.control.value)
        self.touch()

    def _apply_only(self, _e: Any) -> None:
        """只套用（不重算）。"""
        self._apply(run=False)

    def _apply_run(self, _e: Any) -> None:
        """套用並重算 C05（其餘案例維持失效，由導覽列按鈕計算）。"""
        self._apply(run=True)

    def _apply(self, *, run: bool) -> None:
        """套用修改；失敗時就地顯示原因。

參數：
            run: 成功後是否只重算 C05。

回傳：
            無。"""
        self._sync_workspace()
        pid = self.selected or ""
        try:
            param = self._find(pid) if pid else None
            if param is None:
                raise ValueError("請先在左側選一個參數")
            raw = self.draft_value.strip()
            if not self.draft_unknown and raw == "":
                raise ValueError("請輸入新值；要改為未知請勾選「改為未知（不補值）」")
            value = None if self.draft_unknown else parse_number(raw)
            affected = self.session.set_parameter(pid, to_si(param, value), self.draft_reason)
        except ValueError as exc:
            self._report(f"修改失敗：{exc}", ok=False)
            return
        disp, unit = to_display(self._find(pid) or param)
        shown = "未知" if disp is None else f"{fmt(disp)}{' ' + unit if unit else ''}"
        self.draft_reason = self.draft_value = ""
        self.draft_unknown = False
        base = f"已套用 {pid} → {shown}（來源改為研究假設）。"
        self._report(base + self._followup(affected, None), ok=True)
        if run:  # 只要求 C05；敏感度（C07）等維持失效，由使用者按導覽列計算
            state = self.ctx.request_run(("C05",))
            self._report(base + self._followup(affected, state), ok=state != "failed")

    @staticmethod
    def _followup(affected: list[str], state: str | None) -> str:
        """套用後的說明：依計算請求的實際結果描述 C05，其餘失效案例照列。

參數：
            affected: 因本次修改而失效的案例。
            state: request_run 的結果（"started"／"valid"／"busy"／"failed"）；None 表示未要求重算。

回傳：
            字串。"""
        head = {"started": "已送出重算 C05。", "valid": "C05 不需重算。",
                "busy": "目前有計算進行中，尚未重算 C05；完成後請按導覽列右側按鈕。",
                "failed": "無法送出背景計算，尚未重算 C05。"}.get(state or "", "")
        pending = [c for c in affected if not (state == "started" and c == "C05")]
        if pending:
            label = "其他失效案例" if state in ("started", "valid") else "失效"
            return head + f"{label}：{', '.join(pending)}，可用導覽列右側按鈕計算。"
        return head + ("" if affected else "沒有有效結果受影響。")

    def _report(self, message: str, *, ok: bool) -> None:
        """顯示回饋（按鈕下方與訊息列）並重建本分頁。

參數：
            message: 內容。
            ok: 是否成功。

回傳：
            無。"""
        self.feedback, self.feedback_ok = message, ok
        self.ctx.notify(message)
        self.touch()
