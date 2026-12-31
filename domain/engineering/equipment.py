"""WP3 獨立設備模型：壓縮機、水／空氣側相變換熱器、膨脹裝置、水泵與電力、FCU。

每個函式：明確輸入、輸出 dataclass、經公式目錄計算並寫入 trace、檢查物理範圍。
不使用 UI，不直接呼叫 CoolProp（物性經 :class:`TracedPropertyProvider`，濕空氣經既有
``PsychrometricService``）。
"""

from __future__ import annotations

from domain.number_format import display_number

from dataclasses import dataclass
from typing import Any, Protocol

from . import formulas as F
from .properties import TracedPropertyProvider
from .trace import CalculationTrace, TracedValue

STANDARD_GRAVITY = 9.80665


# ============================================================== 壓縮機
@dataclass(frozen=True)
class CompressorSpec:
    """壓縮機參數（全部為 SI；來源由呼叫端以 sources 提供）。

    ``rev_per_hz``：每 Hz 電源頻率對應的機械轉速（rev/s per Hz）。2 極感應馬達忽略轉差時為 1；
    實際值需原廠資料，不可無條件令 Hz = rev/s。
    ``eta_v``：容積效率（定值，渦卷式不套用往復式餘隙容積模型）。
    ``eta_is``：等熵效率（定義冷媒側功）。
    ``eta_em``：冷媒功率→電功率的機電總效率（機械×馬達×驅動）；不可再含等熵損失。
    ``confirmed_frequency_hz``：原廠確認的運轉頻率範圍；範圍外標為研究情境。
    """

    displacement_m3_rev: float
    rev_per_hz: float
    eta_v: float
    eta_is: float
    eta_em: float
    confirmed_frequency_hz: tuple[float, float] | None = None


@dataclass(frozen=True)
class CompressorResult:
    """壓縮機運轉結果。"""

    frequency_hz: float
    speed_rev_s: float
    suction_density_kg_m3: float
    mass_flow_kg_s: float
    suction_enthalpy_j_kg: float
    discharge_enthalpy_j_kg: float
    isentropic_discharge_enthalpy_j_kg: float
    refrigerant_power_w: float
    electric_power_w: float
    loss_to_ambient_w: float
    pressure_ratio: float
    discharge_temperature_k: float
    within_confirmed_range: bool | None
    warnings: tuple[str, ...] = ()


def compressor_operating_point(
    properties: TracedPropertyProvider,
    spec: CompressorSpec,
    *,
    fluid: str,
    reference_state: str,
    evaporating_k: float,
    condensing_k: float,
    superheat_k: float,
    frequency_hz: float,
    trace: CalculationTrace,
    sources: dict[str, str] | None = None,
) -> CompressorResult:
    """壓縮機獨立模型：由吸氣狀態、排氣壓力、頻率求流率與功率。

參數：
    properties: 物性服務。
    spec: 壓縮機參數。
    fluid: 冷媒。
    reference_state: 參考基準。
    evaporating_k: 蒸發（露點）溫度。
    condensing_k: 冷凝（泡點）溫度。
    superheat_k: 吸氣過熱度（溫差）。
    frequency_hz: 驅動頻率。
    trace: 演算紀錄。
    sources: 變數 → 來源。

回傳：
    CompressorResult。

引發：
    ValueError：輸入不合理或物性查詢失敗時。"""
    sources = dict(sources or {})
    if condensing_k <= evaporating_k:
        raise ValueError("壓縮機：冷凝溫度必須高於蒸發溫度。")
    if superheat_k < 0:
        raise ValueError("壓縮機：過熱度不可為負。")
    with trace.group("壓縮機模型", "由吸氣密度、排氣容積、轉速與效率求流率與功率"):
        dew = properties.state(fluid, [("T", evaporating_k), ("Q", 1.0)], reference_state, "蒸發壓力（露點）")
        bubble = properties.state(fluid, [("T", condensing_k), ("Q", 0.0)], reference_state, "冷凝壓力（泡點）")
        p_s, p_d = float(dew["P"]), float(bubble["P"])
        suction = dew if superheat_k == 0 else properties.state(
            fluid, [("P", p_s), ("T", evaporating_k + superheat_k)], reference_state, "壓縮機吸氣狀態 1")
        h1, s1, rho1 = float(suction["H"]), float(suction["S"]), float(suction["D"])
        iso = properties.state(fluid, [("P", p_d), ("S", s1)], reference_state, "等熵排氣狀態 2s")
        h2s = float(iso["H"])
        speed = F.CMP_SPEED.evaluate(trace, sources=sources, f=frequency_hz, k_rev=spec.rev_per_hz)
        m = F.CMP_MDOT.evaluate(trace, sources={**sources, "rho_s": "狀態 1 物性查詢"},
                                rho_s=rho1, V_d=spec.displacement_m3_rev, N=speed, eta_v=spec.eta_v)
        h2 = F.CYC_H2.evaluate(trace, sources=sources, h1=h1, h2s=h2s, eta_is=spec.eta_is)
        w = F.CYC_WR.evaluate(trace, h2=h2, h1=h1)
        W = F.GEN_RATE.evaluate(trace, title="冷媒側壓縮功率 W_r", result_symbol="W_r", m_r=m, q=w)
        P_el = F.CMP_PEL.evaluate(trace, sources=sources, W=W, eta_em=spec.eta_em)
        loss = F.CMP_LOSS.evaluate(trace, P_el=P_el, W=W)
        ratio = F.CYC_PR.evaluate(trace, P_d=p_d, P_s=p_s)
        discharge = properties.state(fluid, [("P", p_d), ("H", h2)], reference_state, "實際排氣狀態 2")
        warnings: list[str] = []
        within = None
        if spec.confirmed_frequency_hz is not None:
            low, high = spec.confirmed_frequency_hz
            within = low <= frequency_hz <= high
            if not within:
                warnings.append(f"頻率 {display_number(frequency_hz, 'g')} Hz 超出已確認範圍 {display_number(low, 'g')}–{display_number(high, 'g')} Hz：結果僅為研究情境，不代表可安全實機運轉")
        else:
            warnings.append("壓縮機確認運轉頻率範圍未知：結果僅為研究情境")
        trace.note("壓縮機能量去向", "P_el − W_r 視為馬達／驅動／機械損失散至環境；冷媒側為絕熱壓縮。"
                   "η_em 只含機電損失，等熵損失已在 η_is 中，未重複扣除。", warnings=warnings)
    return CompressorResult(
        frequency_hz=frequency_hz, speed_rev_s=speed, suction_density_kg_m3=rho1, mass_flow_kg_s=m,
        suction_enthalpy_j_kg=h1, discharge_enthalpy_j_kg=h2, isentropic_discharge_enthalpy_j_kg=h2s,
        refrigerant_power_w=W, electric_power_w=P_el, loss_to_ambient_w=loss, pressure_ratio=ratio,
        discharge_temperature_k=float(discharge["T"]), within_confirmed_range=within, warnings=tuple(warnings),
    )


# ============================================================== 相變換熱器（等溫相變側）
@dataclass(frozen=True)
class PhaseChangeHXResult:
    """一側等溫相變換熱器結果。"""

    role: str
    ua_w_k: float
    capacity_rate_w_k: float
    ntu: float
    effectiveness: float
    heat_w: float
    secondary_inlet_k: float
    secondary_outlet_k: float
    refrigerant_temperature_k: float
    approach_k: float
    warnings: tuple[str, ...] = ()


def phase_change_hx(
    *,
    role: str,
    ua_w_k: float,
    mass_flow_kg_s: float,
    cp_j_kgk: float,
    secondary_inlet_k: float,
    refrigerant_temperature_k: float,
    trace: CalculationTrace,
    sources: dict[str, str] | None = None,
    freeze_warning_k: float | None = None,
    medium: str = "水",
) -> PhaseChangeHXResult:
    """一側等溫相變（C_r = 0）的 ε-NTU 換熱器（蒸發器或冷凝器）。

參數：
    role: ``evaporator``（冷媒吸熱，二次流體降溫）或 ``condenser``（冷媒放熱，二次流體升溫）。
    ua_w_k: 有效 UA。
    mass_flow_kg_s: 二次流體質量流率。
    cp_j_kgk: 二次流體比熱。
    secondary_inlet_k: 二次流體進口溫度。
    refrigerant_temperature_k: 冷媒相變溫度（蒸發 Te 或冷凝 Tc）。
    trace: 演算紀錄。
    sources: 來源。
    freeze_warning_k: 水側出水防凍警示溫度（只是警示，不是控制器）。
    medium: 二次流體名稱。

回傳：
    PhaseChangeHXResult（heat_w 為冷媒吸熱或放熱量，皆為正）。

引發：
    ValueError：溫度方向錯誤（溫度交叉）或角色不合法時。"""
    sources = dict(sources or {})
    if role not in ("evaporator", "condenser"):
        raise ValueError(f"換熱器角色不合法：{role}")
    if role == "evaporator":
        dT_max = secondary_inlet_k - refrigerant_temperature_k
        label = f"蒸發器（{medium}側）"
    else:
        dT_max = refrigerant_temperature_k - secondary_inlet_k
        label = f"冷凝器（{medium}側）"
    if dT_max <= 0:
        raise ValueError(f"{label}：溫度方向錯誤（ΔT_max = {display_number(dT_max, '.4g')} K ≤ 0），無法傳熱。")
    with trace.group(f"{label} ε-NTU", "等溫相變側有效 UA；求熱量與出口溫度"):
        C = F.HX_CAP.evaluate(trace, title=f"{medium}側熱容量率", sources=sources, m_w=mass_flow_kg_s, cp=cp_j_kgk)
        ntu = F.HX_NTU.evaluate(trace, sources=sources, UA=ua_w_k, C_min=C)
        eps = F.HX_EPS_PHASE.evaluate(trace, NTU=ntu)
        q = F.HX_Q_EPS.evaluate(trace, title=f"{label}熱量", eps=eps, C_min=C, dT_max=dT_max,
                                sources={"dT_max": "|二次流體進口 − 冷媒相變溫度|"})
        signed = q if role == "evaporator" else -q
        t_out = F.HX_TOUT.evaluate(trace, title=f"{medium}側出口溫度", T_in=secondary_inlet_k, Q=signed,
                                   m_w=mass_flow_kg_s, cp=cp_j_kgk)
        approach = abs(t_out - refrigerant_temperature_k)
        warnings: list[str] = []
        if freeze_warning_k is not None and role == "evaporator" and t_out < freeze_warning_k:
            warnings.append(f"出水 {t_out - 273.15:.2f} °C 低於防凍警示 {freeze_warning_k - 273.15:.1f} °C（警示，非安全控制）")
        if role == "evaporator" and refrigerant_temperature_k < 273.15 and medium == "水":
            warnings.append(f"蒸發溫度 {refrigerant_temperature_k - 273.15:.2f} °C 低於 0 °C：板片壁面結凍風險（警示）")
        trace.check(f"{label}出口溫度不跨越冷媒溫度", approach >= 0 and (
            (role == "evaporator" and t_out > refrigerant_temperature_k) or (role == "condenser" and t_out < refrigerant_temperature_k)),
            "ε < 1 時出口溫度必介於進口與冷媒溫度之間", values=[TracedValue("approach", approach, "K")])
        for message in warnings:
            trace.note("換熱器警示", message, warnings=[message])
    return PhaseChangeHXResult(role, ua_w_k, C, ntu, eps, q, secondary_inlet_k, t_out, refrigerant_temperature_k,
                               approach, tuple(warnings))


@dataclass(frozen=True)
class DesignUAResult:
    """由設計點反推 UA。"""

    lmtd_k: float
    ua_w_k: float
    heat_w: float
    correction_factor: float


def ua_from_design_point(*, heat_w: float, delta_t1_k: float, delta_t2_k: float, correction_factor: float,
                         trace: CalculationTrace, sources: dict[str, str] | None = None,
                         title: str = "設計點反推 UA") -> DesignUAResult:
    """Q = UA·F·LMTD 反推 UA（校正用途；單點 UA 不代表全部工況）。

參數：
    heat_w: 設計熱量。
    delta_t1_k: 端點溫差 1。
    delta_t2_k: 端點溫差 2。
    correction_factor: F（理想逆流或一側等溫相變為 1）。
    trace: 演算紀錄。
    sources: 來源。
    title: 群組標題。

回傳：
    DesignUAResult。"""
    sources = dict(sources or {})
    with trace.group(title, "Q = UA·F·LMTD；單點反推只屬校正"):
        lm = F.HX_LMTD.evaluate(trace, sources=sources, dT1=delta_t1_k, dT2=delta_t2_k)
        ua = F.HX_UA.evaluate(trace, sources=sources, Q=heat_w, F=correction_factor, LMTD=lm)
    return DesignUAResult(lm, ua, heat_w, correction_factor)


# ============================================================== 膨脹裝置
@dataclass(frozen=True)
class ExpansionResult:
    """等焓節流結果。"""

    inlet_enthalpy_j_kg: float
    outlet_pressure_pa: float
    outlet_temperature_k: float
    outlet_quality: float | None
    lever_rule_quality: float | None
    lever_rule_note: str


def isenthalpic_expansion(properties: TracedPropertyProvider, *, fluid: str, reference_state: str,
                          inlet_enthalpy_j_kg: float, outlet_pressure_pa: float,
                          trace: CalculationTrace) -> ExpansionResult:
    """等焓節流：出口狀態以 (P, h) 物性查詢求得（混合冷媒的相平衡由物性引擎處理）。

另以槓桿法則 x = (h − h_f)/(h_g − h_f) 做「純物質式」獨立示範比較；對 R410A 等非共沸混合冷媒，
同一壓力下泡點與露點溫度不同，槓桿法則只是近似，不作為模型結果。

參數：
    properties: 物性服務。
    fluid: 冷媒。
    reference_state: 參考基準。
    inlet_enthalpy_j_kg: 進口比焓（冷凝器出口 h3）。
    outlet_pressure_pa: 出口絕對壓力（蒸發壓力）。
    trace: 演算紀錄。

回傳：
    ExpansionResult。"""
    with trace.group("膨脹裝置（等焓節流）", "h4 = h3；出口乾度由物性引擎求得"):
        h4 = F.CYC_H4.evaluate(trace, h3=inlet_enthalpy_j_kg)
        out = properties.state(fluid, [("P", outlet_pressure_pa), ("H", h4)], reference_state, "膨脹後狀態 4")
        q = float(out["Q"])
        quality = q if 0.0 <= q <= 1.0 else None
        liquid = properties.state(fluid, [("P", outlet_pressure_pa), ("Q", 0.0)], reference_state, "出口壓力飽和液（泡點）")
        vapor = properties.state(fluid, [("P", outlet_pressure_pa), ("Q", 1.0)], reference_state, "出口壓力飽和氣（露點）")
        lever = F.EXP_QUALITY.evaluate(trace, title="槓桿法則乾度（純物質式，僅比較用）",
                                       h=h4, h_f=float(liquid["H"]), h_g=float(vapor["H"]))
        glide = float(vapor["T"]) - float(liquid["T"])
        note = (f"同壓力下露點 − 泡點 = {glide:.4f} K（溫度滑移）。槓桿法則乾度 {lever:.6f} 與物性引擎乾度 "
                f"{q:.6f} 的差異反映混合冷媒相平衡，模型採物性引擎值。固定 SH/SC 只是穩態閉合假設，"
                "不代表 TXV/EEV 開度或流量特性；閥件 Cv 與開度未建立。")
        trace.note("節流乾度比較與限制", note)
    return ExpansionResult(inlet_enthalpy_j_kg, outlet_pressure_pa, float(out["T"]), quality, lever, note)


# ============================================================== 水泵與電力
@dataclass(frozen=True)
class PumpResult:
    """水泵結果。``real_power_w`` 在 PF 未知時為 None。"""

    mass_flow_kg_s: float
    volume_flow_m3_s: float
    head_m: float | None
    hydraulic_power_w: float | None
    electric_power_from_efficiency_w: float | None
    apparent_power_va: float | None
    real_power_w: float | None
    notes: tuple[str, ...] = ()


def pump_model(*, volume_flow_m3_s: float, density_kg_m3: float, trace: CalculationTrace,
               head_m: float | None = None, pressure_rise_pa: float | None = None, efficiency: float | None = None,
               line_voltage_v: float | None = None, line_current_a: float | None = None,
               power_factor: float | None = None, sources: dict[str, str] | None = None) -> PumpResult:
    """水泵：流量、揚程、水力功率、電功率；三相電力區分視在與實功率。

參數：
    volume_flow_m3_s: 體積流量。
    density_kg_m3: 水密度。
    trace: 演算紀錄。
    head_m: 揚程（與 pressure_rise_pa 擇一）。
    pressure_rise_pa: 泵浦升壓。
    efficiency: 泵浦總效率（未知為 None）。
    line_voltage_v: 量測線電壓。
    line_current_a: 量測線電流。
    power_factor: 功率因數（未知為 None，不以 1 代替）。
    sources: 來源。

回傳：
    PumpResult。"""
    sources = dict(sources or {})
    notes: list[str] = []
    with trace.group("水泵模型", "流量、揚程、水力功率與電力邊界"):
        m = F.PMP_MDOT.evaluate(trace, sources=sources, rho=density_kg_m3, V_dot=volume_flow_m3_s)
        if head_m is None and pressure_rise_pa is not None:
            head_m = F.PMP_HEAD.evaluate(trace, sources=sources, dP=pressure_rise_pa, rho=density_kg_m3, g=STANDARD_GRAVITY)
        hyd = None
        if head_m is not None:
            hyd = F.PMP_PH.evaluate(trace, sources=sources, rho=density_kg_m3, g=STANDARD_GRAVITY, V_dot=volume_flow_m3_s, H=head_m)
        else:
            notes.append("揚程未知：不計算水力功率（不虛構泵曲線）")
        p_eff = None
        if hyd is not None and efficiency is not None:
            p_eff = F.PMP_PEL.evaluate(trace, sources=sources, P_h=hyd, eta_p=efficiency)
        elif hyd is not None:
            notes.append("泵浦效率未知：不由水力功率推算電功率")
        apparent = real = None
        if line_voltage_v is not None and line_current_a is not None:
            apparent = F.ELEC_S3.evaluate(trace, sources=sources, V_L=line_voltage_v, I_L=line_current_a)
            if power_factor is not None:
                real = F.ELEC_P3.evaluate(trace, sources=sources, V_L=line_voltage_v, I_L=line_current_a, PF=power_factor)
            else:
                notes.append("功率因數未知：√3·V·I 只是視在功率（VA），不標為實功率")
        for n in notes:
            trace.note("水泵限制", n)
    return PumpResult(m, volume_flow_m3_s, head_m, hyd, p_eff, apparent, real, tuple(notes))


# ============================================================== FCU（濕空氣）
class PsychrometricStates(Protocol):
    """FCU 需要的濕空氣服務（由既有 PsychrometricService 實作）。"""

    def calculate_from_tdb_rh(self, tdb_k: float, rh: float, altitude_m: float) -> dict[str, Any]: ...

    def calculate_from_tdb_w(self, tdb_k: float, w: float, altitude_m: float) -> dict[str, Any]: ...


CP_DRY_AIR = 1006.0  # J/(kg·K)，ASHRAE 濕空氣章常用值（章節待核對）
CP_WATER_VAPOR = 1860.0  # J/(kg·K)


@dataclass(frozen=True)
class FcuSpecifiedResult:
    """FCU 指定進出風狀態模式結果（空氣側／水側分列，不為吻合而調整）。"""

    dry_air_flow_kg_s: float
    inlet: dict[str, float]
    outlet: dict[str, float]
    total_heat_w: float
    sensible_heat_w: float
    latent_heat_w: float
    condensate_kg_s: float
    condensate_enthalpy_flow_w: float
    coil_heat_net_w: float
    water_side_heat_w: float | None
    water_to_air_ratio: float | None
    coil_condition: str
    warnings: tuple[str, ...] = ()


def fcu_specified_states(psychro: PsychrometricStates, *, dry_air_flow_kg_s: float, inlet_tdb_k: float,
                         inlet_rh: float, outlet_tdb_k: float, outlet_rh: float, altitude_m: float,
                         trace: CalculationTrace, water_flow_kg_s: float | None = None,
                         water_cp_j_kgk: float | None = None, water_in_k: float | None = None,
                         water_out_k: float | None = None, condensate_temperature_k: float | None = None,
                         sources: dict[str, str] | None = None) -> FcuSpecifiedResult:
    """FCU 模式 1：指定進出風狀態（量測或設計），求全熱／顯熱／潛熱與凝結水，另列水側熱量。

參數：
    psychro: 濕空氣服務。
    dry_air_flow_kg_s: 乾空氣質量流率。
    inlet_tdb_k: 進風乾球。
    inlet_rh: 進風 RH（0–1）。
    outlet_tdb_k: 出風乾球。
    outlet_rh: 出風 RH（0–1）。
    altitude_m: 海拔（決定大氣壓力）。
    trace: 演算紀錄。
    water_flow_kg_s: 水流量（選填）。
    water_cp_j_kgk: 水比熱。
    water_in_k: 進水溫度。
    water_out_k: 出水溫度。
    condensate_temperature_k: 凝結水溫度（選填；計入凝結水焓流）。
    sources: 來源。

回傳：
    FcuSpecifiedResult。

引發：
    ValueError：出風含濕量大於進風（非冷卻除濕過程）或 RH 超出 0–1 時。"""
    sources = dict(sources or {})
    for rh in (inlet_rh, outlet_rh):
        if not 0.0 <= rh <= 1.0:
            raise ValueError("FCU：RH 必須介於 0 與 1。")
    warnings: list[str] = []
    with trace.group("FCU（指定進出風狀態）", "濕空氣焓差、含濕量差；乾空氣質量基準；水側另列比較"):
        a_in = psychro.calculate_from_tdb_rh(inlet_tdb_k, inlet_rh, altitude_m)
        a_out = psychro.calculate_from_tdb_rh(outlet_tdb_k, outlet_rh, altitude_m)
        for name, state in (("進風", a_in), ("出風", a_out)):
            trace.add(_psy_step(name, state))
        if a_out["W"] > a_in["W"] + 1e-9:
            raise ValueError("FCU：出風含濕量大於進風，不是冷卻除濕過程。")
        q_t = F.AIR_TOTAL.evaluate(trace, title="空氣側全熱", sources=sources, m_da=dry_air_flow_kg_s,
                                   h_in=float(a_in["H"]), h_out=float(a_out["H"]))
        m_c = F.AIR_COND.evaluate(trace, sources=sources, m_da=dry_air_flow_kg_s, W_in=float(a_in["W"]), W_out=float(a_out["W"]))
        cp_ma = F.AIR_CPMA.evaluate(trace, cp_a=CP_DRY_AIR, W=float(a_in["W"]), cp_v=CP_WATER_VAPOR,
                                    sources={"cp_a": "ASHRAE 常用值（章節待核對）", "cp_v": "ASHRAE 常用值（章節待核對）"})
        q_s = F.AIR_SENS.evaluate(trace, title="空氣側顯熱", m_da=dry_air_flow_kg_s, cp_ma=cp_ma,
                                  T_in=inlet_tdb_k, T_out=outlet_tdb_k)
        q_l = F.AIR_LAT.evaluate(trace, title="空氣側潛熱", Q_total=q_t, Q_sens=q_s)
        q_cw = 0.0
        if condensate_temperature_k is not None and m_c > 0:
            h_c = 4186.0 * (condensate_temperature_k - 273.15)
            q_cw = F.AIR_COND_ENTH.evaluate(trace, title="凝結水帶走焓流", m_cond=m_c, h_cond=h_c,
                                            sources={"h_cond": "液態水 h ≈ 4186·(T − 0 °C)，0 °C 液態水為零點（與濕空氣焓基準一致）"})
        coil = q_t - q_cw
        condition = "濕盤管（有除濕）" if m_c > 0 else "乾盤管（無除濕）"
        q_w = ratio = None
        if None not in (water_flow_kg_s, water_cp_j_kgk, water_in_k, water_out_k):
            q_w = F.HX_WATER.evaluate(trace, title="FCU 水側熱量（回水 − 供水）", sources=sources,
                                      m_w=water_flow_kg_s, cp=water_cp_j_kgk, T_in=water_out_k, T_out=water_in_k)
            ratio = q_w / coil if coil > 0 else None
            if ratio is not None and abs(ratio - 1.0) > 0.1:
                warnings.append(f"水側／空氣側熱量比 {ratio:.3f}：差異 > 10 %，原樣揭露（未為吻合調整），需確認量測對象、位置與同時性")
        if a_out["RH"] > 1.0 + 1e-9:
            warnings.append("出風 RH > 100 %：不合理")
        for message in warnings:
            trace.note("FCU 警示", message, warnings=[message])
    return FcuSpecifiedResult(dry_air_flow_kg_s, dict(a_in), dict(a_out), q_t, q_s, q_l, m_c, q_cw, coil, q_w, ratio,
                              condition, tuple(warnings))


def _psy_step(name: str, state: dict[str, Any]):
    """濕空氣狀態查詢步驟。"""
    from .trace import CalculationStep, StepKind

    return CalculationStep(
        step_id="", kind=StepKind.PROPERTY, title=f"{name}濕空氣狀態",
        purpose="經既有 PsychrometricService（ASHRAE 濕空氣式，舊模型 adapter）查詢",
        inputs=[TracedValue("Tdb", float(state["Tdb"]), "K"), TracedValue("RH", float(state["RH"]), "1"),
                TracedValue("P", float(state["P"]), "Pa", "海拔換算")],
        outputs=[TracedValue("W", float(state["W"]), "kg/kg", "濕空氣服務", "含濕量（kg 水/kg 乾空氣）"),
                 TracedValue("h", float(state["H"]), "J/kg", "濕空氣服務", "比焓（每 kg 乾空氣，0 °C 乾空氣與 0 °C 液態水為零點）"),
                 TracedValue("Tdp", float(state["Tdp"]), "K", "濕空氣服務", "露點")],
        references=["domain.psychrometrics.PsychrometricService"],
        data={"basis": "每 kg 乾空氣"},
    )


@dataclass(frozen=True)
class FcuDryCoilResult:
    """FCU 模式 2（乾盤管顯熱 ε-NTU）結果。"""

    heat_w: float
    air_outlet_k: float
    water_outlet_k: float
    effectiveness: float
    ntu: float
    c_air_w_k: float
    c_water_w_k: float
    dry_coil_valid: bool
    warnings: tuple[str, ...] = ()


def fcu_dry_coil(*, ua_w_k: float, air_flow_kg_s: float, air_cp_j_kgk: float, air_in_k: float, air_dew_point_k: float,
                 water_flow_kg_s: float, water_cp_j_kgk: float, water_in_k: float, trace: CalculationTrace,
                 sources: dict[str, str] | None = None) -> FcuDryCoilResult:
    """FCU 模式 2：乾盤管顯熱 ε-NTU（理想逆流）。進水低於進風露點時標示可能濕盤管（結果為條件式）。

參數：
    ua_w_k: 盤管 UA（研究假設或校正值）。
    air_flow_kg_s: 乾空氣流率。
    air_cp_j_kgk: 濕空氣比熱。
    air_in_k: 進風溫度。
    air_dew_point_k: 進風露點。
    water_flow_kg_s: 水流率。
    water_cp_j_kgk: 水比熱。
    water_in_k: 進水溫度。
    trace: 演算紀錄。
    sources: 來源。

回傳：
    FcuDryCoilResult（heat_w 為空氣放給水的顯熱，正值）。

引發：
    ValueError：進水溫度不低於進風溫度時。"""
    sources = dict(sources or {})
    if water_in_k >= air_in_k:
        raise ValueError("FCU 乾盤管：進水溫度必須低於進風溫度才能冷卻。")
    warnings: list[str] = []
    with trace.group("FCU（乾盤管顯熱 ε-NTU）", "乾盤管、理想逆流；未計潛熱"):
        c_a = F.HX_CAP.evaluate(trace, title="空氣側熱容量率", sources=sources, m_w=air_flow_kg_s, cp=air_cp_j_kgk)
        c_w = F.HX_CAP.evaluate(trace, title="水側熱容量率", sources=sources, m_w=water_flow_kg_s, cp=water_cp_j_kgk)
        c_min, c_max = min(c_a, c_w), max(c_a, c_w)
        ntu = F.HX_NTU.evaluate(trace, sources=sources, UA=ua_w_k, C_min=c_min)
        eps = F.HX_EPS_CF.evaluate(trace, NTU=ntu, C_r=c_min / c_max)
        q = F.HX_Q_EPS.evaluate(trace, title="FCU 顯熱", eps=eps, C_min=c_min, dT_max=air_in_k - water_in_k)
        t_air = F.HX_TOUT.evaluate(trace, title="出風溫度", T_in=air_in_k, Q=q, m_w=air_flow_kg_s, cp=air_cp_j_kgk)
        t_w = F.HX_TOUT.evaluate(trace, title="FCU 出水溫度", T_in=water_in_k, Q=-q, m_w=water_flow_kg_s, cp=water_cp_j_kgk)
        valid = water_in_k >= air_dew_point_k
        if not valid:
            warnings.append(f"進水 {water_in_k - 273.15:.2f} °C 低於進風露點 {air_dew_point_k - 273.15:.2f} °C："
                            "盤管表面可能結露；乾盤管模型未計潛熱，總熱量可能被低估（條件式估計）")
            trace.note("FCU 濕盤管警示", warnings[-1], warnings=warnings[-1:])
    return FcuDryCoilResult(q, t_air, t_w, eps, ntu, c_a, c_w, valid, tuple(warnings))
