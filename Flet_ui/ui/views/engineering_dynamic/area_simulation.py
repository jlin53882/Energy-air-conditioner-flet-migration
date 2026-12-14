"""02 動態模擬：選範本、改情境設定、執行，查看時間響應（關鍵數值、結果動畫、時間序列圖、適用範圍說明）。"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.dynamic import animation, display

from ...theme import TOKENS, style_dropdown
from ..engineering.collapsible import collapsible_card
from ..engineering.widgets import button, caption, card, kpi, text
from .common import banner, field_control, line_chart, table
from .player import ResultPlayer


class SimulationArea:
    """02 動態模擬。"""

    key, title = "simulation", "02 動態模擬"

    def __init__(self, view: Any) -> None:
        self.view = view
        self.player: ResultPlayer | None = None

    def leave(self) -> None:
        """離開或重建前停止動畫。"""
        if self.player is not None:
            self.player.stop()

    def _settings(self) -> ft.Control:
        v, s = self.view, self.view.session
        template = style_dropdown(ft.Dropdown(label="載入情境範本（D01–D12 的變體）", width=460, value=s.draft_origin if s.draft_origin in
                                              {k for k, _ in s.template_ids()} else None,
                                              options=[ft.dropdown.Option(k, label) for k, label in s.template_ids()],
                                              on_select=lambda e: v.load_template(e.control.value)))
        scenario = v.draft_scenario()
        fields: list[ft.Control] = []
        if scenario is not None:
            fields = [field_control(f, display.field_value(f, s.draft, scenario), v.edit_field, disabled=v.running)
                      for f in display.SCENARIO_FIELDS]
        return card("情境設定（草稿）",
                    ft.Row([template, caption("載入範本會取代目前草稿；已儲存的情境不受影響。")], wrap=True, spacing=TOKENS.spacing_sm,
                           vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    text(s.draft.get("title", ""), weight=ft.FontWeight.W_600), caption(s.draft.get("purpose", "")),
                    ft.Row(fields, wrap=True, spacing=TOKENS.spacing_sm, run_spacing=TOKENS.spacing_sm),
                    caption("溫度以 °C 輸入、內部以 K 計算。控制相關設定在「03 控制策略」。修改任一欄位後，下方的舊結果會立即隱藏，需重新執行。"),
                    icon=ft.Icons.EDIT_NOTE_OUTLINED)

    def render(self) -> list[ft.Control]:
        """畫面內容。"""
        v, s = self.view, self.view.session
        self.leave()
        out: list[ft.Control] = [self._settings()]
        problem = s.validate_draft()
        if problem:
            out.append(banner(f"草稿無法執行：{problem}", "error"))
        run = s.draft_run()
        if run is None:
            out.append(card("結果", caption("草稿尚未執行，或執行後又改過設定。按上方「執行模擬」開始；計算在背景進行，可隨時取消。"),
                            icon=ft.Icons.HOURGLASS_EMPTY))
            return out
        line, complete = display.status_line(run)
        out.append(banner(line, "success" if complete else "warning"))
        out.append(card("整段結果", ft.Row([kpi(k["label"], k["value"], k["unit"], note=k["note"], tag=k["tag"]) for k in display.kpis(run)],
                                         wrap=True, spacing=TOKENS.spacing_sm, run_spacing=TOKENS.spacing_sm),
                        caption(f"輸入指紋 {run.fingerprint[:16]}…　模型 {run.model_version}　整段 COP 是能量比（ΣQ·Δt ÷ ΣP·Δt），不是瞬時 COP 的平均。"),
                        actions=[button("匯出這個情境", lambda _e: v.export_run(), icon=ft.Icons.DOWNLOAD_OUTLINED, disabled=v.running)],
                        icon=ft.Icons.INSIGHTS_OUTLINED))
        if animation.frame_count(run) == 0:  # 第一個時間點就失敗：沒有任何可顯示的時間點
            out.append(card("沒有可顯示的時間點", caption("這次執行在第一個時間點就中止，沒有時間序列。請依上方的原因調整設定後重新執行。"),
                            icon=ft.Icons.REPORT_PROBLEM_OUTLINED))
            return out
        self.player = ResultPlayer(run, v.start_loop, lambda: bool(v.visible) and v.current == self.key)
        out.append(card("系統示意圖與結果動畫", self.player, subtitle="示意圖元件沿用 PR17；數值全部來自本頁的 DYN2.QS 結果。",
                        icon=ft.Icons.ANIMATION))
        out.append(card("時間序列", *[line_chart(c) for c in display.charts(run)],
                        caption("圖上的點數過多時等距取樣顯示；匯出的 CSV／JSON 保留每個時間步的完整精度。"), icon=ft.Icons.SHOW_CHART))
        notes = display.applicability_rows(run)
        out.append(card("適用範圍與未知項", table(["說明", "持續時間", "單位"], notes, [640, 100, 60]) if notes
                        else caption("這個情境沒有適用範圍警示或未知項。"), icon=ft.Icons.REPORT_PROBLEM_OUTLINED))
        out.append(collapsible_card("整段 COP 與能量帳",
                                    caption(f"計算期間：模擬時間 0–{display.clock(run.result.valid_duration_s)}。分母有未知項時只是部分邊界的 COP。"),
                                    table(["邊界", "整段 COP", "狀態", "分子", "分母已含", "分母未含（未知）"], display.cop_rows(run),
                                          [90, 90, 90, 260, 330, 150]),
                                    table(["項目", "能量", "單位", "說明"], display.energy_rows(run), [280, 110, 60, 420], page_size=40),
                                    table(["服務品質", "值", "單位"], display.service_rows(run), [220, 110, 60]),
                                    section_key="simulation.energy", open_sections=v.open_sections, icon=ft.Icons.CALCULATE_OUTLINED))
        return out
