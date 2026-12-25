"""第二階段頁面的顯示整理（不含 Flet）：把執行結果整理成表格列、圖表序列與可編輯欄位。

介面只負責排版：單位換算（K↔°C、W→kW、s→min）、缺值語意（未知寫「未知」、未定義寫「未定義」，都不寫 0）與
狀態標籤（部分邊界、探索情境、不可直接比較）都在這裡決定，讓介面、報告與測試看到同一套說法。
這裡不做任何工程計算：所有數值都取自模型輸出。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from domain.engineering.dynamic.simulate import COMPLETED

from .columns import derive
from .service import Comparison, ScenarioRun
from domain.number_text import plain

KELVIN_OFFSET = 273.15
UNKNOWN, UNDEFINED = "未知", "未定義"
COP_STATUS = {"complete": "邊界完整", "partial": "部分邊界", "undefined": UNDEFINED, "unknown": UNKNOWN}
CHART_POINTS = 360


def fmt(value: Any, digits: int = 4) -> str:
    """數值顯示（None＝未知；不補 0）。"""
    if value is None:
        return UNKNOWN
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return plain(value, digits) if math.isfinite(value) else UNKNOWN
    return str(value)


def inputs_text(values: Mapping[str, Any], digits: int = 6) -> str:
    """「已知輸入」的顯示文字：名稱 = 值，以頓號分隔；清單內的數值逐一格式化（不直接印出字典）。"""
    def one(value: Any) -> str:
        if isinstance(value, (list, tuple)):
            return "[" + ", ".join(one(v) for v in value) + "]" if value else "（無）"
        return fmt(value, digits)
    return "、".join(f"{k} = {one(v)}" for k, v in values.items()) or "無"


def celsius(kelvin: float | None) -> float | None:
    """K → °C（顯示用）。"""
    return None if kelvin is None else kelvin - KELVIN_OFFSET


def kwh(joules: float | None) -> float | None:
    """J → kWh（顯示用）。"""
    return None if joules is None else joules / 3.6e6


def clock(seconds: float) -> str:
    """模擬時間 h:mm:ss。"""
    s = int(round(seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


# ---------------------------------------------------------------------- 可編輯欄位
@dataclass(frozen=True)
class Field:
    """草稿的一個可編輯欄位。``kind``：temp（K↔°C）、number、minutes（s↔min）、choice、bool。"""

    path: str
    label: str
    unit: str
    kind: str = "number"
    options: tuple[tuple[str, str], ...] = ()
    hint: str = ""


SCENARIO_FIELDS = (
    Field("duration_s", "模擬時間", "min", "minutes", hint="必須是步長的整數倍"),
    Field("dt_s", "時間步長", "s", hint="預設 30 s；收斂性見驗證 DV12"),
    Field("method", "積分法", "", "choice", (("heun", "Heun（二階，預設）"), ("euler", "顯式 Euler（一階，對照用）"))),
    Field("fcu_model", "FCU 模型", "", "choice", (("wet", "部分乾／部分濕盤管"), ("dry", "乾盤管（只含顯熱）"))),
    Field("room", "啟用房間熱濕模型", "", "bool", hint="關閉時 FCU 進風固定為示範條件"),
    Field("internal_sensible_w", "室內顯熱負載", "W"),
    Field("moisture_gain_kg_s", "室內產濕", "kg/s"),
    Field("outdoor_k", "室外溫度", "°C", "temp"),
    Field("initial.cold_tank_k", "冰水桶初溫", "°C", "temp"),
    Field("initial.hot_tank_k", "熱水桶初溫", "°C", "temp"),
    Field("initial.room_k", "室內初溫", "°C", "temp"),
)
CONTROL_FIELDS = (
    Field("control.service", "服務目標", "", "choice", (("cooling", "冷房"), ("heating", "供熱"), ("dual", "冷熱同時"))),
    Field("control.strategy", "壓縮機策略", "", "choice", (("fixed", "定頻啟停"), ("vfd", "變頻 PI"))),
    Field("control.fixed_frequency_hz", "定頻頻率", "Hz"),
    Field("control.cold_on_k", "冰水桶啟動溫度", "°C", "temp", hint="冰水桶溫度 ≥ 此值時啟動"),
    Field("control.cold_off_k", "冰水桶停機溫度", "°C", "temp", hint="冰水桶溫度 ≤ 此值時停機"),
    Field("control.hot_on_k", "熱水桶啟動溫度", "°C", "temp"),
    Field("control.hot_off_k", "熱水桶停機溫度", "°C", "temp"),
    Field("control.min_off_s", "最短停機時間", "s"),
    Field("control.min_on_s", "最短運轉時間", "s"),
    Field("control.vfd_min_hz", "變頻下限", "Hz", hint="低於已確認的 50 Hz 屬探索情境"),
    Field("control.vfd_max_hz", "變頻上限", "Hz"),
    Field("control.vfd_target_k", "變頻目標冰水溫度", "°C", "temp"),
    Field("control.vfd_kp_hz_per_k", "比例增益 Kp", "Hz/K"),
    Field("control.vfd_ti_s", "積分時間 Ti", "s"),
    Field("control.vfd_rate_hz_per_s", "頻率變化率上限", "Hz/s"),
    Field("control.cold_pump_hz", "冰水泵頻率", "Hz"),
    Field("control.hot_pump_hz", "熱水泵頻率", "Hz"),
    Field("control.idle_pump_off", "停機時關泵", "", "bool"),
    Field("control.room_thermostat", "室溫恆溫器控制 FCU", "", "bool"),
    Field("control.room_setpoint_k", "室溫設定", "°C", "temp"),
    Field("control.room_band_k", "室溫帶寬（±）", "K"),
)


def field_value(field: Field, doc: Mapping[str, Any], scenario: Any) -> Any:
    """欄位目前的有效值（顯示單位）。草稿沒寫的欄位顯示模型實際採用的預設值。"""
    head, _, name = field.path.partition(".")
    if head == "control":
        value = getattr(scenario.control, name)
    elif head == "initial":
        value = getattr(scenario.initial, name)
    elif field.path == "outdoor_k":
        raw = doc.get("outdoor_k")
        value = scenario.outdoor_k.at(0.0) if raw is None or isinstance(raw, Mapping) else raw
    elif field.path in ("duration_s", "dt_s", "method"):
        value = getattr(scenario, field.path)
    elif field.path == "room":
        value = scenario.plant.room is not None
    elif field.path == "fcu_model":
        value = doc.get("fcu_model", "wet")
    else:
        value = doc.get(field.path, getattr(scenario, field.path).at(0.0))
    if value is None:
        return None
    if field.kind == "temp":
        return celsius(value)
    if field.kind == "minutes":
        return value / 60.0
    return value


def field_change(field: Field, raw: Any) -> dict[str, Any]:
    """把使用者輸入轉成草稿的修改（SI）。

引發：
    ValueError：不是數值，或不是允許的選項時。"""
    if field.kind == "bool":
        value: Any = bool(raw)
    elif field.kind == "choice":
        if raw not in {k for k, _ in field.options}:
            raise ValueError(f"「{field.label}」沒有這個選項：{raw}")
        value = raw
    else:
        try:
            number = float(str(raw).strip())
        except ValueError:
            raise ValueError(f"「{field.label}」需要數值：{raw!r}") from None
        if number != number or number in (float("inf"), float("-inf")):
            raise ValueError(f"「{field.label}」需要有限的數值")
        value = number + KELVIN_OFFSET if field.kind == "temp" else number * 60.0 if field.kind == "minutes" else number
    head, _, name = field.path.partition(".")
    return {head: {name: value}} if name else {head: value}


CONFIRMED_MIN_HZ = 50.0  # 歷史資料確認的工作頻率下限（P.CMP.FREQ 的已確認範圍 50–60 Hz）


def control_notices(scenario: Any) -> list[str]:
    """控制設定的提醒（手動工況、探索情境）。"""
    notes = []
    if scenario.manual is not None:
        notes.append("這個情境是手動固定工況（不使用監督控制器）：控制設定不會生效。請改用 D02 之後的範本。")
    c = scenario.control
    if c.strategy == "vfd" and c.vfd_min_hz < CONFIRMED_MIN_HZ:
        notes.append(f"變頻下限 {plain(c.vfd_min_hz)} Hz 低於已確認的 {plain(CONFIRMED_MIN_HZ)} Hz：這是探索情境，不是設備允許的運轉策略，"
                     "結果不可當作可行方案。")
    if c.strategy == "fixed" and not (CONFIRMED_MIN_HZ <= c.fixed_frequency_hz <= 60.0):
        notes.append(f"定頻頻率 {plain(c.fixed_frequency_hz)} Hz 不在已確認的 {plain(CONFIRMED_MIN_HZ)}–60 Hz 內：屬探索情境。")
    return notes


# ---------------------------------------------------------------------- 結果
def kpis(run: ScenarioRun) -> list[dict[str, str]]:
    """首屏關鍵數值（名稱、值、單位、狀態標籤、附註）。"""
    m = run.metrics
    out: list[dict[str, str]] = []

    def add(label: str, value: Any, unit: str, tag: str = "", note: str = "", digits: int = 4) -> None:
        out.append({"label": label, "value": fmt(value, digits), "unit": unit if value is not None else "", "tag": tag, "note": note})

    missing = [k for k, v in m.energies_j.items() if k.startswith("P_") and v is None]
    add("已知電能合計 E", run.known_electric_j / 3.6e6, "kWh", "不含未知功率項" if missing else "", "壓縮機＋已知的泵與風機")
    add("有效冷量 E_cool", m.kwh("Q_cool_useful_w"), "kWh", note="FCU 自空氣移除的熱（全熱）")
    add("有效熱量 E_heat", m.kwh("Q_heat_useful_w"), "kWh", note="熱水負載取熱；排到室外的熱不計")
    for boundary in ("系統冷房", "系統供熱", "雙效", "循環"):
        cop = m.cop[boundary]
        tag = "" if cop.status == "complete" else COP_STATUS.get(cop.status, cop.status)
        out.append({"label": f"{boundary}整段 COP", "value": UNDEFINED if cop.status == "undefined" else fmt(cop.value), "unit": "",
                    "tag": tag, "note": "能量比，不是瞬時 COP 的時間平均"})
    add("壓縮機啟動次數", m.starts, "次", digits=6)
    add("運轉時間占比", m.run_fraction, "", digits=3)
    return out


def cop_rows(run: ScenarioRun) -> list[list[str]]:
    """整段 COP 表：邊界、值、狀態、分子與能量、分母已含項與電能、未含項（計算期間＝有效時間）。"""
    def kwh(value: float | None) -> str:
        return "未知" if value is None else f"{fmt(value / 3.6e6, 5)} kWh"

    return [[c.boundary, UNDEFINED if c.status == "undefined" else fmt(c.value, 5), COP_STATUS.get(c.status, c.status),
             f"{c.numerator_label}：{kwh(c.numerator_j)}", f"{'、'.join(c.included)}：{kwh(c.denominator_j)}",
             "、".join(c.missing) or "無"] for c in run.metrics.cops]


ENERGY_LABELS = (
    ("P_comp_el_w", "壓縮機電能（含驅動）"), ("P_cold_pump_w", "冰水泵電能"), ("P_hot_pump_w", "熱水泵電能"), ("P_fcu_fan_w", "FCU 風機電能"),
    ("P_outdoor_fan_w", "室外風機電能"), ("Q_cool_useful_w", "有效冷量（FCU 全熱）"), ("Q_fcu_sensible_w", "　其中顯熱"),
    ("Q_fcu_latent_w", "　其中潛熱"), ("Q_heat_useful_w", "有效熱量（熱水負載取熱）"), ("Q_e_water_w", "板式蒸發器取熱（水側）"),
    ("Q_c_water_w", "板式冷凝器放熱（水側）"), ("Q_outdoor_reject_w", "室外排熱（不是有效熱）"), ("Q_outdoor_source_w", "室外取熱"),
    ("Q_cold_tank_ambient_w", "冰水桶自環境得熱"), ("Q_hot_tank_loss_w", "熱水桶散熱"), ("W_r_w", "冷媒側壓縮功"),
)


def unknown_energy_text(run: ScenarioRun, key: str) -> str:
    """累計電能未知的原因與已知時段小計（小計只涵蓋部分時間，不是整段總量）。"""
    m = run.metrics
    seconds = m.unknown_power_s.get(key)
    if not seconds:
        return ""
    known_s = m.valid_duration_s - seconds
    tail = f"；已知時段小計 {fmt(m.known_subtotal_j[key] / 3.6e6, 4)} kWh（涵蓋 {plain(known_s / 60, 4)} 分鐘）" if known_s > 0 else ""
    return f"有 {plain(seconds / 60, 4)} 分鐘沒有功率資料，整段電能未知{tail}"


def energy_rows(run: ScenarioRun) -> list[list[str]]:
    """能量帳（kWh；未知不補 0）。"""
    m = run.metrics
    rows = [[label, fmt(m.kwh(key), 5), "kWh" if m.kwh(key) is not None else "", unknown_energy_text(run, key)] for key, label in ENERGY_LABELS]
    for key, change in m.storage_change_j.items():
        rows.append([f"儲能變化：{key}", fmt(change / 3.6e6, 5), "kWh", "期末 − 期初"])
    for key, residual in m.balance_residual_j.items():
        rows.append([f"能量守恆殘差：{key}", fmt(residual / 3.6e6, 3), "kWh", "累積熱流 − 儲能變化"])
    return rows


SERVICE_LABELS = (("room_final_k", "期末室溫", "temp"), ("room_mean_k", "平均室溫", "temp"), ("room_rh_mean", "平均相對濕度", "ratio"),
                  ("room_rh_final", "期末相對濕度", "ratio"), ("setpoint_k", "室溫設定", "temp"),
                  ("time_to_setpoint_s", "首次進入設定帶的時間", "time"),
                  ("time_to_center_s", "首次到設定值的時間", "time"), ("above_band_s", "高於設定帶的時間", "time"),
                  ("unmet_k_h", "進入設定帶後的未滿足度數時", "K·h"), ("over_band_k_h", "整段高於設定帶的度數時", "K·h"))
FAN_HEAT_CAPTION = "FCU 風機功率未知：室溫與服務品質是在風機熱為 0 的假設下算出"


def service_rows(run: ScenarioRun) -> list[list[str]]:
    """服務品質（室溫、濕度、到達時間）。房間未啟用時為空。"""
    rows = []
    for key, label, kind in SERVICE_LABELS:
        if key not in run.metrics.service:
            continue
        value = run.metrics.service[key]
        if kind == "temp":
            rows.append([label, fmt(celsius(value), 4), "°C" if value is not None else ""])
        elif kind == "time":
            rows.append([label, "未到達" if value is None and key in ("time_to_setpoint_s", "time_to_center_s") else fmt(None if value is None else value / 60, 4),
                         "min" if value is not None else ""])
        elif kind == "ratio":
            rows.append([label, fmt(None if value is None else value * 100, 3), "%" if value is not None else ""])
        else:
            rows.append([label, fmt(value, 4), kind if value is not None else ""])
    fan_zero = run.metrics.service.get("fan_heat_zero_s")
    if fan_zero:
        rows.append(["計算條件", f"{FAN_HEAT_CAPTION}（{plain(fan_zero / 60, 4)} min）", ""])
    return rows


DEMAND_LABELS = (("cool_call_s", "有冷房需求的時間"), ("cool_unmet_s", "　冷房需求未滿足"), ("heat_call_s", "有供熱需求的時間"),
                 ("heat_unmet_s", "　供熱需求未滿足"))


def _limit_energy(run: ScenarioRun, *keys: str) -> list[str]:
    values = [run.metrics.limit_energy_j(k) for k in keys]
    if any(v is None for v in values):
        return ["未知", ""]
    return [fmt(sum(v for v in values if v is not None) / 3.6e6, 4), "kWh"]


def control_rows(run: ScenarioRun) -> list[list[str]]:
    """控制行為摘要。"""
    m, cols = run.metrics, run.result.columns
    steps = run.result.steps  # 不含最後一列的期末取樣
    freq = [f for f, on in zip(cols["frequency_hz"][:steps], cols["compressor_on"][:steps]) if on and f is not None]
    codes: dict[str, int] = {}
    for e in run.result.events:
        codes[e.code] = codes.get(e.code, 0) + 1
    rows = [["壓縮機啟動次數", fmt(m.starts, 6), "次"], ["運轉時間占比", fmt(m.run_fraction, 3), ""],
            ["每小時啟停循環", fmt(m.cycles_per_hour, 3), "次/h"], ["冷熱同時有效使用時間", fmt(m.simultaneous_s / 60, 4), "min"],
            ["運轉頻率範圍", f"{plain(min(freq), 4)}–{plain(max(freq), 4)}" if freq else "未運轉", "Hz" if freq else ""],
            ["已知電功率峰值", fmt(None if m.peak_known_power_w is None else m.peak_known_power_w / 1000, 4), "kW"]]
    rows += [[label, fmt(m.demand_s[key] / 60, 4), "min"] for key, label in DEMAND_LABELS if key in m.demand_s]
    if m.limit_windows:
        rows += [["模型限制：運轉中停機", str(m.limit_stops), "次"], ["模型限制：啟動不成立", str(m.limit_blocked), "次"],
                 ["因限制停著的時間", fmt(m.limit_hold_s / 60, 4), "min"],
                 ["　這段時間水泵耗電", *_limit_energy(run, "P_cold_pump_w", "P_hot_pump_w")],
                 ["　這段時間 FCU 供冷", *_limit_energy(run, "Q_cool_useful_w")]]
    rows += [[f"事件：{code}", str(n), "次"] for code, n in sorted(codes.items())]
    return rows


def event_rows(run: ScenarioRun, limit: int = 400) -> list[list[str]]:
    """事件紀錄（時間、代碼、說明）。"""
    rows = [[clock(e.time_s), e.code, e.message] for e in run.result.events[:limit]]
    # 終點的事件：控制器在有效時間的最後一個時間點做的決定，之後沒有已接受的時間步，不計入整段次數
    rows += [[clock(e.time_s), e.code, f"{e.message}（期末取樣：不計入整段次數）"] for e in run.result.end_events]
    return rows


def applicability_rows(run: ScenarioRun) -> list[list[str]]:
    """適用範圍與未知項說明，以及各自持續的模擬時間。"""
    return [[note, fmt(run.result.valid_duration_s / 60, 4), "min"] for note in run.extrapolations] + [
        [note, fmt(seconds / 60, 4), "min"] for note, seconds in sorted(run.result.notes.items(), key=lambda kv: -kv[1])]


CASE_STATUS = {"completed": "全部跑完", "partial": "部分跑完", "failed": "沒有跑完的情境", "not_run": "未執行"}
TERMINATION_SHORT = {"completed": "完成", "cancelled": "已取消（部分）", "solver_failed": "求解失敗（部分）",
                     "model_out_of_range": "超出範圍（部分）"}


def not_applicable_line(item: Mapping[str, Any]) -> str:
    """案例定義中「不適用項目」的一行文字。"""
    return f"{item.get('item', '')}：{item.get('reason', '')}" if item.get("reason") else str(item.get("item", ""))


def consistency_rows(lines: Sequence[Mapping[str, Any]]) -> list[list[str]]:
    """D01 與第一階段穩態結果的一致性表。"""
    return [[str(x["variant_id"]), str(x["reference"]), str(x["label"]), fmt(x["phase1"], 9), fmt(x["dynamic"], 9), str(x["unit"]),
             "—" if x["relative_difference"] is None else f"{plain(x['relative_difference'], 3)}", "通過" if x["passed"] else "未通過"]
            for x in lines]


def status_line(run: ScenarioRun) -> tuple[str, bool]:
    """(狀態說明, 是否完整跑完)。部分結果時明示有效時間範圍。"""
    r = run.result
    if r.termination == COMPLETED:
        return f"完成：模擬 {clock(r.valid_duration_s)}（{r.steps} 步，{r.method}，Δt {plain(r.dt_s)} s），計算耗時 {r.wall_time_s:.1f} s", True
    return (f"部分結果：有效模擬時間 0–{clock(r.valid_duration_s)}（要求 {clock(r.requested_duration_s)}）；{r.message}"), False


# ---------------------------------------------------------------------- 圖表
@dataclass(frozen=True)
class Series:
    """一條曲線：``segments`` 為連續區段（缺值處斷開，不連線、不補 0）。"""

    label: str
    color: str
    segments: tuple[tuple[tuple[float, float], ...], ...]
    dashed: bool = False


@dataclass(frozen=True)
class Chart:
    """一張時間序列圖（x 為模擬時間，分鐘）。"""

    key: str
    title: str
    unit: str
    series: tuple[Series, ...]
    x_max: float
    y_min: float
    y_max: float
    y_step: float = 1.0


def _nice_step(span: float, target: int = 5) -> float:
    """刻度間距：1、2、5 × 10ⁿ 中最接近「分成 target 格」的一個。"""
    raw = span / target
    base = 10.0 ** math.floor(math.log10(raw))
    return next(m * base for m in (1.0, 2.0, 5.0, 10.0) if m * base >= raw)


def _segments(xs: Sequence[float], ys: Sequence[float | None]) -> tuple[tuple[tuple[float, float], ...], ...]:
    out: list[tuple[tuple[float, float], ...]] = []
    current: list[tuple[float, float]] = []
    for x, y in zip(xs, ys):
        if y is None or y != y:
            if current:
                out.append(tuple(current))
                current = []
        else:
            current.append((x, y))
    if current:
        out.append(tuple(current))
    return tuple(out)


def _chart(key: str, title: str, unit: str, xs: Sequence[float], lines: Sequence[tuple[str, str, Sequence[float | None], bool]]) -> Chart:
    series = tuple(Series(label, color, _segments(xs, ys), dashed) for label, color, ys, dashed in lines
                   if any(y is not None for y in ys))
    values = [y for s in series for seg in s.segments for _x, y in seg]
    low, high = (min(values), max(values)) if values else (0.0, 1.0)
    # 幾乎不變的序列（例如定頻 60 Hz）不放大雜訊：以量值的一成作為跨度
    step = _nice_step(max(high - low, 0.1 * max(abs(high), abs(low), 1.0)))
    # 軸界取刻度間距的整數倍（只影響畫面；資料不變）。全部相同的序列上下各留一格。
    y_min, y_max = math.floor(low / step) * step, math.ceil(high / step) * step
    if y_max - y_min < step:
        y_min, y_max = y_min - step, y_max + step
    return Chart(key, title, unit, series, xs[-1] if xs else 1.0, y_min, y_max, step)


def charts(run: ScenarioRun, limit: int = CHART_POINTS) -> list[Chart]:
    """溫度、熱量與功率、頻率、瞬時 COP 四張圖。點數過多時等距取樣（只影響顯示，不影響任何數值）。"""
    cols = derive(run.result.columns)
    n = len(cols["time_s"])
    idx = list(range(n)) if n <= limit else sorted({round(i * (n - 1) / (limit - 1)) for i in range(limit)})
    xs = [cols["time_s"][i] / 60.0 for i in idx]

    def temp(key: str) -> list[float | None]:
        return [celsius(cols[key][i]) for i in idx]

    def kw(key: str) -> list[float | None]:
        return [None if cols[key][i] is None else cols[key][i] / 1000.0 for i in idx]

    def raw(key: str) -> list[float | None]:
        return [cols[key][i] for i in idx]

    return [
        _chart("temperature", "溫度", "°C", xs, [("冰水桶", "cold", temp("cold_tank_k"), False), ("熱水桶", "hot", temp("hot_tank_k"), False),
                                               ("室溫", "room", temp("room_k"), False), ("蒸發溫度", "cold", temp("Te_k"), True),
                                               ("冷凝溫度", "hot", temp("Tc_k"), True)]),
        _chart("power", "熱量與電功率", "kW", xs, [("有效冷量", "cold", kw("Q_cool_useful_w"), False),
                                                 ("有效熱量", "hot", kw("Q_heat_useful_w"), False),
                                                 ("室外排熱（不是有效熱）", "neutral", kw("Q_outdoor_reject_w"), True),
                                                 ("壓縮機電功率", "power", kw("P_comp_el_w"), False)]),
        _chart("frequency", "壓縮機頻率", "Hz", xs, [("頻率", "power", [f if on else None for f, on in zip(raw("frequency_hz"),
                                                                                                         raw("compressor_on"))], False)]),
        _chart("cop", "瞬時 COP（停機時未定義，畫成缺口）", "COP", xs, [("循環", "cold", raw("cop_cycle"), False),
                                                                    ("系統冷房（部分邊界）", "hot", raw("cop_system_cooling"), False)]),
    ]


# ---------------------------------------------------------------------- 比較
def comparison_rows(cmp: Comparison) -> list[list[str]]:
    """比較表：項目、基準、方案、差、相對差、附註。不可直接比較時不列相對差（避免被單獨引用為改善幅度）。"""
    rows = []
    for r in cmp.rows:
        rel = r.get("relative")
        rows.append([r["label"], r.get("base_text") or fmt(r["base"], 5), r.get("other_text") or fmt(r["other"], 5), fmt(r["delta"], 4), r["unit"],
                     "—（不可比）" if not cmp.comparable else "—" if rel is None else f"{rel * 100:+.2f} %", r.get("note", "")])
    return rows


def comparison_verdict(cmp: Comparison) -> tuple[str, bool]:
    """(結論文字, 是否可直接比較)。"""
    if cmp.comparable:
        return f"{cmp.other_id} 與基準 {cmp.base_id} 的邊界、時間與服務目標相同，可直接比較（仍是模型情境，不是實機節能）。", True
    return f"{cmp.other_id} 與基準 {cmp.base_id} 不可直接比較：" + "；".join(cmp.reasons), False


def sensitivity_rows(ranking: Sequence[Mapping[str, Any]]) -> list[list[str]]:
    """敏感度排序表。無法排序的參數保留原因。"""
    rows = []
    for r in ranking:
        span = r["spans"]["cop_system_cooling"]
        lo, hi = r["values"][0], r["values"][-1]
        rows.append(["—" if r.get("rank") is None else str(r["rank"]), r["name"], f"{plain(lo)}–{plain(hi)} {r['unit']}", r["basis"],
                     "無法排序" if span["relative"] is None else f"{span['relative'] * 100:.2f} %", "；".join(r["failures"])])
    return rows
