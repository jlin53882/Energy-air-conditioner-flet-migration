"""系統總覽（區「總覽」）：首屏依序為案例／情境、模型適用性與資料完整性、核心 KPI、系統流程示意、下一步操作；其餘資訊預設收合。"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.glossary import BUTTONS, VARIANT_GUIDE
from application.engineering.session import VALID

from ...theme import TOKENS, style_dropdown
from .collapsible import collapsible_card
from .context import EngineeringTab
from . import overview_sections
from .overview_flow import flow_diagram
from .presentation import fmt, quantity, quantity_rows
from .widgets import PagedTable, button, caption, card, kpi, kv_table, panel, text

DETAIL_KEYS = ["Te_k", "Tc_k", "m_r_kg_s", "pressure_ratio", "T_discharge_k", "eta_v", "T_cold_tank_k"]


def _join(*parts: str) -> str:
    """以分號連接非空字串。

參數：
    parts: 字串。

回傳：
    字串。"""
    return "；".join(p for p in parts if p)


class OverviewTab(EngineeringTab):
    """系統總覽。"""

    key, title, icon = "overview", "系統總覽", ft.Icons.DASHBOARD_OUTLINED
    cases = ("C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08")

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self.variant = "C05-WQ"

    def _variant_name(self) -> str:
        """目前運轉情境的中文名稱。

回傳：
            字串。"""
        return VARIANT_GUIDE.get(self.variant, (self.variant, ""))[0]

    def _on_variant(self, e: Any) -> None:
        self.variant = e.control.value
        self.touch()

    # ------------------------------------------------------------ 案例管理（一律經由 ctx.flow）
    def _case_management(self) -> list[ft.Control]:
        """工程案例管理（收合區塊內容；新建、載入、儲存、另存由案例流程處理）。

回傳：
            控制項清單。"""
        s = self.session
        flow = self.ctx.flow
        saved = s.saved_cases()
        repro = s.reproduction_check() if s.saved_result_digests else {}
        repro_line = ("存檔重現比對：" + "、".join(f"{c} {v}" for c, v in repro.items())) if repro else "（此案例沒有存檔時的結果摘要可比對）"
        return [
            text(f"目前案例：{s.case_title}（代號 {s.case_key}）", weight=ft.FontWeight.W_600),
            caption(f"輸入指紋 {s.fingerprint[:12]}…；參數修改 {len(s.edits)} 筆；人工核對紀錄 {len(s.manual.records)} 筆。{repro_line}"),
            ft.Row([button("新建（預設輸入）", lambda _e: flow.new_case(), icon=ft.Icons.ADD),
                    button(BUTTONS["save"], lambda _e: flow.save(), icon=ft.Icons.SAVE_OUTLINED),
                    button(BUTTONS["save_as"], lambda _e: flow.save_as(), icon=ft.Icons.SAVE_AS_OUTLINED),
                    button("載入…", lambda _e: flow.load_case(), icon=ft.Icons.FOLDER_OPEN_OUTLINED, disabled=not saved)], wrap=True),
            caption("所有分頁共用此案例；切換分頁不會遺失輸入或結果。載入或新建會切換案例，進行中的舊案例計算結果會被丟棄。"),
        ]

    # ------------------------------------------------------------ 結果優先：案例／情境
    def _c05(self) -> tuple[dict[str, Any] | None, list[str]]:
        """C05 有效結果與運轉情境清單（目前情境不存在時改選第一個）。

回傳：
            (C05 結果或 None, 情境清單)。"""
        s = self.session
        res = s.case_results("C05") if s.case_validity("C05") == VALID else None
        variants = list(res) if res else []
        if variants and self.variant not in variants:
            self.variant = variants[0]
        return res, variants

    def _warnings(self) -> list[str]:
        """有效結果中的警示（去除重複）。

回傳：
            清單。"""
        s = self.session
        return sorted({w for c in s.cases if (o := s.valid_outcome(c)) for w in o.warnings})

    def _header(self, variants: list[str]) -> ft.Control:
        """步驟 1：運轉情境下拉（僅本頁）、計算進度與警示數（案例名稱在頁首）。

參數：
            variants: 可選的運轉情境。

回傳：
            控制項。"""
        s = self.session
        valid = sum(1 for c in s.cases if s.case_validity(c) == VALID)
        picker = style_dropdown(ft.Dropdown(label="運轉情境（僅本頁）", value=self.variant if variants else None, width=220,
                                            options=[ft.dropdown.Option(k) for k in variants], on_select=self._on_variant,
                                            disabled=not variants))
        return ft.Row([picker, text(f"已計算 {valid}/{len(s.cases)}・警示 {len(self._warnings())} 則", weight=ft.FontWeight.W_600)],
                      wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=TOKENS.spacing_md)

    # ------------------------------------------------------------ 步驟 2：模型適用性與資料完整性（基礎模式也可見）
    def _limits(self, res: dict[str, Any] | None) -> list[str]:
        """這份結果的重要限制（依目前結果與固定的模型範圍說明）。

參數：
            res: C05 有效結果或 None。

回傳：
            清單。"""
        items: list[str] = []
        if res and self.variant in res:
            r = res[self.variant]["result"]
            if r.get("applicability") == "outside":
                items.append("超出乾盤管適用範圍（探索情境，結果不可作為設計依據）")
            if any(c.get("status") != "complete" for c in r.get("cops", [])):
                items.append("部分 COP：含未知項未計，未以 0 填補；各 COP 的邊界見下方 KPI")
        items.append("管路壓降未耦合進冷媒循環（C03 獨立計算，見「管路設計」）")
        items.append("非實機驗證：理論模型計算結果，靠近實機量測前不可直接採用")
        return items

    def _detail(self, res: dict[str, Any] | None) -> list[ft.Control]:
        """詳細壓力、溫度、質量流率與殘差（收合區塊內容）。

參數：
            res: C05 有效結果或 None。

回傳：
            控制項清單。"""
        if not res or self.variant not in res:
            return [caption("尚無有效結果；詳細數值待計算。")]
        r = res[self.variant]["result"]
        residuals = [[k, fmt(v, 4), "W", fmt(r.get("acceptance_w"), 4)] for k, v in r.get("residuals_w", {}).items()]
        return [kv_table(quantity_rows(r.get("values", {}), DETAIL_KEYS)),
                PagedTable(["殘差方程", "殘差", "單位", "驗收門檻 W"], residuals, [180, 140, 60, 120])]

    def _applicability(self, res: dict[str, Any] | None) -> ft.Control:
        """模型適用性與資料完整性：限制與人工驗證狀態直接顯示（寬版並排，讓 KPI 留在首屏）。

參數：
            res: C05 有效結果或 None。

回傳：
            控制項。"""
        rows = self.session.interpretation_bundle()["status"]
        limits = ft.Row([text(f"⚠ {x}", size=TOKENS.caption, color=TOKENS.warning) for x in self._limits(res)],
                        wrap=True, spacing=TOKENS.spacing_md, run_spacing=2)
        status = ft.Row([caption(f"{k}：{v}") for k, v in rows if k in ("資料完整性", "人工驗證")],
                        wrap=True, spacing=TOKENS.spacing_md, run_spacing=2)
        return panel("模型適用性與資料完整性", limits, status)

    def _status_folds(self, res: dict[str, Any] | None) -> list[ft.Control]:
        """完整狀態列與詳細數值（預設收合，排在 KPI 之後）。

參數：
            res: C05 有效結果或 None。

回傳：
            控制項清單。"""
        states = [ft.Row([ft.Container(text(k, weight=ft.FontWeight.W_600), width=110), ft.Container(caption(v), expand=True)])
                  for k, v in self.session.interpretation_bundle()["status"]]
        return [self._fold("states", "完整狀態（計算、有效性、求解、適用性、資料、人工、實機）", *states,
                           caption("「有效結果 8/8」只代表八個案例都已依目前參數算完，不等於工程物理驗證，也不等於實機驗證。"),
                           icon=ft.Icons.CHECKLIST),
                self._fold("detail", "詳細壓力、溫度、質量流率與殘差", *self._detail(res), icon=ft.Icons.TUNE)]

    # ------------------------------------------------------------ 步驟 3：核心 KPI（各 COP 分開；未知不補 0）
    @staticmethod
    def _value_kpi(label: str, values: dict[str, Any], key: str, source: str, scope: str) -> ft.Control:
        """非 COP 的 KPI（缺項顯示未知）。

參數：
            label: 中文名稱＋符號。
            values: C05 結果數值。
            key: 結果欄位。
            source: 來源說明。
            scope: 超出適用範圍標籤（空字串 = 無）。

回傳：
            控制項。"""
        if values.get(key) is None:
            return kpi(label, "未知", note=source, tag=_join("未知（結果未提供此項）", scope))
        shown, unit = quantity(key, values[key], 4)
        return kpi(label, shown, unit, note=source, tag=scope)

    @staticmethod
    def _cop_kpi(label: str, cop: dict[str, Any] | None, source: str, scope: str, note: str = "") -> ft.Control:
        """COP 的 KPI：依邊界標示完整、部分、無法定義或未計算；未知不顯示 0。

參數：
            label: 中文名稱＋符號。
            cop: COP 結果或 None（該邊界未計算）。
            source: 來源說明。
            scope: 超出適用範圍標籤。
            note: 額外附註。

回傳：
            控制項。"""
        note = _join(source, note)
        if cop is None:
            return kpi(label, "未知", note=note, tag="無法定義（此邊界未計算）")
        value = cop.get("value")
        if value is None:
            return kpi(label, "未知", note=note, tag=_join("無法定義（缺少必要項，不以 0 填補）", scope))
        tag = "邊界完整（非實測）" if cop.get("status") == "complete" else "部分邊界（含未知項未計）"
        return kpi(label, fmt(value, 4), "—", note=note, tag=_join(tag, scope))

    def _hero(self, res: dict[str, Any] | None) -> ft.Control:
        """所選運轉情境的 KPI：冷凍能力、冷凝排熱、壓縮機電功率、主機 COP、系統 COP（雙效 COP 只在結果有此邊界時）。

參數：
            res: C05 有效結果或 None（None 時不顯示任何舊數值）。

回傳：
            控制項。"""
        if not res or self.variant not in res:
            return card("運轉結果", text("C05 目前沒有有效結果（尚未計算，或參數已變更）。失效結果不顯示，也不沿用舊數值。"),
                        caption("請使用頁首的主要計算按鈕（計算待更新案例）更新結果，之後此處會顯示所選情境的 KPI。"), icon=ft.Icons.INSIGHTS)
        r = res[self.variant]["result"]
        v = r.get("values", {})
        source = f"來源：C05 {self.variant}（{self._variant_name()}）；理論模型 B（共同運轉點）"
        scope = "超出適用範圍（探索情境）" if r.get("applicability") == "outside" else ""
        cops = {c["boundary"]: c for c in r.get("cops", [])}
        # 主機 COP 排第一個：初次使用者最先要找的數值；來源只在面板標題列寫一次
        tiles: list[ft.Control] = [
            self._cop_kpi("主機 COP（COP_unit）", cops.get("主機"), "", scope),
            self._cop_kpi("系統 COP（COP_system）", cops.get("系統"), "", scope, note="分子僅乾盤管顯熱，不是總冷房能力"),
            self._value_kpi("冷凍能力 Q_e", v, "Q_e_cycle_w", "", scope),
            self._value_kpi("冷凝排熱 Q_c", v, "Q_c_cycle_w", "", scope),
            self._value_kpi("壓縮機電功率 P_el", v, "P_comp_el_w", "", scope),
        ]
        if "雙效" in cops:
            tiles.append(self._cop_kpi("雙效 COP（COP_dual）", cops["雙效"], "", scope))
        return panel("運轉結果（所選運轉情境）", ft.Row(tiles, wrap=True, spacing=TOKENS.spacing_sm),
                     caption("各 COP 的邊界分開列出，不合併成單一指標；標籤說明完整、部分或無法定義的原因。"), note=source)

    # ------------------------------------------------------------ 步驟 4：系統流程示意
    def _flow(self, res: dict[str, Any] | None) -> ft.Control:
        """系統流程示意（只依現有模型拓撲；數值取自所選情境的 C05 有效結果）。

參數：
            res: C05 有效結果或 None。

回傳：
            控制項。"""
        values = res[self.variant]["result"].get("values", {}) if res and self.variant in res else {}

        def q(key: str) -> str:
            if values.get(key) is None:
                return "未知"
            shown, unit = quantity(key, values[key], 4)
            return f"{shown} {unit}"

        return card("系統流程示意（R410A 雙效熱泵）",
                    caption("數值取自所選運轉情境的 C05 有效結果；框線顏色表示結果狀態。"),
                    *flow_diagram(self.session.case_validity("C05"), q, narrow=self.ctx.viewport.narrow),
                    icon=ft.Icons.ACCOUNT_TREE_OUTLINED)

    # ------------------------------------------------------------ 步驟 5：下一步操作
    def _next_steps(self) -> ft.Control:
        """下一步（直達對應分頁）。

回傳：
            控制項。"""
        ctx = self.ctx
        return card("下一步操作", ft.Row([
            button("調整參數（直達試算）", lambda _e: ctx.select_tab("whatif"), icon=ft.Icons.TUNE),
            button("查看設備細節", lambda _e: ctx.select_tab("equipment"), icon=ft.Icons.PRECISION_MANUFACTURING_OUTLINED),
            button("開始人工核對", lambda _e: ctx.select_tab("verification"), icon=ft.Icons.TASK_ALT),
        ], wrap=True), icon=ft.Icons.ARROW_FORWARD)

    # ------------------------------------------------------------ 收合區塊內容（預設收合）
    def _fold(self, key: str, title: str, *controls: ft.Control, icon: ft.IconData | None = None) -> ft.Control:
        """預設收合的區塊（展開狀態跨重建保留）。

參數：
            key: 區塊鍵。
            title: 標題。
            controls: 內容。
            icon: 圖示。

回傳：
            控制項。"""
        return collapsible_card(title, *controls, section_key=f"overview:{key}", open_sections=self.ctx.open_sections, icon=icon)

    # ------------------------------------------------------------ 組合（基礎與完整模式同一順序）
    def render(self) -> list[ft.Control]:
        res, variants = self._c05()
        return [
            self._header(variants),
            self._applicability(res),
            self._hero(res),
            *self._status_folds(res),
            self._flow(res),
            self._next_steps(),
            self._fold("other", "其他重要結果（C01、C04、驗證矩陣）", *overview_sections.other_results(self.ctx), icon=ft.Icons.INSIGHTS),
            self._fold("runs", "案例執行明細", *overview_sections.run_detail(self.ctx), icon=ft.Icons.PLAY_CIRCLE_OUTLINE),
            self._fold("equipment", "設備狀態", *overview_sections.equipment(self.ctx), icon=ft.Icons.PRECISION_MANUFACTURING_OUTLINED),
            self._fold("cases", "案例說明", *overview_sections.case_guide(self.ctx), icon=ft.Icons.LIST_ALT),
            self._fold("operation", "操作導引", *overview_sections.operation_guide(self.ctx), icon=ft.Icons.MAP_OUTLINED),
            self._fold("glossary", "工程術語表", *overview_sections.glossary(self.ctx), icon=ft.Icons.MENU_BOOK_OUTLINED),
            self._fold("management", "工程案例管理", *self._case_management(), icon=ft.Icons.WORK_OUTLINE),
        ]
