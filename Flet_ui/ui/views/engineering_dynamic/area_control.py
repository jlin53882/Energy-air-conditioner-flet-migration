"""03 控制策略：定頻啟停／變頻 PI、遲滯帶寬、最短運轉與停機時間、水泵與室溫恆溫器；以及這次執行的控制行為。"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.dynamic import display

from ...theme import TOKENS
from ..engineering.widgets import caption, card, text
from .common import banner, field_control, line_chart, table

GROUPS = (
    ("服務與壓縮機策略", ("control.service", "control.strategy", "control.fixed_frequency_hz")),
    ("定頻遲滯啟停", ("control.cold_on_k", "control.cold_off_k", "control.hot_on_k", "control.hot_off_k", "control.min_off_s", "control.min_on_s")),
    ("變頻 PI", ("control.vfd_min_hz", "control.vfd_max_hz", "control.vfd_target_k", "control.vfd_kp_hz_per_k", "control.vfd_ti_s",
               "control.vfd_rate_hz_per_s")),
    ("水泵與室內", ("control.cold_pump_hz", "control.hot_pump_hz", "control.idle_pump_off", "control.room_thermostat",
                "control.room_setpoint_k", "control.room_band_k")),
)
BY_PATH = {f.path: f for f in display.CONTROL_FIELDS}


class ControlArea:
    """03 控制策略。"""

    key, title = "control", "03 控制策略"

    def __init__(self, view: Any) -> None:
        self.view = view

    def render(self) -> list[ft.Control]:
        """畫面內容。"""
        v, s = self.view, self.view.session
        scenario = v.draft_scenario()
        out: list[ft.Control] = []
        if scenario is None:
            out.append(banner(f"草稿無法建立情境：{s.validate_draft()}", "error"))
            return out
        out += [banner(note, "warning") for note in display.control_notices(scenario)]
        groups = [ft.Column([text(title, weight=ft.FontWeight.W_600),
                             ft.Row([field_control(BY_PATH[p], display.field_value(BY_PATH[p], s.draft, scenario), v.edit_field,
                                                   disabled=v.running) for p in paths], wrap=True, spacing=TOKENS.spacing_sm,
                                    run_spacing=TOKENS.spacing_sm)], spacing=TOKENS.spacing_xs) for title, paths in GROUPS]
        out.append(card("控制設定（草稿）", *groups,
                        caption("控制器在每個已接受的時間步取樣一次。保護以「限制停機」呈現：超過排氣或冷凝溫度限制時停機並計入事件，"
                                "不是設備實際的保護邏輯。"), icon=ft.Icons.SETTINGS_SUGGEST_OUTLINED))
        run = s.draft_run()
        if run is None:
            out.append(card("控制行為", caption("草稿尚未執行，或執行後又改過設定。"), icon=ft.Icons.HOURGLASS_EMPTY))
            return out
        charts = {c.key: c for c in display.charts(run)}
        out.append(card("控制行為（這次執行）", table(["項目", "值", "單位"], display.control_rows(run), [240, 140, 70]),
                        line_chart(charts["frequency"], height=180), line_chart(charts["temperature"], height=200),
                        caption("啟停次數少不等於比較好：啟動的瞬時能耗與磨耗沒有資料，本模型無法量化。"), icon=ft.Icons.TIMELINE))
        out.append(card("事件紀錄", table(["模擬時間", "事件", "說明"], display.event_rows(run), [90, 130, 620], page_size=20),
                        icon=ft.Icons.LIST_ALT_OUTLINED))
        return out
