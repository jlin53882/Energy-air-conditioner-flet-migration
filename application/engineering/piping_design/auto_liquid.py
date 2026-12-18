"""液管自動選為最小不閃蒸尺寸的畫面說明（分頁 1 結果列與分頁 2 選型處共用同一段文字）。"""

from __future__ import annotations

from domain.engineering.piping_design.results import LiquidFlash

from .presentation import Fmt, failure_message, size_label
from .session import PipingDesignSession

ALL_FLASH_TEXT = "2～6 分液管都會閃蒸，沒有可用的液管尺寸（維持物理無效，不拿別的數值補上）。"
NO_SIZE_TEXT = "2～6 分液管都沒有可確認全程維持過冷的解（不全是閃蒸），維持物理無效；原因："


def auto_liquid_notice(session: PipingDesignSession, fmt: Fmt) -> tuple[str, str] | None:
    """液管選定說明。

參數：
    session: 研究（需要結果與自動選定紀錄）。
    fmt: 格式化器。

回傳：
    (種類 ok／info／w／er, 文字)；尚無結果時為 None。"""
    auto, result = session.auto_liquid, session.result
    if auto is None or result is None:
        return None
    if auto.chosen_id is None:
        if auto.all_flash:
            return "er", ALL_FLASH_TEXT
        return "er", NO_SIZE_TEXT + (failure_message(auto.first_failure, fmt) if auto.first_failure is not None else "不明")
    line = result.liquid_lines[auto.chosen_id]
    name = size_label(auto.chosen_id)
    basis = f"2～6 分中最小不閃蒸，沿程最低 SC {fmt.delta_t(line.min_margin_k)}"
    if session.liquid_is_manual:
        return "w", (f"液管是手動選的 {size_label(session.selection.liquid_size_id)}（不是自動選定的 {name}）；"
                     "下次按「計算」會重設為最小不閃蒸尺寸。")
    if not auto.changed:
        return "ok", f"液管已自動選為 {name}（{basis}）。"
    if auto.previous_event is not None:
        verb = "會閃蒸" if isinstance(auto.previous_event, LiquidFlash) else "無法求解"
        why = f"原 {size_label(auto.previous_id)} {verb}：{failure_message(auto.previous_event, fmt)}"
    else:
        why = f"原 {size_label(auto.previous_id)} 雖然不閃蒸，但一律使用最小不閃蒸尺寸"
    return "info", f"液管已自動改為 {name}（{basis}）。{why}"
