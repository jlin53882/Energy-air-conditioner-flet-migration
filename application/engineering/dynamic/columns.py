"""動態時間序列的欄位定義：名稱、SI 單位、意義與缺值語意（UI、匯出與報告共用同一份）。

時間基準：``time_s`` 為模擬時間（自情境開始起算的秒數），不是真實計算時間。每一列是該時間點「步初」的
狀態與由它算出的運轉點；累積能量欄（``E_*_j``）是到該時間點為止的積分。
缺值語意：空值（None／CSV 空欄）＝未知或不適用（例如停機時的 Te、功率因數未知的泵功率），不是 0。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from domain.engineering.dynamic.simulate import HEAT_TERMS, POWER_TERMS

MISSING_SEMANTICS = "空值＝未知或不適用，不是 0；失敗或取消之後的時間點不存在（不補值）"
TIME_BASIS = ("time_s 為模擬時間（秒，自情境開始），每列為該時間點步初的狀態與運轉點。最後一列是期末取樣：控制欄位是控制器在終點做的決定，"
              "之後沒有已接受的時間步，那個時間點的事件另列於 end_events，不計入啟動次數等整段指標")


@dataclass(frozen=True)
class Column:
    """一個時間序列欄位。"""

    key: str
    label: str
    unit: str
    description: str = ""
    kind: str = "value"  # state | control | value | power | heat | energy | text


def _c(key: str, label: str, unit: str, description: str = "", kind: str = "value") -> Column:
    return Column(key, label, unit, description, kind)


_BASE = (
    _c("time_s", "模擬時間", "s", "自情境開始起算", "state"),
    _c("cold_tank_k", "冰水桶溫度", "K", "完全混合的桶內水溫（狀態變數）", "state"),
    _c("hot_tank_k", "熱水桶溫度", "K", "完全混合的桶內水溫（狀態變數）", "state"),
    _c("room_k", "室溫", "K", "單區房間空氣與等效熱容的溫度（狀態變數；未啟用房間模型時為空）", "state"),
    _c("room_w", "室內含濕量", "kg/kg", "每公斤乾空氣的水蒸氣質量（狀態變數）", "state"),
    _c("room_rh", "室內相對濕度", "1", "由室溫與含濕量推得，不是狀態變數"),
    _c("compressor_on", "壓縮機運轉", "bool", "", "control"),
    _c("frequency_hz", "壓縮機頻率", "Hz", "停機時為 0", "control"),
    _c("mode", "冷媒流路", "text", "dual／cool_air／heat_air", "control"),
    _c("cold_pump_hz", "冰水泵頻率", "Hz", "", "control"),
    _c("hot_pump_hz", "熱水泵頻率", "Hz", "", "control"),
    _c("fcu_on", "FCU 運轉", "bool", "", "control"),
    _c("hot_load_on", "熱水負載取熱", "bool", "", "control"),
    _c("cool_call", "冷房需求", "bool", "冰水桶遲滯的呼叫；固定工況沒有控制器時為空", "control"),
    _c("heat_call", "供熱需求", "bool", "熱水桶遲滯的呼叫，不代表當下有熱水負載取熱", "control"),
    _c("cool_unmet", "冷房需求未滿足", "bool", "有需求，但壓縮機停著或流路不供冷", "control"),
    _c("heat_unmet", "供熱需求未滿足", "bool", "有需求，但壓縮機停著或流路不供熱", "control"),
    _c("unmet_reason", "需求未滿足原因", "text", "", "control"),
    _c("Te_k", "蒸發溫度", "K", "準穩態運轉點（停機時為空）"),
    _c("Tc_k", "冷凝溫度", "K", "準穩態運轉點（停機時為空）"),
    _c("P_evap_pa", "蒸發壓力", "Pa", "絕對壓力"),
    _c("P_cond_pa", "冷凝壓力", "Pa", "絕對壓力"),
    _c("pressure_ratio", "壓縮比", "1"),
    _c("T_discharge_k", "排氣溫度", "K"),
    _c("m_r_kg_s", "冷媒質量流率", "kg/s"),
    _c("m_cw_kg_s", "冰水質量流率", "kg/s"),
    _c("m_hw_kg_s", "熱水質量流率", "kg/s"),
    _c("T_cw_after_pump_k", "冰水泵出口溫度", "K"),
    _c("T_fcu_water_out_k", "FCU 出水溫度", "K"),
    _c("T_evap_water_in_k", "蒸發器進水溫度", "K"),
    _c("T_evap_water_out_k", "蒸發器出水溫度", "K"),
    _c("T_cond_water_in_k", "冷凝器進水溫度", "K"),
    _c("T_cond_water_out_k", "冷凝器出水溫度", "K"),
    _c("T_air_in_k", "FCU 進風溫度", "K"),
    _c("W_air_in", "FCU 進風含濕量", "kg/kg"),
    _c("T_supply_air_k", "FCU 出風溫度", "K"),
    _c("W_supply_air", "FCU 出風含濕量", "kg/kg"),
    _c("fcu_wet_fraction", "盤管濕區比例", "1", "0＝全乾、1＝全濕"),
    _c("condensate_kg_s", "凝結水量", "kg/s"),
    _c("Q_fcu_total_w", "FCU 全熱", "W", "自空氣移除的顯熱＋潛熱", "heat"),
    _c("Q_room_envelope_w", "外牆傳熱", "W", "進入室內為正", "heat"),
    _c("Q_room_vent_w", "換氣顯熱", "W", "進入室內為正", "heat"),
    _c("Q_room_internal_w", "室內顯熱負載", "W", "", "heat"),
    _c("m_w_room_net_kg_s", "室內水蒸氣淨流率", "kg/s"),
    _c("C_cold_j_k", "冰水桶熱容量", "J/K"),
    _c("C_hot_j_k", "熱水桶熱容量", "J/K"),
    _c("R_evap_w", "蒸發器能量殘差", "W", "冷媒側冷量 − 二次側換熱量"),
    _c("R_cond_w", "冷凝器能量殘差", "W", "冷媒側排熱 − 二次側換熱量"),
    _c("guess_z0", "求解初值 z₀", "1", "ln(蒸發 approach)；重現單步演算用"),
    _c("guess_z1", "求解初值 z₁", "1", "ln(冷凝 approach)；重現單步演算用"),
    _c("applicability", "適用性說明", "text", "", "text"),
    _c("cop_cycle", "瞬時循環 COP", "1", "Q_e,cycle ÷ W_r；停機時未定義"),
    _c("cop_system_cooling", "瞬時系統冷房 COP", "1", "FCU 全熱 ÷ 已知電功率；有未知功率項時為部分邊界"),
    _c("P_known_w", "已知電功率合計", "W", "不含未知項", "power"),
    _c("end_sample", "期末取樣", "1", "1＝最後一列：控制欄位是控制器在終點做的決定，之後沒有已接受的時間步，不計入整段指標", "control"),
)
_HEAT_LABELS = {
    "Q_cool_useful_w": ("有效冷量", "FCU 自空氣移除的熱"), "Q_heat_useful_w": ("有效熱量", "熱水負載取走的熱；排到室外的熱不計"),
    "Q_fcu_sensible_w": ("FCU 顯熱", ""), "Q_fcu_latent_w": ("FCU 潛熱", ""),
    "Q_e_water_w": ("蒸發器自冰水取熱", ""), "Q_c_water_w": ("冷凝器對熱水放熱", ""),
    "Q_outdoor_reject_w": ("室外排熱", "不是有效熱"), "Q_outdoor_source_w": ("室外取熱", ""),
    "Q_cold_pump_heat_w": ("冰水泵熱", "水力功率，進入冰水"), "Q_hot_pump_heat_w": ("熱水泵熱", "水力功率，進入熱水"),
    "Q_cold_tank_ambient_w": ("冰水桶自環境得熱", ""), "Q_hot_tank_loss_w": ("熱水桶散熱", ""),
    "Q_hot_load_w": ("熱水負載取熱", ""), "cold_tank_net_w": ("冰水桶淨熱流", "進入為正"),
    "hot_tank_net_w": ("熱水桶淨熱流", "進入為正"), "W_r_w": ("冷媒側壓縮功", "不是電功率"),
    "Q_e_cycle_w": ("冷媒側冷量", ""), "Q_c_cycle_w": ("冷媒側排熱", ""), "room_net_w": ("房間淨顯熱", "進入為正"),
}
_POWER = tuple(_c(k, label + "電功率", "W", "空值＝未知", "power") for k, label in POWER_TERMS.items())
_HEAT = tuple(_c(k, *(_HEAT_LABELS[k][0], "W", _HEAT_LABELS[k][1]), "heat") for k in HEAT_TERMS)
_ENERGY = tuple(_c("E_" + k[:-2] + "_j", "累積：" + (POWER_TERMS.get(k) or _HEAT_LABELS[k][0]), "J",
                   "到該時間點的積分（與狀態積分相同權重）；空值＝從第一個未知時段的終點起，累計量未知；之後功率又有值也不會恢復", "energy") for k in (*POWER_TERMS, *HEAT_TERMS))
COLUMNS: dict[str, Column] = {c.key: c for c in (*_BASE, *_POWER, *_HEAT, *_ENERGY)}


def column(key: str) -> Column:
    """欄位定義（未登錄的欄位回傳只有 key 的定義）。"""
    return COLUMNS.get(key) or Column(key, key, "")


def derive(columns: dict[str, list[Any]]) -> dict[str, list[Any]]:
    """加入顯示用的衍生欄（瞬時 COP、已知電功率合計）。只做欄位間的四則運算，不重算物理模型。"""
    n = len(columns.get("time_s", []))
    known, cycle, system = [], [], []
    for i in range(n):
        powers = [columns[k][i] for k in POWER_TERMS]
        total = sum(p for p in powers if p is not None)
        known.append(total if any(p is not None for p in powers) else None)
        w_r, q_e = columns["W_r_w"][i], columns["Q_e_cycle_w"][i]
        cycle.append(q_e / w_r if columns["compressor_on"][i] and w_r and w_r > 0 else None)
        q = columns["Q_cool_useful_w"][i]
        system.append(q / total if columns["compressor_on"][i] and total > 0 and q and q > 0 else None)
    out = type(columns)(columns)  # 沒有任何時間點的結果保留「任何欄位都是空清單」的行為
    out.update({"time_s": list(columns.get("time_s", [])), "P_known_w": known, "cop_cycle": cycle, "cop_system_cooling": system})
    return out


def schema(keys: list[str]) -> list[dict[str, str]]:
    """欄位說明表（匯出 JSON／CSV 的單位列用）。"""
    return [{"key": k, "label": column(k).label, "unit": column(k).unit, "description": column(k).description,
             "kind": column(k).kind} for k in keys]
