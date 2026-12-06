"""08 研究分析：敏感度、不確定參數與實驗優先順序、設備匹配與性能瓶頸、簡化水桶時間響應、歷史比對、圖表與工程報告匯出（C05–C08）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import flet as ft

from application.engineering.glossary import BUTTONS

from ...theme import TOKENS
from .comparison_view import full_section
from .context import EngineeringTab
from .explain import explanation_card, interpretation_view
from .presentation import fmt, pct, quantity
from .uncertainty_view import uncertainty_section
from .widgets import FigureSlot, PagedTable, button, caption, card, chips, kpi, stale_notice, text, warnings_block

SECTIONS = (("sensitivity", "敏感度分析"), ("uncertainty", "不確定參數與實驗優先"), ("studies", "壓縮機類比擬合與 UA 研究"),
            ("matching", "設備匹配與性能瓶頸"), ("tank", "水桶時間響應"), ("history", "歷史比對"), ("compare", "參數與結果比較"), ("report", "圖表與報告匯出"))

SENSITIVITY_GUIDE = (
    "目的：找出模型結果最依賴哪些參數，作為優先量測或查證的依據。",
    "基準：C05-WQ 共同運轉點（研究分析的共同運轉點敏感度）與 C01-D 指定設計點；基準參數為「設備參數」頁目前的值。",
    "變動範圍：每個掃描變數的「區間類型」與「依據」欄位說明來源（類比資料分布、規格書、或探索性研究範圍）；沒有依據的範圍不使用。",
    "方法：一次只改一個參數（單變數掃描），其餘維持基準；每個點重新求解共同運轉點。",
    "各輸出的變化方向：看最小／最大欄位與龍捲風圖；同一參數對冷量、電功率與 COP 的方向可能不同。",
    "排序意義：最大相對變化越大，模型結果越依賴該參數；不同輸出（冷量、排熱、電功率、COP、壓降、存量）分開排序，不混成單一排名。",
    "實驗優先順序：敏感度高且來源等級低（E 研究假設、F 未知）的參數，優先取得本機資料。",
    "未收斂情境：「有效點」欄位列出成功點數；未收斂點不會用 0 或內插補值，失敗原因保留在結果中。",
    "使用限制：高敏感度不代表設備故障，也不代表更換設備可節省相同百分比的能源；不含參數交互作用。",
)
FIGURE_NAMES = ("C01_ph", "C01_ts", "C03_scan", "C04_inventory", "C05_cop", "C06_tank", "C07_tornado", "C07_design")


def _q(key: str, value: Any) -> str:
    shown, unit = quantity(key, value, 4)
    return f"{shown} {unit}".strip()


class AnalysisTab(EngineeringTab):
    """研究分析。"""

    key, title, icon = "analysis", "研究分析", ft.Icons.ANALYTICS_OUTLINED
    cases = ("C06", "C07", "C08")

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self.section = "sensitivity"
        self.export_result: dict[str, Any] | None = None
        self.tank_series = "from_operating_point"
        self.studies_loading = False
        self.studies_tried: int | None = None
        self.studies_error = ""

    def _set(self, attr: str, value: Any) -> None:
        setattr(self, attr, value)
        self.touch()

    def _sensitivity(self) -> list[ft.Control]:
        if (n := stale_notice(self.ctx, ("C07",))) is not None:
            return [n]
        r = self.session.case_results("C07") or {}
        op, dp = r.get("operating_point", {}), r.get("design_point", {})

        def ranking(res: dict[str, Any]) -> list[list[str]]:
            return [[str(i + 1), x["label"], x["metric"], pct(x["max_relative_change"]),
                     fmt(x["min"], 4), fmt(x["max"], 4), f"{x['valid_points']}/{x['valid_points'] + x['failed_points']}"]
                    for i, x in enumerate(res.get("ranking", []))]

        variables = [[v["label"], v["unit"], fmt(v["base"], 5), fmt(v["values"], 4), v["range_kind"], v["basis"]] for v in op.get("variables", [])]
        combos = [[c["name"], "是" if c["success"] else "否", *[fmt(c["metrics"].get(k), 4) for k in ("Te_C", "Tc_C", "Q_e_kW", "COP_unit",
                                                                                                    "COP_system_partial")], c["reason"] or "—"]
                  for c in op.get("combinations", [])]
        return [
            explanation_card("敏感度分析怎麼看", SENSITIVITY_GUIDE, terms=("SENS", "OAT", "BASE", "BOUNDS", "REL_CHANGE", "PRIORITY"), ctx=self.ctx,
                             icon=ft.Icons.SCHOOL_OUTLINED),
            card("共同運轉點敏感度（C05-WQ 基準，單變數掃描）",
                 ft.Row([kpi("基準主機 COP", fmt(op.get("base_metrics", {}).get("COP_unit"), 4)),
                         kpi("基準 Te", fmt(op.get("base_metrics", {}).get("Te_C"), 4), "°C"),
                         kpi("基準 Tc", fmt(op.get("base_metrics", {}).get("Tc_C"), 4), "°C")], wrap=True),
                 PagedTable(["排名", "參數", "指標", "最大相對變化 %", "最小", "最大", "有效點"], ranking(op), [40, 160, 90, 110, 80, 80, 60]),
                 FigureSlot(self.ctx, "C07_tornado"), icon=ft.Icons.TUNE),
            card("掃描變數與依據", PagedTable(["參數", "單位", "基準", "掃描值", "區間類型", "依據"], variables, [140, 50, 80, 220, 120, 340]),
                 icon=ft.Icons.LIST_ALT),
            card("組合情境", PagedTable(["情境", "收斂", "Te °C", "Tc °C", "Q_e kW", "主機 COP", "系統 COP（部分）", "說明"], combos,
                                      [260, 40, 70, 70, 70, 80, 110, 200]), icon=ft.Icons.LAYERS_OUTLINED),
            card("指定設計點敏感度（C01-D 基準）", PagedTable(["排名", "參數", "指標", "最大相對變化 %", "最小", "最大", "有效點"], ranking(dp),
                                                       [40, 160, 90, 110, 80, 80, 60]), FigureSlot(self.ctx, "C07_design"), icon=ft.Icons.SHOW_CHART),
        ]

    def _uncertainty(self) -> list[ft.Control]:
        """不確定參數敏感度＋各輸出組的工程解讀。"""
        out = uncertainty_section(self.ctx, self.touch)
        if self.session.uncertainty_valid:
            from application.engineering.interpretation import interpret_sensitivity

            items = interpret_sensitivity(self.session.uncertainty)
            out.append(card("敏感度工程解讀（依輸出分組）", interpretation_view(items, full=self.full), icon=ft.Icons.PSYCHOLOGY_ALT_OUTLINED))
        return out

    def _retry_studies(self) -> None:
        self.studies_tried, self.studies_error = None, ""
        self.touch()

    def _studies(self) -> list[ft.Control]:
        """壓縮機類比效率擬合與 UA 研究（依 C05 有效結果快取；第一次在背景計算）。"""
        s = self.session
        if (n := stale_notice(self.ctx, ("C05",))) is not None:
            return [n]
        cached = s.peek_cached("studies", ("C05",))
        if cached is None and self.studies_error and self.studies_tried == s.result_version:
            return [card("壓縮機類比擬合與 UA 研究", caption(f"計算失敗：{self.studies_error}", TOKENS.error),
                         button("重新計算研究", lambda _e: self._retry_studies(), icon=ft.Icons.REPLAY), icon=ft.Icons.SCIENCE_OUTLINED)]
        if cached is None and (s.studies_fn is None or self.studies_tried == s.result_version):
            return [caption("目前資料不足，無法判定（研究輸入檔不存在或計算未產生結果）。")]
        if cached is None:
            if not self.studies_loading:
                self.studies_loading = True
                version = s.result_version

                def done(outcome: Any) -> None:
                    self.studies_loading = False
                    self.studies_tried = version  # 同一組結果只嘗試一次（避免無結果時重複送出）
                    self.studies_error = (f"{type(outcome.error).__name__}: {outcome.error}" if outcome.error is not None else "")
                    if outcome.error is not None:
                        self.ctx.notify(f"研究計算失敗：{self.studies_error}")
                    self.touch()

                try:
                    self.ctx.runner.submit(s.engineering_studies, done)
                except Exception as exc:  # noqa: BLE001 - 無法送出時復位並顯示原因
                    self.studies_loading = False
                    self.studies_tried, self.studies_error = version, f"{type(exc).__name__}: {exc}"
            cached = s.peek_cached("studies", ("C05",))  # 同步執行器（測試、量測）下已完成
        if cached is None:
            return [card("壓縮機類比擬合與 UA 研究", caption("背景計算中（約數秒；同一組 C05 結果只算一次）…"), icon=ft.Icons.SCIENCE_OUTLINED)]
        cmp_ = cached.get("compressor_fit") or {}
        ua = cached.get("ua") or {}
        blocks: list[ft.Control] = []
        if cmp_:
            rows = []
            for key, t in cmp_.get("targets", {}).items():
                sel = t["selected"]
                rows.append([key, sel["name"], fmt(sel["rmse"], 3), fmt(sel["logo_rmse"], 3), fmt(sel.get("external_rmse"), 3),
                             fmt(sel.get("external_bias"), 3)])
            ops = [[o["label"], fmt(o["te_c"], 4), fmt(o["tc_c"], 4), "是" if o["inside_envelope"] else "否",
                    fmt(o["predicted"].get("eta_is"), 3), fmt(o["predicted"].get("eta_v"), 3), o["warning"] or "—"] for o in cmp_.get("operating_points", [])]
            blocks.append(card(f"壓縮機效率類比擬合（{cmp_.get('status_label', '類比資料')}）",
                               caption("以相似型號 R410A 渦卷壓縮機（Copeland ZP21K5E，非本機型號）公開量測（ORNL）擬合 η_is、η_v、η_em 對 Te、Tc 的關係；以「留一組」交叉驗證（同一 Te 的點為一組）選模，"
                                       "並以另一份 ORNL 報告做外部比對。結果只代表相似設備，不是本機性能，不改變第一階段基準模型。"),
                               PagedTable(["效率", "選定模型", "訓練 RMSE", "交叉驗證 RMSE", "外部 RMSE", "外部偏差"], rows, [70, 90, 90, 110, 90, 90]),
                               PagedTable(["C05 運轉點", "Te °C", "Tc °C", "在資料範圍內", "η_is（擬合）", "η_v（擬合）", "警示"], ops,
                                          [80, 70, 70, 90, 90, 90, 330]),
                               *[caption("・" + x) for x in cmp_.get("limitations", [])[: (99 if self.full else 3)]],
                               caption("擬合誤差的對照圖（實測 vs 擬合）在匯出報告 05 的 §8。"),
                               icon=ft.Icons.SCIENCE_OUTLINED))
        if ua:
            cond = ua.get("condenser", {})
            back = cond.get("backcalculation") or {}
            blocks.append(card("冷凝器與蒸發器 UA 研究",
                               caption(cond.get("comparison", "")),
                               PagedTable(["檢查", "結果", "說明"], [[c["check"], "通過" if c["passed"] else "未通過", c["detail"]]
                                                                for c in back.get("checks", [])], [330, 60, 420]),
                               caption(f"反推 UA {fmt(back.get('ua_w_k'), 5)} W/K；LMTD {fmt(back.get('lmtd_k'), 5)} K（資料類別 {cond.get('data_category', 'C')}）"),
                               caption("蒸發器：" + str((ua.get("evaporator") or {}).get("reason", ""))),
                               caption("流量修正：" + str((ua.get("flow_correction") or {}).get("reason", ""))),
                               caption(str((ua.get("flow_correction") or {}).get("illustrative_note", ""))),
                               *[caption("・" + x) for x in ua.get("limitations", [])], icon=ft.Icons.WHATSHOT_OUTLINED))
        return blocks or [caption("目前資料不足，無法判定。")]

    def _matching(self) -> list[ft.Control]:
        s = self.session
        notices = [n for c in ("C03", "C05", "C07") if (n := stale_notice(self.ctx, (c,))) is not None]
        blocks: list[ft.Control] = []
        c05 = s.case_results("C05") if s.case_validity("C05") == "valid" else None
        if c05:
            rows = []
            for vid, e in c05.items():
                v = e["result"].get("values", {})
                rows.append([vid, _q("Te_k", v.get("Te_k")), _q("Tc_k", v.get("Tc_k")), fmt(v.get("evap_effectiveness"), 3),
                             fmt(v.get("cond_effectiveness"), 3), fmt(v.get("pressure_ratio"), 4), _q("T_discharge_k", v.get("T_discharge_k")),
                             _q("Q_e_cycle_w", v.get("Q_e_cycle_w")), _q("Q_fcu_w", v.get("Q_fcu_w")), _q("cold_tank_net_w", v.get("cold_tank_net_w"))])
            blocks.append(card("設備匹配（C05 共同運轉點）",
                               caption("同一組設備在不同冷凝方式與水桶邊界下的運轉點。冷量與 FCU 負載不相等時冰水桶淨熱不為零（準穩態會升降溫）。"),
                               PagedTable(["運轉點", "Te", "Tc", "ε_蒸發", "ε_冷凝", "壓縮比", "排氣溫度", "Q_e", "Q_FCU", "冰水桶淨熱"], rows,
                                          [70, 80, 80, 60, 60, 60, 90, 80, 80, 90]), icon=ft.Icons.HUB_OUTLINED))
        c07 = s.case_results("C07") if s.case_validity("C07") == "valid" else None
        if c07:
            top = c07["operating_point"]["ranking"][:4]
            blocks.append(card("性能瓶頸（依敏感度排名，模型輸出）",
                               *[text(f"{i + 1}. {x['label']}：主機 COP {fmt(x['min'], 4)}–{fmt(x['max'], 4)}（最大相對變化 "
                                      f"{pct(x['max_relative_change'])} %）", size=TOKENS.caption)
                                 for i, x in enumerate(top)],
                               caption("排名只反映示範點附近的單變數局部影響，不含交互作用；不是實機瓶頸結論。"), icon=ft.Icons.TRENDING_DOWN))
        c03 = s.case_results("C03") if s.case_validity("C03") == "valid" else None
        if c03:
            blocks.append(card("管路匹配（C03）", caption(c03.get("suction_sizing", {}).get("message", "")),
                               caption(f"吸氣管最大允許長度 {_q('length_m', c03.get('suction_max_length_m'))}；吸氣管 ΔT_sat "
                                       f"{_q('saturation_temperature_drop_k', c03.get('suction_line', {}).get('saturation_temperature_drop_k'))}"),
                               warnings_block(c03.get("suction_line", {}).get("warnings", [])), icon=ft.Icons.LINEAR_SCALE))
        return [*notices, *blocks]

    def _tank(self) -> list[ft.Control]:
        if (n := stale_notice(self.ctx, ("C06",))) is not None:
            return [n]
        r = self.session.case_results("C06") or {}
        series = r.get(self.tank_series, {})
        inputs = r.get("from_operating_point_inputs", {})
        rows = [[fmt(p["time_s"], 6), _q("temperature_k", p["temperature_k"]), _q("temperature_k", p["analytic_k"])] for p in series.get("series", [])]
        return [card("簡化水桶時間響應（顯式 Euler、完全混合、固定熱流；非完整動態模擬）",
                     chips((("demo", "§10.1 示範"), ("from_operating_point", "C05-WQ 熱流延伸")), self.tank_series, lambda v: self._set("tank_series", v)),
                     caption(f"桶內水量 {_q('mass_kg', series.get('mass_kg'))}；Euler 與解析解最大差 {_q('max_abs_error_k', series.get('max_abs_error_k'))}；"
                             f"{'已停止：' if series.get('stopped') else ''}{series.get('stop_reason', '')}"),
                     caption(f"延伸熱流來源 {inputs.get('source', '—')}：Q_in {_q('q_in_w', inputs.get('q_in_w'))}、Q_out {_q('q_out_w', inputs.get('q_out_w'))}")
                     if self.tank_series == "from_operating_point" else caption("示範熱流：9 kW 入、12 kW 出。"),
                     FigureSlot(self.ctx, "C06_tank"),
                     PagedTable(["時間 s", "桶溫（Euler）", "桶溫（解析）"], rows, [100, 140, 140], page_size=30), icon=ft.Icons.WATER)]

    def _history(self) -> list[ft.Control]:
        if (n := stale_notice(self.ctx, ("C08",))) is not None:
            return [n]
        r = self.session.case_results("C08") or {}
        rows = [[x["item"], fmt(x["historical"], 6), fmt(x["model"], 6), x["unit"], fmt(x["difference"], 4),
                 pct(x["relative_difference"]), x["comparison_type"], x["note"]]
                for x in r.get("comparisons", [])]
        missing = [[m["parameter_id"], m["name"], m["locator"]] for m in r.get("missing_parameters", [])]
        return [card("歷史資料比對（二手摘要，待核對；不列為驗證通過）",
                     PagedTable(["項目", "歷史值", "模型", "單位", "差", "相對差 %", "比較類型", "說明"], rows, [200, 90, 90, 60, 80, 70, 170, 320]),
                     icon=ft.Icons.HISTORY_EDU),
                card("缺值與不可比較", PagedTable(["參數", "名稱", "位置"], missing, [180, 200, 400]),
                     *[caption("• " + t) for t in r.get("not_comparable", [])], icon=ft.Icons.HELP_OUTLINE)]

    def _export(self, _e: Any) -> None:
        s = self.session
        if s.running:
            self.ctx.notify("計算進行中，請完成後再匯出。")
            return
        if not s.all_valid:
            self.ctx.notify("無法匯出：以下案例未計算或參數已變更：" + ", ".join(c for c in s.cases if s.case_validity(c) != "valid"))
            return
        note = "" if s.uncertainty_valid else "（不確定參數敏感度未計算或已過期，報告 05 第 6、7 節將註明需要重新計算）"
        self.ctx.notify(f"匯出中：圖表、五份報告（Markdown + PDF），約 30 秒…{note}")
        self.ctx.runner.submit(s.export, self._export_done)

    def _export_done(self, outcome: Any) -> None:
        if outcome.error is not None:
            self.ctx.notify(f"匯出失敗：{type(outcome.error).__name__}: {outcome.error}")
        else:
            self.export_result = outcome.value
            self.ctx.notify(f"已匯出至 {outcome.value['run_dir']}")
        self.touch()

    def _report(self) -> list[ft.Control]:
        s = self.session
        files: list[ft.Control] = []
        if self.export_result is not None:
            res = self.export_result
            files = [text(f"輸出目錄：{res['run_dir']}", size=TOKENS.caption),
                     *[caption(f"{stem}：{Path(p.get('pdf', '')).name or '—'}；{Path(p.get('md', '')).name if p.get('md') else ''}")
                       for stem, p in res.get("reports", {}).items()],
                     *[text(f"⚠ {w}", size=TOKENS.caption, color=TOKENS.warning) for w in res.get("warnings", [])]]
        ready = s.all_valid and not s.running
        return [card("工程報告匯出", button(BUTTONS["export"], self._export, icon=ft.Icons.PICTURE_AS_PDF_OUTLINED, primary=True, disabled=not ready),
                     caption("報告、圖表與畫面引用同一份有效結果（同一個 session）；任何案例失效時不可匯出。" if ready else
                             "需全部案例有效才能匯出；請先在「系統總覽」計算。"), *files, icon=ft.Icons.DESCRIPTION_OUTLINED),
                card("圖表（按需產生並快取）", ft.Row([FigureSlot(self.ctx, n, width=460) for n in FIGURE_NAMES], wrap=True), icon=ft.Icons.INSIGHTS)]

    def render(self) -> list[ft.Control]:
        s = self.session
        body = {"sensitivity": self._sensitivity, "uncertainty": self._uncertainty, "studies": self._studies, "matching": self._matching,
                "tank": self._tank, "history": self._history, "report": self._report,
                "compare": lambda: full_section(self.ctx, self.touch)}[self.section]()
        return [ft.Row([chips(SECTIONS, self.section, lambda v: self._set("section", v)),
                        button(BUTTONS["run_analysis"], lambda _e: self.ctx.request_run(("C06", "C07", "C08")), icon=ft.Icons.PLAY_ARROW_ROUNDED,
                               disabled=s.running)], wrap=True),
                caption("研究分析為示範參數下的理論結果；敏感度與瓶頸排名不代表實機性能。"), *body]
