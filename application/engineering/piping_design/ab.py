"""A/B 案例比較：兩個槽位各保存一份凍結快照；之後改表單不會改寫 A 或 B。

- A 可以是「目前結果」或「無管路基準」；B 為調整後的目前結果。
- Δ = B − A；相對改變率 = (B − A)/A × 100%，A 為 0 或無值時只列絕對變化。
- 回油需求比例的差以百分點（pp）表示。兩案用同一參考流速重新評估（只讀各自快照）。
- 任何一邊無效、不適用或未保存時，其餘結果保留，不計算無意義的差。
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace

from domain.engineering.piping_design import MODEL_VERSION
from domain.engineering.piping_design.catalog import CATALOG_VERSION
from domain.engineering.piping_design.inputs import PipeSelection, StudyConditions
from domain.engineering.piping_design.results import Baseline, ValidCombination

from .plain import plain_number
from .presentation import DASH, Fmt, conditions_summary, failure_message, oil_assessment_at, size_label, thin_name
from .session import Freshness, PipingDesignSession


class SlotError(ValueError):
    """無法保存槽位（沒有最新結果、草稿未提交等）。"""


@dataclass(frozen=True)
class CaseSlot:
    """一個凍結的案例快照。"""

    name: str
    kind: str
    """``current``（含管路的目前結果）或 ``baseline``（同工況無管路基準）。"""
    conditions: StudyConditions
    selection: PipeSelection
    fingerprint: str
    model_version: str
    catalog_version: str
    combo: ValidCombination | None
    baseline: Baseline
    reason: str = ""
    """combo 為 None 時的原因（物理無效、資料不足…）。"""


def make_slot(session: PipingDesignSession, name: str, kind: str = "current") -> CaseSlot:
    """由最新、已提交的結果建立槽位。

參數：
    session: 研究。
    name: ``A`` 或 ``B``。
    kind: ``current`` 或 ``baseline``。

回傳：
    CaseSlot。

引發：
    SlotError：沒有結果、結果過期或有尚未提交的修改時。"""
    if session.result is None:
        raise SlotError("尚無計算結果：請先計算再保存")
    if session.draft_dirty or session.freshness != Freshness.FRESH:
        raise SlotError("目前結果已過期或表單有未提交的修改：請先重新計算，再保存為 A／B")
    combo = session.current_combination()
    valid = combo if isinstance(combo, ValidCombination) else None
    reason = "" if valid is not None or combo is None else failure_message(combo, Fmt())
    if kind == "baseline":
        valid, reason = None, ""
    return CaseSlot(name, kind, session.result.conditions, session.selection, session.result_fingerprint or "",
                    MODEL_VERSION, CATALOG_VERSION, valid, session.result.baseline, reason)


def differing_conditions(a: CaseSlot, b: CaseSlot) -> list[str]:
    """兩案不同的輸入條件與管徑（欄位名稱）。

參數：
    a: 槽位 A。
    b: 槽位 B。

回傳：
    欄位名稱清單。"""
    names = [f.name for f in fields(StudyConditions) if getattr(a.conditions, f.name) != getattr(b.conditions, f.name)]
    if "route" in names:  # 總長、高差、彎頭數與位置由路徑推得，不算另外的變因
        names = [n for n in names if n not in ("total_length_m", "vertical_length_m", "elbows_per_line", "indoor_position")]
    if "metering" in names and "heating" in names:  # 膨脹閥在室內時不計算暖房，不算另外的變因
        names.remove("heating")
    if a.kind == "current" and b.kind == "current":
        if a.selection.liquid_size_id != b.selection.liquid_size_id:
            names.append("liquid_size_id")
        if a.selection.suction_size_id != b.selection.suction_size_id:
            names.append("suction_size_id")
    return names


def _metrics(slot: CaseSlot, ref: float) -> dict[str, float | None]:
    base = slot.baseline.cycle.performance
    if slot.combo is None:
        if slot.kind != "baseline":
            return {}
        return {"cop": base.cop, "capacity": base.capacity_w, "power": base.compressor_power_w,
                "flow": base.mass_flow_kg_s}
    c = slot.combo
    perf = c.cycle.performance
    oil, item = oil_assessment_at(c, ref)
    applicable = oil is not None and oil.applicable and item is not None
    return {
        "cop": perf.cop, "capacity": perf.capacity_w, "power": perf.compressor_power_w, "flow": perf.mass_flow_kg_s,
        "dp_liquid_friction": c.liquid.dp_friction_with_elbows_pa, "dp_liquid_elev": c.liquid.dp_elevation_pa,
        "dp_liquid": c.liquid.dp_total_pa, "dp_suction_friction": c.suction.dp_friction_with_elbows_pa,
        "dp_suction_elev": c.suction.dp_elevation_pa, "dp_suction": c.suction.dp_total_pa,
        "min_sc": None if c.liquid.two_phase else c.liquid.min_margin_k,
        "thin_share": None if c.liquid.dp_share is None else c.liquid.dp_share * 100.0, "velocity": c.suction.max_velocity_m_s,
        "riser_vmin": oil.min_riser_velocity_m_s if applicable else None,
        "oil_flow": item.minimum_mass_flow_kg_s if applicable else None,
        "oil_ratio": item.demand_ratio * 100.0 if applicable else None,
    }


# (鍵, 名稱, 格式函式名稱, 單位種類)；單位種類決定 Δ 的格式與是否計算相對改變率
ROWS = (
    ("cop", "COP", "number", "x"), ("capacity", "製冷量", "power", "x"), ("power", "壓縮機功率", "power", "x"),
    ("flow", "研究質量流率", "mass_flow", "x"),
    ("dp_liquid_friction", "液管 摩擦＋彎頭", "pressure_difference", "signed"),
    ("dp_liquid_elev", "液管 靜壓（帶號）", "pressure_difference", "signed"),
    ("dp_liquid", "液管 總壓差", "pressure_difference", "signed"),
    ("dp_suction_friction", "吸氣管 摩擦＋彎頭", "pressure_difference", "signed"),
    ("dp_suction_elev", "吸氣管 靜壓（帶號）", "pressure_difference", "signed"),
    ("dp_suction", "吸氣管 總壓差", "pressure_difference", "signed"),
    ("min_sc", "液管最低過冷度", "delta_t", "x"),
    ("thin_share", "細管占可用壓差（差以 pp 表示）", "percent_points", "pp"), ("velocity", "吸氣管最大流速", "velocity", "x"),
    ("riser_vmin", "上升段最低流速", "velocity", "x"), ("oil_flow", "回油最低質量流率需求", "mass_flow", "x"),
    ("oil_ratio", "回油需求比例（差以 pp 表示）", "percent_points", "pp"),
)


def _rows(ma: dict, mb: dict):
    """適用的列：過冷度與細管占比依膨脹閥位置擇一，兩案都沒有細管占比時不列，反之亦然。"""
    share = any(m.get("thin_share") is not None for m in (ma, mb))
    margin = any(m.get("min_sc") is not None for m in (ma, mb)) or not share
    return [row for row in ROWS if (row[0] != "thin_share" or share) and (row[0] != "min_sc" or margin)]


def _thin(a: CaseSlot | None, b: CaseSlot | None) -> str:
    """兩案較細那條管的共同名稱。"""
    names = {thin_name(slot.conditions) for slot in (a, b) if slot is not None} or {"液管"}
    return names.pop() if len(names) == 1 else "液管／細管"


def _show(value: float | None, fn: str, fmt: Fmt) -> str:
    if value is None:
        return DASH
    if fn == "percent_points":
        return f"{value:.1f}%"
    if fn == "number":
        return fmt.number(value, 4)
    return getattr(fmt, fn)(value)


def compare_rows(a: CaseSlot | None, b: CaseSlot | None, fmt: Fmt, oil_ref: float = 7.62) -> list[list[str]]:
    """比較表：項目、A、B、Δ（B−A）、相對改變。

只有 A、B 都有數值時才算差；回油專屬項在任一邊不適用時顯示「不適用」，不是 0。

參數：
    a: 槽位 A（可為 None）。
    b: 槽位 B（可為 None）。
    fmt: 格式化器。
    oil_ref: 兩案共用的回油參考流速。

回傳：
    表格列。"""
    ma = _metrics(a, oil_ref) if a is not None else {}
    mb = _metrics(b, oil_ref) if b is not None else {}
    rows = []
    for key, label, fn, kind in _rows(ma, mb):
        va, vb = ma.get(key), mb.get(key)
        delta = rel = DASH
        if va is not None and vb is not None:
            diff = vb - va
            if kind == "pp":
                delta = f"{diff:+.1f} pp"
            else:
                delta = _signed(diff, fn, fmt)
                if va != 0 and kind != "signed":
                    rel = f"{diff / va * 100.0:+.2f}%"
                elif va != 0:
                    rel = f"{diff / abs(va) * 100.0:+.2f}%"
        rows.append([label if key == "min_sc" else label.replace("液管", _thin(a, b)), _cell(va, key, ma, fn, fmt), _cell(vb, key, mb, fn, fmt), delta, rel])
    return rows


def _cell(value: float | None, key: str, metrics: dict, fn: str, fmt: Fmt) -> str:
    """單格顯示：有值顯示數值；回油專屬項在有效案例中無值＝不適用；其餘無值＝—。"""
    if value is not None:
        return _show(value, fn, fmt)
    if key in ("riser_vmin", "oil_flow", "oil_ratio") and "dp_liquid" in metrics:
        return "不適用"
    return DASH


def _signed(diff: float, fn: str, fmt: Fmt) -> str:
    text = _show(diff, fn, fmt)
    return text if text.startswith(("-", "+", "−")) else "+" + text


def slot_lines(slot: CaseSlot | None, fmt: Fmt) -> list[str]:
    """槽位的工況摘要（輸入、管徑、版本、類型、狀態）。

參數：
    slot: 槽位或 None。
    fmt: 格式化器。

回傳：
    文字行。"""
    if slot is None:
        return ["尚未保存"]
    kind = "無管路基準" if slot.kind == "baseline" else "含管路的目前結果"
    pipes = "—" if slot.kind == "baseline" else (
        f"{thin_name(slot.conditions)} {size_label(slot.selection.liquid_size_id)}／吸氣管 {size_label(slot.selection.suction_size_id)}")
    lines = [f"類型：{kind}", conditions_summary(slot.conditions, None, None, fmt), f"管徑：{pipes}",
             f"版本：{slot.model_version}／{slot.catalog_version}／指紋 {slot.fingerprint[:8]}"]
    if slot.reason:
        lines.append(f"此案例無效：{slot.reason}（沒有 COP，不計算差異）")
    return lines


CONDITION_LABELS = {
    "liquid_size_id": "液管管徑", "suction_size_id": "吸氣管管徑", "indoor_position": "室內機位置",
    "total_length_m": "管路總長", "vertical_length_m": "垂直高差", "subcooling_k": "過冷度",
    "superheat_k": "過熱度", "capacity_w": "製冷量", "evaporating_temperature_k": "蒸發溫度",
    "condensing_temperature_k": "冷凝溫度", "isentropic_efficiency": "等熵效率", "segments": "分段數",
    "roughness_m": "粗糙度", "elbows_per_line": "彎頭數", "elbow_le_over_d": "彎頭 Le/D", "fluid": "冷媒",
    "reference_state": "基準狀態", "oil_thresholds_m_s": "回油門檻", "metering": "膨脹閥位置", "heating": "暖房工況（只影響暖房）",
    "route": "管路路徑",
}


def condition_label(name: str) -> str:
    """條件欄位的中文名稱（找不到時原樣回傳）。"""
    return CONDITION_LABELS.get(name, name)


def attribution_hint(a: CaseSlot | None, b: CaseSlot | None) -> str:
    """是否為單變因比較的提示。

參數：
    a: 槽位 A。
    b: 槽位 B。

回傳：
    提示文字（空字串表示無需提示）。"""
    if a is None or b is None:
        return ""
    names = differing_conditions(a, b)
    if a.kind == "baseline":
        return "A 是無管路基準：差異包含管長、彎頭與高差等全部管路效應，不能歸因於單一管徑。"
    if len(names) == 0:
        return "A、B 的輸入與管徑相同。"
    if len(names) > 1:
        return f"A、B 有 {len(names)} 項條件不同（{'、'.join(condition_label(n) for n in names)}）：不是單變因比較，不能把差異歸因於其中一項。"
    return f"單變因比較：只有{condition_label(names[0])}不同。"


def compare_chart_specs(a: CaseSlot | None, b: CaseSlot | None, fmt: Fmt, oil_ref: float = 7.62):
    """同單位的比較圖規格（A、B 兩個類別；缺值保留原因）。

參數：
    a: 槽位 A。
    b: 槽位 B。
    fmt: 格式化器。
    oil_ref: 回油參考流速。

回傳：
    ChartSpec 清單。"""
    from .comparison import ChartSeries, ChartSpec, thin_refs

    ma = _metrics(a, oil_ref) if a is not None else {}
    mb = _metrics(b, oil_ref) if b is not None else {}
    cats = ("A", "B")
    gaps = tuple("" if m else "未保存／無效" for m in (ma, mb))
    tag = f"A/B 比較｜回油參考 {plain_number(oil_ref, 6)} m/s"

    def pair(key, conv=lambda v: v):
        return tuple(None if m.get(key) is None else conv(m[key]) for m in (ma, mb))

    pu = fmt.pressure_difference_value(0.0)[1]
    return [
        ChartSpec("ab_cop", "COP", "COP（無因次）", cats, (ChartSeries("COP", pair("cop")),), gaps, (), tag),
        ChartSpec("ab_dp", "總壓差（帶號）", f"壓差（{pu}）", cats, (
            ChartSeries(_thin(a, b), pair("dp_liquid", lambda v: fmt.pressure_difference_value(v)[0])),
            ChartSeries("吸氣管", pair("dp_suction", lambda v: fmt.pressure_difference_value(v)[0]))), gaps,
            (("0", 0.0),), tag, zero_based=False, signed=True),
        ChartSpec("ab_sc", "細管占可用壓差", "占比（%）", cats, (ChartSeries("占比", pair("thin_share")),), gaps,
                  thin_refs(*(s.conditions.fluid for s, m in ((a, ma), (b, mb)) if m.get("thin_share") is not None)), tag) if any(m.get("thin_share") is not None for m in (ma, mb)) else
        ChartSpec("ab_sc", "液管最低過冷度", f"最低 SC（{fmt.delta_t_value(0.0)[1]}）", cats,
                  (ChartSeries("最低 SC", pair("min_sc", lambda v: fmt.delta_t_value(v)[0])),), gaps,
                  (("SC = 0", 0.0),), tag, signed=True),
        ChartSpec("ab_oil", "回油需求比例", "需求比例（%）", cats, (ChartSeries("需求比例", pair("oil_ratio")),),
                  tuple(g or ("不適用" if m and m.get("oil_ratio") is None else "") for g, m in zip(gaps, (ma, mb))),
                  (("100%", 100.0),), tag + "｜僅流速篩查"),
    ]


# ----- 畫面用的分組比較表與長條資料（純排版資料；數值與上面的 compare_rows 同源）-----
ROW_GROUPS = {
    "cop": "性能", "capacity": "性能", "power": "性能", "flow": "性能",
    "dp_liquid_friction": "液管", "dp_liquid_elev": "液管", "dp_liquid": "液管", "min_sc": "液管", "thin_share": "液管",
    "dp_suction_friction": "吸氣管", "dp_suction_elev": "吸氣管", "dp_suction": "吸氣管", "velocity": "吸氣管",
    "riser_vmin": "回油", "oil_flow": "回油", "oil_ratio": "回油",
}
GROUP_ORDER = ("性能", "液管", "吸氣管", "回油")


@dataclass(frozen=True)
class CompareRow:
    """分組比較表的一列；``rel_share`` 是相對改變的 ±100% 置中差異條（-1～1，沒有時為 None）。"""

    group: str
    label: str
    a: str
    b: str
    delta: str
    rel: str
    rel_share: float | None


def compare_table(a: CaseSlot | None, b: CaseSlot | None, fmt: Fmt, oil_ref: float = 7.62) -> list[CompareRow]:
    """依「性能／液管／吸氣管／回油」分組的比較表；差異條不分好壞。"""
    ma = _metrics(a, oil_ref) if a is not None else {}
    mb = _metrics(b, oil_ref) if b is not None else {}
    out = []
    for (key, label, _fn, kind), row in zip(_rows(ma, mb), compare_rows(a, b, fmt, oil_ref), strict=True):
        va, vb = ma.get(key), mb.get(key)
        share = None
        if va is not None and vb is not None and va != 0 and kind != "pp":
            share = max(-1.0, min(1.0, (vb - va) / abs(va)))
        out.append(CompareRow(ROW_GROUPS[key], row[0], row[1], row[2], row[3], row[4], share))
    ordered = sorted(out, key=lambda r: GROUP_ORDER.index(r.group))  # 穩定排序：同組項目維持原順序
    return [replace(r, group=_thin(a, b)) if r.group == "液管" else r for r in ordered]


def differing_pipes(a: CaseSlot | None, b: CaseSlot | None) -> tuple[bool, bool]:
    """(液管管徑不同, 吸氣管管徑不同)；任一案是無管路基準或尚未保存時為 (False, False)。"""
    if a is None or b is None or a.kind != "current" or b.kind != "current":
        return False, False
    return (a.selection.liquid_size_id != b.selection.liquid_size_id,
            a.selection.suction_size_id != b.selection.suction_size_id)


@dataclass(frozen=True)
class BarEntry:
    """比較長條的一條：``share`` 為 0～1（相對同一組最大絕對值）。"""

    label: str
    value_text: str
    share: float


@dataclass(frozen=True)
class BarGroup:
    """一組並排長條（A、B 兩案）；沒有可畫的值時 ``empty`` 為說明文字。"""

    title: str
    entries: tuple[BarEntry, ...]
    empty: str = ""


def compare_bars(a: CaseSlot | None, b: CaseSlot | None, fmt: Fmt, oil_ref: float = 7.62) -> list[BarGroup]:
    """四組簡單長條（COP、總壓差、液管最低過冷度、回油需求比例）；免算圖、深淺色模式一致。"""
    if a is None or b is None:
        return []
    ma, mb = _metrics(a, oil_ref), _metrics(b, oil_ref)

    def group(title: str, key: str, fn: str, empty: str) -> BarGroup:
        pairs = [(name, m.get(key)) for name, m in (("A", ma), ("B", mb))]
        if any(v is None for _n, v in pairs):
            return BarGroup(title, (), empty)
        top = max(abs(v) for _n, v in pairs) or 1.0
        return BarGroup(title, tuple(BarEntry(n, _show(v, fn, fmt), abs(v) / top) for n, v in pairs))

    without = [name for name, m in (("A", ma), ("B", mb)) if m.get("oil_ratio") is None]
    if "dp_liquid" not in ma or "dp_liquid" not in mb:
        oil_note = "其中一案沒有這一項。"
    elif len(without) == 2:
        oil_note = "兩案都不適用（沒有上升段），沒有可繪製的有效值。"
    else:
        oil_note = f"{''.join(without)} 案沒有吸氣上升段、不適用，無法並列；另一案的數值請看比較表。"
    dp = []
    if "dp_liquid" in ma and "dp_liquid" in mb:
        top = max(abs(m[k]) for m in (ma, mb) for k in ("dp_liquid", "dp_suction")) or 1.0
        for name, m in (("A", ma), ("B", mb)):
            dp.append(BarEntry(f"{name} {_thin(a, b)}", _show(m["dp_liquid"], "pressure_difference", fmt), abs(m["dp_liquid"]) / top))
            dp.append(BarEntry(f"{name} 吸氣管", _show(m["dp_suction"], "pressure_difference", fmt), abs(m["dp_suction"]) / top))
    return [group("COP", "cop", "number", "其中一案沒有 COP。"),
            BarGroup("總壓差（帶號）", tuple(dp), "" if dp else "無管路基準沒有管路壓降。"),
            group("細管占可用壓差", "thin_share", "percent_points", "其中一案沒有兩相細管，無法並列。")
            if any(m.get("thin_share") is not None for m in (ma, mb)) else
            group("液管最低過冷度", "min_sc", "delta_t", "無管路基準沒有液管。"),
            group("回油需求比例", "oil_ratio", "percent_points", oil_note)]
