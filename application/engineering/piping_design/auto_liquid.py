"""冷凍循環與管路頁共用的雙管選型說明。"""

from domain.engineering.piping_design.inputs import PRIMARY_THRESHOLD_M_S
from domain.engineering.piping_design.results import LineSolution, LiquidFlash, ValidCombination

from .presentation import Fmt, failure_message, size_label
from .session import MIN_SC_K, PipingDesignSession

ALL_FLASH_TEXT = "2～6 分液管都會閃蒸，沒有可用的液管尺寸。"


def auto_liquid_notice(session: PipingDesignSession, fmt: Fmt) -> tuple[str, str] | None:
    """顯示目前組合及設計門檻，保留物理失敗和設計未達標的區別。"""
    auto, result = session.auto_sizing, session.result
    if auto is None or result is None:
        return None
    if auto.reason == "全部閃蒸":
        return "er", ALL_FLASH_TEXT
    if auto.reason == "液管無解":
        event = next(x for x in result.liquid_lines.values() if not isinstance(x, LiquidFlash))
        return "er", "液管均無解（不全是閃蒸）。" + failure_message(event, fmt)
    combo = session.current_combination()
    status = "手動選擇，下次計算會重新自動選型" if session.selection_is_manual else "自動選型"
    if auto.reason:
        status = ("手動選擇，" if session.selection_is_manual else "") + "未達選型條件，" + auto.reason
        if auto.reason == "液管過冷裕量不足":
            best = max(x.min_margin_k for x in result.liquid_lines.values() if isinstance(x, LineSolution))
            status += f"（各管徑中最高的沿程最低 SC {fmt.delta_t(best)}）"
        status += "，僅供比較" if isinstance(combo, ValidCombination) else "，目前組合無效"
    elif auto.changed and not session.selection_is_manual:
        old = result.liquid_lines[auto.previous.liquid_size_id]
        if not isinstance(old, LineSolution):
            status += f"（原 {size_label(auto.previous.liquid_size_id)} {failure_message(old, fmt)}）"
    limits = (f"沿程最低 SC 須高於 {fmt.delta_t(MIN_SC_K)}，摩擦含彎頭上限（等效 {fmt.delta_t(1.0)}）"
              f"液管 {fmt.pressure_difference(result.liquid_limit_pa)}、吸氣管 {fmt.pressure_difference(result.suction_limit_pa)}")
    notes = [status, limits]
    warnings = []
    if isinstance(combo, ValidCombination):
        notes.append(f"目前最低 SC {fmt.delta_t(combo.liquid.min_margin_k)}")
        for name, line in (("液管", combo.liquid), ("吸氣管", combo.suction)):
            if line.dp_total_pa > 100_000:
                warnings.append(f"{name}總壓降超過 {fmt.pressure_difference(100_000)}，請檢查高差與壓降")
        oil = combo.suction.oil_return
        if oil and oil.applicable:
            if any(x.threshold_m_s == PRIMARY_THRESHOLD_M_S and not x.met for x in oil.thresholds):
                warnings.append("吸氣上升段未達回油參考流速")
            notes.append("最低負載回油仍須另核對")
    kind = "w" if warnings or auto.reason or session.selection_is_manual else "info" if auto.changed else "ok"
    return kind, "。".join(notes + warnings) + "。"
