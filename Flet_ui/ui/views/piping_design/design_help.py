"""Shared terminology and sizing evidence for the piping workspace."""

import flet as ft

from application.engineering.piping_design.auto_liquid import selection_reasons, sizing_facts, sizing_limit, sizing_status
from application.engineering.piping_design.presentation import line_name

from .kit import card, hint, tag, txt
from .spec import C


TERMS = {
    "選型與壓力": (
        "自動選型按細管（液管）、吸氣管由小到大，取第一組達標的有效循環。最高 COP 只比較固定細管下可計算的吸氣管。",
        "室外機膨脹：冷房時膨脹閥在室外機，細管裡是閥後兩相冷媒，沒有過冷度。細管壓降最多占冷凝與蒸發壓差的 43%（R410A 為 48%），其餘留給膨脹閥；"
        "這是參考原廠機型實際管徑的專案設定，不是標準規定。R410A 7 至 9.2 kW 各廠 2 分、3 分都有，以原廠說明書為準。兩相壓降採均相流估算，未經小管徑實驗驗證。",
        "室內機膨脹：細管裡是過冷液，以下液管過冷度規則只適用這種配置。",
        "ΔP = 入口壓力 − 出口壓力。總壓差含直管、彎頭及高差，靜壓為負表示壓力回升。abs 表示絕對壓力。",
        "摩擦等效 ΔTsat = T0 − Tsat(P0 − 直管及彎頭損失)。液管用冷凝端，吸氣管用蒸發端。排除高差，與實際降溫不同。",
        "摩擦等效超過 1 K 只提醒。吸氣管超過 1.5 K 才淘汰，這是專案設定，不是標準規定。液管最低 SC 不高於 0.5 K 才淘汰，低於 2 K 提醒。總壓差超過 100 kPa 另作提醒。",
        "設計超限仍可計算。物理無效表示超出單相模型，例如閃蒸或壓力異常。無法換算時不以零代替。",
    ),
    "熱力狀態": (
        "Tsat 是當地壓力對應的飽和溫度。液管過冷度 SC = Tsat − T，吸氣管過熱度 SH = T − Tsat。",
        "出口 SC 是冷凝器出口過冷度。沿程最低 SC 參考值為 2 K，低於時提醒。相對參考值的裕量 = 最低 SC − 2 K。0 K 為飽和液邊界，越界後可能閃蒸。",
        "閃蒸是部分液體汽化。h 為比焓，s 為比熵，質量流率為每秒通過的冷媒質量。壓縮比採排氣與吸氣的絕對壓力比。",
        "等熵效率是理想等熵壓縮功與實際壓縮功之比。理論 COP = 冷凍能力 ÷ 壓縮功率。",
    ),
    "流動與回油": (
        "OD 是銅管外徑，ID 是流通內徑。ρ 為單位體積質量，μ 為動力黏度。Re 雷諾數用於判斷流動型態。",
        "f 為 Darcy 摩擦因子。ε 是管壁絕對粗糙度，Le/D 是彎頭等效管長除以內徑。",
        "回油需求比例 = 上升段最低參考質量流率 ÷ 研究質量流率。超過 100% 代表未達參考流速。部分負載須另核對。",
    ),
    "性能與驗證": (
        "無管路基準沿用相同熱力條件，管長、高差與彎頭歸零。ΔCOP 是相對基準的變化百分比。ΔW 是壓縮功率減去基準功率。",
        "能量平衡殘差 = 冷凝放熱率 − 冷凍能力 − 壓縮功率。封閉僅代表數值平衡。收斂指加密分段後結果趨於穩定。",
        "掃描達標值只代表已算出的離散點。研究門檻不能代替設備廠商的配管及回油規範。",
    ),
}


def glossary():
    return card("工程名詞與判定依據", *[
        ft.ExpansionTile(title=txt(title, 14, C.ink),
                         controls=[ft.Container(hint(note, C.ink2), padding=8) for note in notes])
        for title, notes in TERMS.items()
    ])


def sizing_card(session, combo, fmt):
    rows = []
    for line in (combo.liquid, combo.suction):
        _used, limit = sizing_limit(line, session.result)
        rows.append(ft.Row([txt(line_name(line), 13, C.ink), tag(*sizing_status(session, line, limit)),
                            *[hint(v, C.ink2) for v in sizing_facts(line, limit, fmt)[:2]]], wrap=True, spacing=12))
    return card("目前管徑的設計檢查", *rows, *[hint(note) for note in selection_reasons(session, fmt)],
                sub=("吸氣管摩擦不計高差，細管看總壓降。" if combo.liquid.two_phase else "摩擦不計高差。")
                + ("手動選擇將於下次計算重設。" if session.selection_is_manual else ""))
