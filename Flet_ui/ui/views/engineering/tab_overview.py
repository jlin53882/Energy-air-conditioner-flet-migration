"""系統總覽（區「總覽」）：首屏依序為案例／情境、模型適用性與資料完整性、核心 KPI、系統流程示意、下一步操作；其餘資訊預設收合。"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.glossary import BUTTONS, CASE_GUIDE, OPERATION_GUIDE, VARIANT_GUIDE
from application.engineering.session import VALID, VALIDITY_LABELS

from ...theme import TOKENS, style_dropdown
from .collapsible import collapsible_card
from .context import EngineeringTab
from .explain import GlossaryBrowser, info_button
from .overview_flow import flow_diagram
from .presentation import fmt, quantity, quantity_rows, status_label
from .widgets import PagedTable, button, caption, card, kpi, kv_table, text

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
        """步驟 1：案例名稱、運轉情境下拉（僅本頁）與計算進度與警示數。

參數：
            variants: 可選的運轉情境。

回傳：
            控制項。"""
        s = self.session
        valid = sum(1 for c in s.cases if s.case_validity(c) == VALID)
        picker = style_dropdown(ft.Dropdown(label="運轉情境（僅本頁）", value=self.variant if variants else None, width=220,
                                            options=[ft.dropdown.Option(k) for k in variants], on_select=self._on_variant,
                                            disabled=not variants))
        return ft.Row([text(f"工作案例：{s.case_title}（{s.case_key}）", weight=ft.FontWeight.W_600), picker,
                       text(f"已計算 {valid}/{len(s.cases)}・警示 {len(self._warnings())} 則", weight=ft.FontWeight.W_600)],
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
        """模型適用性與資料完整性（狀態列＋限制；詳細數值收合）。

參數：
            res: C05 有效結果或 None。

回傳：
            控制項。"""
        rows = self.session.interpretation_bundle()["status"]
        return card("模型適用性與資料完整性",
                    *[ft.Row([ft.Container(text(k, weight=ft.FontWeight.W_600), width=110),
                              ft.Container(caption(v), expand=True)]) for k, v in rows],
                    *[text(f"⚠ {x}", size=TOKENS.caption, color=TOKENS.warning) for x in self._limits(res)],
                    caption("「有效結果 8/8」只代表八個案例都已依目前參數算完，不等於工程物理驗證，也不等於實機驗證。"),
                    self._fold("detail", "詳細壓力、溫度、質量流率與殘差", *self._detail(res), icon=ft.Icons.TUNE),
                    icon=ft.Icons.RULE)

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
        tiles: list[ft.Control] = [
            self._value_kpi("冷凍能力 Q_e", v, "Q_e_cycle_w", source, scope),
            self._value_kpi("冷凝排熱 Q_c", v, "Q_c_cycle_w", source, scope),
            self._value_kpi("壓縮機電功率 P_el", v, "P_comp_el_w", source, scope),
            self._cop_kpi("主機 COP（COP_unit）", cops.get("主機"), source, scope),
            self._cop_kpi("系統 COP（COP_system）", cops.get("系統"), source, scope, note="分子僅乾盤管顯熱，不是總冷房能力"),
        ]
        if "雙效" in cops:
            tiles.append(self._cop_kpi("雙效 COP（COP_dual）", cops["雙效"], source, scope))
        return card("運轉結果（所選運轉情境）", ft.Row(tiles, wrap=True, spacing=TOKENS.spacing_sm),
                    caption("各 COP 的邊界分開列出，不合併成單一指標；標籤說明完整、部分或無法定義的原因。"), icon=ft.Icons.INSIGHTS)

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

    def _other_results(self) -> list[ft.Control]:
        """C01、C04 與驗證矩陣的 KPI。

回傳：
            控制項清單。"""
        s = self.session
        tiles: list[ft.Control] = []
        c01 = s.case_results("C01") if s.case_validity("C01") == VALID else None
        if c01 and "C01-D" in c01:
            sm = c01["C01-D"]["summary"]
            tiles.append(kpi("C01-D 循環 COP（冷）", fmt(sm["cop_cycle_cooling"], 4), "—", note="指定設計點（模型 A）"))
            tiles.append(kpi("C01-D 冷凍能力", *quantity("refrigeration_capacity_w", sm["refrigeration_capacity_w"], 4)))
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
        return [ft.Row(tiles, wrap=True) if tiles else caption("尚無有效結果；請先計算。")]

    def _run_detail(self) -> list[ft.Control]:
        """案例執行明細（只列出狀態；計算請用頁首的主要按鈕）。

回傳：
            控制項清單。"""
        s = self.session
        rows, colors = [], []
        for cid in s.cases:
            o = s.outcomes.get(cid)
            validity = s.case_validity(cid)
            rows.append([cid, CASE_TITLES.get(cid, ""), VALIDITY_LABELS[validity],
                         status_label(o.status) if o is not None else "—", str(len(o.trace.steps)) if o else "—",
                         str(len(o.warnings)) if o else "—", f"{o.elapsed_s:.2f} s" if o else "—", (o.error or "") if o else ""])
            colors.append(TOKENS.error if (o is not None and o.status == "failed") else (TOKENS.warning if validity == "stale" else None))
        plan = s.plan()
        return [caption(f"需計算：{', '.join(plan) if plan else '無（全部有效）'}。修改參數後只重算受影響的案例與其下游。"),
                PagedTable(["案例", "內容", "結果狀態", "模型狀態", "演算步驟", "警示", "執行時間", "錯誤"], rows,
                           [45, 150, 170, 80, 70, 50, 80, 300], row_colors=colors)]

    def _equipment(self) -> list[ft.Control]:
        """設備狀態。

回傳：
            控制項清單。"""
        s = self.session
        rows = []
        for _key, name, model, cid, _field in EQUIPMENT:
            o = s.outcomes.get(cid)
            warn = [w for w in (o.warnings if o else [])][:1]
            rows.append([name, model, cid, VALIDITY_LABELS[s.case_validity(cid)], status_label(o.status) if o else "—",
                         warn[0] if warn else "—"])
        return [PagedTable(["設備", "模型", "案例", "結果狀態", "模型狀態", "代表警示"], rows, [120, 220, 45, 170, 80, 380])]

    def _case_guide(self) -> list[ft.Control]:
        """案例說明（保留原始 ID，加中文名稱與用途；C05 四個變體）。

回傳：
            控制項清單。"""
        rows = [[cid, name, purpose] for cid, (name, purpose) in CASE_GUIDE.items()]
        rows += [[vid, name, purpose] for vid, (name, purpose) in VARIANT_GUIDE.items()]
        return [PagedTable(["案例", "中文名稱", "用途"], rows, [70, 150, 640], page_size=20),
                ft.Row([caption("準穩態與整體穩態的差別"), info_button(self.ctx, "QUASI"), info_button(self.ctx, "STEADY")], spacing=2)]

    def _operation_guide(self) -> list[ft.Control]:
        """操作導引（按鈕名稱與實際按鈕一致）。

回傳：
            控制項清單。"""
        rows = [[f"{i + 1}. {step}", how] for i, (step, how) in enumerate(OPERATION_GUIDE)]
        return [PagedTable(["步驟", "怎麼做"], rows, [130, 730], page_size=20)]

    def _glossary(self) -> list[ft.Control]:
        """工程術語表。

回傳：
            控制項清單。"""
        return [caption("每個術語含物理意義、用途、增減影響、常見誤解；完整工程模式另含公式、適用條件、合理範圍與文獻。"),
                GlossaryBrowser(self.ctx)]

    # ------------------------------------------------------------ 組合（基礎與完整模式同一順序）
    def render(self) -> list[ft.Control]:
        res, variants = self._c05()
        return [
            self._header(variants),
            self._applicability(res),
            self._hero(res),
            self._flow(res),
            self._next_steps(),
            self._fold("other", "其他重要結果（C01、C04、驗證矩陣）", *self._other_results(), icon=ft.Icons.INSIGHTS),
            self._fold("runs", "案例執行明細", *self._run_detail(), icon=ft.Icons.PLAY_CIRCLE_OUTLINE),
            self._fold("equipment", "設備狀態", *self._equipment(), icon=ft.Icons.PRECISION_MANUFACTURING_OUTLINED),
            self._fold("cases", "案例說明", *self._case_guide(), icon=ft.Icons.LIST_ALT),
            self._fold("operation", "操作導引", *self._operation_guide(), icon=ft.Icons.MAP_OUTLINED),
            self._fold("glossary", "工程術語表", *self._glossary(), icon=ft.Icons.MENU_BOOK_OUTLINED),
            self._fold("management", "工程案例管理", *self._case_management(), icon=ft.Icons.WORK_OUTLINE),
        ]
