"""系統總覽的流程示意：只依現有模型拓撲（與原架構圖相同的元件與連接），不新增連接或箭頭。

寬版以換行的橫向排列；窄版（內容區小於斷點）改為直向排列。文字替代說明列出冷媒流向順序與水側迴路。
數值只來自 C05 有效結果，失效或缺項顯示「未知」，不補 0。
"""

from __future__ import annotations

from collections.abc import Callable

import flet as ft

from application.engineering.session import VALID, VALIDITY_LABELS

from ...theme import TOKENS
from .widgets import caption, text

REFRIGERANT_TEXT = ("冷媒迴路順序：蒸發器 → 壓縮機 → 冷凝器 → 膨脹裝置；膨脹裝置出口回到蒸發器入口（閉合迴路）。"
                    "冷媒在蒸發器吸熱、在冷凝器放熱。")
WATER_TEXT = ("水側迴路：FCU、冰水桶＋冰水泵與蒸發器水側之間依箭頭雙向循環；冷凝器二次側與熱水桶／室外空氣之間雙向交換熱量。"
              "圖中的箭頭表示迴路內的熱量或流體交換，不表示單一方向的管線。")


def _box(title: str, validity: str, lines: list[str]) -> ft.Control:
    """元件方塊（框線顏色表示 C05 結果狀態）。

參數：
    title: 元件名稱。
    validity: C05 結果狀態（valid／stale／其他）。
    lines: 方塊內的數值行。

回傳：
    控制項。"""
    color = {VALID: TOKENS.success, "stale": TOKENS.error}.get(validity, TOKENS.text_muted)
    return ft.Container(
        content=ft.Column([text(title, weight=ft.FontWeight.W_600), *[caption(x) for x in lines],
                           text(f"● C05 {VALIDITY_LABELS[validity]}", size=TOKENS.overline, color=color)], spacing=1),
        width=150, padding=TOKENS.spacing_sm, border=ft.Border.all(2, color), border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
        bgcolor=TOKENS.surface)


def _arrow(icon: ft.IconData) -> ft.Control:
    """連接箭頭。"""
    return ft.Container(ft.Icon(icon, color=TOKENS.text_muted, size=20), padding=ft.Padding.symmetric(horizontal=2))


def _chain(items: list[ft.Control], arrows: list[ft.IconData | None], *, narrow: bool) -> ft.Control:
    """依序排列元件與箭頭：寬版換行橫排，窄版直排。

參數：
    items: 元件（長度 n）。
    arrows: 相鄰元件之間的箭頭圖示（長度 n－1）；None 表示兩組之間只留空隙、不畫箭頭（原圖的分組間距）。
    narrow: 是否窄版。

回傳：
    控制項。"""
    seq: list[ft.Control] = []
    for i, box in enumerate(items):
        seq.append(box)
        if i < len(arrows):
            icon = arrows[i]
            if icon is None:
                seq.append(ft.Container(width=None if narrow else 24, height=8 if narrow else None))
            else:
                seq.append(_arrow(icon))
    if narrow:
        return ft.Column(seq, spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
    return ft.Row(seq, wrap=True, spacing=2)


def flow_diagram(validity: str, q: Callable[[str], str], *, narrow: bool) -> list[ft.Control]:
    """系統流程示意（冷媒迴路與水側迴路）加文字替代說明。

參數：
    validity: C05 結果狀態。
    q: 欄位鍵 → 「數值 單位」字串（缺項為「未知」）。
    narrow: 是否窄版（直向排列）。

回傳：
    控制項清單。"""
    refrigerant = _chain([
        _box("蒸發器", validity, [f"Te {q('Te_k')}", f"Q_e {q('Q_e_cycle_w')}"]),
        _box("壓縮機", validity, [f"P_el {q('P_comp_el_w')}", f"排氣 {q('T_discharge_k')}"]),
        _box("冷凝器", validity, [f"Tc {q('Tc_k')}", f"Q_c {q('Q_c_cycle_w')}"]),
        _box("膨脹裝置", validity, ["等焓節流", f"ṁ {q('m_r_kg_s')}"]),
    ], [ft.Icons.ARROW_DOWNWARD if narrow else ft.Icons.ARROW_FORWARD] * 3, narrow=narrow)
    water_left = [
        _box("FCU", validity, [f"Q {q('Q_fcu_w')}", f"出風 {q('T_fcu_air_out_k')}"]),
        _box("冰水桶＋冰水泵", validity, [f"桶溫 {q('T_cold_tank_k')}", f"淨熱 {q('cold_tank_net_w')}"]),
        _box("蒸發器水側", validity, [f"進 {q('T_evap_water_in_k')}", f"出 {q('T_evap_water_out_k')}"]),
    ]
    water_right = [
        _box("冷凝器二次側", validity, [f"進 {q('T_cond_in_k')}", f"出 {q('T_cond_out_k')}"]),
        _box("熱水桶／室外空氣", validity, [f"淨熱 {q('hot_tank_net_w')}"]),
    ]
    swap = ft.Icons.SWAP_VERT if narrow else ft.Icons.SYNC_ALT
    # 冰水側三個元件之間與熱水側兩個元件之間有箭頭；兩組之間只留間距（原圖即無連接）
    water = _chain(water_left + water_right, [swap, swap, None, swap], narrow=narrow)
    return [
        text("冷媒迴路", weight=ft.FontWeight.W_600), refrigerant,
        text("冰水／熱水迴路", weight=ft.FontWeight.W_600), water,
        caption("文字替代說明：" + REFRIGERANT_TEXT),
        caption(WATER_TEXT),
    ]
