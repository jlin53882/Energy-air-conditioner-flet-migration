"""第二階段控制策略：定頻遲滯、變頻 PI、冷媒流路選擇與模型限制停機（純規則，無副作用以外的狀態）。

控制器只在每個「已接受的時間步」開頭被呼叫一次（:meth:`Supervisor.update`），輸出在該步內保持不變；
積分器的預測點不會呼叫控制器，所以啟停計時、事件與積分項不會被試探步重複觸發。

所有設定值都是研究情境：PR17 的 7／8 °C、180 s、40／38 °C、60／110 °C 是歷史設定，不是原廠保護規格。
``limit_*`` 只是模型適用範圍的停機條件，不代表能保護真實設備。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .plant import Controls, RefMode
from domain.number_text import plain


@dataclass(frozen=True)
class ControlConfig:
    """控制設定（SI；溫度為 K）。"""

    service: str = "cooling"  # cooling | heating | dual
    strategy: str = "fixed"  # fixed（定頻啟停）| vfd（變頻 PI）
    fixed_frequency_hz: float = 60.0
    # 冷房：冰水桶 ≥ cold_on 啟動、≤ cold_off 停機；供熱：熱水桶 ≤ hot_on 啟動、≥ hot_off 停機
    cold_on_k: float = 281.15
    cold_off_k: float = 280.15
    hot_on_k: float = 315.15
    hot_off_k: float = 323.15
    min_off_s: float = 180.0
    min_on_s: float = 0.0
    # 流路：熱水桶 ≥ hot_limit 時不再進板式冷凝器（改室外排熱），≤ hot_return 且停留 dwell 後回復；冰水側同理
    heat_recovery: bool = True
    hot_limit_k: float = 313.15
    hot_return_k: float = 311.15
    cold_limit_k: float = 278.15
    cold_return_k: float = 280.15
    mode_dwell_s: float = 300.0
    # 變頻 PI（輸出 Hz）
    vfd_min_hz: float = 50.0
    vfd_max_hz: float = 60.0
    vfd_target_k: float = 280.65
    vfd_kp_hz_per_k: float = 10.0
    vfd_ti_s: float = 300.0
    vfd_rate_hz_per_s: float = 0.5
    vfd_deadband_k: float = 0.1
    # 模型限制（None＝不檢查）
    limit_discharge_k: float | None = None
    limit_condensing_k: float | None = None
    limit_freeze_k: float | None = None
    limit_lift_k: float | None = None
    # 類比壓縮機運轉範圍圖上沒有採用為停機條件的三條邊界：只用來標示運轉點是否在圖的範圍內
    envelope_te_min_k: float | None = None
    envelope_te_max_k: float | None = None
    envelope_tc_min_k: float | None = None  # 冷凝溫度 − 蒸發溫度的上限（壓縮機運轉範圍的斜邊）
    # 水泵與負載
    cold_pump_hz: float = 60.0
    hot_pump_hz: float = 60.0
    idle_pump_off: bool = False
    # 室溫恆溫器（FCU 啟停）：室溫 ≥ 設定 + 帶寬 開、≤ 設定 − 帶寬 關；未啟用時 FCU 只看時間表
    room_thermostat: bool = False
    room_setpoint_k: float = 299.15
    room_band_k: float = 0.5
    sample_s: float = 0.0  # 0＝每個時間步取樣


@dataclass(frozen=True)
class Measurements:
    """控制器看到的量測（None 或非有限值表示感測器無效）。

排氣、冷凝與蒸發器出水三項保留給單獨測試控制器時使用；模擬時模型限制由 :meth:`Supervisor.enforce_limits`
以本步步初的運轉點判斷，不經這裡。"""

    cold_tank_k: float | None
    hot_tank_k: float | None
    discharge_k: float | None = None
    condensing_k: float | None = None
    evaporator_water_out_k: float | None = None
    room_k: float | None = None


@dataclass(frozen=True)
class ControlEvent:
    """控制事件（時間為事件生效的時間步開頭）。"""

    time_s: float
    code: str
    message: str


ENVELOPE_NOTES = {
    "te_min": "蒸發溫度低於類比壓縮機運轉範圍圖的下限（未作為停機條件）",
    "te_max": "蒸發溫度高於類比壓縮機運轉範圍圖的上限（未作為停機條件）",
    "tc_min": "冷凝溫度低於類比壓縮機運轉範圍圖的下限（未作為停機條件）",
}


def envelope_notes(config: ControlConfig, values: Mapping[str, Any]) -> tuple[str, ...]:
    """運轉點落在類比壓縮機運轉範圍圖「沒有採用為停機條件」的三條邊界之外時的適用性說明。

這三條邊界（蒸發溫度上下限、冷凝溫度下限）只用來標示，不改變控制輸出；每一步獨立判斷，同一步可能同時有多項，
各項的累計秒數不可相加。壓縮機沒有運轉（沒有蒸發與冷凝溫度）時沒有說明。"""
    te, tc = values.get("Te_k"), values.get("Tc_k")
    out = []
    if _valid(te) and config.envelope_te_min_k is not None and te < config.envelope_te_min_k:
        out.append(ENVELOPE_NOTES["te_min"])
    if _valid(te) and config.envelope_te_max_k is not None and te > config.envelope_te_max_k:
        out.append(ENVELOPE_NOTES["te_max"])
    if _valid(tc) and config.envelope_tc_min_k is not None and tc < config.envelope_tc_min_k:
        out.append(ENVELOPE_NOTES["tc_min"])
    return tuple(out)


LIMIT_HOLD = "模型限制"  # 因模型限制停著（直到下一次成功啟動）


def _valid(x: float | None) -> bool:
    return x is not None and math.isfinite(x)


@dataclass
class Supervisor:
    """監督控制器（可重現：相同輸入序列產生相同輸出與事件）。"""

    config: ControlConfig
    on: bool = False
    frequency_hz: float = 0.0
    mode: RefMode = RefMode.DUAL
    since_s: float = -math.inf  # 目前啟停狀態開始時間
    mode_since_s: float = -math.inf
    integral_hz: float = 0.0
    cool_demand: bool = False
    heat_demand: bool = False
    plate_cond_ok: bool = True
    plate_evap_ok: bool = True
    sensor_fault: bool = False
    fcu_call: bool = True
    last_sample_s: float = -math.inf
    last_update_s: float | None = None
    starts: int = 0
    events: list[ControlEvent] = field(default_factory=list)
    _held: Controls | None = None
    _started_at: float | None = None  # 最近一次啟動的時間（判斷「啟動當下就超限」）
    _start_undo: tuple[int, bool, float | None] = (0, True, None)
    _blocked: str = ""  # 停機等待中的原因（沒有可用流路、模型限制）；空字串＝一般的最短停機時間
    evap_return_k: float | None = None  # 防凍改走室外取熱後，冰水桶回到這個溫度才重新使用板式蒸發器

    def _event(self, t: float, code: str, message: str) -> None:
        self.events.append(ControlEvent(t, code, message))

    def _hysteresis(self, m: Measurements) -> None:
        c = self.config
        if c.service in ("cooling", "dual") and _valid(m.cold_tank_k):
            if m.cold_tank_k >= c.cold_on_k:
                self.cool_demand = True
            elif m.cold_tank_k <= c.cold_off_k:
                self.cool_demand = False
        if c.service in ("heating", "dual") and _valid(m.hot_tank_k):
            if m.hot_tank_k <= c.hot_on_k:
                self.heat_demand = True
            elif m.hot_tank_k >= c.hot_off_k:
                self.heat_demand = False

    def _serves(self, mode: RefMode) -> bool:
        """這個流路能不能滿足目前至少一項需求（雙效兩項都能；冷房排熱只有冷、室外取熱只有熱）。"""
        return (self.cool_demand and mode is not RefMode.HEAT_AIR) or (self.heat_demand and mode is not RefMode.COOL_AIR)

    def _select_mode(self, t: float, m: Measurements) -> tuple[RefMode | None, RefMode | None]:
        """回傳 (能滿足目前需求的流路, 只看水桶溫度時可用的流路)；沒有則為 None。

兩組水桶門檻在 PR17 分屬兩種運轉（docs/simulation-model.md §2.2），這裡依「目前有哪一項需求」套用：
    - 熱水桶 40／38 °C（hot_limit／hot_return）是**冷房時餘熱回收**的規則：熱水夠熱就改排室外。
    - 熱水桶 42／45 °C（hot_on／hot_off）是**供熱**的啟停規則：有供熱需求時板式冷凝器一直可用，直到需求解除。
      供熱呼叫若套用 40 °C 的規則，會變成為了供熱而啟動、卻把熱全部排到室外。
流路要先能滿足需求才會被選用；切換後的最短停留時間只擋「還能滿足需求」的流路，不強迫停在沒有用的流路上。"""
        c = self.config
        useless = self.on and (self.cool_demand or self.heat_demand) and not self._serves(self.mode)  # 運轉中的流路已不能滿足任何需求：不受停留時間限制
        settled = t - self.mode_since_s >= c.mode_dwell_s or useless
        if c.service == "heating":
            self.plate_cond_ok = True  # 供熱：熱水桶上限由 hot_off 遲滯停機處理，不改走室外排熱
        elif not c.heat_recovery:
            self.plate_cond_ok = False
        elif self.heat_demand:
            self.plate_cond_ok = self.plate_cond_ok or settled
        elif self.plate_cond_ok and m.hot_tank_k >= c.hot_limit_k:
            self.plate_cond_ok = False
        elif not self.plate_cond_ok and m.hot_tank_k <= c.hot_return_k and settled:
            self.plate_cond_ok = True
        if c.service == "cooling":
            self.plate_evap_ok = True
        elif self.plate_evap_ok and m.cold_tank_k <= c.cold_limit_k:
            self.plate_evap_ok = False
        elif not self.plate_evap_ok and m.cold_tank_k >= (self.evap_return_k or c.cold_return_k) and settled:
            self.plate_evap_ok = True
            self.evap_return_k = None
        usable = ([RefMode.DUAL] if self.plate_evap_ok and self.plate_cond_ok else []) + (
            [RefMode.COOL_AIR] if self.plate_evap_ok else []) + ([RefMode.HEAT_AIR] if self.plate_cond_ok else [])
        return next((x for x in usable if self._serves(x)), None), (usable[0] if usable else None)

    def unmet(self) -> tuple[bool, bool, str]:
        """(冷房需求未滿足, 供熱需求未滿足, 原因)。需求＝水桶遲滯的呼叫，不是末端的合格判定。"""
        cool = self.cool_demand and not (self.on and self.mode is not RefMode.HEAT_AIR)
        heat = self.heat_demand and not (self.on and self.mode is not RefMode.COOL_AIR)
        if not (cool or heat):
            return cool, heat, ""
        if self.sensor_fault:
            return cool, heat, "感測器無效"
        if self.on:
            return cool, heat, "目前流路只能滿足另一項需求"
        return cool, heat, self._blocked or "最短停機時間"

    def _stop(self, t: float, code: str, message: str) -> None:
        if self.on:
            self.on = False
            self.since_s = t
            self.frequency_hz = 0.0
            self._event(t, code, message)

    def _pi(self, t: float, m: Measurements) -> float:
        """PI ＋ 死區 ＋ 限幅 ＋ 條件積分抗飽和 ＋ 變化率限制。"""
        c = self.config
        dt = 0.0 if self.last_update_s is None else t - self.last_update_s
        if c.service == "heating":
            error = c.hot_off_k - (m.hot_tank_k or 0.0)  # 熱水低於目標 → 加頻
        else:
            error = (m.cold_tank_k or 0.0) - c.vfd_target_k  # 冰水高於目標 → 加頻
        if abs(error) < c.vfd_deadband_k:
            error = 0.0
        raw = c.vfd_min_hz + c.vfd_kp_hz_per_k * error + self.integral_hz
        saturated_high = raw >= c.vfd_max_hz and error > 0
        saturated_low = raw <= c.vfd_min_hz and error < 0
        if c.vfd_ti_s > 0 and not (saturated_high or saturated_low):
            self.integral_hz += c.vfd_kp_hz_per_k * error * dt / c.vfd_ti_s
            raw = c.vfd_min_hz + c.vfd_kp_hz_per_k * error + self.integral_hz
        target = min(c.vfd_max_hz, max(c.vfd_min_hz, raw))
        step = c.vfd_rate_hz_per_s * dt
        return min(self.frequency_hz + step, max(self.frequency_hz - step, target))

    def update(self, t: float, m: Measurements, fcu_on: bool, hot_load_on: bool) -> Controls:
        """在時間 t 取樣並回傳本步的控制輸出。"""
        c = self.config
        if self._held is not None and c.sample_s > 0 and t - self.last_sample_s < c.sample_s - 1e-9:
            return Controls(self._held.compressor_on, self._held.frequency_hz, self._held.mode, self._held.cold_pump_hz,
                            self._held.hot_pump_hz, fcu_on and self.fcu_call, hot_load_on)
        self.last_sample_s = t
        if c.room_thermostat and _valid(m.room_k):
            call = self.fcu_call
            if m.room_k >= c.room_setpoint_k + c.room_band_k:
                call = True
            elif m.room_k <= c.room_setpoint_k - c.room_band_k:
                call = False
            if call is not self.fcu_call:
                self.fcu_call = call
                self._event(t, "fcu_on" if call else "fcu_off",
                            f"室溫 {m.room_k - 273.15:.2f} °C：FCU {'開啟' if call else '關閉'}（恆溫器）")
        fcu_on = fcu_on and self.fcu_call
        needed = [m.cold_tank_k, m.hot_tank_k] if (c.service != "cooling" or c.heat_recovery) else [m.cold_tank_k]
        fault = not all(_valid(x) for x in needed)
        if fault and not self.sensor_fault:
            self._stop(t, "sensor_invalid", "水桶溫度感測值無效：壓縮機停機，待感測恢復")
            if not self.events or self.events[-1].code != "sensor_invalid":
                self._event(t, "sensor_invalid", "水桶溫度感測值無效：維持停機，待感測恢復")
        elif not fault and self.sensor_fault:
            self._event(t, "sensor_restored", "水桶溫度感測值恢復")
        self.sensor_fault = fault
        if not fault:
            self._hysteresis(m)
            mode, tank_mode = self._select_mode(t, m)
            demand = self.cool_demand or self.heat_demand
            started = False
            limit = self._limit(m.discharge_k, m.condensing_k, m.evaporator_water_out_k)[0] if self.on else None
            if limit is not None:  # 限制優先於一般控制與最短運轉時間
                self._blocked = LIMIT_HOLD
                self._stop(t, "limit_stop", f"{limit}：停機（模型適用範圍條件，非設備保護規格）")
            elif self.on and tank_mode is None:  # 兩個板式換熱器都不可用：立即停機，不受最短運轉時間限制
                self._blocked = self._no_path()
                self._stop(t, "no_valid_mode", f"{self._blocked}：停機（需求衝突）")
            elif self.on and demand and mode is None and t - self.since_s >= c.min_on_s:
                self._blocked = self._no_path()
                self._stop(t, "no_valid_mode", f"{self._blocked}：停機")
            elif self.on and not demand and t - self.since_s >= c.min_on_s:
                self._stop(t, "stop", "達停機溫度，壓縮機停機")
            elif not self.on and demand and mode is not None and t - self.since_s >= c.min_off_s:
                self.on = True
                self.since_s = t
                self.starts += 1
                self._blocked = ""
                self.mode = mode
                self.mode_since_s = t
                self.frequency_hz = c.fixed_frequency_hz if c.strategy == "fixed" else c.vfd_min_hz
                self.integral_hz = 0.0  # 無突跳：由最低頻率起步，積分項歸零；啟動的這個取樣不做 PI
                started = True
                self._started_at = t
                # 啟動當下若超限，這次啟動要整個撤回：記下啟動事件的位置與啟動前的流路可用狀態
                self._start_undo = (len(self.events), self.plate_evap_ok, self.evap_return_k)
                self._event(t, "start", f"壓縮機啟動（{plain(self.frequency_hz)} Hz，{mode.value}）")
            elif not self.on and demand and mode is None and self._blocked != self._no_path():
                self._blocked = self._no_path()
                self._event(t, "no_path", f"{self._blocked}：等待，不啟動")
            if not self.on and (not demand or (mode is not None and self._blocked != LIMIT_HOLD)):
                self._blocked = ""  # 需求解除，或流路又可用了：剩下的只是最短停機時間
            if mode is None and self.on:
                mode = tank_mode  # 需求已解除或在最短運轉時間內：沿用水桶溫度允許的流路，直到可以停機
            if self.on and mode is not None and mode is not self.mode:
                self._event(t, "mode", f"冷媒流路 {self.mode.value} → {mode.value}")
                self.mode = mode
                self.mode_since_s = t
            if self.on and c.strategy == "vfd" and not started:
                self.frequency_hz = self._pi(t, m)
        self.last_update_s = t
        return self._outputs(fcu_on, hot_load_on)

    def _no_path(self) -> str:
        """目前的需求沒有可用流路的原因。"""
        wants = "、".join(x for x, on in (("冷房", self.cool_demand), ("供熱", self.heat_demand)) if on) or "目前沒有"
        shut = "、".join(x for x, ok in (("板式蒸發器（冰水側）", self.plate_evap_ok), ("板式冷凝器（熱水側）", self.plate_cond_ok)) if not ok)
        return f"{wants}需求沒有可用流路（{shut}停用）"

    def _limit(self, discharge_k: float | None, condensing_k: float | None, water_out_k: float | None,
               evaporating_k: float | None = None) -> tuple[str | None, bool]:
        """超出模型限制的原因（全部列出，以「；」連接；沒有則 None）與防凍限制是否成立。

同一個運轉點可能同時超出多項限制；全部回報，呼叫端才能在防凍成立時先試替代流路，而不是被排在前面的另一項
限制直接停機。"""
        c = self.config
        reasons: list[str] = []
        if (c.limit_lift_k is not None and _valid(condensing_k) and _valid(evaporating_k)
                and condensing_k - evaporating_k >= c.limit_lift_k):
            reasons.append(f"冷凝與蒸發溫度差 {condensing_k - evaporating_k:.1f} K（冷凝 {condensing_k - 273.15:.1f} °C、"
                           f"蒸發 {evaporating_k - 273.15:.1f} °C）達模型限制")
        if c.limit_discharge_k is not None and _valid(discharge_k) and discharge_k >= c.limit_discharge_k:
            reasons.append(f"排氣溫度 {discharge_k - 273.15:.1f} °C 達模型限制")
        if c.limit_condensing_k is not None and _valid(condensing_k) and condensing_k >= c.limit_condensing_k:
            reasons.append(f"冷凝溫度 {condensing_k - 273.15:.1f} °C 達模型限制")
        freeze = (c.limit_freeze_k is not None and self.mode is not RefMode.HEAT_AIR and _valid(water_out_k)
                  and water_out_k <= c.limit_freeze_k)
        if freeze:
            reasons.append(f"蒸發器出水 {water_out_k - 273.15:.1f} °C 低於防凍限制")
        return ("；".join(reasons) or None), freeze

    def enforce_limits(self, t: float, values: Mapping[str, Any], cold_tank_k: float) -> Controls | None:
        """以本步步初的運轉點檢查模型限制；超限時改變控制輸出並回傳，否則回傳 None。

超限的運轉點不被接受（呼叫端以回傳的控制輸出重算本步）：
    - 防凍限制成立（不論是否同時超出其他限制）、目前為冷熱同時流路、且有供熱需求：改走室外取熱
      （板式蒸發器停用），壓縮機不停。冰水桶回升到「觸發時的桶溫＋流路回復帶寬」才重新使用板式蒸發器，
      避免在限制邊緣反覆切換。呼叫端以新流路重算後會再檢查一次全部限制；新流路仍超限就走下一項（停機或撤回啟動）。
      每個時間點最多換一次流路：換過之後流路是室外取熱，防凍限制不再成立，第二次只可能停機。
    - 其餘：停機。若是啟動當下就超限，這次啟動不成立（不計入啟動次數，事件為 limit_blocked）；
      之後每隔最短停機時間重試，限制成因未解除就不會運轉。

參數：
    t: 本步開頭的時間（s）。
    values: 本步步初評估的輸出（T_discharge_k、Tc_k、Te_k、T_evap_water_out_k）。
    cold_tank_k: 冰水桶溫度（K）。"""
        if not self.on or self._held is None:
            return None
        c = self.config
        water_out = values.get("T_evap_water_out_k") if values.get("Te_k") is not None else None
        reason, freeze = self._limit(values.get("T_discharge_k"), values.get("Tc_k"), water_out, values.get("Te_k"))
        if reason is None:
            return None
        # 改走室外取熱只有在確實有供熱需求時才有意義；只有冷房需求時那個流路不供冷，要停機
        if freeze and self.mode is RefMode.DUAL and self.heat_demand and self.plate_cond_ok:
            self.plate_evap_ok = False
            self.evap_return_k = max(c.cold_return_k, cold_tank_k + (c.cold_return_k - c.cold_limit_k))
            self._event(t, "mode", f"{reason}：冷媒流路 {self.mode.value} → {RefMode.HEAT_AIR.value}"
                                   f"（冰水桶回到 {self.evap_return_k - 273.15:.1f} °C 才重新使用板式蒸發器）")
            self.mode = RefMode.HEAT_AIR
            self.mode_since_s = t
        elif self._started_at == t:
            self.on = False
            self.frequency_hz = 0.0
            self.starts -= 1
            # 撤回這個時間點的啟動事件，以及同一時間點因防凍而做的流路切換（沒有任何運轉發生，不留下狀態）
            index, self.plate_evap_ok, self.evap_return_k = self._start_undo
            del self.events[index:]
            self._blocked = LIMIT_HOLD
            self._event(t, "limit_blocked", f"{reason}：啟動條件下的運轉點已超出限制，不啟動"
                                            "（模型適用範圍條件，非設備保護規格）")
        else:
            self._blocked = LIMIT_HOLD
            self._stop(t, "limit_stop", f"{reason}：停機（模型適用範圍條件，非設備保護規格）")
        return self._outputs(self._held.fcu_on, self._held.hot_load_on)

    def block_unsolvable_start(self, t: float, message: str) -> Controls | None:
        """啟動當下的運轉點無解時撤回這次啟動（只在有設定任一模型限制、且確實是這個時間點啟動時）。

運轉中途無解不在此處理：那是求解失敗，模擬就此終止。"""
        c = self.config
        limited = any(x is not None for x in (c.limit_discharge_k, c.limit_condensing_k, c.limit_freeze_k, c.limit_lift_k))
        if not (limited and self.on and self._started_at == t and self._held is not None):
            return None
        self.on = False
        self.frequency_hz = 0.0
        self.starts -= 1
        index, self.plate_evap_ok, self.evap_return_k = self._start_undo
        del self.events[index:]
        self._blocked = LIMIT_HOLD
        self._event(t, "limit_blocked", f"啟動條件下冷媒側無解（運轉點超出模型可解範圍）：不啟動。{message}")
        return self._outputs(self._held.fcu_on, self._held.hot_load_on)

    def _outputs(self, fcu_on: bool, hot_load_on: bool) -> Controls:
        c = self.config
        hot_needed = hot_load_on or (self.on and self.mode is not RefMode.COOL_AIR)
        cold_needed = fcu_on or (self.on and self.mode is not RefMode.HEAT_AIR)
        cold_hz = c.cold_pump_hz if (cold_needed or not c.idle_pump_off) else 0.0
        hot_hz = c.hot_pump_hz if (hot_needed or not c.idle_pump_off) else 0.0
        if self.on and self.mode is RefMode.COOL_AIR and c.idle_pump_off and not hot_load_on:
            hot_hz = 0.0
        self._held = Controls(self.on, self.frequency_hz, self.mode, cold_hz, hot_hz, fcu_on, hot_load_on)
        return self._held
