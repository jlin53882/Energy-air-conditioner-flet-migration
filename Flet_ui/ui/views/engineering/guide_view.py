"""07 計算驗證：核心人工驗算指南（12 主題）。主題清單，以及步驟式工作區（1 已知條件、2 公式與計算方法、3 人工計算、4 結果比對）。

組裝在 application.engineering.manual_guide，此處只管狀態、導覽與人工輸入。人工值只由使用者填寫，系統不代填模型值或參考值。
欄位變更即寫入草稿（隨案例存檔，但不算已核對）；只有按「記錄」才寫入人工核對紀錄（與驗證矩陣共用）。步驟內容在 guide_steps。
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any

import flet as ft

from application.engineering.catalog import formula_rows
from application.engineering.verification import MANUAL_STATES, ManualCheckBook

from ...theme import TOKENS, style_dropdown, style_text_field
from . import guide_steps as S
from .search_box import SearchBox
from .widgets import button, caption, card, chips, safe_update, text

STEPS = (("1", "1 已知條件"), ("2", "2 公式與計算方法"), ("3", "3 人工計算"), ("4", "4 結果比對"))
FILTERS = (("all", "全部"), ("checked", "已核對"), ("questioned", "有疑義"), ("unchecked", "未核對"), ("stale", "過期"))


class GuidePanel:
    """人工驗算指南的狀態（主題、步驟、驗證列、獨立驗算模式、表單）；與驗證矩陣共用同一份人工核對紀錄。"""

    def __init__(self, ctx: Any, on_changed: Any) -> None:
        """建立。

參數：
            ctx: 分頁共用環境。
            on_changed: 重建分頁。

回傳：
            無。"""
        self.ctx, self.on_changed = ctx, on_changed
        self.topic_id: str | None = None
        self.step = 1
        self.row_key: str | None = None
        self.row_by_topic: dict[str, str] = {}
        self.last: tuple[str, int] | None = None  # 繼續上次位置
        self.reveal = False  # 獨立驗算模式預設隱藏參考答案
        self.filter = "all"
        self.has_draft = self.draft_stale = False
        self._loaded: tuple[int, int] | None = None  # 表單載入時的 (結果版本, 人工紀錄版本)
        self._formulas: dict[str, dict[str, Any]] | None = None
        self._list_box: ft.Column | None = None
        self.search = SearchBox("搜尋主題（編號、名稱、案例、說明）", lambda _q: self._refresh_list())
        self.f_result = self._field("人工計算結果（數值）", 170)
        self.f_unit = style_text_field(ft.TextField(label="單位（同本列，唯讀）", dense=True, width=150, read_only=True), dense=True)
        self.f_source = self._field("資料來源（物性表、型錄、量測…）", 240)
        self.f_method = self._field("計算方式（計算機、試算表…）", 220)
        self.f_reviewer = self._field("核對者", 140)
        self.f_notes = self._field("備註", 240)
        self.f_comment = self._field("結論說明", 420)
        self.f_status = style_dropdown(ft.Dropdown(label="核對結論", value=MANUAL_STATES[0], width=180,
                                                   on_select=lambda _e: self._on_field(),
                                                   options=[ft.dropdown.Option(x) for x in MANUAL_STATES]))

    def _field(self, label: str, width: int) -> ft.TextField:
        """文字欄位（任何變更即寫入草稿）。"""
        return style_text_field(ft.TextField(label=label, dense=True, width=width, on_change=lambda _e: self._on_field()), dense=True)

    # ------------------------------------------------------------ 資料與狀態
    def _topics(self) -> list[Any]:
        """主題組裝結果（session 快取）。"""
        return self.ctx.session.manual_guide()

    def _find(self, topics: list[Any]) -> Any | None:
        """目前展開的主題（沒有則 None）。"""
        return next((t for t in topics if t.topic.topic_id == self.topic_id), None)

    def _chosen(self, t: Any | None) -> dict[str, Any] | None:
        """目前選取的驗證列比較資料（主題不可用時為 None）。"""
        if t is None or not t.available:
            return None
        return next((c for c in t.comparisons if S.key_of(c) == self.row_key), None)

    def _status(self, t: Any) -> str:
        """主題狀態：過期（結果失效或有過期紀錄）優先，其次為有疑義、已核對、未核對。"""
        if not t.available or any(c["stale"] for c in t.comparisons):
            return "stale"
        return t.progress

    def _formula_map(self) -> dict[str, dict[str, Any]]:
        """公式目錄（依 ID；只組一次）。"""
        if self._formulas is None:
            self._formulas = {r["formula_id"]: r for r in formula_rows()}
        return self._formulas

    # ------------------------------------------------------------ 導覽
    def _remember(self) -> None:
        """記住目前位置（繼續上次位置用）。"""
        if self.topic_id is not None:
            self.last = (self.topic_id, self.step)

    def open_topic(self, tid: str) -> None:
        """展開主題（從步驟 1 開始；回到此主題上次選過的驗證列並載入草稿或既有紀錄）。"""
        self.topic_id, self.step = tid, 1
        self.row_key = self.row_by_topic.get(tid)
        self._sync_form()
        self._remember()
        self.on_changed()

    def back_to_list(self) -> None:
        """回到主題清單。"""
        self.topic_id = None
        self.on_changed()

    def goto_step(self, n: int) -> None:
        """前往步驟（限制在 1–4）。"""
        self.step = min(max(1, int(n)), 4)
        self._remember()
        self.on_changed()

    def step_next(self) -> None:
        """下一步。"""
        self.goto_step(self.step + 1)

    def step_prev(self) -> None:
        """上一步。"""
        self.goto_step(self.step - 1)

    def continue_last(self) -> None:
        """回到上次的主題與步驟。"""
        if self.last is None:
            return
        self.topic_id, self.step = self.last
        self.row_key = self.row_by_topic.get(self.topic_id)
        self._sync_form()
        self.on_changed()

    def select_row(self, key: str) -> None:
        """選取驗證列：載入草稿（優先）或未過期的既有紀錄；沒有則留空，不代填。"""
        self.row_key = key
        if self.topic_id is not None:
            self.row_by_topic[self.topic_id] = key
        self._sync_form()
        self._remember()
        self.on_changed()

    def set_reveal(self, on: bool) -> None:
        """顯示或隱藏參考答案（獨立驗算模式）。"""
        self.reveal = bool(on)
        self.on_changed()

    def set_filter(self, value: str) -> None:
        """設定清單的狀態篩選（FILTERS 的值）。"""
        self.filter = value
        self.on_changed()

    # ------------------------------------------------------------ 表單與草稿
    def _sync_form(self) -> None:
        """依目前主題與列載入表單：草稿優先，其次未過期的既有紀錄；沒有選取列時清空。"""
        c = self._chosen(self._find(self._topics()))
        self._loaded = (self.ctx.session.result_version, self.ctx.session.manual_version)
        if c is None:
            self._fill(None, {})
            self.has_draft = self.draft_stale = False
            return
        s, row = self.ctx.session, c["row"]
        draft = s.manual_draft(row)
        self.has_draft, self.draft_stale = draft is not None, bool(draft and draft["stale"])
        if draft is not None:
            src: dict[str, Any] = draft
        else:
            st = s.manual_status(row)  # 過期紀錄不帶入（舊值只在舊紀錄說明中顯示）
            src = st if ManualCheckBook.key(row) in s.manual.records and not st["stale"] else {}
        self._fill(row, src)

    def _fill(self, row: Any | None, src: Any) -> None:
        """把草稿（字串）或紀錄放入表單欄位；缺的欄位留空。"""
        mr = src.get("manual_result")
        # 輸入欄位：之後會再讀回成數值，保留可解析的寫法（不經顯示用的格式函式）
        self.f_result.value = mr if isinstance(mr, str) else ("" if mr is None else f"{mr:.10g}")
        self.f_status.value = src.get("status") if src.get("status") in MANUAL_STATES else MANUAL_STATES[0]
        self.f_reviewer.value = str(src.get("reviewer") or "")
        self.f_method.value = str(src.get("method") or "")
        self.f_source.value = str(src.get("data_source") or "")
        self.f_comment.value = str(src.get("comment") or "")
        self.f_notes.value = str(src.get("notes") or "")
        self.f_unit.value = row.unit if row is not None else ""

    def _on_field(self) -> None:
        """欄位變更：寫入草稿（原始字串；不是人工核對紀錄，不重建畫面以免打斷輸入）。"""
        c = self._chosen(self._find(self._topics()))
        if c is None:
            return
        s, row = self.ctx.session, c["row"]
        s.set_manual_draft(row, manual_result=self.f_result.value or "", status=self.f_status.value or "",
                           reviewer=self.f_reviewer.value or "", method=self.f_method.value or "",
                           data_source=self.f_source.value or "", comment=self.f_comment.value or "", notes=self.f_notes.value or "")
        draft = s.manual_draft(row)
        self.has_draft, self.draft_stale = draft is not None, bool(draft and draft["stale"])
        self.ctx.draft_changed()

    def _revalidate(self) -> None:
        """重繪前對齊目前資料：沒有草稿而結果或紀錄已變更時重新載入表單；有草稿時保留輸入並更新過期狀態。"""
        c = self._chosen(self._find(self._topics()))
        if c is None:
            return
        s = self.ctx.session
        draft = s.manual_draft(c["row"])
        if draft is None and self._loaded != (s.result_version, s.manual_version):
            self._sync_form()
        else:
            self.has_draft, self.draft_stale = draft is not None, bool(draft and draft["stale"])

    def confirm_draft(self) -> None:
        """確認過期草稿已依目前結果重新核對（之後才能記錄）。"""
        c = self._chosen(self._find(self._topics()))
        if c is None:
            return
        self.ctx.session.confirm_manual_draft(c["row"])
        self.draft_stale = False
        self.on_changed()

    def record(self, next_row: bool = False) -> None:
        """按下「記錄」：以使用者輸入寫入人工核對（不代填模型值或參考值）；成功後清除此列草稿。

參數：
            next_row: True 為記錄後前往下一項（回到步驟 3）。

回傳：
            無。"""
        s, t = self.ctx.session, self._find(self._topics())
        c = self._chosen(t)
        if c is None:
            self.ctx.notify("請先選擇要核對的驗證列。")
            return
        if s.manual_draft(c["row"]) is None and self._loaded != (s.result_version, s.manual_version):
            self._sync_form()
            self.ctx.notify("這一列的結果或核對紀錄已在別處改變：表單已重新載入，請確認後再記錄。")
            self.on_changed()
            return
        raw = (self.f_result.value or "").strip()
        try:
            value = float(raw) if raw else None
        except ValueError:
            self.ctx.notify("人工計算結果必須是數值（可留空）。")
            return
        row = c["row"]
        draft = s.manual_draft(row)
        if draft is not None and draft["stale"]:
            self.ctx.notify("草稿建立後結果或核對紀錄已改變：請先確認已依目前結果重新核對。")
            return
        try:
            s.set_manual_check(row, self.f_status.value or MANUAL_STATES[0], self.f_reviewer.value or "", date.today().isoformat(),
                               self.f_method.value or "", self.f_comment.value or "", manual_result=value, unit=row.unit,
                               data_source=self.f_source.value or "", notes=self.f_notes.value or "")
        except ValueError as exc:
            self.ctx.notify(f"無法記錄：{exc}")
            return
        s.clear_manual_draft(row)
        self.ctx.notify("已記錄人工驗算（與驗證矩陣共用紀錄；按頁首「存檔」或 Ctrl+S 寫入檔案）。")
        cs = t.comparisons
        idx = next(i for i, x in enumerate(cs) if S.key_of(x) == self.row_key)
        if next_row and idx + 1 < len(cs):
            self.step = 3
            self.select_row(S.key_of(cs[idx + 1]))
            return
        if next_row:
            self.ctx.notify("已是本主題最後一項。")
        self._sync_form()
        self.on_changed()

    # ------------------------------------------------------------ 畫面
    def controls(self) -> list[ft.Control]:
        """指南總覽與展開的主題。

回傳：
            控制項清單。"""
        topics = self._topics()
        t = self._find(topics)
        if t is not None:
            self._revalidate()
            return [self._workspace(t)]
        self.topic_id = None
        n = Counter(self._status(x) for x in topics)
        head = card("核心人工驗算指南",
                    text(f"共 {len(topics)} 個主題；本次有數值 {sum(1 for x in topics if x.available)} 個。"),
                    caption(f"已核對 {n['checked']}、有疑義 {n['questioned']}、未核對 {n['unchecked']}、過期 {n['stale']}"
                            "（過期含結果失效需重新計算）。"),
                    caption("每個主題依序為：1 已知條件、2 公式與計算方法、3 人工計算、4 結果比對。「參考值」是程式以獨立實作重算的值，"
                            "不是人工結果；人工結果只由您填寫，系統不代填。只閱讀不等於已驗證。"),
                    icon=ft.Icons.SCHOOL_OUTLINED)
        self._list_box = ft.Column(self._list_items(topics), spacing=TOKENS.spacing_xs)
        last = f"（{self.last[0]} 步驟 {self.last[1]}）" if self.last else ""
        return [head, card("主題清單", chips(FILTERS, self.filter, self.set_filter), self.search.field,
                           button("繼續上次位置" + last, lambda _e: self.continue_last(), icon=ft.Icons.HISTORY,
                                  disabled=self.last is None), self._list_box, icon=ft.Icons.LIST_ALT)]

    def _refresh_list(self) -> None:
        """只更新清單區（搜尋輸入時使用，不重建整個分頁）。"""
        if self._list_box is None:
            return
        self._list_box.controls = self._list_items(self._topics())
        safe_update(self._list_box)

    def _list_items(self, topics: list[Any]) -> list[ft.Control]:
        """符合篩選與搜尋條件的主題列。"""
        q = self.search.applied.strip().lower()
        out: list[ft.Control] = []
        for t in topics:
            tp, status = t.topic, self._status(t)
            hay = f"{tp.topic_id} {tp.title} {' '.join(tp.cases)} {tp.purpose}".lower()
            if (self.filter != "all" and status != self.filter) or (q and q not in hay):
                continue
            out.append(S.topic_item(tp, status, str(len(t.comparisons)) if t.available else "—", self.open_topic))
        return out or [caption("沒有符合條件的主題。")]

    def _workspace(self, t: Any) -> ft.Control:
        """展開的主題：步驟列、上一步／下一步、獨立驗算切換與目前步驟內容。"""
        tp, status = t.topic, self._status(t)
        top = ft.Row([button("返回主題清單", lambda _e: self.back_to_list(), icon=ft.Icons.ARROW_BACK),
                      caption(S.STATUS_TEXT[status], TOKENS.warning if status == "stale" else None)], wrap=True)
        if not t.available:  # 結果失效：記錄按鈕停用，但舊紀錄仍可查看
            off = ft.Row([button("記錄", lambda _e: None, icon=ft.Icons.TASK_ALT, disabled=True),
                          button("記錄並前往下一項", lambda _e: None, icon=ft.Icons.SKIP_NEXT, disabled=True)], wrap=True)
            return card(f"{tp.topic_id} {tp.title}", top, caption(t.reason, TOKENS.warning), *S.old_notes(self, tp), off,
                        icon=ft.Icons.MENU_BOOK)
        c = self._chosen(t)
        reveal_bar = ft.Row([caption("參考答案已顯示（模型值與參考值可見，不代表已核對）。" if self.reveal else
                                     "獨立驗算模式：模型值與參考值已隱藏，請先自行計算並填寫人工值。"),
                             button("隱藏參考答案" if self.reveal else "顯示參考答案", lambda _e: self.set_reveal(not self.reveal),
                                    icon=ft.Icons.VISIBILITY_OFF if self.reveal else ft.Icons.VISIBILITY)], wrap=True)
        nav = ft.Row([button("上一步", lambda _e: self.step_prev(), icon=ft.Icons.NAVIGATE_BEFORE, disabled=self.step <= 1),
                      button("下一步", lambda _e: self.step_next(), icon=ft.Icons.NAVIGATE_NEXT, disabled=self.step >= 4)], wrap=True)
        body: list[ft.Control] = [ft.Column(self._step_body(t, c), spacing=TOKENS.spacing_xs)]
        if self.ctx.session.display_mode == "full":
            body.append(S.full_card(self.ctx, t, self.reveal))
        return card(f"{tp.topic_id} {tp.title}", top, reveal_bar,
                    chips(STEPS, str(self.step), lambda v: self.goto_step(int(v))), nav, *body, icon=ft.Icons.MENU_BOOK)

    def _step_body(self, t: Any, c: dict[str, Any] | None) -> list[ft.Control]:
        """目前步驟的內容。"""
        if self.step == 1:
            return S.step_known(t)
        if self.step == 2:
            return S.step_formula(t, self._formula_map(), self.reveal, self.ctx.session)
        if self.step == 3:
            return S.manual_step(self, t, c)
        return S.compare_step(self, t, c, can_record=c is not None and self.ctx.session.row_valid(c["row"]))
