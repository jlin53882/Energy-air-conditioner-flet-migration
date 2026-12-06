"""02 設備參數：設備規格、參數來源、適用工況、未知參數、工程假設與文獻依據、驗證狀態；修改紀錄。"""

from __future__ import annotations

from typing import Any

import flet as ft

from .assumption_panel import AssumptionPanel
from .comparison_view import baseline_bar, parameter_table, status_line
from .context import EngineeringTab
from .parameter_editor import ParameterEditor
from .presentation import SOURCE_LABELS, fmt
from .widgets import PagedTable, caption, card, chips

# 依參數 ID 前綴分組（搜尋欄同時比對 ID 與名稱）
GROUPS = (("all", "全部"), ("P.CMP", "壓縮機"), ("P.EVAP", "蒸發器"), ("P.COND", "冷凝器"), ("P.OUT", "室外側"), ("PUMP", "水泵"),
          ("P.FCU", "FCU"), ("P.T811", "表 8.1.1"), ("P.CW", "冰水"), ("P.HW", "熱水"), ("P.TANK", "水桶"), ("P.CYC", "循環／歷史"),
          ("C03.", "管路（C03）"), ("C04.", "存量（C04）"))


class ParametersTab(EngineeringTab):
    """設備參數。"""

    key, title, icon = "parameters", "設備參數", ft.Icons.TUNE
    cases = ()

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self.group = "all"
        self.editor: ParameterEditor | None = None
        self.assumptions: AssumptionPanel | None = None

    def _on_group(self, value: str) -> None:
        self.group = value
        if self.editor is not None:
            self.editor.query.value = "" if value == "all" else value
        self.touch()

    def render(self) -> list[ft.Control]:
        s = self.session
        if self.editor is None:
            self.editor = ParameterEditor(self.ctx)
        else:
            self.editor.refresh(update=False)
        if self.assumptions is None:
            self.assumptions = AssumptionPanel(self.ctx)
        else:
            self.assumptions.refresh(update=False)
        params = s.all_parameters()
        by_source: dict[str, int] = {}
        for p in params:
            by_source[p["source_type"]] = by_source.get(p["source_type"], 0) + 1
        unknown = [p for p in params if p["si_value"] is None]
        edits = [[e["parameter_id"], fmt(e["from"]), fmt(e["to"]), e["reason"]] if "parameter_id" in e
                 else [f"假設 {e.get('assumption_id', '')}", "—", "；".join(f"{k}={v}" for k, v in e.get("changes", {}).items()), e["reason"]]
                 for e in s.edits]
        return [
            card("參數來源分布", caption("；".join(f"{SOURCE_LABELS.get(k, k)}：{v}" for k, v in sorted(by_source.items()))
                                         + f"；合計 {len(params)} 個。"),
                 caption("文獻推估（L）含類比推估，只代表相似設備；示範與研究假設（E）不是實機參數；未知（F）不補值，相關結果標為部分結果或資料缺口。"),
                 icon=ft.Icons.SOURCE_OUTLINED),
            card("參數怎麼看", caption("1. 先看來源等級：A 實測、B 原廠最可靠；E 研究假設與 F 未知是結果不確定性的主要來源。"),
                 caption("2. 在下方「要修改的參數」選一個參數，會顯示它的用途、數值變大／變小的影響與詳細說明按鈕（？）。"),
                 caption("3. 範圍欄只在有依據時顯示；沒有來源的範圍不會被補上。"), icon=ft.Icons.SCHOOL_OUTLINED),
            card("工程假設與文獻依據", self.assumptions,
                 subtitle="公式驗證與文獻支持不等於實機性能驗證；範圍不是統計信賴區間。", icon=ft.Icons.MENU_BOOK_OUTLINED),
            card(f"未知參數（{len(unknown)}）", PagedTable(["參數 ID", "名稱", "影響（出處／說明）"],
                                                        [[p["parameter_id"], str(p.get("name", "")), str(p.get("source_locator", ""))] for p in unknown],
                                                        [190, 200, 560]), icon=ft.Icons.HELP_OUTLINE),
            card("設備規格與參數", chips(GROUPS, self.group, self._on_group), self.editor, icon=ft.Icons.TUNE),
            card("修改前後比較（相對比較基準）", status_line(cmp := s.comparison()), baseline_bar(self.ctx, self.touch), parameter_table(cmp),
                 caption("「影響案例與重算狀態」顯示讀取此參數的案例是否已依新值重新計算；結果差異見「穩態求解」與「研究分析 → 參數與結果比較」。"),
                 icon=ft.Icons.COMPARE_ARROWS),
            card(f"修改紀錄（{len(edits)}）", PagedTable(["參數", "原值", "新值", "理由"], edits, [190, 110, 110, 420]) if edits
                 else caption("尚無修改。"), icon=ft.Icons.HISTORY),
        ]
