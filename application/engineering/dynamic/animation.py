"""把 DYN2.QS 的時間序列轉成 PR17 動畫示意圖看得懂的時間步記錄。

第二階段重用 PR17 的示意圖元件（管路、閥位、流動點、狀態點數值框），但資料全部來自 DYN2.QS：這裡只做欄位對應，
不重算任何物理量。PR17 的引擎不參與計算。

對應上的限制（顯示用，不進入任何指標）：
    - 吸氣溫度＝吸氣端飽和溫度＋過熱度、液管溫度＝冷凝溫度－過冷度：由模型的定義關係還原，模型沒有另外輸出這兩欄。
    - 泵流量以 GPM 顯示是 PR17 元件的慣例；DYN2.QS 的流量單位是 kg/s，換算只用於圖上文字。
    - PR17 的再熱、多區欄位在 DYN2.QS 不存在，維持 0／空。
"""

from __future__ import annotations

from domain.heat_pump.components import VALVES_OPEN, RefrigerantMode
from domain.heat_pump.simulation import OperationMode, StepRecord

from .service import ScenarioRun

_MODE = {"dual": RefrigerantMode.DUAL, "cool_air": RefrigerantMode.SMART_COOLING, "heat_air": RefrigerantMode.SMART_HEATING}
_KG_S_PER_GPM = 0.0630902  # 水、約 1 kg/L：1 US gal/min = 3.785411784 L/min


def frame_count(run: ScenarioRun) -> int:
    """可播放的時間點數。"""
    return len(run.result.columns["time_s"])


def record_at(run: ScenarioRun, index: int) -> StepRecord:
    """第 ``index`` 個時間點的示意圖記錄。"""
    c = run.result.columns
    plant, control = run.scenario.plant, run.scenario.control

    def v(key: str, default: float | None = None) -> float | None:
        value = c[key][index] if key in c else None
        return default if value is None else value

    on = bool(c["compressor_on"][index])
    mode = _MODE.get(str(c["mode"][index]), RefrigerantMode.DUAL)
    te, tc = v("Te_k"), v("Tc_k")
    fcu_on = bool(c["fcu_on"][index])
    heating = control.service == "heating"
    return StepRecord(
        time_s=c["time_s"][index], dt_s=run.result.dt_s, operation=OperationMode.HEATING if heating else OperationMode.COOLING,
        mode=mode, compressor_on=on, frequency_hz=v("frequency_hz", 0.0), frequency_limit_hz=control.vfd_max_hz,
        valves_open=VALVES_OPEN[mode], fans=frozenset({"A", "B"}) if fcu_on else frozenset(),
        cold_water_k=c["cold_tank_k"][index], hot_water_k=c["hot_tank_k"][index], evaporating_k=te, condensing_k=tc,
        evaporating_pressure_pa=v("P_evap_pa"), condensing_pressure_pa=v("P_cond_pa"), pressure_ratio=v("pressure_ratio"),
        mass_flow_kg_s=v("m_r_kg_s", 0.0), discharge_k=v("T_discharge_k"), suction_enthalpy_j_kg=None, discharge_enthalpy_j_kg=None,
        liquid_enthalpy_j_kg=None, cooling_w=v("Q_e_cycle_w", 0.0), heating_w=v("Q_c_cycle_w", 0.0),
        compressor_power_w=v("P_comp_el_w", 0.0), fan_coil_load_w=v("Q_fcu_total_w", 0.0), fan_power_w=v("P_fcu_fan_w", 0.0),
        pump_power_w=v("P_cold_pump_w", 0.0) + v("P_hot_pump_w", 0.0), cold_tank_loss_w=v("Q_cold_tank_ambient_w", 0.0),
        hot_tank_loss_w=v("Q_hot_tank_loss_w", 0.0), energy_used_j=0.0, fan_coil_energy_j=v("E_Q_cool_useful_j", 0.0),
        warnings=frozenset(),
        suction_temperature_k=None if te is None else te - plant.suction_penalty_k + plant.superheat_k,
        liquid_temperature_k=None if tc is None else tc - plant.subcooling_k,
        evaporator_water_in_k=v("T_evap_water_in_k"), evaporator_water_out_k=v("T_evap_water_out_k"),
        condenser_water_in_k=v("T_cond_water_in_k"), condenser_water_out_k=v("T_cond_water_out_k"),
        outdoor_heat_w=v("Q_outdoor_reject_w", 0.0) + v("Q_outdoor_source_w", 0.0),
        cold_pump_hz=v("cold_pump_hz", 0.0), hot_pump_hz=v("hot_pump_hz", 0.0),
        cold_pump_gpm=v("m_cw_kg_s", 0.0) / _KG_S_PER_GPM, hot_pump_gpm=v("m_hw_kg_s", 0.0) / _KG_S_PER_GPM,
        cold_pump_power_w=v("P_cold_pump_w", 0.0), hot_pump_power_w=v("P_hot_pump_w", 0.0),
        room_k=v("room_k"), room_rh=v("room_rh"), room_humidity_ratio=v("room_w"),
        coil_sensible_w=v("Q_fcu_sensible_w", 0.0), coil_latent_w=v("Q_fcu_latent_w", 0.0), condensate_kg_s=v("condensate_kg_s", 0.0),
        supply_k=v("T_supply_air_k"), fans_running=frozenset({"A", "B"}) if fcu_on else frozenset(),
        outdoor_fan_power_w=v("P_outdoor_fan_w", 0.0),
    )
