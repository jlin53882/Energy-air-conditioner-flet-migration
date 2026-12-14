"""04 性能改善：情境快照（存檔／另存／載入／刪除）、比較基準、與基準比較，以及 D01–D12 案例研究與敏感度排序。"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.dynamic import catalog, display
from application.engineering.dynamic.study import sensitivity_ranking

from ...theme import TOKENS, style_dropdown, style_text_field
from ..engineering.collapsible import collapsible_card
from ..engineering.widgets import button, caption, card, text
from .common import banner, bullet_list, table


class ImprovementArea:
    """04 性能改善。"""

    key, title = "improvement", "04 性能改善"

    def __init__(self, view: Any) -> None:
        self.view = view
        self.name = style_text_field(ft.TextField(label="情境名稱（不含空白與斜線）", width=280, dense=True), dense=True)
        self.case_pick = style_dropdown(ft.Dropdown(label="案例", width=460, value="D07",
                                                    options=[ft.dropdown.Option(c.case_id, f"{c.case_id}　{c.title}")
                                                             for c in view.session.cases]))

    # ---- 快照
    def _snapshots(self) -> ft.Control:
        v, s = self.view, self.view.session
        rows: list[ft.Control] = []
        for name, snap in s.saved.items():
            stale = s.is_stale(name)
            summary = snap.summary or {}
            cop = next((c for c in summary.get("metrics", {}).get("cops", []) if c["boundary"] == "系統冷房"), None)
            partial = "" if summary.get("termination", "completed") == "completed" else (
                f"部分結果（只到 {display.clock(summary.get('valid_duration_s') or 0.0)}）　")
            info = "尚未執行就存檔（沒有摘要）" if not summary else (
                f"存檔時的摘要：{partial}已知電能 {display.fmt(display.kwh(summary.get('known_electric_j')), 4)} kWh"
                + (f"、系統冷房整段 COP {display.fmt(cop['value'])}（{display.COP_STATUS.get(cop['status'], cop['status'])}）" if cop else ""))
            tags = (["比較基準"] if name == s.baseline_name else []) + (["舊快照：模型或參數已變更，摘要不代表目前結果"] if stale else [])
            rows.append(ft.Container(
                content=ft.Column([
                    ft.Row([text(name, weight=ft.FontWeight.W_600), caption(f"{snap.saved_utc}　指紋 {snap.fingerprint[:12]}…"),
                            *[text(t, size=TOKENS.caption, color=TOKENS.warning, weight=ft.FontWeight.W_600) for t in tags]], wrap=True,
                           spacing=TOKENS.spacing_sm),
                    caption(info),
                    ft.Row([button("載入為草稿", lambda _e, n=name: v.load_saved(n), disabled=v.running),
                            button("執行", lambda _e, n=name: v.run_saved(n), icon=ft.Icons.PLAY_ARROW, disabled=v.running),
                            button("取消基準" if name == s.baseline_name else "設為比較基準",
                                   lambda _e, n=name: v.set_baseline(None if n == s.baseline_name else n)),
                            button("刪除", lambda _e, n=name: v.delete_saved(n), icon=ft.Icons.DELETE_OUTLINE, disabled=v.running)],
                           wrap=True, spacing=TOKENS.spacing_xs)], spacing=TOKENS.spacing_xs),
                padding=TOKENS.spacing_sm, border=ft.Border.all(1, TOKENS.border), border_radius=ft.BorderRadius.all(TOKENS.radius_sm)))
        return card("情境快照",
                    ft.Row([self.name, button("另存目前草稿", lambda _e: v.save_as(self.name.value or "", overwrite=False),
                                              icon=ft.Icons.SAVE_OUTLINED, primary=True, disabled=v.running),
                            button("覆寫同名情境", lambda _e: v.save_as(self.name.value or "", overwrite=True), disabled=v.running)],
                           wrap=True, spacing=TOKENS.spacing_sm, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    caption("快照存下當時的情境設定、輸入指紋與模型版本，之後不會被草稿的修改影響；要改只能另存或明確覆寫。"),
                    *(rows or [caption("還沒有儲存的情境。")]), icon=ft.Icons.BOOKMARKS_OUTLINED)

    # ---- 與基準比較
    def _comparison(self) -> ft.Control:
        v, s = self.view, self.view.session
        if s.baseline_name is None:
            return card("與基準比較", caption("先在上方把一個已儲存的情境設為比較基準。"), icon=ft.Icons.COMPARE_ARROWS)
        run = s.draft_run()
        if run is None:
            return card("與基準比較", caption(f"基準：{s.baseline_name}。目前草稿尚未執行（或已修改），沒有可比較的結果。"),
                        icon=ft.Icons.COMPARE_ARROWS)
        cmp = s.compare_with_baseline(run)
        if cmp is None:
            return card("與基準比較",
                        caption(f"基準「{s.baseline_name}」在這次開啟後還沒執行。存檔裡的摘要是當時的結果，不拿來和現在的結果比較。"),
                        button("執行基準", lambda _e: v.run_saved(s.baseline_name), icon=ft.Icons.PLAY_ARROW, primary=True, disabled=v.running),
                        icon=ft.Icons.COMPARE_ARROWS)
        verdict, ok = display.comparison_verdict(cmp)
        return card("與基準比較", banner(verdict, "success" if ok else "warning"),
                    table(["項目", "基準", "方案", "差", "單位", "相對差", "附註"], display.comparison_rows(cmp), [200, 100, 100, 100, 60, 90, 280]),
                    *([text("需一併揭露", weight=ft.FontWeight.W_600), bullet_list(cmp.disclosures)] if cmp.disclosures else []),
                    caption("差值是同一模型、同一假設下兩個情境的差，不是實機節能量。不可直接比較時，相對差不解讀為改善或退步。"),
                    actions=[button("匯出比較", lambda _e: v.export_run(with_comparison=True), icon=ft.Icons.DOWNLOAD_OUTLINED, disabled=v.running)],
                    icon=ft.Icons.COMPARE_ARROWS)

    # ---- 案例研究
    def _study(self) -> ft.Control:
        v, s = self.view, self.view.session
        body: list[ft.Control] = [
            ft.Row([self.case_pick, button("執行這個案例", lambda _e: v.run_cases([self.case_pick.value]), icon=ft.Icons.PLAY_ARROW,
                                           primary=True, disabled=v.running)], wrap=True, spacing=TOKENS.spacing_sm,
                   vertical_alignment=ft.CrossAxisAlignment.CENTER),
            caption("每個案例含數個 3 小時的情境，一個情境約 15–20 秒；D12 另含 24 個掃描點，約 8 分鐘。全部案例請用命令列入口。")]
        study = s.study
        for o in ([] if study is None else study.cases):
            base = study.runs.get(o.case.baseline) if o.case.baseline else None
            body.append(text(f"{o.case.case_id}　{o.case.title}（{display.CASE_STATUS.get(o.status, o.status)}）", weight=ft.FontWeight.W_600))
            body.append(caption(o.case.purpose))
            body += [banner(f"{vid} 執行失敗：{err}", "error") for vid, err in o.errors.items()]
            body += [caption(f"不適用：{display.not_applicable_line(item)}") for item in o.case.not_applicable]
            if o.consistency:
                body.append(table(["情境", "第一階段", "項目", "第一階段值", "動態模型值", "單位", "相對差", "判定"],
                                  display.consistency_rows(o.consistency), [90, 90, 150, 130, 130, 60, 100, 60]))
            rows = [[r.run_id + ("（探索）" if r.run_id in o.case.exploratory else ""), display.TERMINATION_SHORT.get(r.result.termination, r.result.termination),
                     display.fmt(display.kwh(r.known_electric_j), 5), display.fmt(r.metrics.kwh("Q_cool_useful_w"), 5),
                     display.fmt(r.metrics.kwh("Q_heat_useful_w"), 5), display.fmt(r.metrics.cop["系統冷房"].value, 4),
                     display.COP_STATUS.get(r.metrics.cop["系統冷房"].status, ""), str(r.metrics.starts), display.fmt(r.metrics.run_fraction, 3)]
                    for r in o.runs.values()]
            body.append(table(["情境", "結束狀態", "已知電能 kWh", "有效冷量 kWh", "有效熱量 kWh", "系統冷房 COP", "邊界", "啟動", "運轉占比"],
                              rows, [170, 110, 110, 110, 110, 110, 80, 60, 80]))
            for cmp in o.comparisons:
                verdict, ok = display.comparison_verdict(cmp)
                body.append(banner(verdict, "success" if ok else "warning"))
            if base is not None and o.sweeps:
                body.append(text("單參數掃描的敏感度排序（依系統冷房整段 COP 的相對變動）", weight=ft.FontWeight.W_600))
                body.append(table(["排序", "參數", "掃描區間", "區間依據", "COP 相對變動", "無法排序的原因"],
                                  display.sensitivity_rows(sensitivity_ranking(base, o.sweeps)), [50, 240, 170, 240, 110, 240]))
                body.append(caption("這是模型對參數的敏感度（一次只改一個參數），不是量測不確定度，也不是機率區間。"))
        if study is not None and study.cancelled:
            body.append(banner("這次研究被取消：沒跑到的情境與掃描點不在結果內。", "warning"))
        if study is not None and study.limited_duration_s is not None:
            body.append(banner(f"這次研究把每個情境縮短為 {display.fmt(study.limited_duration_s, 6)} s，不是完整情境。", "warning"))
        return card("D01–D12 案例研究", *body, icon=ft.Icons.SCIENCE_OUTLINED)

    def render(self) -> list[ft.Control]:
        """畫面內容。"""
        return [self._snapshots(), self._comparison(), self._study(),
                collapsible_card("可考慮的改善方向與需要的量測（研究假說，不是建議的改裝）",
                                 table(["案例", "方向", "模型顯示的傾向", "不確定之處", "需要的量測"], [list(c) for c in catalog.CANDIDATES],
                                       [60, 240, 280, 280, 220]),
                                 section_key="improvement.candidates", open_sections=self.view.open_sections, icon=ft.Icons.LIGHTBULB_OUTLINE)]
