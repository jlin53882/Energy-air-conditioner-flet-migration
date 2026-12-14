"""第二階段時間積分：固定步長、控制取樣與積分分離、事件、終止原因與單步演算重現。

數值方法（選擇理由）：
- 固定步長的顯式單步法（預設 Heun 兩段法，可選 Euler）。控制輸出、流路與啟停只在步與步之間改變，
  步內為常數，因此右端在每一步內是平滑的；不使用自適應步長，避免求解器的試探步重複觸發啟停計時與事件。
- 累積能量以與狀態相同的權重積分（Heun：兩段功率的平均），所以「水桶儲能變化 = 淨熱流積分」在浮點誤差內成立。
- 任何一步的運轉點求解失敗即終止，回報失敗原因與有效時間範圍；不以上一步結果填補。累積能量與適用性計時
  一律停在最後一個有資料列的時間點，與有效時間範圍一致。
- 模型限制（排氣、冷凝、防凍）以本步步初的運轉點判斷：超限的運轉點不被接受，本步改以停機（或可用的替代流路）
  重算。時間序列中因此不會出現超限的運轉點；定頻時結果不隨步長改變（變頻時控制器在取樣點加頻後才會碰到限制，
  每次運轉的長度仍受取樣間隔影響）。
- 每一步保存狀態、控制輸出與求解初值，選定時間步可用 :func:`replay_step` 以完整演算模式重算，數值與快速模式相同。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from ..properties import TracedPropertyProvider
from ..trace import CalculationTrace, NullTrace
from . import formulas as DF
from . import moist_air as psy
from .control import ControlConfig, ControlEvent, Measurements, Supervisor, envelope_notes
from .plant import Boundary, Controls, PlantSpec, RefMode, State, StepEval, evaluate
from domain.number_text import equals, plain

COMPLETED, CANCELLED, SOLVER_FAILED, OUT_OF_RANGE = "completed", "cancelled", "solver_failed", "model_out_of_range"
TERMINATION_LABELS = {COMPLETED: "完成", CANCELLED: "使用者取消（部分結果）", SOLVER_FAILED: "運轉點求解失敗（部分結果）",
                      OUT_OF_RANGE: "超出模型適用範圍（部分結果）"}
STATE_RANGE_K = {"cold_tank_k": (273.65, 313.15), "hot_tank_k": (278.15, 353.15), "room_k": (278.15, 318.15)}
# 功率項：欄位 → 顯示名稱。值為 None 的時間步記為「未知時段」，該項整段能量即為未知（不以 0 代替）。
POWER_TERMS = {"P_comp_el_w": "壓縮機（含驅動）", "P_cold_pump_w": "冰水泵", "P_hot_pump_w": "熱水泵",
               "P_fcu_fan_w": "FCU 風機", "P_outdoor_fan_w": "室外風機", "P_other_w": "其他用電"}
# 時間步數與步長的範圍：時間表切換點的比對容許 1e-9 的相對誤差（見 Schedule.at）；限制步數與步長後，
# 這個容差最多是步長的千分之一，不會把相鄰時間步當成同一個時間點。
MAX_STEPS = 1_000_000
MIN_DT_S = 1e-6
_NOTE_VALUE = re.compile(r"(蒸發溫度|出水|頻率) -?\d+(?:\.\d+)? (°C|Hz)")
HEAT_TERMS = ("Q_cool_useful_w", "Q_heat_useful_w", "Q_fcu_sensible_w", "Q_fcu_latent_w", "Q_e_water_w", "Q_c_water_w",
              "Q_outdoor_reject_w", "Q_outdoor_source_w", "Q_cold_pump_heat_w", "Q_hot_pump_heat_w", "Q_cold_tank_ambient_w",
              "Q_hot_tank_loss_w", "Q_hot_load_w", "cold_tank_net_w", "hot_tank_net_w", "W_r_w", "Q_e_cycle_w", "Q_c_cycle_w",
              "room_net_w")


@dataclass(frozen=True)
class Schedule:
    """隨時間變化的輸入：``points`` 為依時間遞增的 (秒, 值)；``kind`` step（階梯保持）或 linear（線性內插）。"""

    points: tuple[tuple[float, float], ...]
    kind: str = "step"

    @classmethod
    def constant(cls, value: float) -> Schedule:
        """常數。"""
        return cls(((0.0, float(value)),))

    def at(self, t: float, *, left: bool = False) -> float:
        """時間 t 的值（超出範圍取端點）。

階梯型在切換點預設回傳切換後的值（右極限）；``left=True`` 回傳切換前的值（左極限），供一個時間步的
「步末」評估使用：切換點落在步末時，這一步整段都還是切換前的值。線性型連續，兩者相同。
切換點的比對容許 1e-9 的相對誤差（時間由步數乘步長得到，會有浮點誤差）；模擬限制了步數與步長
（MAX_STEPS、MIN_DT_S），這個容差最多是步長的千分之一。"""
        pts = self.points
        if t <= pts[0][0]:
            return pts[0][1]
        for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
            if self.kind != "step":
                if t < t1:
                    return v0 + (v1 - v0) * (t - t0) / (t1 - t0)
                continue
            eps = 1e-9 * max(1.0, abs(t1))
            if (t <= t1 + eps) if left else (t < t1 - eps):
                return v0
        return pts[-1][1]

    def switch_times(self) -> tuple[float, ...]:
        """階梯型的切換時間（第一個點之後值有改變的時間點）；線性型沒有。"""
        if self.kind != "step":
            return ()
        return tuple(b[0] for a, b in zip(self.points, self.points[1:]) if b[1] != a[1])


@dataclass(frozen=True)
class Scenario:
    """一個可重現的動態情境（全部輸入）。"""

    scenario_id: str
    title: str
    plant: PlantSpec
    control: ControlConfig
    duration_s: float
    dt_s: float
    initial: State
    outdoor_k: Schedule
    outdoor_rh: Schedule
    ambient_k: Schedule
    air_in_k: Schedule
    air_in_rh: Schedule
    fcu_on: Schedule = Schedule.constant(1.0)
    hot_load_on: Schedule = Schedule.constant(0.0)
    internal_sensible_w: Schedule = Schedule.constant(0.0)
    moisture_gain_kg_s: Schedule = Schedule.constant(0.0)
    method: str = "heun"  # heun | euler
    # 手動控制（D01 等固定工況）：有值時不使用監督控制器
    manual: Controls | None = None
    # 感測器失效時段（秒）：這段時間內控制器收到無效的水桶溫度
    sensor_invalid: tuple[tuple[float, float], ...] = ()
    purpose: str = ""

    def boundary(self, t: float, *, left: bool = False) -> Boundary:
        """時間 t 的外界條件。``left=True`` 取階梯時間表在 t 的左極限（一個時間步的步末評估用）。"""
        def at(s: Schedule) -> float:
            return s.at(t, left=left)

        t_out, t_in = at(self.outdoor_k), at(self.air_in_k)
        return Boundary(outdoor_k=t_out, outdoor_w=psy.humidity_ratio(t_out, at(self.outdoor_rh)), ambient_k=at(self.ambient_k),
                        air_in_k=t_in, air_in_w=psy.humidity_ratio(t_in, at(self.air_in_rh)),
                        internal_sensible_w=at(self.internal_sensible_w), moisture_gain_kg_s=at(self.moisture_gain_kg_s))


@dataclass
class SimulationResult:
    """模擬結果。``columns`` 每欄長度相同（每個時間點一列）；None 表示該量在該時間點未知或不適用。"""

    scenario_id: str
    termination: str
    message: str
    dt_s: float
    method: str
    requested_duration_s: float
    valid_duration_s: float
    columns: dict[str, list[Any]] = field(default_factory=dict)
    events: list[ControlEvent] = field(default_factory=list)  # 有效時間 [0, valid_duration_s) 內的控制事件
    # 期末取樣（最後一列）那個時間點的控制事件：控制器在有效時間的終點做的決定，之後沒有任何已接受的時間步，
    # 不計入啟動次數、限制事件等整段指標。最後一列的控制欄位就是這些決定之後的輸出。
    end_events: list[ControlEvent] = field(default_factory=list)
    notes: dict[str, float] = field(default_factory=dict)  # 適用性說明 → 累計秒數
    energies_j: dict[str, float | None] = field(default_factory=dict)
    unknown_power_s: dict[str, float] = field(default_factory=dict)
    starts: int = 0
    solver_evaluations: int = 0
    wall_time_s: float = 0.0
    # 有未知時段的功率項：已知時段的電能小計（J）。涵蓋時間 = 有效時間 − unknown_power_s；不可當成整段總量
    known_subtotal_j: dict[str, float] = field(default_factory=dict)

    @property
    def steps(self) -> int:
        """已完成的時間步數。"""
        return max(0, len(self.columns.get("time_s", [])) - 1)

    @property
    def complete(self) -> bool:
        """是否跑完要求的時間。"""
        return self.termination == COMPLETED


class _NoRows(dict):
    """沒有任何時間點的結果（第一個時間點就失敗）：任何欄位都是空清單，讓下游的顯示與匯出走「沒有資料」的路徑。"""

    def __missing__(self, key: str) -> list[Any]:
        return []


def _controls(scn: Scenario, sup: Supervisor | None, t: float, state: State) -> Controls:
    fcu_on, hot_on = scn.fcu_on.at(t) >= 0.5, scn.hot_load_on.at(t) >= 0.5
    if scn.manual is not None:
        return replace(scn.manual, fcu_on=fcu_on and scn.manual.fcu_on, hot_load_on=hot_on or scn.manual.hot_load_on)
    assert sup is not None
    invalid = any(a <= t < b for a, b in scn.sensor_invalid)
    m = Measurements(None if invalid else state.cold_tank_k, None if invalid else state.hot_tank_k, room_k=state.room_k)
    return sup.update(t, m, fcu_on, hot_on)


def _row(cols: dict[str, list[Any]], t: float, state: State, u: Controls, ev: StepEval, guess: tuple[float, float] | None,
         energy: dict[str, float | None], unmet: tuple[bool, bool, bool, bool, str] | None) -> None:
    def put(key: str, value: Any) -> None:
        cols.setdefault(key, []).append(value)

    put("time_s", t)
    put("cold_tank_k", state.cold_tank_k)
    put("hot_tank_k", state.hot_tank_k)
    put("room_k", state.room_k)
    put("room_w", state.room_w)
    put("compressor_on", u.compressor_on)
    put("frequency_hz", u.frequency_hz if u.compressor_on else 0.0)
    put("mode", u.mode.value)
    put("cold_pump_hz", u.cold_pump_hz)
    put("hot_pump_hz", u.hot_pump_hz)
    put("fcu_on", u.fcu_on)
    put("hot_load_on", u.hot_load_on)
    # 水桶遲滯的需求呼叫、目前的運轉有沒有滿足它，以及沒滿足的原因（手動固定工況沒有控制器：留空）
    for i, key in enumerate(("cool_call", "heat_call", "cool_unmet", "heat_unmet", "unmet_reason")):
        put(key, None if unmet is None else unmet[i])
    put("guess_z0", None if guess is None else guess[0])
    put("guess_z1", None if guess is None else guess[1])
    for key, value in ev.values.items():
        put(key, value)
    put("R_evap_w", None if ev.residuals_w is None else ev.residuals_w[0])
    put("R_cond_w", None if ev.residuals_w is None else ev.residuals_w[1])
    put("applicability", "；".join(ev.notes))
    for key, value in energy.items():
        put("E_" + key[:-2] + "_j", value)


def simulate(scn: Scenario, properties: TracedPropertyProvider, *, progress: Callable[[float, float], None] | None = None,
             cancelled: Callable[[], bool] | None = None) -> SimulationResult:
    """執行動態模擬（快速模式：不保存逐步演算）。

參數：
    scn: 情境。
    properties: 物性服務。
    progress: 進度回呼 (已完成模擬秒數, 總模擬秒數)。
    cancelled: 取消查詢；每個時間步檢查一次（合作式取消）。

回傳：
    SimulationResult。部分結果時 ``termination`` 說明原因，``valid_duration_s`` 為有效時間範圍。

引發：
    ValueError：步長、時間或積分法不合法時。"""
    import time as _time

    if scn.dt_s <= 0 or scn.duration_s <= 0:
        raise ValueError("步長與模擬時間必須為正。")
    if scn.method not in ("heun", "euler"):
        raise ValueError(f"不支援的積分法：{scn.method}")
    steps = int(round(scn.duration_s / scn.dt_s))
    if abs(steps * scn.dt_s - scn.duration_s) > 1e-9 * scn.duration_s:
        raise ValueError("模擬時間必須是步長的整數倍。")
    if steps > MAX_STEPS or scn.dt_s < MIN_DT_S:
        raise ValueError("時間步數不可超過 100 萬步、步長不可小於 0.000001 秒（1 微秒）。")
    started = _time.perf_counter()
    fast = NullTrace()
    props = properties.with_trace(fast)
    sup = None if scn.manual is not None else Supervisor(scn.control)
    state = scn.initial
    cols: dict[str, list[Any]] = {}
    energy: dict[str, float | None] = {k: 0.0 for k in (*POWER_TERMS, *HEAT_TERMS)}
    subtotal = {k: 0.0 for k in POWER_TERMS}  # 已知時段的小計：不是整段總量，只和未知時間一起回報
    unknown_s = {k: 0.0 for k in POWER_TERMS}
    notes: dict[str, float] = {}
    guess: tuple[float, float] | None = None
    nfev = 0
    termination, message = COMPLETED, TERMINATION_LABELS[COMPLETED]
    accepted: tuple[dict[str, float | None], dict[str, float], dict[str, float], dict[str, float]] | None = None
    t = 0.0
    n = 0
    while True:
        t = n * scn.dt_s
        u = _controls(scn, sup, t, state)
        used_guess = guess if u.compressor_on else None
        ev1 = evaluate(scn.plant, state, u, scn.boundary(t), props, fast, used_guess)
        nfev += ev1.nfev
        # 模型限制以本步步初的運轉點判斷：超限時這個運轉點不被接受，改以替代流路或停機重算（最多兩次：流路 → 停機）
        for _ in range(2):
            if sup is None or not (u.compressor_on and ev1.ok):
                break
            changed = sup.enforce_limits(t, ev1.values, state.cold_tank_k)
            if changed is None:
                break
            u = changed
            used_guess = guess if u.compressor_on else None
            ev1 = evaluate(scn.plant, state, u, scn.boundary(t), props, fast, used_guess)
            nfev += ev1.nfev
        if not ev1.ok and sup is not None and u.compressor_on:
            # 啟動當下冷媒側就無解（運轉點在模型可解範圍之外）：有設定模型限制時視同啟動不成立，改以停機重算
            blocked = sup.block_unsolvable_start(t, ev1.message)
            if blocked is not None:
                u, used_guess = blocked, None
                ev1 = evaluate(scn.plant, state, u, scn.boundary(t), props, fast, None)
                nfev += ev1.nfev
        if not ev1.ok:
            termination, message = SOLVER_FAILED, f"t {equals(t)} s：{ev1.message}"
            if accepted is not None:  # 上一步積分到這個時間點，但這個時間點沒有資料列：能量退回最後一列
                energy, unknown_s, notes, subtotal = accepted
            if sup is not None and n > 0:  # 這個時間點的控制事件與啟動也不算（沒有對應的資料列）
                sup.events[:] = [e for e in sup.events if e.time_s < t]
                sup.starts = sum(1 for e in sup.events if e.code == "start")
            break
        if u.compressor_on:
            # 類比壓縮機運轉範圍圖上沒有採用為停機條件的邊界：運轉點在外面時只標示（計入適用性說明）
            extra = envelope_notes(scn.control, ev1.values)
            if extra:
                ev1 = replace(ev1, notes=(*ev1.notes, *extra))
        _row(cols, t, state, u, ev1, used_guess, energy, None if sup is None else (sup.cool_demand, sup.heat_demand, *sup.unmet()))
        guess = ev1.z if ev1.z is not None else guess
        if n == steps:
            break
        if cancelled is not None and cancelled():
            termination, message = CANCELLED, f"使用者於模擬時間 {plain(t)} s 取消"
            break
        ev2 = ev1
        if scn.method == "heun":
            # 步末評估取邊界時間表的左極限：切換點落在步末時，這一步整段都還是切換前的值
            ev2 = evaluate(scn.plant, state.advanced(ev1.rates, scn.dt_s), u, scn.boundary((n + 1) * scn.dt_s, left=True), props, fast,
                           ev1.z)
            nfev += ev2.nfev
            if not ev2.ok:
                termination, message = SOLVER_FAILED, f"t {equals(t)} s 的預測點：{ev2.message}"
                break
        rates = {k: 0.5 * (ev1.rates[k] + ev2.rates[k]) for k in ev1.rates}
        new_state = state.advanced(rates, scn.dt_s)
        bad = [f"{name} = {getattr(new_state, name) - 273.15:.2f} °C 超出 {plain(lo - 273.15)}–{plain(hi - 273.15)} °C"
               for name, (lo, hi) in STATE_RANGE_K.items()
               if getattr(new_state, name) is not None and not lo <= getattr(new_state, name) <= hi]
        if new_state.room_w is not None and not 0.0 <= new_state.room_w <= psy.saturation_humidity_ratio(new_state.room_k or 293.15) * 1.0001 + 1e-9:
            bad.append("室內含濕量超出 0–飽和")
        if bad:
            # 這一步不被接受：狀態、累積能量與有效時間都停在上一個時間點
            termination, message = OUT_OF_RANGE, f"t {equals((n + 1) * scn.dt_s)} s：" + "；".join(bad)
            break
        state = new_state
        accepted = (dict(energy), dict(unknown_s), dict(notes), dict(subtotal))
        for key in energy:
            a, b = ev1.values.get(key), ev2.values.get(key)
            if a is None or b is None:
                # 有一步未知，從這一步的終點起整段累計就是未知；之後又有功率值也補不回缺的那一段
                unknown_s[key] = unknown_s.get(key, 0.0) + scn.dt_s
                energy[key] = None
                continue
            step = 0.5 * (a + b) * scn.dt_s
            if key in subtotal:
                subtotal[key] += step
            if (so_far := energy[key]) is not None:
                energy[key] = so_far + step
        for note in ev1.notes:
            key = _NOTE_VALUE.sub(r"\1", note)  # 同一種說明合併計時（逐點數值留在 applicability 欄）
            notes[key] = notes.get(key, 0.0) + scn.dt_s
        n += 1
        if progress is not None and (n % 20 == 0 or n == steps):
            progress(n * scn.dt_s, scn.duration_s)
    valid = cols["time_s"][-1] if cols.get("time_s") else 0.0
    if not cols:
        cols = _NoRows()
    if termination != COMPLETED and progress is not None:
        progress(valid, scn.duration_s)
    # 整段指標只算有效時間 [0, valid) 內的事件；發生在終點（最後一列的時間）的事件另外保存，不計入啟動次數
    events = [e for e in sup.events if e.time_s < valid] if sup is not None else []
    end_events = [e for e in sup.events if e.time_s >= valid] if sup is not None else []
    if sup is not None:
        starts = sum(1 for e in events if e.code == "start")
    else:
        starts = 1 if scn.manual and scn.manual.compressor_on and valid > 0 else 0
    return SimulationResult(
        scn.scenario_id, termination, message, scn.dt_s, scn.method, scn.duration_s, valid, cols, events, end_events, notes,
        dict(energy), {k: v for k, v in unknown_s.items() if v > 0 and k in POWER_TERMS}, starts, nfev, _time.perf_counter() - started,
        {k: subtotal[k] for k in POWER_TERMS if unknown_s[k] > 0})


def step_snapshot(result: SimulationResult, index: int) -> tuple[State, Controls, tuple[float, float] | None]:
    """取出第 index 個時間點的狀態、控制輸出與求解初值。"""
    c = result.columns
    state = State(c["cold_tank_k"][index], c["hot_tank_k"][index], c["room_k"][index], c["room_w"][index])
    u = Controls(bool(c["compressor_on"][index]), c["frequency_hz"][index], RefMode(c["mode"][index]), c["cold_pump_hz"][index],
                 c["hot_pump_hz"][index], bool(c["fcu_on"][index]), bool(c["hot_load_on"][index]))
    g0, g1 = c["guess_z0"][index], c["guess_z1"][index]
    return state, u, (None if g0 is None else (g0, g1))


def replay_step(scn: Scenario, result: SimulationResult, index: int, properties: TracedPropertyProvider,
                trace: CalculationTrace) -> dict[str, Any]:
    """以完整演算模式重算第 index 個時間步（同一狀態快照、同一控制輸出、同一求解初值）。

寫入 trace 的每個步驟都是這次重算實際執行的計算；回傳值含本步的兩段評估與下一狀態，可與快速模式的
時間序列逐欄比對（應在浮點誤差內相同）。

參數：
    scn: 情境。
    result: 快速模式結果。
    index: 時間點索引（0 起算；最後一個時間點只有步初評估）。
    properties: 物性服務。
    trace: 完整演算紀錄。

回傳：
    {"time_s", "stage1", "stage2", "next_state", "has_step"}。"""
    state, u, g = step_snapshot(result, index)
    t = result.columns["time_s"][index]
    props = properties.with_trace(trace)
    with trace.group(f"時間步 {index}（t {equals(t)} s）步初評估", "狀態與控制輸出取自模擬紀錄"):
        ev1 = evaluate(scn.plant, state, u, scn.boundary(t), props, trace, g)
    out: dict[str, Any] = {"time_s": t, "stage1": ev1, "stage2": None, "next_state": None, "has_step": False}
    if index >= result.steps or not ev1.ok:
        return out
    dt = scn.dt_s
    ev2 = ev1
    if scn.method == "heun":
        with trace.group("預測點評估（Heun 第二段）", "T* = T_n + Δt·Ṫ_1；控制輸出不變"):
            ev2 = evaluate(scn.plant, state.advanced(ev1.rates, dt), u,
                           scn.boundary(result.columns["time_s"][index + 1], left=True), props, trace, ev1.z)
    with trace.group("狀態更新", "Heun：x_{n+1} = x_n + Δt·(ẋ_1 + ẋ_2)/2；Euler：x_{n+1} = x_n + Δt·ẋ_1"):
        def step(name: str, x0: float, key: str, humidity: bool = False) -> float:
            if scn.method == "heun":
                f = DF.HEUN_W if humidity else DF.HEUN_T
                kw = {"W0" if humidity else "T0": x0, "r1": ev1.rates[key], "r2": ev2.rates[key], "dt": dt}
            else:
                f = DF.EULER_W if humidity else DF.EULER_T
                kw = {"W0" if humidity else "T0": x0, "r1": ev1.rates[key], "dt": dt}
            return f.evaluate(trace, title=name, **kw)

        nxt = State(step("冰水桶溫度", state.cold_tank_k, "cold_tank_k"), step("熱水桶溫度", state.hot_tank_k, "hot_tank_k"),
                    None if state.room_k is None else step("室溫", state.room_k, "room_k"),
                    None if state.room_w is None else step("室內含濕量", state.room_w, "room_w", True))
        for key, label in (("P_comp_el_w", "壓縮機電能"), ("Q_cool_useful_w", "有效冷量"), ("Q_heat_useful_w", "有效熱量")):
            a, b = ev1.values.get(key), ev2.values.get(key)
            if a is not None and b is not None and result.columns["E_" + key[:-2] + "_j"][index] is not None:
                DF.ENERGY_STEP.evaluate(trace, title=f"本步累積：{label}", E0=result.columns["E_" + key[:-2] + "_j"][index],
                                        P1=a, P2=b, dt=dt)
    out.update({"stage2": ev2, "next_state": nxt, "has_step": True})
    return out
