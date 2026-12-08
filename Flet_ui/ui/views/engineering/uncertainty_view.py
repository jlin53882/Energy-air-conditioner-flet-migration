"""研究分析分頁的「不確定參數敏感度與實驗優先順序」區塊（呈現 session 結果；計算在背景執行緒由 session 執行）。"""

from __future__ import annotations

from typing import Any

import flet as ft

from application.engineering.glossary import BUTTONS

from .context import TabContext
from .presentation import fmt, pct
from .widgets import PagedTable, button, caption, card


def uncertainty_section(ctx: TabContext, on_changed: Any) -> list[ft.Control]:
    """建立區塊。

參數：
    ctx: 分頁共用環境。
    on_changed: 狀態改變後重建分頁的回呼。

回傳：
    控制項清單。"""
    s = ctx.session

    def done(outcome: Any) -> None:
        if outcome.error is not None:
            ctx.notify(f"不確定參數敏感度失敗：{type(outcome.error).__name__}: {outcome.error}")
        elif not outcome.value:
            ctx.notify("工作案例已切換或已取消，結果未採用。")
        else:
            ctx.notify(f"不確定參數敏感度完成（{s.uncertainty['elapsed_s']:.1f} s）。")
        on_changed()

    def start(_e: Any) -> None:
        if s.uncertainty_running:
            ctx.notify("不確定參數敏感度正在計算中。")
            return
        ctx.notify("不確定參數敏感度計算中（背景執行，約 30–60 秒；每個參數上下限各重算一次）…")
        try:
            ctx.runner.submit(s.run_uncertainty, done)
        except Exception as exc:  # noqa: BLE001 - 無法送出時直接回報
            ctx.notify(f"無法開始：{exc}")
        on_changed()

    study = s.uncertainty
    valid = s.uncertainty_valid
    head = [button(BUTTONS["run_uncertainty"], start, icon=ft.Icons.PLAY_ARROW_ROUNDED, disabled=s.uncertainty_running),
            caption("計算中…" if s.uncertainty_running else ("結果有效" if valid else
                    ("參數已變更，需重新計算" if study is not None else "尚未計算")))]
    intro = caption("以工程假設紀錄的範圍上下限逐一代入（一次一個參數），重算讀取該參數的案例（C01、C03、C04、C05 基準變體）。"
                    "範圍是類比設備量測分布或探索性研究範圍，不是統計信賴區間；排序不含交互作用。")
    if study is None or not valid:
        return [card("不確定參數敏感度與實驗優先順序", ft.Row(head, wrap=True), intro, icon=ft.Icons.SCIENCE_OUTLINED)]
    rows_by_id = {r["assumption_id"]: r for r in study["rows"]}
    live = s.assumption_book.records  # 未來驗證方法可編輯且不影響結果有效性：顯示目前紀錄
    blocks: list[ft.Control] = []
    for g in study["groups"].values():
        rank = [[str(i), x["assumption_id"], rows_by_id[x["assumption_id"]]["name"], pct(x["max_rel_change"]),
                 rows_by_id[x["assumption_id"]]["basis_label"]] for i, x in enumerate(g["ranking"], 1)]
        prio = [[str(i), x["assumption_id"], fmt(100 * x["priority_score"], 4),
                 live[x["assumption_id"]].future_verification if x["assumption_id"] in live else rows_by_id[x["assumption_id"]]["future_verification"]]
                for i, x in enumerate(g["priority"], 1)]
        blocks.append(card(g["label"],
                           PagedTable(["排序", "假設", "名稱", "組內最大相對變化 %", "依據"], rank, [40, 130, 220, 140, 260], page_size=10),
                           caption("實驗優先（分數 = 最大相對變化 × 依據權重；權重為工程判斷）："),
                           PagedTable(["優先", "假設", "分數", "建議量測／取得資料"], prio, [40, 130, 70, 560], page_size=10),
                           icon=ft.Icons.LEADERBOARD_OUTLINED))
    per_output = []
    for o in study["outputs"]:
        ids = study.get("top_by_output", {}).get(o["key"], [])
        kind = "絕對變化 K" if o["key"] in ("Te_C", "Tc_C") else "相對變化"
        per_output.append([o["label"], kind, "、".join(f"{a}（{rows_by_id[a]['name']}）" if a in rows_by_id else a for a in ids) or "—"])
    blocks.insert(0, card("各輸出分別排序（前五名，大到小）", caption("冷量、排熱、電功率、COP、壓降與存量分開排序；不同物理量的百分比不混合比較。"),
                          PagedTable(["輸出", "指標", "前五名"], per_output, [200, 90, 620], page_size=15), icon=ft.Icons.FORMAT_LIST_NUMBERED))
    temps = [[r["assumption_id"], r["name"], fmt(r["abs_change_k"].get("Te_C"), 3), fmt(r["abs_change_k"].get("Tc_C"), 3),
              "；".join(r["failures"]) or "—"] for r in study["rows"]]
    base = study["baseline"]
    return [card("不確定參數敏感度與實驗優先順序", ft.Row(head, wrap=True), intro,
                 caption(f"基準（{study['base_variant']}）：" + "；".join(f"{o['label']} {fmt(base.get(o['key']), 4)} {o['unit']}"
                                                                    for o in study["outputs"])),
                 icon=ft.Icons.SCIENCE_OUTLINED),
            *blocks,
            card("Te／Tc 絕對變化與未收斂點", PagedTable(["假設", "名稱", "ΔTe [K]", "ΔTc [K]", "未收斂／失敗"], temps, [130, 220, 80, 80, 360]),
                 icon=ft.Icons.THERMOSTAT)]
