"""冷凍循環與管路頁共用的雙管選型說明。"""

from domain.engineering.piping_design.inputs import PRIMARY_THRESHOLD_M_S
from domain.engineering.piping_design.results import (
    FRICTION_NOTICE, LOW_SC_NOTICE, MAX_SUCTION_DT_K, REFERENCE_DT_K, REFERENCE_SC_K, LineSolution, LiquidFlash,
    ValidCombination,
    design_issues, design_notices, friction_threshold_k, max_thin_dp_share, thin_sizes_vary_by_maker,
)

from domain.engineering.piping_design.catalog import SIZE_IDS

from .heating_view import heating_accepts, heating_warning
from .presentation import Fmt, failure_message, is_outdoor, size_label, thin_check, thin_name
from .session import MIN_SC_K, PipingDesignSession

ALL_FLASH_TEXT = "2～6 分液管都會閃蒸，沒有可用的液管尺寸。"
MIXED_THIN_TEXT = "這個能力的 R410A 機型，各廠細管 2 分、3 分都有，請以原廠說明書為準"


def auto_liquid_notice(session: PipingDesignSession, fmt: Fmt) -> tuple[str, str] | None:
    """顯示目前組合及設計門檻，保留物理失敗和設計未達標的區別。"""
    auto, result = session.auto_sizing, session.result
    if auto is None or result is None:
        return None
    if auto.reason == "全部閃蒸":
        return "er", ALL_FLASH_TEXT
    thin = thin_name(result.conditions)
    if auto.reason == "細管無解":
        return "er", "2～6 分細管都無解。" + failure_message(next(iter(result.liquid_lines.values())), fmt)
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
    rule = (f"細管壓降最多占冷凝與蒸發壓差的 {max_thin_dp_share(result.conditions.fluid):.0%}，其餘留給膨脹閥" if is_outdoor(result.conditions)
            else f"液管沿程最低 SC 須高於 {fmt.delta_t(MIN_SC_K)}")
    limits = (f"{rule}，吸氣管摩擦含彎頭上限 {fmt.pressure_difference(result.suction_limit_pa)}"
              f"（等效 {fmt.delta_t(MAX_SUCTION_DT_K)}）")
    notes = [status, limits]
    if is_outdoor(result.conditions) and thin_sizes_vary_by_maker(result.conditions.fluid, result.conditions.capacity_w):
        notes.append(MIXED_THIN_TEXT)
    warnings = []
    if warm := heating_warning(result, session.selection.liquid_size_id, session.selection.suction_size_id, fmt):
        warnings.append(warm.rstrip("。"))
    if isinstance(combo, ValidCombination):
        notes.append(f"目前最低 SC {fmt.delta_t(combo.liquid.min_margin_k)}" if not combo.liquid.two_phase
                     else "目前{0} {1}".format(*thin_check(combo.liquid, fmt)))
        for name, line in ((thin, combo.liquid), ("吸氣管", combo.suction)):
            if line.dp_total_pa > 100_000 and not line.two_phase:
                warnings.append(f"{name}總壓降超過 {fmt.pressure_difference(100_000)}，請檢查高差與壓降")
            if LOW_SC_NOTICE in design_notices(line):
                warnings.append(f"液管最低 SC 低於參考值 {fmt.delta_t(REFERENCE_SC_K)}，管長或高差增加時可能閃蒸")
            if FRICTION_NOTICE in design_notices(line):
                warnings.append(f"{name}摩擦等效 {dt_text(line.profile[-1].friction_delta_t_k, fmt)}，"
                                f"參考值 {fmt.delta_t(REFERENCE_DT_K)}")
        if FRICTION_NOTICE in design_notices(combo.suction):
            warnings.append(f"COP 相對無管路 {combo.delta_cop_percent:+.1f}%，可改選大一級吸氣管比較")
        oil = combo.suction.oil_return
        if oil and oil.applicable:
            if any(x.threshold_m_s == PRIMARY_THRESHOLD_M_S and not x.met for x in oil.thresholds):
                warnings.append("吸氣上升段未達回油參考流速")
            notes.append("最低負載回油仍須另核對")
    kind = "w" if warnings or auto.reason or session.selection_is_manual else "info" if auto.changed else "ok"
    return kind, "。".join(notes + warnings) + "。"


def dt_text(value, fmt):
    if value is None:
        return "無法換算"
    number, unit = fmt.delta_t_value(value)
    return f"{number:.3f} {unit}"


def sizing_limit(line, result):
    """管徑檢查用的 (實際壓降, 參考或上限)，單位 Pa；兩相細管看總壓降占用的膨脹閥壓差。"""
    if line.two_phase:
        return line.dp_total_pa, line.max_dp_share * line.available_dp_pa
    return line.dp_friction_with_elbows_pa, result.liquid_reference_pa if line.role == "liquid" else result.suction_limit_pa


def sizing_facts(line, limit, fmt):
    if line.two_phase:
        name, value, note = thin_check(line, fmt)
        return (f"總壓降 {fmt.pressure_difference(line.dp_total_pa, 2)} ／ 上限 {fmt.pressure_difference(limit, 2)}",
                f"{name} {value}{note}", f"膨脹閥剩餘壓差 {fmt.pressure_difference(line.available_dp_pa - line.dp_total_pa, 2)}")
    loss = line.dp_friction_with_elbows_pa
    dt = line.profile[-1].friction_delta_t_k
    ratio = f"{loss / limit:.1%}" if limit else "—"
    threshold = friction_threshold_k(line.role)
    label = "上限" if line.role == "suction" else "參考"
    return (f"摩擦含彎頭 {fmt.pressure_difference(loss, 2)} ／ {label} {fmt.pressure_difference(limit, 2)}（{ratio}）",
            f"等效 ΔTsat {dt_text(dt, fmt)} ／ {label} {fmt.delta_t(threshold)}",
            f"溫差餘量 {dt_text(None if dt is None else threshold - dt, fmt)}")


def sizing_status(session, line, limit):
    issues = design_issues(line, limit)
    if issues:
        return "、".join(issues), "w" if limit is not None else ""
    label = "符合條件"
    if not session.selection_is_manual and session.auto_sizing and not session.auto_sizing.reason:
        if getattr(session.auto_sizing.selection, line.role + "_size_id") == line.tube.size_id:
            label = "自動選型"
    notices = design_notices(line)
    return "・".join((label, *notices)), "w" if notices else "ok"


def selection_reasons(session, fmt):
    """Explain the immediately smaller size, without attributing a pair failure to a valid line."""
    auto, study = session.auto_sizing, session.result
    if not auto or not study or auto.reason or session.selection_is_manual:
        return []
    notes = []
    for name, sid, lines, limit in (
        (thin_name(study.conditions), auto.selection.liquid_size_id, study.liquid_lines, None),
        ("吸氣管", auto.selection.suction_size_id, study.suction_lines, study.suction_limit_pa),
    ):
        index = SIZE_IDS.index(sid)
        if index == 0:
            continue
        smaller = SIZE_IDS[index - 1]
        candidate = lines[smaller]
        if not isinstance(candidate, LineSolution):
            why = "沿程閃蒸" if isinstance(candidate, LiquidFlash) else failure_message(candidate, fmt)
        else:
            details = []
            for issue in design_issues(candidate, limit):
                if candidate.two_phase:
                    details.append("占可用壓差 {1}{2}，超過上限".format(*thin_check(candidate, fmt)))
                elif issue == "壓降超限":
                    details.append(f"摩擦壓降 {fmt.pressure_difference(candidate.dp_friction_with_elbows_pa, 2)} 超限"
                                   f"（{dt_text(candidate.profile[-1].friction_delta_t_k, fmt)}）")
                elif issue == "過冷裕量不足":
                    details.append(f"最低 SC {fmt.delta_t(candidate.min_margin_k)} 裕量不足")
                else:
                    details.append(issue)
            if not details and study.heating is not None and not any(
                    heating_accepts(study.heating, *((smaller, other) if lines is study.liquid_lines else (other, smaller))) for other in SIZE_IDS):
                details.append("暖房沒有合格的組合")
            why = "、".join(details) or "未形成符合條件的有效組合"
        notes.append(f"{name} {size_label(smaller)} {why}，選用 {size_label(sid)}。")
    return notes


def performance_values(combo, study, fmt):
    states = combo.cycle.states
    delta = combo.cycle.performance.compressor_power_w - study.baseline.cycle.performance.compressor_power_w
    return fmt.power(delta), f"{states['2'].pressure_pa / states['1'].pressure_pa:.3f}"


def margin_reserve(line, fmt):
    return fmt.delta_t(line.min_margin_k - REFERENCE_SC_K)
