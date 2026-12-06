"""01 系統總覽：工程案例管理、系統架構圖、執行模型、設備狀態與重要結果。"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.glossary import BUTTONS, CASE_GUIDE, OPERATION_GUIDE, VARIANT_GUIDE
from application.engineering.session import VALID, VALIDITY_LABELS

from ...theme import TOKENS, style_dropdown, style_text_field
from .context import EngineeringTab
from .presentation import STATUS_LABELS, fmt, quantity
from .explain import GlossaryBrowser, info_button
from .widgets import PagedTable, button, caption, card, kpi, text

# 設備 → (顯示名稱, 模型, 主要結果所在案例, C05 結果欄位)
EQUIPMENT = (
    ("compressor", "壓縮機", "容積效率＋等熵效率模型", "C02", "P_comp_el_w"),
    ("condenser", "冷凝器", "等溫相變 ε-NTU（水冷／氣冷）", "C02", "Q_c_hx_w"),
    ("expansion", "膨脹裝置", "等焓節流", "C02", "Tc_k"),
    ("evaporator", "蒸發器", "等溫相變 ε-NTU", "C02", "Q_e_hx_w"),
    ("cold_tank", "冰水桶", "完全混合能量平衡", "C06", "T_cold_tank_k"),
    ("pump", "冰水泵／熱水泵", "揚程與水力功率；PF 未知", "C02", "T_cw_after_pump_k"),
    ("fcu", "FCU", "表 8.1.1 指定狀態／乾盤管 ε-NTU", "C02", "Q_fcu_w"),
    ("piping", "冷媒與水側管路", "Darcy-Weisbach／均相流", "C03", None),
    ("charge", "冷媒存量", "ρ×V 分區（均相）", "C04", None),
)
CASE_TITLES = {cid: name for cid, (name, _purpose) in CASE_GUIDE.items()}  # 案例中文名稱（唯一來源：術語登錄表）


class OverviewTab(EngineeringTab):
    """系統總覽。"""

    key, title, icon = "overview", "系統總覽", ft.Icons.DASHBOARD_OUTLINED
    cases = ("C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08")

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self.new_key = style_text_field(ft.TextField(label="案例代號（小寫英數）", dense=True, width=200), dense=True)
        self.new_title = style_text_field(ft.TextField(label="案例名稱", dense=True, width=260), dense=True)
        self.load_key = style_dropdown(ft.Dropdown(label="已存檔案例", width=220))
        self.variant = "C05-WQ"

    # ------------------------------------------------------------ 案例管理
    def _save(self, _e: Any, *, as_new: bool) -> None:
        try:
            key = (self.new_key.value or "").strip() if as_new else None
            name = self.session.save(key or None, (self.new_title.value or "").strip() if as_new else None)
            self.ctx.notify(f"已存檔：{name}（輸入、修改紀錄、人工核對、結果摘要指紋）。")
        except (OSError, ValueError) as exc:
            self.ctx.notify(f"存檔失敗：{exc}")
        self.touch()

    def _load(self, _e: Any) -> None:
        try:
            if not self.load_key.value:
                raise ValueError("請選擇案例")
            ok = self.session.load(self.load_key.value)
            self.ctx.notify("已載入；結果需重新計算（重算後會與存檔時的結果摘要比對）。" if ok else "找不到此案例。")
        except (OSError, ValueError, KeyError) as exc:
            self.ctx.notify(f"載入失敗：{exc}")
        self.ctx.refresh()

    def _new(self, _e: Any) -> None:
        try:
            self.session.new_case((self.new_key.value or "").strip(), self.new_title.value or "")
            self.ctx.notify("已建立新工程案例（預設輸入，未存檔）。")
        except ValueError as exc:
            self.ctx.notify(f"建立失敗：{exc}")
        self.ctx.refresh()

    def _case_management(self) -> ft.Control:
        s = self.session
        saved = s.saved_cases()
        self.load_key.options = [ft.dropdown.Option(k) for k in saved]
        repro = s.reproduction_check() if s.saved_result_digests else {}
        repro_line = ("存檔重現比對：" + "、".join(f"{c} {v}" for c, v in repro.items())) if repro else "（此案例沒有存檔時的結果摘要可比對）"
        return card(
            "工程案例管理",
            text(f"目前案例：{s.case_title}（代號 {s.case_key}）", weight=ft.FontWeight.W_600),
            caption(f"輸入指紋 {s.fingerprint[:12]}…；參數修改 {len(s.edits)} 筆；人工核對紀錄 {len(s.manual.records)} 筆。{repro_line}"),
            ft.Row([self.new_key, self.new_title,
                    button("新建（預設輸入）", self._new, icon=ft.Icons.ADD),
                    button("存檔", lambda e: self._save(e, as_new=False), icon=ft.Icons.SAVE_OUTLINED),
                    button("另存為代號", lambda e: self._save(e, as_new=True), icon=ft.Icons.SAVE_AS_OUTLINED)], wrap=True),
            ft.Row([self.load_key, button("載入", self._load, icon=ft.Icons.FOLDER_OPEN_OUTLINED, disabled=not saved)], wrap=True),
            caption("八個分頁共用此案例；切換分頁不會遺失輸入或結果。載入或新建會切換案例，進行中的舊案例計算結果會被丟棄。"),
            icon=ft.Icons.WORK_OUTLINE)

    # ------------------------------------------------------------ 架構圖
    def _box(self, title: str, case_id: str, lines: list[str]) -> ft.Control:
        validity = self.session.case_validity(case_id)
        color = {VALID: TOKENS.success, "stale": TOKENS.error}.get(validity, TOKENS.text_muted)
        return ft.Container(
            content=ft.Column([text(title, weight=ft.FontWeight.W_600), *[caption(x) for x in lines],
                               text(f"● {case_id} {VALIDITY_LABELS[validity]}", size=TOKENS.overline, color=color)], spacing=1),
            width=150, padding=TOKENS.spacing_sm, border=ft.Border.all(2, color), border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
            bgcolor=TOKENS.surface)

    @staticmethod
    def _arrow(icon: ft.IconData = ft.Icons.ARROW_FORWARD) -> ft.Control:
        return ft.Container(ft.Icon(icon, color=TOKENS.text_muted, size=20), padding=ft.Padding.symmetric(horizontal=2))

    def _diagram(self) -> ft.Control:
        s = self.session
        res = s.case_results("C05") if s.case_validity("C05") == VALID else None
        variants = list(res) if res else []
        if variants and self.variant not in variants:
            self.variant = variants[0]
        v = (res or {}).get(self.variant, {}).get("result", {}).get("values", {}) if res else {}

        def q(key: str) -> str:
            if key not in v:
                return "—"
            shown, unit = quantity(key, v[key], 4)
            return f"{shown} {unit}"

        refrigerant = ft.Row([
            self._box("蒸發器", "C05", [f"Te {q('Te_k')}", f"Q_e {q('Q_e_cycle_w')}"]), self._arrow(),
            self._box("壓縮機", "C05", [f"P_el {q('P_comp_el_w')}", f"排氣 {q('T_discharge_k')}"]), self._arrow(),
            self._box("冷凝器", "C05", [f"Tc {q('Tc_k')}", f"Q_c {q('Q_c_cycle_w')}"]), self._arrow(),
            self._box("膨脹裝置", "C05", ["等焓節流", f"ṁ {q('m_r_kg_s')}"]),
        ], wrap=True, spacing=2)
        water = ft.Row([
            self._box("FCU", "C05", [f"Q {q('Q_fcu_w')}", f"出風 {q('T_fcu_air_out_k')}"]), self._arrow(ft.Icons.SYNC_ALT),
            self._box("冰水桶＋冰水泵", "C05", [f"桶溫 {q('T_cold_tank_k')}", f"淨熱 {q('cold_tank_net_w')}"]), self._arrow(ft.Icons.SYNC_ALT),
            self._box("蒸發器水側", "C05", [f"進 {q('T_evap_water_in_k')}", f"出 {q('T_evap_water_out_k')}"]),
            ft.Container(width=24),
            self._box("冷凝器二次側", "C05", [f"進 {q('T_cond_in_k')}", f"出 {q('T_cond_out_k')}"]), self._arrow(ft.Icons.SYNC_ALT),
            self._box("熱水桶／室外空氣", "C05", [f"淨熱 {q('hot_tank_net_w')}"]),
        ], wrap=True, spacing=2)
        options = [ft.dropdown.Option(k) for k in variants]
        picker = style_dropdown(ft.Dropdown(label="運轉點", value=self.variant if variants else None, width=160, options=options,
                                            on_select=self._on_variant, disabled=not variants))
        return card("系統架構圖（R410A 雙效熱泵）", ft.Row([picker, caption("數值取自 C05 共同運轉點有效結果；框線顏色表示結果狀態。")], wrap=True),
                    text("冷媒迴路", weight=ft.FontWeight.W_600), refrigerant, text("冰水／熱水迴路", weight=ft.FontWeight.W_600), water,
                    icon=ft.Icons.ACCOUNT_TREE_OUTLINED)

    def _on_variant(self, e: Any) -> None:
        self.variant = e.control.value
        self.touch()

    # ------------------------------------------------------------ 執行與狀態
    def _run_card(self) -> ft.Control:
        s = self.session
        rows, colors = [], []
        for cid in s.cases:
            o = s.outcomes.get(cid)
            validity = s.case_validity(cid)
            rows.append([cid, CASE_TITLES.get(cid, ""), VALIDITY_LABELS[validity],
                         STATUS_LABELS.get(o.status, o.status) if o is not None else "—", str(len(o.trace.steps)) if o else "—",
                         str(len(o.warnings)) if o else "—", f"{o.elapsed_s:.2f} s" if o else "—", (o.error or "") if o else ""])
            colors.append(TOKENS.error if (o is not None and o.status == "failed") else (TOKENS.warning if validity == "stale" else None))
        plan = s.plan()
        return card("執行模型", ft.Row([
            button(BUTTONS["run_all"], lambda _e: self.ctx.request_run(None), icon=ft.Icons.PLAY_ARROW_ROUNDED, primary=True,
                   disabled=s.running or not plan),
            button(BUTTONS["force_all"], lambda _e: self.ctx.request_run(tuple(s.cases), force=True), icon=ft.Icons.REPLAY,
                   disabled=s.running)], wrap=True),
            caption(f"需計算：{', '.join(plan) if plan else '無（全部有效）'}。修改參數後只重算受影響的案例與其下游。"),
            PagedTable(["案例", "內容", "結果狀態", "模型狀態", "演算步驟", "警示", "執行時間", "錯誤"], rows,
                       [45, 150, 170, 80, 70, 50, 80, 300], row_colors=colors),
            icon=ft.Icons.PLAY_CIRCLE_OUTLINE)

    def _equipment(self) -> ft.Control:
        s = self.session
        rows = []
        for _key, name, model, cid, _field in EQUIPMENT:
            o = s.outcomes.get(cid)
            warn = [w for w in (o.warnings if o else [])][:1]
            rows.append([name, model, cid, VALIDITY_LABELS[s.case_validity(cid)], STATUS_LABELS.get(o.status, "—") if o else "—",
                         warn[0] if warn else "—"])
        return card("設備狀態", PagedTable(["設備", "模型", "案例", "結果狀態", "模型狀態", "代表警示"], rows, [120, 220, 45, 170, 80, 380]),
                    icon=ft.Icons.PRECISION_MANUFACTURING_OUTLINED)

    def _key_results(self) -> ft.Control:
        s = self.session
        tiles: list[ft.Control] = []
        c01 = s.case_results("C01") if s.case_validity("C01") == VALID else None
        if c01 and "C01-D" in c01:
            sm = c01["C01-D"]["summary"]
            tiles.append(kpi("C01-D 循環 COP（冷）", fmt(sm["cop_cycle_cooling"], 4), "—", note="指定設計點（模型 A）"))
            tiles.append(kpi("C01-D 冷凍能力", *quantity("refrigeration_capacity_w", sm["refrigeration_capacity_w"], 4)))
        c05 = s.case_results("C05") if s.case_validity("C05") == VALID else None
        if c05 and "C05-WQ" in c05:
            res05 = c05["C05-WQ"]["result"]
            cops = {c["boundary"]: c for c in res05["cops"]}
            scope = "；超出模型適用範圍（探索情境）" if res05.get("applicability") == "outside" else ""
            for b in ("主機", "系統"):
                c = cops.get(b)
                if c:
                    note = "邊界完整（非實測）" if c["status"] == "complete" else "部分邊界（含未知項未計）"
                    if b == "系統":
                        note += "；分子僅乾盤管顯熱"
                    tiles.append(kpi(f"C05-WQ {b} COP", fmt(c["value"], 4), "—", note=note + scope))
        c04 = s.case_results("C04") if s.case_validity("C04") == VALID else None
        if c04:
            demo = c04["inventory_complete_demo"]
            complete = demo.get("status") == "complete"
            tiles.append(kpi("C04 示範存量" + ("（全部容積已知）" if complete else "（已知小計）"), fmt(demo["known_subtotal_kg"], 4), "kg",
                             note=("簡化迴路條件式估算（示範容積），不是整台充填量" if complete else "部分結果：已知小計不是全系統總量")))
        if s.verification:
            from application.engineering.verification import matrix_summary

            m = matrix_summary(s.verification)
            tiles.append(kpi("驗證矩陣通過", f"{m['pass']}/{m['total']}", "列", note=f"未通過 {m['fail']}、待驗證 {m['pending']}"))
        warn = sorted({w for c in s.cases if (o := s.valid_outcome(c)) for w in o.warnings})
        return card("重要結果總覽", ft.Row(tiles, wrap=True) if tiles else caption("尚無有效結果；請先計算。"),
                    caption(f"有效結果中的警示 {len(warn)} 則（詳見各分頁）。"), icon=ft.Icons.INSIGHTS)

    # ------------------------------------------------------------ 說明與導覽
    def _status_panel(self) -> ft.Control:
        """模型狀態：結果有效性、數值求解、物理適用性、人工驗證、實機驗證分開列出（不把有效結果數當成物理驗證）。"""
        rows = self.session.interpretation_bundle()["status"]
        return card("模型狀態（分開判讀）", *[ft.Row([ft.Container(text(k, weight=ft.FontWeight.W_600), width=110),
                                              ft.Container(caption(v), expand=True)]) for k, v in rows],
                    caption("「有效結果 8/8」只代表八個案例都已依目前參數算完，不等於工程物理驗證，也不等於實機驗證。"),
                    icon=ft.Icons.RULE)

    def _case_guide(self) -> ft.Control:
        """案例說明（保留原始 ID，加中文名稱與用途；C05 四個變體）。"""
        rows = [[cid, name, purpose] for cid, (name, purpose) in CASE_GUIDE.items()]
        rows += [[vid, name, purpose] for vid, (name, purpose) in VARIANT_GUIDE.items()]
        return card("案例說明", PagedTable(["案例", "中文名稱", "用途"], rows, [70, 150, 640], page_size=20),
                    ft.Row([caption("準穩態與整體穩態的差別"), info_button(self.ctx, "QUASI"), info_button(self.ctx, "STEADY")], spacing=2),
                    icon=ft.Icons.LIST_ALT)

    def _operation_guide(self) -> ft.Control:
        """操作導引（按鈕名稱與實際按鈕一致）。"""
        rows = [[f"{i + 1}. {step}", how] for i, (step, how) in enumerate(OPERATION_GUIDE)]
        return card("操作導引", PagedTable(["步驟", "怎麼做"], rows, [130, 730], page_size=20), icon=ft.Icons.MAP_OUTLINED)

    def _glossary(self) -> ft.Control:
        return card("工程術語表", caption("每個術語含物理意義、用途、增減影響、常見誤解；完整工程模式另含公式、適用條件、合理範圍與文獻。"),
                    GlossaryBrowser(self.ctx), icon=ft.Icons.MENU_BOOK_OUTLINED)

    def render(self) -> list[ft.Control]:
        if self.full:
            return [self._case_management(), self._run_card(), self._status_panel(), self._key_results(), self._diagram(),
                    self._equipment(), self._case_guide(), self._glossary()]
        return [self._run_card(), self._status_panel(), self._key_results(), self._diagram(), self._case_guide(),
                self._operation_guide(), self._glossary(), self._equipment(), self._case_management()]
