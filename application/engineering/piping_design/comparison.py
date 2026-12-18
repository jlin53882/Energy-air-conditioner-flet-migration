"""管徑比較圖表資料：由研究結果組成與繪圖無關的資料規格（顯示單位已換算）。

所有數值都來自 StudyResult 的全精度結果；無效、缺資料與不適用的管徑以 ``None`` 與狀態文字表示，
圖上不畫成 0、不連線、不內插。本模組不做物理計算，只做挑選、帶號整理與單位換算。
"""

from __future__ import annotations

from dataclasses import dataclass

from domain.engineering.piping_design.catalog import IN_TO_M, SIZE_IDS, catalog_entry
from domain.engineering.piping_design.results import LineSolution, ValidCombination
from domain.engineering.piping_design.study import StudyResult
from domain.units import engineering_units as eu

from .plain import plain_number
from .presentation import DASH, STATUS_LABELS, Fmt, oil_assessment_at, size_label, status_of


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
    return (f"液管 {size_label(liquid_id)}｜L={plain_number(c.total_length_m, 6)} m、垂直 {c.vertical_ratio:.0%}、"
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


def liquid_chart(result: StudyResult, fmt: Fmt, tag: str = "") -> ChartSpec:
    """液管沿程最低過冷度（SC＝0 為閃蒸邊界）。

參數：
    result: 研究結果。
    fmt: 格式化器。

回傳：
    ChartSpec。"""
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
                     (ChartSeries("最低 SC", tuple(values)),), tuple(gaps), (("SC = 0（閃蒸邊界）", 0.0),),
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
    gaps = []
    for sid in SIZE_IDS:
        line = lines[sid]
        if isinstance(line, LineSolution):
            for name, pa in zip(cols, (line.dp_friction_pa, line.dp_elbows_pa, line.dp_elevation_pa, line.dp_total_pa)):
                cols[name].append(fmt.pressure_difference_value(pa)[0])
            gaps.append("")
        else:
            for name in cols:
                cols[name].append(None)
            gaps.append(STATUS_LABELS[status_of(line)])
    name = "液管" if role == "liquid" else "吸氣管"
    return ChartSpec(f"dp_{role}", f"{name}壓差分解（ΔP＝P_in−P_out）", f"壓差（{unit}）", _categories(),
                     tuple(ChartSeries(n, tuple(v)) for n, v in cols.items()), tuple(gaps), (("0", 0.0),),
                     f"{tag[:8]}｜總壓差＝直管＋彎頭＋靜壓；不是絕對壓力", zero_based=False, signed=True)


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
    elif request.mode == "vertical":
        xlabel = "垂直比例（%）"
    elif request.mode == "subcooling":
        xs, xlabel = tuple(fmt.delta_t_value(p.x)[0] for p in points), f"SC₄（{fmt.delta_t_value(0.0)[1]}）"
    else:
        xlabel = "管徑"
    gaps = tuple("" if p.status == "valid" else status_label(p) for p in points)
    tag = f"{MODES[request.mode]}掃描｜{result.fingerprint[:8]}｜其餘條件固定為基準案例"
    kind = "line" if numeric else "bar"
    if request.mode == "diameter":
        tag = f"{tag}｜掃{'吸氣管' if request.role == 'suction' else '液管'}，另一管固定"

    def spec(key, title, ylabel, getter, ref=(), signed=False, name=None):
        values = tuple(getter(p) if p.status == "valid" else None for p in points)
        return ChartSpec(key, title, ylabel, cats, (ChartSeries(name or title, values),), gaps, ref, tag,
                         zero_based=not signed and kind == "bar", signed=signed, kind=kind, xs=xs, xlabel=xlabel)

    pu = fmt.pressure_difference_value(0.0)[1]
    vu = fmt.velocity_value(0.0)[1]
    mu = fmt.mass_flow_value(0.0)[1]
    ref_v = fmt.velocity_value(request.oil_reference_m_s)
    return [
        spec("sw_cop", "理論 COP", "COP（無因次）", lambda p: p.cop),
        spec("sw_dcop", "ΔCOP（對同熱力輸入的無管路基準）", "ΔCOP（%）", lambda p: p.delta_cop_percent, (("0", 0.0),), True),
        ChartSpec("sw_dp", "液管／吸氣管總壓差（帶號）", f"壓差（{pu}）", cats, (
            ChartSeries("液管", tuple(fmt.pressure_difference_value(p.liquid_dp_total_pa)[0] if p.status == "valid" else None
                                     for p in points)),
            ChartSeries("吸氣管", tuple(fmt.pressure_difference_value(p.suction_dp_total_pa)[0] if p.status == "valid" else None
                                       for p in points))), gaps, (("0", 0.0),), tag, zero_based=False, signed=True, kind=kind,
            xs=xs, xlabel=xlabel),
        spec("sw_sc", "液管最低過冷度", f"最低 SC（{fmt.delta_t_value(0.0)[1]}）",
             lambda p: fmt.delta_t_value(p.min_subcooling_k)[0], (("SC = 0（閃蒸邊界）", 0.0),), True),
        _oil_spec("sw_vmin", "吸氣上升段最低流速", f"流速（{vu}）", points, gaps, cats, tag, kind, xs, xlabel,
                  lambda p: fmt.velocity_value(p.riser_min_velocity_m_s)[0] if p.oil_applicable else None,
                  ((f"參考 {ref_v[0]:.2f} {vu}", ref_v[0]),)),
        _oil_spec("sw_oil", "回油需求比例", "最低質量流率需求 ÷ 研究質量流率（%）", points, gaps, cats, tag, kind, xs, xlabel,
                  lambda p: p.oil_ratio * 100.0 if p.oil_applicable else None, (("100%", 100.0),)),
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


def profile_spec(line, metric: str, role: str, fmt: Fmt) -> ChartSpec:
    """沿程剖面（單一指標；x＝沿程位置）。

參數：
    line: 管路結果（含 ``profile`` 取樣）。
    metric: ``pressure``／``margin``／``velocity``／``temperature``。
    role: ``liquid`` 或 ``suction``（決定「過冷度」或「過熱度」）。
    fmt: 格式化器。

回傳：
    ChartSpec（kind=line）。"""
    samples = line.profile
    xs = tuple(fmt.length_value(s.position_m)[0] for s in samples)
    factor, p_unit = fmt.pressure_axis()
    if metric == "pressure":
        values, label = tuple(s.pressure_pa / 1000.0 * factor for s in samples), f"壓力（{p_unit}）"
    elif metric == "margin":
        values = tuple(fmt.delta_t_value(s.margin_k)[0] for s in samples)
        label = f"{'過冷度 SC' if role == 'liquid' else '過熱度 SH'}（{fmt.delta_t_value(0.0)[1]}）"
    elif metric == "velocity":
        values, label = tuple(fmt.velocity_value(s.velocity_m_s)[0] for s in samples), f"流速（{fmt.velocity_value(0.0)[1]}）"
    else:
        values = tuple(fmt.temperature_value(s.temperature_k)[0] for s in samples)
        label = f"溫度（{fmt.temperature_value(273.15)[1]}）"
    refs = (("0 K＝閃蒸", 0.0),) if role == "liquid" and metric == "margin" else ()
    return ChartSpec(f"profile_{role}_{metric}", label, label, tuple(f"{x:.2f}" for x in xs), (ChartSeries(label, values),), (), refs,
                     kind="line", xs=xs, xlabel=f"沿程位置（{fmt.length_unit()}）")
