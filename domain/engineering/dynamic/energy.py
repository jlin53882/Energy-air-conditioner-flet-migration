"""第二階段能源帳與整段指標：累積能量、各邊界的整段 COP、儲能變化、啟停與服務品質。

原則：
- 整段 COP = 同一有效時間範圍內的「有效能量 ÷ 輸入電能」，不是瞬時 COP 的時間平均；停機時段的輔機耗電仍在分母。
- 功率未知的項目不以 0 代替：該項列為缺項，COP 標為部分邊界（partial）。
- 排到室外的熱不是有效熱；水桶儲能變化另列，不併入末端交付量。
- 模擬未跑完時所有指標只代表有效時間範圍，並帶覆蓋率。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..trace import CalculationTrace
from . import formulas as DF
from .plant import PlantSpec
from .simulate import COMPLETED, POWER_TERMS, SimulationResult

J_PER_KWH = 3.6e6
DRY_PROXY_NOTE = "FCU 乾盤管適用範圍外"
# 「整段高於設定帶的度時」相差超過這個比例就不可直接比較（研究約定，不是標準）；不論兩方有沒有達到設定都適用。
# 相差不到 0.01 K·h（報告顯示的最小位數）視為相同：兩方都接近 0 時，比例沒有意義
OVER_BAND_TOLERANCE = 0.05
OVER_BAND_RESOLUTION_K_H = 0.01
FAN_HEAT_NOTE = "FCU 風機功率未知"  # plant.evaluate 在風機運轉但功率未知時加的適用性說明


@dataclass(frozen=True)
class PeriodCop:
    """整段期間 COP（一個邊界）。``value`` 為 None 表示未定義。"""

    boundary: str
    numerator_label: str
    numerator_j: float | None
    denominator_j: float | None
    value: float | None
    status: str  # complete | partial | undefined
    included: tuple[str, ...]
    missing: tuple[str, ...]
    statement: str
    proxy_numerator: bool = False


@dataclass
class PeriodMetrics:
    """整段指標。能量單位 J；None＝未知或不適用。"""

    scenario_id: str
    termination: str
    valid_duration_s: float
    coverage: float
    energies_j: dict[str, float | None]
    unknown_power_s: dict[str, float]
    cops: tuple[PeriodCop, ...]
    simultaneous_s: float
    starts: int
    run_fraction: float
    cycles_per_hour: float
    peak_known_power_w: float | None
    storage_change_j: dict[str, float]
    balance_residual_j: dict[str, float]
    service: dict[str, float | None] = field(default_factory=dict)
    applicability_s: dict[str, float] = field(default_factory=dict)
    # 模型限制：事件次數（停機＋啟動不成立），以及「因限制而停著」的時間（限制事件起，到下一次成功啟動或期末）
    # 停機與拒啟分開計數：一次停機後可能多次嘗試啟動都不成立，事件筆數不是停機次數
    limit_stops: int = 0
    limit_blocked: int = 0
    limit_hold_s: float = 0.0
    # 每一段「因限制而停著」的時間與這段時間的能量（區間兩端累計量相減；未知為 None）
    limit_windows: tuple[dict[str, Any], ...] = ()
    # 需求（水桶遲滯的呼叫）與未滿足的時間（s）；手動固定工況沒有控制器時為空
    demand_s: dict[str, float] = field(default_factory=dict)
    known_subtotal_j: dict[str, float] = field(default_factory=dict)  # 部分時段未知的功率項：已知時段小計

    @property
    def limit_events(self) -> int:
        """限制事件筆數（停機＋啟動不成立）。"""
        return self.limit_stops + self.limit_blocked

    def limit_energy_j(self, key: str) -> float | None:
        """所有限制停機時段內某能量項的合計（任一段未知則未知）。"""
        values = [w["energies_j"].get(key) for w in self.limit_windows]
        return None if any(v is None for v in values) else sum(values)

    @property
    def limit_hold_fraction(self) -> float:
        """因模型限制而停機的時間占有效時間的比例。"""
        return self.limit_hold_s / self.valid_duration_s if self.valid_duration_s else 0.0

    @property
    def cop(self) -> dict[str, PeriodCop]:
        """邊界名稱 → COP。"""
        return {c.boundary: c for c in self.cops}

    def kwh(self, key: str) -> float | None:
        """某能量項（kWh）。"""
        value = self.energies_j.get(key)
        return None if value is None else value / J_PER_KWH


def _cop(boundary: str, label: str, numerator: float | None, terms: list[tuple[str, float | None]], trace: CalculationTrace | None,
         proxy: bool = False, reason: str | None = None) -> PeriodCop:
    known = [(n, v) for n, v in terms if v is not None]
    missing = tuple(n for n, v in terms if v is None)
    denominator = sum(v for _, v in known)
    if reason is None and (numerator is None or numerator <= 0):
        reason = f"分子 {label} 不為正"
    if reason is None and (not known or denominator <= 0):
        reason = "已知分母電能為 0"
    if reason is not None:
        statement = f"{boundary}整段 COP 未定義：{reason}"
        if trace is not None:
            trace.note(f"{boundary}整段 COP", statement)
        return PeriodCop(boundary, label, numerator, denominator if known else None, None, "undefined",
                         tuple(n for n, _ in known), missing, statement, proxy)
    value = DF.COP_PERIOD.evaluate(trace, title=f"{boundary}整段 COP", result_symbol=f"COP_{boundary},period",
                                   sources={"E_useful": label, "E_el": " + ".join(n for n, _ in known)},
                                   E_useful=numerator, E_el=denominator)
    statement = f"{boundary}整段 COP = {value:.4f}（分子：{label}；分母：{' + '.join(n for n, _ in known)}）"
    statement += f"；未含未知項：{'、'.join(missing)}，僅為部分邊界" if missing else "；邊界完整（不代表各功率已實測）"
    if any("泵" in n for n, _ in known):
        statement += "；泵實功率為假設值（量測的視在功率 × 情境功率因數；熱水泵沒有量測，沿用冰水泵資料）"
    if proxy:
        statement += "；分子為代理口徑（乾盤管適用範圍外的顯熱，不是總冷房能力）"
    if trace is not None:
        trace.note(f"{boundary}整段 COP 邊界", statement, warnings=[statement] if missing or proxy else [])
    return PeriodCop(boundary, label, numerator, denominator, value, "partial" if missing else "complete",
                     tuple(n for n, _ in known), missing, statement, proxy)


def _window(result: SimulationResult, start: float, end: float, stops: int, blocked: int) -> dict[str, Any]:
    """一段限制停機時間的能量：用累計欄在區間兩端的差，與整段指標同一套積分。"""
    c = result.columns
    i, j = (int(round(t / result.dt_s)) for t in (start, end))

    def delta(key: str) -> float | None:
        a, b = c["E_" + key[:-2] + "_j"][i], c["E_" + key[:-2] + "_j"][j]
        return None if a is None or b is None else b - a

    return {"start_s": start, "end_s": end, "duration_s": end - start, "stops": stops, "blocked": blocked,
            "energies_j": {k: delta(k) for k in (*POWER_TERMS, "Q_cool_useful_w", "Q_heat_useful_w", "cold_tank_net_w", "hot_tank_net_w")}}


def period_metrics(result: SimulationResult, plant: PlantSpec, trace: CalculationTrace | None = None, *,
                   setpoint_k: float | None = None, band_k: float = 0.5) -> PeriodMetrics:
    """由模擬結果計算整段指標（只使用原始時間序列與同權重的累積能量，不使用降採樣資料）。

參數：
    result: 模擬結果。
    plant: 設備參數（熱容量）。
    trace: 演算紀錄（None 時只計算）。
    setpoint_k: 室溫設定（有房間模型時計算服務品質）。
    band_k: 室溫容許帶。

回傳：
    PeriodMetrics。"""
    c, e, dt = result.columns, result.energies_j, result.dt_s
    n = result.steps
    valid = result.valid_duration_s
    terms = [(label, e.get(key)) for key, label in POWER_TERMS.items()]
    by_key = dict(zip(POWER_TERMS, terms))
    proxy = any(DRY_PROXY_NOTE in note for note in result.notes)
    cool, heat = e.get("Q_cool_useful_w"), e.get("Q_heat_useful_w")
    empty = "有效時間為 0（沒有已接受的時間步）" if valid <= 0 else None
    simultaneous = sum(dt for i in range(n) if (c["Q_cool_useful_w"][i] or 0) > 0 and (c["Q_heat_useful_w"][i] or 0) > 0)
    cops = [
        _cop("循環", "E_e,cycle（冷媒側冷量）", e.get("Q_e_cycle_w"), [("W_r 冷媒側壓縮功", e.get("W_r_w"))], trace, reason=empty),
        _cop("主機", "E_e,cycle（冷媒側冷量）", e.get("Q_e_cycle_w"), [by_key["P_comp_el_w"], by_key["P_outdoor_fan_w"]], trace,
             reason=empty),
        _cop("系統冷房", "E_cool,useful（FCU 自空氣移除的熱）", cool, terms, trace, proxy, reason=empty),
        _cop("系統供熱", "E_heat,useful（熱水負載取熱）", heat, terms, trace, reason=empty),
        _cop("雙效", "E_cool,useful + E_heat,useful", (cool or 0.0) + (heat or 0.0), terms, trace, proxy,
             reason=empty or (None if (cool or 0) > 0 and (heat or 0) > 0 else "這段時間內有效冷量或有效熱量為 0（排到室外的熱不計）")),
    ]
    stops = blocked = 0
    opened = (0, 0)
    windows: list[dict[str, Any]] = []
    hold_from: float | None = None
    for event in result.events:
        if event.time_s >= valid:  # 終點的事件不屬於有效時間 [0, valid)
            break
        if event.code in ("limit_stop", "limit_blocked"):
            if hold_from is None:
                hold_from, opened = event.time_s, (stops, blocked)
            stops, blocked = stops + (event.code == "limit_stop"), blocked + (event.code == "limit_blocked")
        elif event.code == "start" and hold_from is not None:
            windows.append(_window(result, hold_from, event.time_s, stops - opened[0], blocked - opened[1]))
            hold_from = None
    if hold_from is not None:
        windows.append(_window(result, hold_from, valid, stops - opened[0], blocked - opened[1]))
    demand: dict[str, float] = {}
    if n > 0 and c["cool_call"][0] is not None:
        demand = {f"{key}_s": sum(dt for i in range(n) if c[key][i]) for key in ("cool_call", "cool_unmet", "heat_call", "heat_unmet")}
    on = c.get("compressor_on", [])
    run_s = sum(dt for i in range(n) if on[i])
    # 峰值只看有效時間內的取樣（不含最後一列的期末取樣：那是終點的控制決定，之後沒有已接受的時間步）
    known_power = [sum(c[k][i] for k in POWER_TERMS if c[k][i] is not None) for i in range(n)]
    storage, residual = {}, {}
    for name, cap_key, net in (("cold_tank", "C_cold_j_k", "cold_tank_net_w"), ("hot_tank", "C_hot_j_k", "hot_tank_net_w")):
        if n == 0:
            continue
        cap = c[cap_key][0]
        storage[name] = DF.STORAGE_CHANGE.evaluate(trace, title=f"{'冰' if name == 'cold_tank' else '熱'}水桶儲能變化", C=cap,
                                                   T_a=c[name + "_k"][n], T_b=c[name + "_k"][0])
        if e.get(net) is not None:
            residual[name] = storage[name] - e[net]
    if plant.room is not None and n > 0 and c["room_k"][0] is not None:
        storage["room"] = DF.STORAGE_CHANGE.evaluate(trace, title="房間儲能變化", C=plant.room.heat_capacity_j_k,
                                                     T_a=c["room_k"][n], T_b=c["room_k"][0])
        if e.get("room_net_w") is not None:
            residual["room"] = storage["room"] - e["room_net_w"]
    service: dict[str, float | None] = {}
    if plant.room is not None and n > 0 and c["room_k"][0] is not None:
        temps, rh = c["room_k"][: n + 1], c["room_rh"][: n + 1]
        service = {"room_final_k": temps[-1], "room_mean_k": sum(temps) / len(temps), "room_rh_mean": sum(rh) / len(rh),
                   "room_rh_final": rh[-1], "room_w_final": c["room_w"][n]}
        if setpoint_k is not None:
            limit = setpoint_k + band_k
            reached = next((c["time_s"][i] for i in range(n + 1) if temps[i] <= limit), None)
            service.update({
                # time_to_setpoint_s：首次進入容許帶（≤ 設定 ＋ 帶寬）；time_to_center_s：首次到設定值本身。起始就在帶內時為 0
                "setpoint_k": setpoint_k, "band_k": band_k, "time_to_setpoint_s": reached,
                "time_to_center_s": next((c["time_s"][i] for i in range(n + 1) if temps[i] <= setpoint_k), None),
                # 達設定點之後才算未滿足：拉低溫階段另以 time_to_setpoint_s 表示
                "unmet_k_h": None if reached is None else sum(max(0.0, temps[i] - limit) * dt for i in range(n) if c["time_s"][i] >= reached) / 3600.0,
                "above_band_s": sum(dt for i in range(n) if temps[i] > limit),
                # 整段（含拉低溫階段）高於設定帶的度時：兩方都沒達到設定時用它揭露服務差異
                "over_band_k_h": sum(max(0.0, temps[i] - limit) * dt for i in range(n)) / 3600.0})
        fan_zero_s = sum(seconds for note, seconds in result.notes.items() if FAN_HEAT_NOTE in note)
        if fan_zero_s > 0:
            service["fan_heat_zero_s"] = fan_zero_s  # 室溫是在 FCU 風機熱為 0 的假設下算出的時間（風機功率未知）
    return PeriodMetrics(
        result.scenario_id, result.termination, valid, valid / result.requested_duration_s if result.requested_duration_s else 0.0,
        dict(e), dict(result.unknown_power_s), tuple(cops), simultaneous, result.starts, run_s / valid if valid else 0.0,
        result.starts / (valid / 3600.0) if valid else 0.0, max(known_power) if known_power else None, storage, residual, service,
        dict(result.notes), stops, blocked, sum(w["duration_s"] for w in windows), tuple(windows), demand, dict(result.known_subtotal_j))


def comparable(a: PeriodMetrics, b: PeriodMetrics, *, tolerance_k_h: float = 0.25) -> tuple[bool, list[str]]:
    """兩個情境的整段指標能否直接比較（公平性檢查）。

回傳 (可否, 原因)。不可直接比較的原因包括：終止原因不同或未跑完、有效時間不同、缺項不同、
代理分子、服務品質（一方未達設定、進入設定帶後的未滿足度時、整段高於設定帶的度時）差異超過容許值、因模型限制而停機的時間占比相差超過 5 個百分點。"""
    reasons: list[str] = []
    for m, tag in ((a, "基準"), (b, "方案")):
        if m.termination != COMPLETED:
            reasons.append(f"{tag}未跑完（{m.termination}，覆蓋率 {m.coverage:.0%}）")
    if abs(a.valid_duration_s - b.valid_duration_s) > 1e-6:
        reasons.append("有效時間範圍不同")
    if set(a.unknown_power_s) != set(b.unknown_power_s):
        reasons.append("未知功率項不同（COP 分母邊界不同）")
    if a.cop["系統冷房"].proxy_numerator != b.cop["系統冷房"].proxy_numerator:
        reasons.append("冷量口徑不同（一方為乾盤管適用範圍外的顯熱代理值）")
    if abs(a.limit_hold_fraction - b.limit_hold_fraction) > 0.05:
        reasons.append(f"因模型限制而停機的時間占比不同（{a.limit_hold_fraction:.0%} 對 {b.limit_hold_fraction:.0%}）："
                       "耗電差異含限制停機的影響，不能當成效率差異")
    if "setpoint_k" in a.service and "setpoint_k" in b.service:
        ua, ub = a.service.get("unmet_k_h"), b.service.get("unmet_k_h")
        if (ua is None) != (ub is None):
            reasons.append("一方未達室溫設定")
        elif ua is not None and ub is not None and abs(ua - ub) > tolerance_k_h:
            reasons.append(f"服務品質不同（進入設定帶之後的未滿足度時 {ua:.2f} 對 {ub:.2f} K·h）")
        # 整段（含拉低溫）高於設定帶的度時：不論有沒有達到設定都要比。只看「都進過設定帶」會把降溫比較慢的一方當成同等服務。
        # 不用平均室溫差：前後半段一正一負會互相抵銷。
        oa, ob = a.service.get("over_band_k_h"), b.service.get("over_band_k_h")
        if oa is not None and ob is not None and abs(oa - ob) > max(OVER_BAND_TOLERANCE * max(oa, ob), OVER_BAND_RESOLUTION_K_H):
            head = "兩方都未達室溫設定，而且離設定的程度不同" if ua is None and ub is None else "服務品質不同"
            reasons.append(f"{head}（整段高於設定帶 {oa:.2f} 對 {ob:.2f} K·h，相差超過 {OVER_BAND_TOLERANCE:.0%}）")
    return not reasons, reasons


def as_dict(m: PeriodMetrics) -> dict[str, Any]:
    """序列化（JSON）。"""
    return {
        "scenario_id": m.scenario_id, "termination": m.termination, "valid_duration_s": m.valid_duration_s, "coverage": m.coverage,
        "energies_j": m.energies_j, "energies_kwh": {k: (None if v is None else v / J_PER_KWH) for k, v in m.energies_j.items()},
        "unknown_power_s": m.unknown_power_s,
        "cops": [{"boundary": x.boundary, "value": x.value, "status": x.status, "numerator_label": x.numerator_label,
                  "numerator_j": x.numerator_j, "denominator_j": x.denominator_j, "included": list(x.included),
                  "missing": list(x.missing), "proxy_numerator": x.proxy_numerator, "statement": x.statement} for x in m.cops],
        "simultaneous_s": m.simultaneous_s, "starts": m.starts, "run_fraction": m.run_fraction, "cycles_per_hour": m.cycles_per_hour,
        "peak_known_power_w": m.peak_known_power_w, "storage_change_j": m.storage_change_j, "balance_residual_j": m.balance_residual_j,
        "service": m.service, "applicability_s": m.applicability_s, "limit_events": m.limit_events, "limit_stops": m.limit_stops,
        "limit_blocked": m.limit_blocked, "limit_hold_s": m.limit_hold_s, "limit_windows": list(m.limit_windows), "demand_s": m.demand_s,
        "known_subtotal_j": m.known_subtotal_j,
        "limit_hold_fraction": m.limit_hold_fraction,
    }
