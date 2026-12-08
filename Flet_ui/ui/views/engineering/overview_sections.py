"""系統總覽的收合區塊：其他重要結果、案例執行明細、設備狀態、案例說明、操作導引與術語表。"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.glossary import CASE_GUIDE, OPERATION_GUIDE, VARIANT_GUIDE
from application.engineering.session import VALID, VALIDITY_LABELS

from ...theme import TOKENS
from .explain import GlossaryBrowser, info_button
from .presentation import fmt, quantity, status_label
from .widgets import PagedTable, caption, kpi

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


def other_results(ctx: Any) -> list[ft.Control]:
    """C01、C04 與驗證矩陣的 KPI。

參數：
    ctx: 分頁共用內容。

回傳：
    控制項清單。"""
    s = ctx.session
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

def run_detail(ctx: Any) -> list[ft.Control]:
    """案例執行明細（只列出狀態；計算請用頁首的主要按鈕）。

參數：
    ctx: 分頁共用內容。

回傳：
    控制項清單。"""
    s = ctx.session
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

def equipment(ctx: Any) -> list[ft.Control]:
    """設備狀態。

參數：
    ctx: 分頁共用內容。

回傳：
    控制項清單。"""
    s = ctx.session
    rows = []
    for _key, name, model, cid, _field in EQUIPMENT:
        o = s.outcomes.get(cid)
        warn = [w for w in (o.warnings if o else [])][:1]
        rows.append([name, model, cid, VALIDITY_LABELS[s.case_validity(cid)], status_label(o.status) if o else "—",
                     warn[0] if warn else "—"])
    return [PagedTable(["設備", "模型", "案例", "結果狀態", "模型狀態", "代表警示"], rows, [120, 220, 45, 170, 80, 380])]

def case_guide(ctx: Any) -> list[ft.Control]:
    """案例說明（保留原始 ID，加中文名稱與用途；C05 四個變體）。

參數：
    ctx: 分頁共用內容。

回傳：
    控制項清單。"""
    rows = [[cid, name, purpose] for cid, (name, purpose) in CASE_GUIDE.items()]
    rows += [[vid, name, purpose] for vid, (name, purpose) in VARIANT_GUIDE.items()]
    return [PagedTable(["案例", "中文名稱", "用途"], rows, [70, 150, 640], page_size=20),
            ft.Row([caption("準穩態與整體穩態的差別"), info_button(ctx, "QUASI"), info_button(ctx, "STEADY")], spacing=2)]

def operation_guide(ctx: Any) -> list[ft.Control]:
    """操作導引（按鈕名稱與實際按鈕一致）。

參數：
    ctx: 分頁共用內容。

回傳：
    控制項清單。"""
    rows = [[f"{i + 1}. {step}", how] for i, (step, how) in enumerate(OPERATION_GUIDE)]
    return [PagedTable(["步驟", "怎麼做"], rows, [130, 730], page_size=20)]

def glossary(ctx: Any) -> list[ft.Control]:
    """工程術語表。

參數：
    ctx: 分頁共用內容。

回傳：
    控制項清單。"""
    return [caption("每個術語含物理意義、用途、增減影響、常見誤解；完整工程模式另含公式、適用條件、合理範圍與文獻。"),
            GlossaryBrowser(ctx)]
