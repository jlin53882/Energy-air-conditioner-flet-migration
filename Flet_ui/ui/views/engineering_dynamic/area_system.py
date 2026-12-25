"""01 系統配置：研究定位、設備與確認狀態、冷媒流路、與前兩個 PR 的重用關係、第二階段參數與模型限制。"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.dynamic import catalog, display

from ...theme import TOKENS
from ..engineering.collapsible import collapsible_card
from ..engineering.widgets import caption, card, text
from .common import banner, bullet_list, table

SOURCE_LABELS = {"A": "A 原始資料", "B": "B 規格轉錄", "C": "C 物性資料庫", "L": "L 文獻", "D": "D 推算", "E": "E 示範假設", "F": "F 未知"}


class SystemArea:
    """01 系統配置。"""

    key, title = "system", "01 系統配置"

    def __init__(self, view: Any) -> None:
        self.view = view

    def render(self) -> list[ft.Control]:
        """畫面內容。"""
        s = self.view.session
        params = [p for p in s.service.parameters["parameters"] if p["parameter_id"].startswith("P2.")]
        unknown = [p for p in params if p.get("si_value") is None]
        rows = [[p["parameter_id"], p["name"], display.fmt(p.get("si_value"), 6), p.get("si_unit", "") if p.get("si_value") is not None else "",
                 SOURCE_LABELS.get(p.get("source_type", ""), p.get("source_type", "")), p.get("source_locator", "")] for p in params]
        colors = [TOKENS.warning if p.get("si_value") is None or p.get("source_type") in ("E", "F") else None for p in params]
        return [
            card("研究定位", text(catalog.POSITIONING),
                 banner("模型 DYN2.QS：冷媒側是每個時間點的準穩態運轉點，水桶與房間是動態狀態。結果是情境研究，不是性能認證。", "info"),
                 icon=ft.Icons.INFO_OUTLINED),
            card("設備與確認狀態",
                 table(["設備", "狀態", "說明"], [[n, catalog.COMPONENT_STATUS[st], note] for n, st, note in catalog.COMPONENTS],
                       [200, 110, 620], row_colors=[None if st == "confirmed" else TOKENS.warning for _n, st, _x in catalog.COMPONENTS]),
                 subtitle="「已知存在」不等於規格已確認；未確認的規格在參數表以 E／F 標示。", icon=ft.Icons.DEVICE_HUB_OUTLINED),
            card("冷媒流路（三種）",
                 *[ft.Column([text(f"{name}（{key}）", weight=ft.FontWeight.W_600), caption(f"流路：{path}"), caption(f"運轉設備：{devices}"),
                              caption(f"有效能量：{useful}"), caption(f"說明：{note}")], spacing=2)
                   for key, name, path, devices, useful, note in catalog.MODES], icon=ft.Icons.ALT_ROUTE_OUTLINED),
            card(f"第二階段新增參數（{len(params)} 項；未知 {len(unknown)} 項）",
                 caption("第一階段的參數直接沿用同一份快照，不在這裡重複列出。未知值顯示「未知」，計算時不以 0 或 1 代入。"),
                 table(["ID", "名稱", "值（SI）", "單位", "來源", "出處"], rows, [170, 230, 110, 70, 110, 420], row_colors=colors),
                 icon=ft.Icons.TUNE_OUTLINED),
            collapsible_card("與 PR18（穩態核心）、PR17（動態引擎）的重用關係",
                             table(["項目", "來源", "處理方式"], [list(r) for r in catalog.REUSE], [240, 80, 620]),
                             section_key="system.reuse", open_sections=self.view.open_sections, icon=ft.Icons.MERGE_OUTLINED),
            collapsible_card("模型限制（解讀結果前請先看）", bullet_list(catalog.LIMITATIONS), section_key="system.limits",
                             open_sections=self.view.open_sections, icon=ft.Icons.REPORT_PROBLEM_OUTLINED),
        ]
