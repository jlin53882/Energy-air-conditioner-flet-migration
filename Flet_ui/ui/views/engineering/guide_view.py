"""07 計算驗證：核心人工驗算指南（12 主題；組裝在 application.engineering.manual_guide，此處只呈現與收集人工輸入）。"""

from __future__ import annotations

from datetime import date
from typing import Any

import flet as ft

from application.engineering.glossary import BUTTONS
from application.engineering.manual_guide import overview
from application.engineering.verification import MANUAL_STATES

from ...theme import TOKENS, style_dropdown, style_text_field
from .explain import info_button
from .presentation import fmt
from .widgets import PagedTable, button, caption, card, text

PROGRESS_LABELS = {"checked": "人工已核對", "questioned": "有疑義", "unchecked": "未核對"}


class GuidePanel:
    """人工驗算指南的狀態（展開哪個主題、人工輸入欄位）；與驗證矩陣共用同一份人工核對紀錄。"""

    def __init__(self, ctx: Any, on_changed: Any) -> None:
        """建立。

參數：
            ctx: 分頁共用環境。
            on_changed: 重建分頁。

回傳：
            無。"""
        self.ctx = ctx
        self.on_changed = on_changed
        self.topic_id: str | None = None
        self.row_key: str | None = None
        self.f_result = style_text_field(ft.TextField(label="人工計算結果（數值）", dense=True, width=170), dense=True)
        self.f_unit = style_text_field(ft.TextField(label="單位（同本列）", dense=True, width=110, read_only=True), dense=True)
        self.f_source = style_text_field(ft.TextField(label="資料來源（物性表、型錄、量測…）", dense=True, width=240), dense=True)
        self.f_method = style_text_field(ft.TextField(label="計算方式（計算機、試算表…）", dense=True, width=200), dense=True)
        self.f_status = style_dropdown(ft.Dropdown(label="核對結論", value=MANUAL_STATES[0], width=150,
                                                   options=[ft.dropdown.Option(x) for x in MANUAL_STATES]))
        self.f_reviewer = style_text_field(ft.TextField(label="核對者", dense=True, width=120), dense=True)
        self.f_comment = style_text_field(ft.TextField(label="結論說明", dense=True, width=220), dense=True)
        self.f_notes = style_text_field(ft.TextField(label="備註", dense=True, width=220), dense=True)

    def _open(self, tid: str) -> None:
        self.topic_id = None if self.topic_id == tid else tid
        self.row_key = None
        self.on_changed()

    def _choose_row(self, key: str | None, comparisons: list[dict[str, Any]] | None = None) -> None:
        self.row_key = key
        chosen = next((c for c in comparisons or [] if _key(c) == key), None)
        if chosen is not None:  # 載入既有紀錄（避免覆寫時遺失已填的值）；沒有紀錄時欄位留空，不代填
            st = self.ctx.session.manual_status(chosen["row"])
            fresh = not st.get("stale")
            mr = st.get("manual_result") if fresh else None
            self.f_result.value = "" if mr is None else f"{mr:.10g}"
            self.f_unit.value = chosen["unit"]
            self.f_source.value = (st.get("data_source") or "") if fresh else ""
            self.f_method.value = (st.get("method") or "") if fresh else ""
            self.f_status.value = st.get("status") if st.get("status") in MANUAL_STATES else MANUAL_STATES[0]
            self.f_reviewer.value = (st.get("reviewer") or "") if fresh else ""
            self.f_comment.value = (st.get("comment") or "") if fresh else ""
            self.f_notes.value = (st.get("notes") or "") if fresh else ""
        self.on_changed()

    def _save(self, comparisons: list[dict[str, Any]]) -> None:
        chosen = next((c for c in comparisons if _key(c) == self.row_key), None)
        if chosen is None:
            self.ctx.notify("請先選擇要核對的項目。")
            return
        raw = (self.f_result.value or "").strip()
        try:
            value = float(raw) if raw else None
        except ValueError:
            self.ctx.notify("人工計算結果必須是數值（可留空）。")
            return
        try:
            self.ctx.session.set_manual_check(chosen["row"], self.f_status.value or MANUAL_STATES[0], self.f_reviewer.value or "",
                                              date.today().isoformat(), self.f_method.value or "", self.f_comment.value or "",
                                              manual_result=value, unit=chosen["unit"], data_source=self.f_source.value or "",
                                              notes=self.f_notes.value or "")
            self.ctx.notify("已記錄人工驗算（與驗證矩陣共用紀錄；到「系統總覽」存檔即保存）。")
        except ValueError as exc:
            self.ctx.notify(f"無法記錄：{exc}")
        self.on_changed()

    def controls(self) -> list[ft.Control]:
        """指南總覽與展開的主題。

回傳：
            控制項清單。"""
        topics = self.ctx.session.manual_guide()
        ov = overview(topics)
        head = card("核心人工驗算指南",
                    text(f"共 {ov['total']} 個主題；本次有數值 {ov['available']} 個。人工已核對 {ov['checked']}、"
                         f"有疑義 {ov['questioned']}、未核對 {ov['unchecked']}。"),
                    caption("每個主題依序列出：A 目的、B 已知量、C 求解目標、D 公式與條件、E 計算步驟、F 人工步驟、"
                            "G 模型／參考值／人工值比較、H 結果代表什麼、I 延伸閱讀。數值全部取自本次計算結果。"),
                    caption("「參考值」是程式以獨立實作重算的值，不是人工結果；人工結果只由您填寫，系統不代填。只閱讀不等於已驗證。"),
                    icon=ft.Icons.SCHOOL_OUTLINED)
        rows = []
        for t in topics:
            status = PROGRESS_LABELS[t.progress] if t.available else "需重新計算"
            rows.append(ft.Row([ft.Container(text(f"{t.topic.topic_id} {t.topic.title}"), width=330),
                                ft.Container(caption(status, color=TOKENS.warning if t.progress == "questioned" or not t.available else None),
                                             width=110),
                                ft.Container(caption("、".join(t.topic.cases)), width=120),
                                button("收合" if self.topic_id == t.topic.topic_id else "展開",
                                       lambda _e, tid=t.topic.topic_id: self._open(tid), icon=ft.Icons.UNFOLD_MORE)],
                               vertical_alignment=ft.CrossAxisAlignment.CENTER))
        out: list[ft.Control] = [head, card("主題清單", *rows, icon=ft.Icons.LIST_ALT)]
        chosen = next((t for t in topics if t.topic.topic_id == self.topic_id), None)
        if chosen is not None:
            out.append(self._detail(chosen))
        return out

    def _detail(self, t: Any) -> ft.Control:
        tp = t.topic
        if not t.available:
            return card(f"{tp.topic_id} {tp.title}", caption(t.reason), icon=ft.Icons.INFO_OUTLINE)
        sec: list[ft.Control] = [
            caption(f"對應案例：{'、'.join(tp.cases)}；驗證列：{'、'.join(sorted({r.verification_id for r in t.rows}))}"),
            _h("A. 目的"), text(tp.purpose),
            _h("B. 已知量（數值為 SI 單位，取自本次結果）"),
            PagedTable(["名稱", "數值", "來源", "假設"], [[k["name"], k["value"], k["source"], k["assumption"]] for k in t.knowns],
                       [160, 160, 260, 420], page_size=12),
            _h("C. 求解目標"), text(tp.target),
            _h("D. 公式與條件"), text(f"{'、'.join(tp.formula_ids)}（Formula Registry；公式詳細見「公式目錄與變形」）"), caption(tp.conditions),
            _h("E. 計算步驟"), *[caption(f"{i}. {s}") for i, s in enumerate(t.step_lines(), 1)],
            _h("F. 人工步驟"), *[caption(f"{i}. {s}") for i, s in enumerate(tp.manual, 1)],
            _h("G. 模型值、參考值與人工值比較"),
            PagedTable(["項目", "單位", "模型值", "參考值（程式重算）", "人工值", "模型 vs 參考", "人工 vs 模型", "容許誤差", "程式比對", "人工核對"],
                       [[f"{c['verification_id']} {c['case_id']} {c['item']}", c["unit"], fmt(c["model"], 7), fmt(c["reference"], 7),
                         fmt(c["manual"], 7) if c["manual"] is not None else "尚未填寫", fmt(c["model_ref_rel"], 3),
                         fmt(c["manual_model_rel"], 3), c["tolerance"], c["auto_conclusion"], c["manual_status"]] for c in t.comparisons],
                       [300, 60, 110, 120, 100, 90, 90, 130, 160, 140], page_size=10,
                       on_select=lambda i: self._choose_row(_key(t.comparisons[i]), t.comparisons)),
            caption("點選上表一列後，在下方填寫人工驗算結果；誤差由系統以您填寫的值計算。"),
            self._form(t.comparisons),
            _h("H. 結果代表什麼"), text(tp.meaning),
            _h("I. 延伸閱讀"), ft.Row([info_button(self.ctx, tid) for tid in tp.terms], wrap=True),
            *[caption(x) for x in t.further_reading()],
        ]
        return card(f"{tp.topic_id} {tp.title}", *sec, icon=ft.Icons.MENU_BOOK)

    def _form(self, comparisons: list[dict[str, Any]]) -> ft.Control:
        chosen = next((c for c in comparisons if _key(c) == self.row_key), None)
        if chosen is None:
            return caption("尚未選擇要核對的項目。")
        return ft.Column([
            text(f"人工驗算：{chosen['verification_id']} {chosen['case_id']} {chosen['item']}（模型值 {fmt(chosen['model'], 7)} {chosen['unit']}）"),
            ft.Row([self.f_result, self.f_unit, self.f_source, self.f_method], wrap=True),
            ft.Row([self.f_status, self.f_reviewer, self.f_comment, self.f_notes,
                    button(BUTTONS["record_check"], lambda _e: self._save(comparisons), icon=ft.Icons.TASK_ALT,
                           disabled=not self.ctx.session.row_valid(chosen["row"]))], wrap=True),
            caption("紀錄綁定此列結果的依賴指紋、公式與模型版本；參數變更後舊紀錄保留但標示過期，需重新核對。"),
        ], spacing=4)


def _key(c: dict[str, Any]) -> str:
    return f"{c['verification_id']}|{c['case_id']}|{c['item']}"


def _h(title: str) -> ft.Control:
    return text(title, weight=ft.FontWeight.W_600)
