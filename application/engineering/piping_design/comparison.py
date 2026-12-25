"""管徑比較圖表資料：由研究結果組成與繪圖無關的資料規格（顯示單位已換算）。

所有數值都來自 StudyResult 的全精度結果；無效、缺資料與不適用的管徑以 ``None`` 與狀態文字表示，
圖上不畫成 0、不連線、不內插。本模組不做物理計算，只做挑選、帶號整理與單位換算。
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from domain.engineering.piping_design.catalog import IN_TO_M, SIZE_IDS, catalog_entry
from domain.engineering.piping_design.results import (
    REFERENCE_DT_K, REFERENCE_SC_K, LineSolution, ValidCombination, friction_threshold_k, max_thin_dp_share,
)
from domain.engineering.piping_design.study import StudyResult
from domain.units import engineering_units as eu

from .plain import plain_number
from .presentation import DASH, STATUS_LABELS, Fmt, is_outdoor, oil_assessment_at, size_label, status_of, thin_name


@dataclass(frozen=True)
class ChartSeries:
    """一組同單位的數列；``None`` 代表該管徑無值（原因在 ``ChartSpec.gaps``）。"""

    name: str
    values: tuple[float | None, ...]


@dataclass(frozen=True)
class ChartSpec:
    """與繪圖函式庫無關的圖表規格（可雜湊，供快取）。"""

    key: str
    title: str
    ylabel: str
    categories: tuple[str, ...]
    series: tuple[ChartSeries, ...]
    gaps: tuple[str, ...] = ()
    """與 categories 同長：該類別沒有值時的原因（有值為空字串）。"""
    ref_lines: tuple[tuple[str, float], ...] = ()
    caption: str = ""
    zero_based: bool = True
    signed: bool = False
    stacked_first: int = 0
    """前幾個數列是正向堆疊（其餘獨立並排）；0 表示全部並排。"""
    kind: str = "bar"
    """``bar``（分類軸）或 ``line``（數值軸，無值處斷線、不內插）。"""
    xs: tuple[float, ...] = ()
    xlabel: str = "管徑"


def _gap(combo) -> str:
    return STATUS_LABELS[status_of(combo)]


def _categories() -> tuple[str, ...]:
    return tuple(f"{catalog_entry(sid).label}\n{catalog_entry(sid).nominal_label}" for sid in SIZE_IDS)


def _context(result: StudyResult, liquid_id: str, tag: str) -> str:
    c = result.conditions
    return (f"{thin_name(c)} {size_label(liquid_id)}｜L={plain_number(c.total_length_m, 6)} m、垂直 {c.vertical_ratio:.0%}、"
            f"室內機在{'上' if c.net_height_m > 0 else ('下' if c.net_height_m < 0 else '同高')}｜{tag[:8]}")


def _valid(result: StudyResult, liquid_id: str):
    return [result.combination(liquid_id, sid) for sid in SIZE_IDS]


def suction_charts(result: StudyResult, liquid_id: str, fmt: Fmt, tag: str = "") -> list[ChartSpec]:
    """吸氣管並列比較：COP、ΔCOP、摩擦＋彎頭與靜壓、流速四張圖。

參數：
    result: 研究結果。
    liquid_id: 固定液管。
    fmt: 格式化器（決定單位）。
    tag: 結果指紋（標在圖上）。

回傳：
    四張 ChartSpec。"""
    combos = _valid(result, liquid_id)
    gaps = tuple("" if isinstance(c, ValidCombination) else _gap(c) for c in combos)
    cats, ctx = _categories(), _context(result, liquid_id, tag)
    baseline = result.baseline.cycle.performance.cop

    def pick(getter):
        return tuple(getter(c) if isinstance(c, ValidCombination) else None for c in combos)

    pressure_label = fmt.pressure_difference_value(0.0)[1]
    velocity_label = fmt.velocity_value(0.0)[1]

    def pv(pa):
        return fmt.pressure_difference_value(pa)[0]

    def vv(v):
        return fmt.velocity_value(v)[0]

    def riser(c):
        oil = c.suction.oil_return
        return vv(oil.min_riser_velocity_m_s) if oil is not None and oil.applicable else None

    return [
        ChartSpec("suction_cop", "理論 COP vs 吸氣管尺寸", "COP（無因次）", cats,
                  (ChartSeries("COP", pick(lambda c: c.cycle.performance.cop)),), gaps,
                  (("無管路基準", baseline),), ctx),
        ChartSpec("suction_delta_cop", "相對無管路基準的 ΔCOP", "ΔCOP（%）＝(COP−COP₀)/COP₀", cats,
                  (ChartSeries("ΔCOP", pick(lambda c: c.delta_cop_percent)),), gaps, (("0（無差異）", 0.0),),
                  ctx + "｜負值＝COP 低於無管路基準", zero_based=False, signed=True),
        ChartSpec("suction_dp", "吸氣管壓差分解（帶號）", f"壓差（{pressure_label}）", cats, (
            ChartSeries("摩擦＋彎頭", pick(lambda c: pv(c.suction.dp_friction_with_elbows_pa))),
            ChartSeries("靜壓（負＝壓力回升）", pick(lambda c: pv(c.suction.dp_elevation_pa))),
            ChartSeries("總壓差 P_in−P_out", pick(lambda c: pv(c.suction.dp_total_pa)))), gaps, (("0", 0.0),),
            ctx, zero_based=False, signed=True),
        ChartSpec("suction_velocity", "吸氣管流速", f"流速（{velocity_label}）", cats, (
            ChartSeries("全管最大流速", pick(lambda c: vv(c.suction.max_velocity_m_s))),
            ChartSeries("上升段最低流速（不適用不畫）", pick(riser))), gaps, (), ctx + "｜回油門檻只用於上升段"),
    ]


def marginal_rows(result: StudyResult, liquid_id: str, fmt: Fmt) -> list[list[str]]:
    """相鄰有效吸氣管尺寸的邊際效益（跨過無效／缺資料尺寸時標示實際比較基準）。

參數：
    result: 研究結果。
    liquid_id: 固定液管。
    fmt: 格式化器。

回傳：
    表格列：尺寸、比較基準、COP 差、相對改善%。"""
    rows: list[list[str]] = []
    previous: tuple[str, float] | None = None
    best = max((c.cycle.performance.cop for c in _valid(result, liquid_id) if isinstance(c, ValidCombination)), default=None)
    for sid, combo in zip(SIZE_IDS, _valid(result, liquid_id)):
        if not isinstance(combo, ValidCombination):
            rows.append([size_label(sid), _gap(combo), DASH, DASH])
            continue
        cop = combo.cycle.performance.cop
        mark = "（有效候選中最高 COP）" if best is not None and cop == best else ""
        if previous is None:
            rows.append([size_label(sid) + mark, "—（第一個有效尺寸）", DASH, DASH])
        else:
            base_id, base_cop = previous
            rows.append([size_label(sid) + mark, f"相對 {size_label(base_id)}", f"{cop - base_cop:+.4f}",
                         f"{(cop - base_cop) / base_cop * 100.0:+.2f}%"])
        previous = (sid, cop)
    return rows


def thin_refs(*fluids: str) -> tuple[tuple[str, float], ...]:
    """細管占比圖的上限線（%）；比較的冷媒上限不同時各畫一條。"""
    return tuple((f"上限 {x:.0%}", x * 100) for x in sorted({max_thin_dp_share(fluid) for fluid in fluids}))


def thin_chart(result: StudyResult, key: str, note: str) -> ChartSpec:
    """室外節流：各細管總壓降占可用壓差（P_c − P_e）的比例。"""
    lines = [result.liquid_lines[sid] for sid in SIZE_IDS]
    return ChartSpec(key, "細管占可用壓差", "占比（%）", _categories(),
                     (ChartSeries("占比", tuple(x.dp_share * 100 if isinstance(x, LineSolution) else None for x in lines)),),
                     tuple("" if isinstance(x, LineSolution) else STATUS_LABELS[status_of(x)] for x in lines),
                     thin_refs(result.conditions.fluid), note)


def liquid_chart(result: StudyResult, fmt: Fmt, tag: str = "") -> ChartSpec:
    """液管沿程最低過冷度（SC＝0 為閃蒸邊界）。

參數：
    result: 研究結果。
    fmt: 格式化器。

回傳：
    ChartSpec。"""
    if is_outdoor(result.conditions):
        return thin_chart(result, "liquid_min_sc", f"固定工況｜{tag[:8]}｜均相流估算，不代表實機合規")
    values, gaps = [], []
    for sid in SIZE_IDS:
        line = result.liquid_lines[sid]
        if isinstance(line, LineSolution):
            values.append(fmt.delta_t_value(line.min_margin_k)[0])
            gaps.append("")
        else:
            values.append(None)
            gaps.append(STATUS_LABELS[status_of(line)])
    unit = fmt.delta_t_value(0.0)[1]
    return ChartSpec("liquid_min_sc", "液管沿程最低過冷度", f"最低 SC（{unit}）", _categories(),
                     (ChartSeries("最低 SC", tuple(values)),), tuple(gaps), sc_refs(fmt),
                     f"固定工況｜{tag[:8]}｜僅依研究單相條件，不代表實機合規")


def pressure_chart(result: StudyResult, role: str, fmt: Fmt, tag: str = "") -> ChartSpec:
    """單管壓差分解（直管、彎頭、靜壓與總壓差，帶號）。

參數：
    result: 研究結果。
    role: ``liquid`` 或 ``suction``。
    fmt: 格式化器。

回傳：
    ChartSpec。"""
    lines = result.liquid_lines if role == "liquid" else result.suction_lines
    unit = fmt.pressure_difference_value(0.0)[1]
    cols: dict[str, list] = {"直管摩擦": [], "彎頭": [], "靜壓（負＝回升）": [], "總壓差": []}
    outdoor = role == "liquid" and is_outdoor(result.conditions)
    if outdoor:
        cols = {"直管摩擦": [], "彎頭": [], "靜壓（負＝回升）": [], "加速": [], "總壓差": []}
    gaps = []
    for sid in SIZE_IDS:
        line = lines[sid]
        if isinstance(line, LineSolution):
            for name, pa in zip(cols, (
                    line.dp_friction_pa, line.dp_elbows_pa, line.dp_elevation_pa,
                    *((line.dp_acceleration_pa,) if outdoor else ()), line.dp_total_pa), strict=True):
                cols[name].append(fmt.pressure_difference_value(pa)[0])
            gaps.append("")
        else:
            for name in cols:
                cols[name].append(None)
            gaps.append(STATUS_LABELS[status_of(line)])
    name = thin_name(result.conditions) if role == "liquid" else "吸氣管"
    return ChartSpec(f"dp_{role}", f"{name}壓差分解（ΔP＝P_in−P_out）", f"壓差（{unit}）", _categories(),
                     tuple(ChartSeries(n, tuple(v)) for n, v in cols.items()), tuple(gaps), (("0", 0.0),),
                     f"{tag[:8]}｜總壓差＝直管＋彎頭＋靜壓{'＋加速' if outdoor else ''}；不是絕對壓力", zero_based=False, signed=True)


def oil_charts(result: StudyResult, liquid_id: str, ref: float, fmt: Fmt, tag: str = "") -> list[ChartSpec]:
    """回油專項：COP、上升段最低流速（含參考線）、需求比例（含 100% 線）。

參數：
    result: 研究結果。
    liquid_id: 固定液管。
    ref: 選用的參考流速（m/s）。
    fmt: 格式化器。

回傳：
    三張 ChartSpec。"""
    combos = _valid(result, liquid_id)
    cats, ctx = _categories(), _context(result, liquid_id, tag)
    cop, vmin, ratio, gaps = [], [], [], []
    for combo in combos:
        if not isinstance(combo, ValidCombination):
            cop.append(None), vmin.append(None), ratio.append(None), gaps.append(_gap(combo))
            continue
        cop.append(combo.cycle.performance.cop)
        oil, item = oil_assessment_at(combo, ref)
        if oil is None or not oil.applicable or item is None:
            vmin.append(None), ratio.append(None), gaps.append("不適用（無吸氣上升段）")
        else:
            vmin.append(fmt.velocity_value(oil.min_riser_velocity_m_s)[0]), ratio.append(item.demand_ratio * 100.0), gaps.append("")
    cop_gaps = tuple("" if not isinstance(c, type(None)) and isinstance(c, ValidCombination) else _gap(c) for c in combos)
    unit = fmt.velocity_value(0.0)[1]
    return [
        ChartSpec("oil_cop", "理論 COP", "COP（無因次）", cats, (ChartSeries("COP", tuple(cop)),), cop_gaps, (), ctx),
        ChartSpec("oil_vmin", "吸氣上升段最低流速", f"流速（{unit}）", cats, (ChartSeries("上升段最低流速", tuple(vmin)),),
                  tuple(gaps), ((f"參考 {fmt.velocity_value(ref)[0]:.2f} {unit}", fmt.velocity_value(ref)[0]),),
                  ctx + "｜只取吸氣上升段取樣點"),
        ChartSpec("oil_ratio", "回油需求比例", "最低質量流率需求 ÷ 研究質量流率（%）", cats,
                  (ChartSeries("需求比例", tuple(ratio)),), tuple(gaps), (("100%（目前研究流量）", 100.0),),
                  ctx + "｜≤100%＝達到流速參考，非回油保證"),
    ]


def spec_rows(fmt: Fmt) -> list[list[str]]:
    """管規表（含壁厚與流通截面積）。

參數：
    fmt: 格式化器。

回傳：
    表格列。"""
    rows = []
    for sid in SIZE_IDS:
        e = catalog_entry(sid)
        area = e.flow_area_m2
        rows.append([
            e.label, e.nominal_label, fmt.diameter(e.outer_diameter_m),
            DASH if e.wall_in is None else fmt.diameter(e.wall_in * IN_TO_M),
            "待核對" if e.inner_diameter_in is None else fmt.diameter(e.inner_diameter_in * IN_TO_M),
            DASH if area is None else (f"{eu.m2_to_in2(area):.4f} in²" if fmt.ip else f"{area * 1e6:.2f} mm²"),
            "已核對" if e.verification_status == "verified" else "資料待核對（不可計算）", "軟質退火盤管（ACR）", e.source_id,
        ])
    return rows


def sweep_charts(result, fmt: Fmt) -> list[ChartSpec]:
    """敏感度掃描圖：每個指標一張，共用同一個 X 軸；無效點斷線並標原因，不當零值。

參數：
    result: SweepResult。
    fmt: 格式化器。

回傳：
    ChartSpec 清單。"""
    from .sweep import MODES, status_label

    request = result.request
    points = result.points
    numeric = request.mode != "diameter"
    cats = tuple(p.label for p in points)
    xs = tuple(p.x for p in points) if numeric else ()
    if request.mode == "length":
        xs, xlabel = tuple(fmt.length_value(p.x)[0] for p in points), f"總長（{fmt.length_unit()}）"
    elif request.mode == "capacity":
        xlabel = "冷凍能力（BTU/h）" if fmt.ip else "冷凍能力（kW）"
        if fmt.ip:
            xs = tuple(eu.w_to_btu_h(p.x * 1000) for p in points)
    elif request.mode == "vertical":
        xlabel = "垂直比例（%）"
    elif request.mode == "subcooling":
        xs, xlabel = tuple(fmt.delta_t_value(p.x)[0] for p in points), f"SC₄（{fmt.delta_t_value(0.0)[1]}）"
    else:
        xlabel = "管徑"
    gaps = tuple("" if p.status == "valid" else status_label(p) for p in points)
    tag = f"{MODES[request.mode]}掃描｜{result.fingerprint[:8]}｜其餘條件固定為基準案例"
    kind = "line" if numeric else "bar"
    outdoor, thin = is_outdoor(request.base), thin_name(request.base)
    if request.mode == "diameter":
        tag = f"{tag}｜掃{'吸氣管' if request.role == 'suction' else thin}，另一管固定"

    def spec(key, title, ylabel, getter, ref=(), signed=False, name=None):
        values = tuple(getter(p) if p.status == "valid" else None for p in points)
        return ChartSpec(key, title, ylabel, cats, (ChartSeries(name or title, values),), gaps, ref, tag,
                         zero_based=not signed and kind == "bar", signed=signed, kind=kind, xs=xs, xlabel=xlabel)

    pu = fmt.pressure_difference_value(0.0)[1]
    vu = fmt.velocity_value(0.0)[1]
    mu = fmt.mass_flow_value(0.0)[1]
    ref_v = fmt.velocity_value(request.oil_reference_m_s)
    def dt_spec(role, name):
        def get_dt(point):
            value = getattr(point, role + "_dt_k")
            return None if value is None else fmt.delta_t_value(value)[0]
        chart = spec("sw_" + role + "_dt", name + "摩擦等效 ΔTsat", "ΔTsat（" + fmt.delta_t_value(1)[1] + "）",
                     get_dt, dt_refs(fmt, role))
        return replace(chart, gaps=tuple(gap or ("無法換算" if value is None else "")
                                         for gap, value in zip(gaps, chart.series[0].values, strict=True)))

    return [
        spec("sw_cop", "理論 COP", "COP（無因次）", lambda p: p.cop),
        spec("sw_dcop", "ΔCOP（對同熱力輸入的無管路基準）", "ΔCOP（%）", lambda p: p.delta_cop_percent, (("0", 0.0),), True),
        ChartSpec("sw_dp", f"{thin}／吸氣管總壓差（帶號）", f"壓差（{pu}）", cats, (
            ChartSeries(thin, tuple(fmt.pressure_difference_value(p.liquid_dp_total_pa)[0] if p.status == "valid" else None
                                     for p in points)),
            ChartSeries("吸氣管", tuple(fmt.pressure_difference_value(p.suction_dp_total_pa)[0] if p.status == "valid" else None
                                       for p in points))), gaps, (("0", 0.0),), tag, zero_based=False, signed=True, kind=kind,
            xs=xs, xlabel=xlabel),
        spec("sw_sc", "細管占可用壓差", "占比（%）", lambda p: p.thin_dp_share * 100, (("0", 0.0), *thin_refs(request.base.fluid)), True)
        if outdoor else
        spec("sw_sc", "液管最低過冷度", f"最低 SC（{fmt.delta_t_value(0.0)[1]}）",
             lambda p: fmt.delta_t_value(p.min_subcooling_k)[0], sc_refs(fmt), True),
        _oil_spec("sw_vmin", "吸氣上升段最低流速", f"流速（{vu}）", points, gaps, cats, tag, kind, xs, xlabel,
                  lambda p: fmt.velocity_value(p.riser_min_velocity_m_s)[0] if p.oil_applicable else None,
                  ((f"參考 {ref_v[0]:.2f} {vu}", ref_v[0]),)),
        _oil_spec("sw_oil", "回油需求比例", "最低質量流率需求 ÷ 研究質量流率（%）", points, gaps, cats, tag, kind, xs, xlabel,
                  lambda p: p.oil_ratio * 100.0 if p.oil_applicable else None, (("100%", 100.0),)),
        *(() if outdoor else (dt_spec("liquid", "液管"),)), dt_spec("suction", "吸氣管"),
        spec("sw_power", "相對無管路的功率變化", "ΔW（BTU/h）" if fmt.ip else "ΔW（W）",
             lambda p: eu.w_to_btu_h(p.delta_power_w) if fmt.ip else p.delta_power_w, signed=True),
        _oil_spec("sw_flow", "回油最低質量流率需求", f"質量流率（{mu}）", points, gaps, cats, tag, kind, xs, xlabel,
                  lambda p: fmt.mass_flow_value(p.oil_min_flow_kg_s)[0] if p.oil_applicable else None, ()),
    ]


def _oil_spec(key, title, ylabel, points, gaps, cats, tag, kind, xs, xlabel, getter, refs) -> ChartSpec:
    values = tuple(getter(p) if p.status == "valid" else None for p in points)
    new_gaps = tuple(g if g else ("不適用（無吸氣上升段）" if p.status == "valid" and not p.oil_applicable else "")
                     for p, g in zip(points, gaps))
    return ChartSpec(key, title, ylabel, cats, (ChartSeries(title, values),), new_gaps, refs, tag + "｜回油僅為流速篩查",
                     kind=kind, xs=xs, xlabel=xlabel)


PROFILE_METRICS = ("pressure", "margin", "velocity", "temperature")


def sc_refs(fmt):
    value, unit = fmt.delta_t_value(REFERENCE_SC_K)
    return (("飽和液 0", 0.0), (f"SC 參考 {plain_number(value)} {unit}", value))


def dt_refs(fmt, role):
    """參考線：兩管都有提醒用參考值，只有吸氣管另有淘汰上限。"""
    reference, unit = fmt.delta_t_value(REFERENCE_DT_K)
    refs = ((f"參考 {plain_number(reference)} {unit}", reference),)
    limit = fmt.delta_t_value(friction_threshold_k(role))[0]
    return refs if limit == reference else (*refs, (f"上限 {plain_number(limit)} {unit}", limit))


def friction_grade(value, refs):
    """長條顏色：參考值內 ok，超過參考值 wa，超過淘汰上限 hi。"""
    if value <= refs[0][1]:
        return "ok"
    return "wa" if len(refs) == 1 or value <= refs[-1][1] else "hi"


def friction_chart(result, role, fmt):
    if role == "liquid" and is_outdoor(result.conditions):
        return thin_chart(result, "dt_liquid", "總壓降 ÷（冷凝壓力 − 蒸發壓力）")
    lines = result.liquid_lines if role == "liquid" else result.suction_lines
    values, gaps = [], []
    for sid in SIZE_IDS:
        line = lines[sid]
        dt = line.profile[-1].friction_delta_t_k if isinstance(line, LineSolution) else None
        values.append(fmt.delta_t_value(dt)[0] if dt is not None else None)
        gaps.append(STATUS_LABELS[status_of(line)] if not isinstance(line, LineSolution) else "無法換算" if dt is None else "")
    title = ("液管" if role == "liquid" else "吸氣管") + "摩擦等效飽和溫差"
    return ChartSpec("dt_" + role, title, f"ΔTsat（{fmt.delta_t_value(1)[1]}）", _categories(),
                     (ChartSeries("ΔTsat", tuple(values)),), tuple(gaps), dt_refs(fmt, role), "含彎頭，不含高差")


def profile_spec(line, metric: str, role: str, fmt: Fmt) -> ChartSpec:
    """沿程圖共用資料，缺少物性時保留斷點，不補零。"""
    samples = line.profile
    xs = tuple(fmt.length_value(s.position_m)[0] for s in samples)
    factor, p_unit = fmt.pressure_axis()
    refs = ()
    unit = fmt.delta_t_value(1)[1]

    def series(name, getter):
        return ChartSeries(name, tuple(getter(s) for s in samples))

    if metric == "pressure":
        label = f"壓力（{p_unit}）"
        curves = (series("壓力", lambda s: s.pressure_pa / 1000 * factor),)
    elif metric == "margin" and line.two_phase:
        label, curves = "乾度 x", (series("乾度 x", lambda s: s.quality),)
    elif metric == "margin":
        label = f"{'過冷度 SC' if role == 'liquid' else '過熱度 SH'}（{unit}）"
        curves = (series(label, lambda s: fmt.delta_t_value(s.margin_k)[0]),)
        if role == "liquid":
            refs = sc_refs(fmt)
    elif metric == "velocity":
        label = f"流速（{fmt.velocity_value(0)[1]}）"
        curves = (series("流速", lambda s: fmt.velocity_value(s.velocity_m_s)[0]),)
        if role == "suction" and line.oil_return and line.oil_return.applicable:
            from domain.engineering.piping_design.inputs import PRIMARY_THRESHOLD_M_S
            refs = (("僅上升段 " + fmt.velocity(PRIMARY_THRESHOLD_M_S), fmt.velocity_value(PRIMARY_THRESHOLD_M_S)[0]),)
    elif metric == "temperature":
        label = f"溫度（{fmt.temperature_value(273.15)[1]}）"
        curves = (series("實際 T", lambda s: fmt.temperature_value(s.temperature_k)[0]),
                  series("當地 Tsat", lambda s: fmt.temperature_value(s.saturation_temperature_k)[0]))
    elif metric == "cumulative":
        label = f"累計壓差（{fmt.pressure_difference_value(0)[1]}）"
        def dp(pa):
            return fmt.pressure_difference_value(pa)[0]
        def total(s):
            return s.dp_straight_cum_pa + s.dp_elbows_cum_pa + s.dp_elevation_cum_pa + s.dp_acceleration_cum_pa
        curves = (series("直管", lambda s: dp(s.dp_straight_cum_pa)),
                  series("彎頭", lambda s: dp(s.dp_elbows_cum_pa)),
                  series("高差", lambda s: dp(s.dp_elevation_cum_pa)),
                  *((series("加速", lambda s: dp(s.dp_acceleration_cum_pa)),) if line.two_phase else ()),
                  series("總壓差", lambda s: dp(total(s))))
    elif metric == "equivalent":
        label = f"摩擦等效 ΔTsat（{unit}）"
        curves = (series("ΔTsat", lambda s: None if s.friction_delta_t_k is None else fmt.delta_t_value(s.friction_delta_t_k)[0]),)
        refs = dt_refs(fmt, role)
    elif metric == "density":
        label = "密度（lb/ft³）" if fmt.ip else "密度（kg/m³）"
        curves = (series("密度", lambda s: eu.kg_m3_to_lb_ft3(s.density_kg_m3) if fmt.ip else s.density_kg_m3),)
    elif metric == "reynolds":
        label, curves = "雷諾數 Re", (series("Re", lambda s: s.reynolds),)
    elif metric == "darcy":
        label, curves = "Darcy 摩擦因子 f", (series("f", lambda s: s.darcy_factor),)
    else:
        raise ValueError(metric)
    gaps = tuple("無法換算" if v is None else "" for v in curves[0].values)
    return ChartSpec(f"profile_{role}_{metric}", label, label, tuple(f"{x:.2f}" for x in xs), curves, gaps, refs,
                     kind="line", xs=xs, xlabel=f"沿程位置（{fmt.length_unit()}）")
