"""試算表單：新值與理由、輸入即時預覽、暫時試算、正式套用、恢復與撤銷。

暫時試算在輸入副本上計算（:mod:`application.engineering.exploration`），不改正式案例；
正式套用才寫入參數（理由必填），並依相依關係重算讀取此參數的案例。
"""

from __future__ import annotations

from domain.number_format import display_number

from typing import Any

import flet as ft

from application.engineering import exploration
from application.engineering.glossary import BUTTONS, terms_for_parameter
from application.engineering.param_tools import change_preview, check_new_value, dependents, impact, limits

from ...theme import TOKENS, chip_button_style, style_text_field
from .explain import info_button
from .presentation import SOURCE_LABELS, fmt, is_absolute_temperature, to_display, to_display_value, to_si
from .whatif_results import trial_controls
from .whatif_rows import parse_number
from .widgets import button, caption, card, safe_update, text

REASON_CHIPS = ("情境試算", "依新資料更新", "敏感度檢查")


class FormMixin:
    """``WhatIfTab`` 的表單與套用流程。"""

    # ------------------------------------------------------------ 表單
    def _form_card(self) -> ft.Control:
        """目前參數的表單。"""
        p = self._find(self.selected) if self.selected else None
        if p is None:
            return card("2 改數值", caption("請先在清單選一個參數。"))
        pid = str(p["parameter_id"])
        disp, unit = to_display(p)
        suffix = f" {unit}" if unit else ""
        self.preview = ft.Column(spacing=2)
        self.preview.controls = self._preview_lines(p)
        value = style_text_field(ft.TextField(label=f"新值（{unit}）" if unit else "新值（無因次）", value=self.draft_value, dense=True,
                                              disabled=self.draft_unknown, on_change=self._on_value), dense=True)
        unknown_box = ft.Checkbox(label="改為未知（不補值）", value=self.draft_unknown, on_change=self._on_unknown)
        reason = style_text_field(ft.TextField(label="修改理由（正式套用必填）", value=self.draft_reason, dense=True,
                                               on_change=self._on_reason), dense=True)
        reason_chips = ft.Row([ft.Button(content=r, style=chip_button_style(False), on_click=lambda _e, r=r: self._fill_reason(r))
                               for r in REASON_CHIPS], wrap=True, spacing=TOKENS.spacing_xs)
        busy = self.session.busy_kind
        trial_row = ft.Row([button("暫時試算（不改案例）", self._trial, icon=ft.Icons.SCIENCE_OUTLINED, primary=True,
                                   disabled=bool(busy))], wrap=True)
        if busy == "trial":
            trial_row.controls += [ft.ProgressRing(width=16, height=16, stroke_width=2), caption("計算中，可按頁首「取消」")]
        formal = ft.Row([button(BUTTONS["apply_run"], lambda _e: self._confirm(True), icon=ft.Icons.PLAY_ARROW_ROUNDED),
                         button(BUTTONS["apply_param"], lambda _e: self._confirm(False), icon=ft.Icons.EDIT_NOTE)], wrap=True)
        original = self.session.original_parameter(pid) or p
        original_disp, _unit = to_display(original)
        restore = ft.Row([button("清除草稿", self._clear_draft, icon=ft.Icons.BACKSPACE_OUTLINED),
                          button("恢復專案原值…", self._restore_original, icon=ft.Icons.RESTORE,
                                 disabled=original.get("si_value") == p.get("si_value")),
                          button("撤銷最近的正式修改…", lambda _e: self.ctx.flow.undo(), icon=ft.Icons.UNDO,
                                 disabled=self.session.undoable_edit() is None)], wrap=True)
        feedback = text(self.feedback, size=TOKENS.caption, color=TOKENS.success if self.feedback_ok else TOKENS.error) \
            if self.feedback else caption("")
        return card("2 改數值", text(str(p.get("name") or pid), weight=ft.FontWeight.W_600),
                    caption(f"參數 ID：{pid}｜符號：{p.get('symbol') or '—'}"),
                    caption(f"目前值：{fmt(disp)}{suffix if disp is not None else ''}｜專案原值："
                            f"{fmt(original_disp)}{suffix if original_disp is not None else ''}"),
                    caption(f"來源：{SOURCE_LABELS.get(p['source_type'], p['source_type'])}｜{p.get('source_locator') or '未記錄'}"),
                    *self._range_lines(p), value, unknown_box, self.preview, trial_row,
                    caption("暫時試算不需理由，不會改案例、基準、人工紀錄、存檔或報告。"),
                    ft.Divider(height=1), reason, reason_chips, formal, feedback,
                    caption("正式套用後來源改為 E 研究假設，保留原值與理由。"
                            + ("絕對溫度以 °C 輸入，儲存為 K。" if is_absolute_temperature(p) else "")),
                    restore, *self._explain(pid))

    def _range_lines(self, p: dict[str, Any]) -> list[ft.Control]:
        """物理限制與研究建議範圍（顯示單位）。"""
        hard, research = limits(self.session, str(p["parameter_id"]))
        _disp, unit = to_display(p)
        suffix = f" {unit}" if unit else ""

        def span(r: Any) -> str:
            low, high = to_display_value(p, r.low), to_display_value(p, r.high)
            return f"{'—' if low is None else fmt(low)}–{'—' if high is None else fmt(high)}{suffix}"

        out = [caption(f"物理限制（超出會拒絕）：{span(hard)}")] if hard is not None else []
        out += [caption(f"研究建議範圍（不是安全界線）：{span(r)}（{r.basis}）") for r in research]
        return out or [caption("沒有登錄的範圍。")]

    def _preview_lines(self, p: dict[str, Any]) -> list[ft.Control]:
        """輸入中的差值、百分比、範圍提醒與影響案例。"""
        pid = str(p["parameter_id"])
        s = self.session
        new: float | None = None
        out: list[ft.Control] = []
        raw = self.draft_value.strip()
        if self.draft_unknown or raw:
            try:
                new = None if self.draft_unknown else to_si(p, parse_number(raw))
                warnings = check_new_value(s, pid, new)
            except ValueError as exc:
                return [caption(f"無法使用這個值：{exc}", color=TOKENS.error)]
            disp, unit = to_display(p)
            shown = "未知" if new is None else fmt(to_display_value(p, new))
            diff, rel, note = change_preview(p.get("si_value"), new, temperature=is_absolute_temperature(p))
            line = f"目前 {fmt(disp)} → 新值 {shown}{' ' + unit if unit else ''}"
            if diff is not None:
                line += f"；差值 {display_number(diff, '+.4g')}{' K' if is_absolute_temperature(p) else (' ' + unit if unit else '')}"
            line += f"（{rel:+.2f} %）" if rel is not None else (f"（{note}）" if note else "")
            out.append(caption(line))
            out += [caption(w, color=TOKENS.warning) for w in warnings]
        affected, _need = impact(s, pid, new if (self.draft_unknown or raw) else p.get("si_value"))
        out.append(caption(f"正式套用會使這些有效結果失效：{', '.join(affected) if affected else '（目前沒有）'}"))
        return out

    def _on_value(self, e: Any) -> None:
        """輸入中：只更新預覽，不重建表單、不計算模型。"""
        self.draft_value = e.control.value
        p = self._find(self.selected or "")
        if p is not None:
            self.preview.controls = self._preview_lines(p)
            safe_update(self.preview)
        self._refresh_trial()
        self.ctx.draft_changed()

    def _refresh_trial(self) -> None:
        """輸入改變後讓試算卡標示它已不是目前輸入的結果（不重建表單）。"""
        if self.trial_box is not None:
            self.trial_box.controls = trial_controls(self)
            safe_update(self.trial_box)

    def _on_reason(self, e: Any) -> None:
        self.draft_reason = e.control.value
        self.ctx.draft_changed()

    def _on_unknown(self, e: Any) -> None:
        self.draft_unknown = bool(e.control.value)
        self.touch()

    def _fill_reason(self, reason: str) -> None:
        self.draft_reason = reason
        self.touch()

    def _explain(self, pid: str) -> list[ft.Control]:
        """參數的用途與增減影響（取自術語登錄表；未連結術語時明確說明）。"""
        terms = terms_for_parameter(pid)
        if not terms:
            return [caption("術語表尚未連結此參數的用途說明；請參考出處與工程假設紀錄。")]
        out: list[ft.Control] = []
        for t in terms[:3]:
            out.append(ft.Row([text(f"{t.title}：{t.purpose}", size=TOKENS.caption), info_button(self.ctx, t.term_id)],
                              spacing=2, wrap=True))
            if t.increase:
                out.append(caption(f"　數值變大：{t.increase}"))
            if t.decrease:
                out.append(caption(f"　數值變小：{t.decrease}"))
        return out

    # ------------------------------------------------------------ 輸入
    def _input_value(self) -> tuple[dict[str, Any], float | None]:
        """(參數, 新的 SI 值)；輸入不合法時引發 ValueError。"""
        self._sync_workspace()
        param = self._find(self.selected) if self.selected else None
        if param is None:
            raise ValueError("請先選一個參數")
        raw = self.draft_value.strip()
        if not self.draft_unknown and raw == "":
            raise ValueError("請輸入新值；要改為未知請勾選「改為未知（不補值）」")
        return param, None if self.draft_unknown else to_si(param, parse_number(raw))

    def _report(self, message: str, *, ok: bool) -> None:
        """顯示回饋（表單內與訊息列）並重建本分頁。"""
        self.feedback, self.feedback_ok = message, ok
        self.ctx.notify(message)
        self.touch()

    # ------------------------------------------------------------ 暫時試算
    def _trial(self, _e: Any = None) -> None:
        """送出暫時試算（背景執行；不改正式資料）。"""
        s = self.session
        try:
            param, value = self._input_value()
            pid = str(param["parameter_id"])
            plan = exploration.prepare(s, pid, (value,), "trial")
        except (ValueError, RuntimeError) as exc:
            self._report(f"無法試算：{exc}", ok=False)
            return
        self.section = "compare"

        def done(outcome: Any) -> None:
            usable = s.release_aux(plan.job)
            if plan.job.workspace_id != s.workspace_id:
                return  # 案例已切換：舊工作的結果與訊息都不呈現在新案例
            if outcome.error is not None:
                self.ctx.alert(f"暫時試算失敗：{type(outcome.error).__name__}: {outcome.error}。正式案例沒有改變；請調整數值後再試。")
                self._report("暫時試算失敗。", ok=False)
            elif not usable:
                self._report("暫時試算已取消或案例已切換，結果丟棄。", ok=False)
            else:
                self.trials[pid] = outcome.value
                self._report("暫時試算完成（未保存）。", ok=True)

        self._report("暫時試算計算中…", ok=True)
        try:
            self.ctx.runner.submit(lambda: exploration.execute_trial(s, plan), done)
        except Exception as exc:  # noqa: BLE001 - 無法送出時要釋放計算槽
            s.release_aux(plan.job)
            self._report(f"無法送出暫時試算：{exc}", ok=False)

    # ------------------------------------------------------------ 正式套用
    def _confirm(self, run: bool) -> None:
        """套用前列出參數、新值、理由與影響案例。"""
        try:
            param, value = self._input_value()
            check_new_value(self.session, str(param["parameter_id"]), value)
            if not self.draft_reason.strip():
                raise ValueError("修改參數必須填寫理由。")
        except ValueError as exc:
            self._report(f"修改失敗：{exc}", ok=False)
            return
        _disp, unit = to_display(param)
        shown = "未知" if value is None else f"{fmt(to_display_value(param, value))}{' ' + unit if unit else ''}"
        affected, _need = impact(self.session, str(param["parameter_id"]), value)
        self.ctx.flow.show("正式套用參數修改？",
                           [text(f"{param.get('name') or param['parameter_id']}（{param['parameter_id']}）→ {shown}"),
                            caption(f"理由：{self.draft_reason.strip()}"),
                            caption(f"會失效的有效結果：{', '.join(affected) if affected else '（目前沒有）'}"),
                            caption("套用後會依相依關係重算受影響的案例。" if run else "只套用，不重算。")],
                           [("套用", lambda: self._apply(run=run)), ("取消", None)])

    def _apply_only(self, _e: Any = None) -> None:
        self._apply(run=False)

    def _apply_run(self, _e: Any = None) -> None:
        self._apply(run=True)

    def _apply(self, *, run: bool) -> None:
        """寫入正式參數；失敗時就地顯示原因。

參數：
            run: 是否接著重算受影響的案例。

回傳：
            無。"""
        try:
            param, value = self._input_value()
            pid = str(param["parameter_id"])
            self.session.set_parameter(pid, value, self.draft_reason)
        except ValueError as exc:
            self._report(f"修改失敗：{exc}", ok=False)
            return
        disp, unit = to_display(self._find(pid) or param)
        shown = "未知" if disp is None else f"{fmt(disp)}{' ' + unit if unit else ''}"
        self.drafts.pop(pid, None)
        self.trials.pop(pid, None)
        self._after_change(pid, f"已套用 {pid} → {shown}（來源改為研究假設）。", run=run)

    def _after_change(self, pid: str, head: str, *, run: bool) -> None:
        """依相依關係找出需要重算的案例；回饋只描述實際發生的事。"""
        s = self.session
        targets = [c for c in dependents(s, pid) if s.case_validity(c) != "valid"]
        names = "、".join(targets)
        untouched = "C05 不需重算。" if "C05" not in targets and s.case_validity("C05") == "valid" else ""
        if not targets:
            self._report(f"{head}沒有有效結果受影響。{untouched}", ok=True)
            return
        if not run:
            self._report(f"{head}失效：{names}，可用頁首按鈕計算。{untouched}", ok=True)
            return
        self._report(head, ok=True)
        state = self.ctx.request_run(tuple(targets))
        tail = {"started": f"已送出重算 {names}。", "valid": "不需重算。",
                "busy": f"目前有計算進行中，尚未重算 {names}；完成後請按頁首按鈕。",
                "failed": f"無法送出背景計算，尚未重算 {names}。"}.get(state, "")
        self._report(head + tail + untouched, ok=state != "failed")

    # ------------------------------------------------------------ 恢復
    def _clear_draft(self, _e: Any = None) -> None:
        self.drafts.pop(self.selected or "", None)
        self.feedback = ""
        self.touch()

    def _restore_original(self, _e: Any = None) -> None:
        """恢復專案原值（沿用理由欄；需確認）。"""
        pid = self.selected or ""
        if not self.draft_reason.strip():
            self._report("恢復原值前請先填寫理由。", ok=False)
            return

        def restore() -> None:
            try:
                self.session.restore_original(pid, self.draft_reason)
            except ValueError as exc:
                self._report(str(exc), ok=False)
                return
            self.drafts.pop(pid, None)
            self.trials.pop(pid, None)
            self._after_change(pid, f"已把 {pid} 恢復為專案原值。", run=False)

        self.ctx.flow.show("恢復專案原值？", [text(f"{pid} 會回到專案預設值；這是一筆正式修改，會留下紀錄。")],
                           [("恢復", restore), ("取消", None)])
