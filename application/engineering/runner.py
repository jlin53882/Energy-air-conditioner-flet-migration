"""第一階段案例執行（C01–C08）：每個案例由版本化文件與參數 registry 驅動，產生結果與 Calculation Trace。

本模組只協調 domain 模型；不做檔案 I/O、不畫圖、不依賴 UI。第二階段動態模型可直接呼叫
:class:`EngineeringPhase1Service` 的單一模組方法（例如 ``operating_point``）做每個時間步的穩態子問題。
"""

from __future__ import annotations

from domain.number_format import display_number

import dataclasses
import math
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from domain.engineering import formulas as F
from domain.engineering.charge import InventoryItem, RegisterComponent, compute_inventory, system_inventory
from domain.engineering.cycle import run_design_point_cycle
from domain.engineering.equipment import (
    CompressorSpec,
    compressor_operating_point,
    fcu_specified_states,
    isenthalpic_expansion,
    phase_change_hx,
    pump_model,
    ua_from_design_point,
)
from domain.engineering.parameters import MissingParameterError, ParameterRegistry
from domain.engineering.piping import (
    PipeSegment,
    max_allowable_length,
    saturation_temperature_drop,
    scan_pipes,
    single_phase_segment,
    size_pipe,
    two_phase_homogeneous_segment,
    STANDARD_COPPER_ID_M,
)
from domain.engineering.properties import TracedPropertyProvider
from domain.engineering.sensitivity import ScanVariable, run_sensitivity
from domain.engineering.system import FcuSpec, SystemResult, SystemSpec, solve_operating_point, with_spec
from domain.engineering.tank import simulate_tank, tank_mass_from_volume
from domain.engineering.trace import CalculationTrace, DetailLevel
from domain.refrigeration.vapor_compression import VaporCompressionInputs

from .cases import CASE_DEPENDENCIES, MISSING_UPSTREAM, Bindings, CaseDocument, dependency_fingerprint, fingerprint, load_registry

MODEL_VERSION = "engineering-phase1/1.0"


def to_jsonable(value: Any) -> Any:
    """轉為可 JSON 序列化（dataclass 展開、NaN/Inf 轉 None、tuple 轉 list）。

參數：
    value: 任意值。

回傳：
    JSON 相容值。"""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if hasattr(value, "value") and hasattr(value, "name") and not isinstance(value, (str, int)):
        return to_jsonable(value.value)
    return value


@dataclass
class CaseOutcome:
    """一個案例的執行結果。status：success／partial／failed。"""

    case_id: str
    name: str
    case_kind: str
    status: str
    results: dict[str, Any]
    trace: CalculationTrace
    input_fingerprint: str
    warnings: list[str] = field(default_factory=list)
    parameters_used: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    accessed_parameters: list[str] = field(default_factory=list)
    presence_parameters: list[str] = field(default_factory=list)
    dependency_fingerprint: str = ""
    elapsed_s: float = 0.0  # 執行時間（效能紀錄；不寫入 results.json，因為不可重現）

    def summary(self) -> dict[str, Any]:
        """序列化（不含 trace 與 raw 物件）。

回傳：
            dict。"""
        return {
            "case_id": self.case_id, "name": self.name, "case_kind": self.case_kind, "status": self.status,
            "input_fingerprint": self.input_fingerprint, "warnings": self.warnings, "error": self.error,
            "results": to_jsonable(self.results), "parameters_used": self.parameters_used,
            "accessed_parameters": self.accessed_parameters, "dependency_fingerprint": self.dependency_fingerprint,
        }


class EngineeringPhase1Service:
    """第一階段工程模型的 application service。"""

    def __init__(self, state_service: Any, psychrometric_service: Any, *, detail: DetailLevel = DetailLevel.FULL) -> None:
        """建立。

參數：
            state_service: ThermodynamicStateService（canonical SI 狀態與輸送性質）。
            psychrometric_service: PsychrometricService。
            detail: trace 詳細程度（不影響數值）。

回傳：
            無。"""
        self.state_service = state_service
        self.psychro = psychrometric_service
        self.detail = detail

    # ------------------------------------------------------------ 執行全部
    def run_all(self, global_parameters: Mapping[str, Any], case_payloads: Mapping[str, Mapping[str, Any]],
                progress: Callable[[str], None] | None = None,
                cancelled: Callable[[], bool] | None = None) -> dict[str, CaseOutcome]:
        """依相依順序執行 C01–C08。

參數：
            global_parameters: 全域參數文件。
            case_payloads: 案例 ID → 案例文件。
            progress: 進度回呼。
            cancelled: 取消查詢（回傳 True 時停止後續案例）。

回傳：
            案例 ID → CaseOutcome。"""
        return self.run_cases(global_parameters, case_payloads, CASE_DEPENDENCIES, {}, progress, cancelled)

    def run_cases(self, global_parameters: Mapping[str, Any], case_payloads: Mapping[str, Mapping[str, Any]],
                  case_ids: Iterable[str], previous: Mapping[str, CaseOutcome] | None = None,
                  progress: Callable[[str], None] | None = None,
                  cancelled: Callable[[], bool] | None = None) -> dict[str, CaseOutcome]:
        """依相依順序只執行指定案例（增量執行）；``previous`` 提供仍有效的上游結果。

參數：
            global_parameters: 全域參數文件。
            case_payloads: 案例 ID → 案例文件。
            case_ids: 要執行的案例。
            previous: 仍有效、不需重算的案例結果（作為上游輸入）。
            progress: 進度回呼。
            cancelled: 取消查詢（回傳 True 時停止後續案例）。

回傳：
            只含本次執行的案例 ID → CaseOutcome。"""
        wanted = set(case_ids)
        known: dict[str, CaseOutcome] = dict(previous or {})
        fresh: dict[str, CaseOutcome] = {}
        for case_id in CASE_DEPENDENCIES:
            if case_id not in wanted or case_id not in case_payloads:
                continue
            if cancelled is not None and cancelled():
                break
            if progress:
                progress(case_id)
            outcome = self.run_case(global_parameters, case_payloads[case_id], known)
            known[case_id] = fresh[case_id] = outcome
        return fresh

    def run_case(self, global_parameters: Mapping[str, Any], payload: Mapping[str, Any],
                 previous: Mapping[str, CaseOutcome] | None = None) -> CaseOutcome:
        """執行單一案例；資料缺口或模型失敗時回傳 failed／partial，不中斷其他案例。

參數：
            global_parameters: 全域參數。
            payload: 案例文件。
            previous: 已執行案例（相依）。

回傳：
            CaseOutcome。"""
        started = time.perf_counter()
        case = CaseDocument.from_dict(payload)
        registry = load_registry(global_parameters, case)
        trace = CalculationTrace(case.case_id, str(case.payload.get("name", "")), self.detail)
        outcome = CaseOutcome(case.case_id, str(case.payload.get("name", "")), str(case.payload["case_kind"]), "success",
                              {}, trace, fingerprint(global_parameters, case.payload))
        handler = getattr(self, f"_run_{case.case_id.lower()}")
        try:
            handler(case, registry, trace, outcome, dict(previous or {}))
        except MissingParameterError as exc:
            outcome.status, outcome.error = "failed", f"資料缺口：{exc}"
        except (ValueError, RuntimeError, ArithmeticError) as exc:
            outcome.status, outcome.error = "failed", f"{type(exc).__name__}: {exc}"
        if outcome.error:
            trace.note("案例失敗", outcome.error, warnings=[outcome.error])
        outcome.warnings = sorted(set(outcome.warnings) | set(trace.warnings))
        outcome.accessed_parameters = sorted(registry.accessed)
        outcome.presence_parameters = sorted(registry.presence_accessed - registry.accessed)
        upstream = {dep: previous[dep].dependency_fingerprint if previous and dep in previous else MISSING_UPSTREAM
                    for dep in CASE_DEPENDENCIES[case.case_id]}
        outcome.dependency_fingerprint = dependency_fingerprint(global_parameters, case.payload, outcome.accessed_parameters, upstream,
                                                        outcome.presence_parameters)
        outcome.elapsed_s = time.perf_counter() - started
        return outcome

    # ------------------------------------------------------------ 共用
    def _props(self, trace: CalculationTrace) -> TracedPropertyProvider:
        """建立本案例的物性服務。"""
        return TracedPropertyProvider(self.state_service, trace)

    @staticmethod
    def _settings(case: CaseDocument) -> tuple[str, str]:
        """冷媒與參考基準。"""
        s = case.settings
        return str(s["fluid"]), str(s["reference_state"])

    # ------------------------------------------------------------ C01
    def _run_c01(self, case, registry, trace, outcome, previous) -> None:
        """C01 指定設計點。"""
        fluid, ref = self._settings(case)
        props = self._props(trace)
        for variant in case.payload["variants"]:
            b = Bindings(registry, variant["bindings"])
            values = (f"Te {b.v('Te') - 273.15:.2f}／Tc {b.v('Tc') - 273.15:.2f} °C、SH {display_number(b.v('SH'), 'g')}／SC {display_number(b.v('SC'), 'g')} K、"
                      f"η_is {display_number(b.v('eta_is'), 'g')}、ṁ {display_number(b.v('m_r'), 'g')} kg/s")  # 由實際執行參數產生，避免固定文字過時
            with trace.group(f"{variant['variant_id']}：{variant['label']}：{values}", variant.get("kind_note", "")):
                result = run_design_point_cycle(props, VaporCompressionInputs(
                    fluid, b.v("Te"), b.v("Tc"), b.v("SH"), b.v("SC"), b.v("eta_is"), mass_flow_kg_s=b.v("m_r"),
                    reference_state=ref), trace, sources=b.sources({"eta_is": "eta_is", "m_r": "m_r"}))
            outcome.results[variant["variant_id"]] = {
                "label": f"{variant['label']}：{values}", "kind_note": variant.get("kind_note", ""),
                "summary": result.summary(), "states": [dataclasses.asdict(s) for s in result.states],
                "checks": result.checks, "warnings": list(result.warnings),
            }
            outcome.raw[variant["variant_id"]] = result
            outcome.parameters_used.extend(b.used())

    # ------------------------------------------------------------ C02
    def _run_c02(self, case, registry, trace, outcome, previous) -> None:
        """C02 獨立設備定點。"""
        fluid, ref = self._settings(case)
        props = self._props(trace)
        b = Bindings(registry, case.payload["bindings"])
        outcome.parameters_used.extend(b.used())
        r: dict[str, Any] = {}
        with trace.group("§5.2 示範演算：水側熱量", "Q = ṁ_w·c_p·(T_in − T_out)；示範溫度，不是量測"):
            r["demo_water_heat_w"] = F.HX_WATER.evaluate(trace, sources=b.sources({"m_w": "m_demo", "cp": "cp", "T_in": "T_demo_in", "T_out": "T_demo_out"}),
                                                         m_w=b.v("m_demo"), cp=b.v("cp"), T_in=b.v("T_demo_in"), T_out=b.v("T_demo_out"))
        spec = CompressorSpec(b.v("V_d"), b.v("k_rev"), b.v("eta_v"), b.v("eta_is"), b.v("eta_em"), (b.v("f_min"), b.v("f_max")))
        comp = compressor_operating_point(props, spec, fluid=fluid, reference_state=ref, evaporating_k=b.v("Te"),
                                          condensing_k=b.v("Tc"), superheat_k=b.v("SH"), frequency_hz=b.v("f"), trace=trace,
                                          sources=b.sources({"V_d": "V_d", "k_rev": "k_rev", "eta_v": "eta_v", "eta_is": "eta_is", "eta_em": "eta_em", "f": "f"}))
        r["compressor"] = comp
        r["evaporator"] = phase_change_hx(role="evaporator", ua_w_k=b.v("UA_e"), mass_flow_kg_s=b.v("m_cw"), cp_j_kgk=b.v("cp"),
                                          secondary_inlet_k=b.v("T_cw_in"), refrigerant_temperature_k=b.v("Te"), trace=trace,
                                          sources=b.sources({"UA": "UA_e", "m_w": "m_cw", "cp": "cp"}), freeze_warning_k=b.v("freeze"))
        r["condenser"] = phase_change_hx(role="condenser", ua_w_k=b.v("UA_c"), mass_flow_kg_s=b.v("m_hw"), cp_j_kgk=b.v("cp"),
                                         secondary_inlet_k=b.v("T_hw_in"), refrigerant_temperature_k=b.v("Tc_fwd"), trace=trace,
                                         sources=b.sources({"UA": "UA_c", "m_w": "m_hw", "cp": "cp"}))
        with trace.group("板式冷凝器設計點反推 UA（校正，非驗證）", "UA = Q/(F·LMTD)，F = 1（一側相變）"):
            r["condenser_design_ua_w_k"] = F.HX_UA.evaluate(trace, sources=b.sources({"Q": "Q_c_design", "LMTD": "LMTD_design"}),
                                                            Q=b.v("Q_c_design"), F=1.0, LMTD=b.v("LMTD_design"))
        r["lmtd_demo"] = ua_from_design_point(heat_w=b.v("Q_c_design"), delta_t1_k=5.01, delta_t2_k=2.5, correction_factor=1.0,
                                              trace=trace, title="LMTD 示範（端點溫差 5.01 K／2.5 K，示範值）")
        cycle = run_design_point_cycle(props, VaporCompressionInputs(fluid, b.v("Te"), b.v("Tc"), b.v("SH"), b.v("SC"), b.v("eta_is"),
                                                                     reference_state=ref), trace)
        r["expansion"] = isenthalpic_expansion(props, fluid=fluid, reference_state=ref,
                                               inlet_enthalpy_j_kg=cycle.cycle.states["3"].enthalpy_j_kg,
                                               outlet_pressure_pa=cycle.cycle.evaporating_pressure_pa, trace=trace)
        r["pump"] = pump_model(volume_flow_m3_s=b.v("m_cw") / b.v("rho_w"), density_kg_m3=b.v("rho_w"), trace=trace,
                               head_m=b.v("H_pump"), efficiency=b.opt("eta_p"), line_voltage_v=b.v("V_L"),
                               line_current_a=b.v("I_L"), power_factor=b.opt("PF"),
                               sources=b.sources({"rho": "rho_w", "H": "H_pump", "V_L": "V_L", "I_L": "I_L"}))
        r["fcu_table_8_1_1"] = fcu_specified_states(
            self.psychro, dry_air_flow_kg_s=b.v("fcu_m_da"), inlet_tdb_k=b.v("fcu_T_in"), inlet_rh=b.v("fcu_RH_in"),
            outlet_tdb_k=b.v("fcu_T_out"), outlet_rh=b.v("fcu_RH_out"), altitude_m=float(case.settings.get("altitude_m", 0.0)),
            trace=trace, water_flow_kg_s=b.v("fcu_m_w"), water_cp_j_kgk=b.v("cp"), water_in_k=b.v("fcu_Tw_in"),
            water_out_k=b.v("fcu_Tw_out"), condensate_temperature_k=b.v("fcu_Tw_in"),
            sources=b.sources({"m_da": "fcu_m_da", "m_w": "fcu_m_w"}))
        outcome.results.update(r)
        outcome.raw.update(r)
        outcome.raw["cycle"] = cycle

    # ------------------------------------------------------------ C03
    def _run_c03(self, case, registry, trace, outcome, previous) -> None:
        """C03 管路。"""
        fluid, ref = self._settings(case)
        props = self._props(trace)
        c01 = previous.get("C01")
        if c01 is None or case.payload["source_cycle"] not in c01.raw:
            raise ValueError("C03 需要 C01-D 的冷媒狀態點（請先執行 C01）。")
        cyc = c01.raw[case.payload["source_cycle"]].cycle
        m = float(cyc.mass_flow_kg_s)
        st = cyc.states
        g = registry.value
        rough = g("C03.ROUGH.CU")
        r: dict[str, Any] = {"coupling": {
            "source_case": f"C01 設計點 {case.payload['source_cycle']}（Pe {cyc.evaporating_pressure_pa / 1e3:.1f} kPa、"
                           f"Pc {cyc.condensing_pressure_pa / 1e3:.1f} kPa、ṁ {m:.5f} kg/s）",
            "cycle_pressure_drop": "冷凍循環（C01、C05）假設管路壓降為零：吸氣、排氣、液管的壓降與飽和溫度損失未回饋到 Te、Tc 或壓縮機吸排氣壓力。",
            "not_c05": "本頁管路結果以 C01 指定設計點計算，不是 C05 共同運轉點的實際管路壓降。",
            "cop_effect": "改變管徑或管長只改變本頁的流速、壓降與內容積，不會改變任何 COP（目前沒有物理耦合）。",
            "water_flow": "水側流量為指定值（參數），不是由水泵性能曲線與管路阻抗共同求解；水泵曲線未取得。",
            "phase2": "第二階段可由設備端口壓力修正循環（吸氣壓降 → 吸氣壓力下降）與水力網路求解流量。",
        }}

        def transport(point, label):
            """單相狀態黏度。"""
            return props.transport_si(fluid, [("P", point.pressure_pa), ("T", point.temperature_k)], label)["VISCOSITY"]

        mu1, mu2, mu3 = transport(st["1"], "吸氣黏度"), transport(st["2"], "排氣黏度"), transport(st["3"], "液管黏度")
        liq = PipeSegment("RL-01", "冷凝器出口", "膨脹裝置", "refrigerant", "liquid", g("C03.LIQ.L"), g("C03.LIQ.D"), rough,
                          g("C03.LIQ.DZ"), g("C03.LIQ.K"), length_source=registry.source("C03.LIQ.L"))
        suc = PipeSegment("RS-01", "蒸發器出口", "壓縮機吸氣", "refrigerant", "vapor", g("C03.SUC.L"), g("C03.SUC.D"), rough,
                          0.0, g("C03.SUC.K"), length_source=registry.source("C03.SUC.L"))
        dis = PipeSegment("RD-01", "壓縮機排氣", "冷凝器入口", "refrigerant", "vapor", g("C03.DIS.L"), g("C03.DIS.D"), rough,
                          0.0, g("C03.DIS.K"), length_source=registry.source("C03.DIS.L"))
        tp = PipeSegment("RT-01", "膨脹裝置", "蒸發器入口", "refrigerant", "two_phase", g("C03.TP.L"), g("C03.TP.D"), rough,
                         0.0, 0.0, length_source=registry.source("C03.TP.L"))
        r["liquid_line"] = single_phase_segment(liq, mass_flow_kg_s=m, density_kg_m3=st["3"].density_kg_m3, viscosity_pa_s=mu3, trace=trace,
                                                saturation_drop=saturation_temperature_drop(props, fluid=fluid, reference_state=ref,
                                                                                            pressure_pa=st["3"].pressure_pa, quality=0.0))
        r["suction_line"] = single_phase_segment(suc, mass_flow_kg_s=m, density_kg_m3=st["1"].density_kg_m3, viscosity_pa_s=mu1, trace=trace,
                                                 saturation_drop=saturation_temperature_drop(props, fluid=fluid, reference_state=ref,
                                                                                             pressure_pa=st["1"].pressure_pa, quality=1.0))
        r["discharge_line"] = single_phase_segment(dis, mass_flow_kg_s=m, density_kg_m3=st["2"].density_kg_m3, viscosity_pa_s=mu2, trace=trace)
        r["two_phase_line"] = two_phase_homogeneous_segment(props, tp, fluid=fluid, reference_state=ref,
                                                            inlet_pressure_pa=st["4"].pressure_pa, enthalpy_j_kg=st["4"].enthalpy_j_kg,
                                                            mass_flow_kg_s=m, trace=trace)
        water_p = 2.0e5
        wstate = props.state("Water", [("P", water_p), ("T", 285.15)], "DEF", "冰水 12 °C、2 bar(a) 物性")
        mu_w = props.transport_si("Water", [("P", water_p), ("T", 285.15)], "冰水黏度")["VISCOSITY"]
        cw = PipeSegment("WC-01", "冰水泵", "FCU／蒸發器（合計直管）", "water", "water", g("C03.CW.L"), g("C03.CW.D"),
                         g("C03.ROUGH.STEEL"), 0.0, g("C03.CW.K"), length_source=registry.source("C03.CW.L"))
        r["chilled_water_line"] = single_phase_segment(cw, mass_flow_kg_s=registry.value("P.CW.FLOW_60HZ"),
                                                       density_kg_m3=float(wstate["D"]), viscosity_pa_s=mu_w, trace=trace)
        trace.note("水路壓降範圍", "只含直管與 ΣK；FCU、板式換熱器、閥件設備壓降未知，未計入；封閉滿水迴路不計供回水靜揚程。")
        min_v = registry.optional("C03.MINV.SUC")
        if min_v is None:
            trace.note("回油流速篩查", "吸氣管回油最低流速無原廠／規範閾值：標為待確認，選管不套用下限。",
                       warnings=["吸氣管回油最低流速待確認"])
        r["suction_sizing"] = size_pipe(suc, mass_flow_kg_s=m, density_kg_m3=st["1"].density_kg_m3, viscosity_pa_s=mu1,
                                        max_dp_pa=g("C03.MAXDP.SUC"), max_velocity_m_s=g("C03.MAXV.SUC"),
                                        min_velocity_m_s=min_v or 0.0, trace=trace)
        r["suction_sizing_infeasible"] = size_pipe(suc, mass_flow_kg_s=m, density_kg_m3=st["1"].density_kg_m3, viscosity_pa_s=mu1,
                                                   max_dp_pa=50.0, max_velocity_m_s=g("C03.MAXV.SUC"),
                                                   candidates=STANDARD_COPPER_ID_M[:3], trace=trace)
        r["suction_max_length_m"] = max_allowable_length(suc, mass_flow_kg_s=m, density_kg_m3=st["1"].density_kg_m3,
                                                         viscosity_pa_s=mu1, max_dp_pa=g("C03.MAXDP.SUC"), trace=trace)
        r["suction_scan"] = scan_pipes(suc, lengths=(("短（示範）", 3.0), ("中（示範）", 10.0), ("長（示範）", 20.0)),
                                       diameters=STANDARD_COPPER_ID_M[3:6], mass_flow_kg_s=m, density_kg_m3=st["1"].density_kg_m3,
                                       viscosity_pa_s=mu1, trace=trace)
        vseg = PipeSegment("V-8.5", "示範", "示範", "refrigerant", "vapor", g("C03.V.L"), g("C03.V.D"), 0.0, 0.0, g("C03.V.K"),
                           length_source=registry.source("C03.V.L"))
        with trace.group("§8.5 單相吸氣管驗算案例", "ṁ 0.072、ρ 30、Di 18 mm、L 5 m、f 0.02、ΣK 2（皆示範）"):
            r["spec_suction_demo"] = single_phase_segment(vseg, mass_flow_kg_s=g("C03.V.M"), density_kg_m3=g("C03.V.RHO"),
                                                          viscosity_pa_s=mu1, trace=trace, friction_override=g("C03.V.F"))
        outcome.results.update(r)
        outcome.raw.update(r)
        outcome.raw["mass_flow"] = m
        outcome.raw["segments"] = {seg.segment_id: seg for seg in (liq, suc, dis, tp, cw)}

    # ------------------------------------------------------------ C04
    def _run_c04(self, case, registry, trace, outcome, previous) -> None:
        """C04 冷媒存量。"""
        fluid, ref = self._settings(case)
        props = self._props(trace)
        c01, c03 = previous.get("C01"), previous.get("C03")
        if c01 is None or c03 is None or c03.status == "failed":
            raise ValueError("C04 需要 C01-D 狀態點與 C03 管路容積。")
        cyc = c01.raw[case.payload["source_cycle"]].cycle
        st = cyc.states
        g = registry.value
        b = Bindings(registry, case.payload["bindings"])
        r: dict[str, Any] = {}
        with trace.group("§8.5 單相液管存量驗算", "Di 8 mm、L 5 m、ρ 1000 kg/m³（示範）"):
            area = F.PIP_AREA.evaluate(trace, D=g("C04.V.D"))
            vol = F.PIP_VOL.evaluate(trace, A=area, L=g("C04.V.L"))
            r["spec_liquid_demo"] = {"volume_m3": vol, "mass_kg": F.INV_MASS.evaluate(trace, rho=g("C04.V.RHO"), V=vol)}
        with trace.group("§8.5 HEM 驗算", "x 0.2、ρ_l 1000、ρ_g 30、V 2 L（示範）"):
            x, rl, rg, v = g("C04.HEM.X"), g("C04.HEM.RHOL"), g("C04.HEM.RHOG"), g("C04.HEM.V")
            alpha = F.TP_ALPHA.evaluate(trace, x=x, rho_l=rl, rho_g=rg)
            rho_mix = F.TP_RHO_MIX.evaluate(trace, alpha=alpha, rho_g=rg, rho_l=rl)
            rho_hem = F.TP_RHO_HEM.evaluate(trace, x=x, rho_g=rg, rho_l=rl)
            limits = {f"alpha_x{xx:g}": F.TP_ALPHA.evaluate(trace, title=f"端點 x = {display_number(xx, 'g')}", x=xx, rho_l=rl, rho_g=rg) for xx in (0.0, 1.0)}
            r["spec_hem_demo"] = {"alpha": alpha, "rho_mix": rho_mix, "rho_hem": rho_hem,
                                  "mass_kg": F.INV_MASS.evaluate(trace, rho=rho_mix, V=v), **limits}
        pe, pc = cyc.evaporating_pressure_pa, cyc.condensing_pressure_pa
        sat = {}
        for key, p in (("e", pe), ("c", pc)):
            sat[f"rho_l_{key}"] = float(props.state(fluid, [("P", p), ("Q", 0.0)], ref, f"飽和液密度（{key}）")["D"])
            sat[f"rho_g_{key}"] = float(props.state(fluid, [("P", p), ("Q", 1.0)], ref, f"飽和氣密度（{key}）")["D"])
        x4 = float(st["4"].quality)
        ve, vc = g("C04.EVAP.V"), g("C04.COND.V")
        fe, fd, fc = g("C04.EVAP.F_TP"), g("C04.COND.F_DSH"), g("C04.COND.F_TP")
        pipes = {k: c03.raw[k] for k in ("liquid_line", "suction_line", "discharge_line")}
        tp_seg = c03.raw["segments"]["RT-01"]
        with trace.group("膨脹後兩相管內容積（C03 管段 RT-01）", ""):
            tp_vol = F.PIP_VOL.evaluate(trace, A=F.PIP_AREA.evaluate(trace, D=tp_seg.inner_diameter_m), L=tp_seg.length_m,
                                        sources={"L": tp_seg.length_source})

        def items(shell_volume: float | None, receiver: tuple[float | None, tuple[float, float] | None] | None) -> list[InventoryItem]:
            """宣告的存量元件。"""
            src_cycle = "C01-D 狀態點（CoolProp）"
            lst = [
                InventoryItem("RL-01", "液管", "pipe:RL-01", "single_phase", pipes["liquid_line"].volume_m3, "C03 管段 RL-01（示範長度）",
                              st["3"].density_kg_m3, density_source=f"狀態 3 {src_cycle}"),
                InventoryItem("RS-01", "吸氣管", "pipe:RS-01", "single_phase", pipes["suction_line"].volume_m3, "C03 管段 RS-01",
                              st["1"].density_kg_m3, density_source=f"狀態 1 {src_cycle}"),
                InventoryItem("RD-01", "排氣管", "pipe:RD-01", "single_phase", pipes["discharge_line"].volume_m3, "C03 管段 RD-01",
                              st["2"].density_kg_m3, density_source=f"狀態 2 {src_cycle}"),
                InventoryItem("RT-01", "膨脹後兩相管", "pipe:RT-01", "two_phase", tp_vol, "C03 管段 RT-01",
                              x_in=x4, x_out=x4, rho_l=sat["rho_l_e"], rho_g=sat["rho_g_e"], density_source="蒸發壓力飽和密度"),
                InventoryItem("EV-TP", "蒸發器", "hx:evap:tp", "two_phase", ve * fe, "C04.EVAP.V × C04.EVAP.F_TP（情境）",
                              x_in=x4, x_out=1.0, rho_l=sat["rho_l_e"], rho_g=sat["rho_g_e"], density_source="蒸發壓力飽和密度"),
                InventoryItem("EV-SH", "蒸發器", "hx:evap:sh", "single_phase", ve * (1 - fe), "C04.EVAP.V × (1 − φ_tp)",
                              0.5 * (sat["rho_g_e"] + st["1"].density_kg_m3), density_source="飽和氣與狀態 1 密度平均（近似）"),
                InventoryItem("CD-DSH", "冷凝器", "hx:cond:dsh", "single_phase", vc * fd, "C04.COND.V × φ_dsh",
                              0.5 * (st["2"].density_kg_m3 + sat["rho_g_c"]), density_source="狀態 2 與飽和氣密度平均（近似）"),
                InventoryItem("CD-TP", "冷凝器", "hx:cond:tp", "two_phase", vc * fc, "C04.COND.V × φ_tp",
                              x_in=1.0, x_out=0.0, rho_l=sat["rho_l_c"], rho_g=sat["rho_g_c"], density_source="冷凝壓力飽和密度"),
                InventoryItem("CD-SC", "冷凝器", "hx:cond:sc", "single_phase", vc * (1 - fd - fc), "C04.COND.V × (1 − φ_dsh − φ_tp)",
                              0.5 * (sat["rho_l_c"] + st["3"].density_kg_m3), density_source="飽和液與狀態 3 密度平均（近似）"),
                InventoryItem("CMP-SHELL", "壓縮機殼體", "cmp:shell", "single_phase" if shell_volume is not None else "unknown",
                              shell_volume, "P.CMP.SHELL_VOLUME_DEMO" if shell_volume is not None else "P.CMP.SHELL_VOLUME（未知）",
                              st["2"].density_kg_m3 if shell_volume is not None else None,
                              density_source="假設高壓殼（排氣密度）；殼體壓力側未確認"),
            ]
            if receiver is not None:
                vol, bounds = receiver
                lst.append(InventoryItem("REC", "儲液器", "rec", "single_phase", vol, "C04.RECEIVER.V", st["3"].density_kg_m3,
                                         volume_bounds_m3=bounds, bounds_basis="情境：無儲液器～2 L 滿液" if bounds else "",
                                         density_source="狀態 3 液體密度（滿液上限情境）"))
            return lst

        zones = {"蒸發器": ve, "冷凝器": vc}
        with trace.group("完整示範存量（所有宣告元件有值）", "條件式完整估算"):
            r["inventory_complete_demo"] = compute_inventory(items(b.v("V_shell_demo"), None), trace, zone_groups=zones)
        with trace.group("部分結果案例：壓縮機殼體容積未知＋儲液器未知（無上下限）", "只能給已知小計"):
            r["inventory_partial_unknown"] = compute_inventory(items(b.opt("V_shell"), (None, None)), trace, zone_groups=zones)
        with trace.group("部分結果案例：只有儲液器未知（有依據的上下限）", "已知小計＋條件式範圍"):
            r["inventory_partial_bounded"] = compute_inventory(
                items(b.v("V_shell_demo"), (registry.optional("C04.RECEIVER.V"), (g("C04.RECEIVER.V_LOW"), g("C04.RECEIVER.V_HIGH")))),
                trace, zone_groups=zones)
        bounded = r["inventory_partial_bounded"]
        bounds = {}
        if bounded.conditional_range_kg is not None:
            bounds["REC"] = (bounded.conditional_range_kg[0] - bounded.known_subtotal_kg, bounded.conditional_range_kg[1] - bounded.known_subtotal_kg)
        register = [RegisterComponent(**{**c, "item_ids": tuple(c.get("item_ids", ()))}) for c in case.payload.get("system_register", [])]
        with trace.group("整台系統冷媒清冊（與簡化迴路分開）", "已知小計、未計入元件、條件式上下限、總量是否可確認"):
            r["system_inventory"] = system_inventory(register, r["inventory_complete_demo"], bounds)
            trace.note("系統存量狀態", r["system_inventory"].statement,
                       warnings=[] if r["system_inventory"].total_confirmable else ["系統總冷媒存量無法確認：只有簡化迴路與已知元件小計"])
        r["mass_flow_vs_inventory_note"] = (f"冷媒質量流率 {display_number(cyc.mass_flow_kg_s, '.4g')} kg/s 與存量（kg）為不同物理量；"
                                            "存量只由 ρ×V 計算。")
        outcome.results.update(r)
        outcome.raw.update(r)
        if r["inventory_complete_demo"].status != "complete" or not r["system_inventory"].total_confirmable:
            outcome.status = "partial"  # 簡化迴路完整不代表整台系統完整

    # ------------------------------------------------------------ C05
    def system_spec(self, case: CaseDocument, registry: ParameterRegistry, variant: Mapping[str, Any], trace: CalculationTrace) -> SystemSpec:
        """由綁定建立 SystemSpec（含 FCU 露點、泵熱與泵電力情境）。

參數：
            case: 案例。
            registry: 參數。
            variant: 變體。
            trace: 演算紀錄。

回傳：
            SystemSpec。"""
        fluid, ref = self._settings(case)
        b = Bindings(registry, variant["bindings"])
        air_in = self.psychro.calculate_from_tdb_rh(b.v("fcu_T_in"), b.v("fcu_RH_in"), float(case.settings.get("altitude_m", 0.0)))
        rho_w = b.v("rho_w")
        with trace.group("系統輔助量", "泵熱、泵電力情境、水桶質量"):
            cold_pump = pump_model(volume_flow_m3_s=b.v("m_cw") / rho_w, density_kg_m3=rho_w, trace=trace, head_m=b.v("H_cold"),
                                   sources=b.sources({"rho": "rho_w", "H": "H_cold"}))
            p_pump = F.ELEC_P_FROM_S.evaluate(trace, title="冰水泵實功率（研究情境：視在功率 × 假設 PF）",
                                              sources=b.sources({"S": "S_pump", "PF": "PF"}), S=b.v("S_pump"), PF=b.v("PF"))
            hot_heat = hot_power = None
            if variant["condenser_side"] == "water":
                hot_pump = pump_model(volume_flow_m3_s=b.v("m_c") / rho_w, density_kg_m3=rho_w, trace=trace, head_m=b.v("H_hot"),
                                      sources=b.sources({"rho": "rho_w", "H": "H_hot"}))
                hot_heat = hot_pump.hydraulic_power_w
                hot_power = p_pump
                trace.note("熱水泵電力", "熱水泵無實測：電力沿用冰水泵情境值（研究假設）", warnings=["熱水泵電力為研究假設"])
            tank_mass = tank_mass_from_volume(b.v("V_tank") * 1000.0, rho_w, trace)
            trace.note("泵熱進入水", "假設水力功率 ρgV̇H 全部以摩擦熱進入循環水；馬達損失散至環境。揚程取額定值（對應流量待核對）。")
        comp = CompressorSpec(b.v("V_d"), b.v("k_rev"), b.v("eta_v"), b.v("eta_is"), b.v("eta_em"), (b.v("f_min"), b.v("f_max")))
        fcu = FcuSpec(b.v("fcu_UA"), b.v("fcu_m_da"), b.v("fcu_cp"), b.v("fcu_T_in"), float(air_in["Tdp"]), b.opt("fcu_fan"))
        return SystemSpec(
            fluid=fluid, reference_state=ref, superheat_k=b.v("SH"), subcooling_k=b.v("SC"), compressor=comp, frequency_hz=b.v("f"),
            evaporator_ua_w_k=b.v("UA_e"), chilled_water_flow_kg_s=b.v("m_cw"), water_cp_j_kgk=b.v("cp"), fcu=fcu,
            condenser_side=variant["condenser_side"], condenser_ua_w_k=b.v("UA_c"), condenser_flow_kg_s=b.v("m_c"),
            condenser_cp_j_kgk=b.v("cp_c"), condenser_inlet_k=b.opt("T_c_in"), cold_tank_k=b.opt("T_cold"), mode=variant["mode"],
            cold_pump_heat_w=cold_pump.hydraulic_power_w or 0.0, hot_pump_heat_w=hot_heat or 0.0,
            cold_tank_ua_w_k=b.v("tank_UA"), hot_tank_ua_w_k=b.v("tank_UA"), ambient_k=b.v("T_amb"),
            hot_load_ua_w_k=b.opt("hot_UA"), hot_load_sink_k=b.opt("hot_sink"), tank_mass_kg=tank_mass,
            freeze_warning_k=b.v("freeze"), cold_pump_power_w=p_pump, hot_pump_power_w=hot_power,
            outdoor_fan_power_w=b.opt("fan_out"), other_power_w=0.0,
        )

    def operating_point(self, spec: SystemSpec, trace: CalculationTrace | None = None) -> SystemResult:
        """第二階段可重用的單一共同運轉點介面（純計算，無全域狀態）。

參數：
            spec: 系統輸入。
            trace: 演算紀錄（None 時使用摘要 trace）。

回傳：
            SystemResult。"""
        trace = trace or CalculationTrace("OP", detail=DetailLevel.SUMMARY)
        return solve_operating_point(spec, self._props(trace), trace)

    def _run_c05(self, case, registry, trace, outcome, previous) -> None:
        """C05 共同運轉點。"""
        any_fail = False
        for variant in case.payload["variants"]:
            with trace.group(f"{variant['variant_id']}：{variant['label']}", ""):
                spec = self.system_spec(case, registry, variant, trace)
                result = solve_operating_point(spec, self._props(trace), trace)
            outcome.results[variant["variant_id"]] = {"label": variant["label"], "result": result,
                                                      "spec": {k: v for k, v in dataclasses.asdict(spec).items()}}
            outcome.raw[variant["variant_id"]] = {"spec": spec, "result": result}
            outcome.parameters_used.extend(Bindings(registry, variant["bindings"]).used())
            # 數值收斂但超出模型適用範圍（例如乾盤管可能結露）也只能算部分結果，不以 success 呈現
            any_fail |= not result.engineering_valid
        if any_fail:
            outcome.status = "partial"

    # ------------------------------------------------------------ C06
    def _run_c06(self, case, registry, trace, outcome, previous) -> None:
        """C06 水桶時間響應。"""
        g = registry.value
        b = Bindings(registry, case.payload["bindings"])
        mass = tank_mass_from_volume(b.v("V_tank") * 1000.0, b.v("rho_w"), trace)
        with trace.group("§10.1 示範（M 160 kg、Q_in 9 kW、Q_out 12 kW、Δt 5 s）", ""):
            demo = simulate_tank(mass_kg=mass, cp_j_kgk=b.v("cp"), initial_k=g("C06.T0"), q_in_w=g("C06.QIN"), q_out_w=g("C06.QOUT"),
                                 dt_s=g("C06.DT"), duration_s=g("C06.DURATION"), trace=trace, min_k=g("C06.MIN_T"), traced_steps=2)
        outcome.results["demo"] = demo
        c05 = previous.get("C05")
        src = case.payload.get("source_operating_point")
        if c05 is not None and src in c05.raw and c05.raw[src]["result"].success:
            v = c05.raw[src]["result"].values
            spec = c05.raw[src]["spec"]
            q_in = v["Q_fcu_w"] + spec.cold_pump_heat_w + v["Q_cold_tank_ambient_w"]
            with trace.group(f"{src} 準穩態熱流延伸（固定熱流，非動態耦合）",
                             "以運轉點的 FCU 負載＋泵熱＋桶體得熱為 Q_in、蒸發器取熱為 Q_out；實際熱流會隨桶溫改變"):
                op = simulate_tank(mass_kg=mass, cp_j_kgk=b.v("cp"), initial_k=v["T_cold_tank_k"], q_in_w=q_in, q_out_w=v["Q_e_cycle_w"],
                                   dt_s=g("C06.DT"), duration_s=3600.0, trace=trace, min_k=g("C06.MIN_T"), traced_steps=1)
            outcome.results["from_operating_point"] = op
            outcome.results["from_operating_point_inputs"] = {"source": src, "q_in_w": q_in, "q_out_w": v["Q_e_cycle_w"]}
        else:
            outcome.results["from_operating_point"] = None
            outcome.warnings.append("C05-WQ 未成功，未產生運轉點延伸時間序列")
            outcome.status = "partial"
        outcome.raw.update(outcome.results)

    # ------------------------------------------------------------ C07
    def _run_c07(self, case, registry, trace, outcome, previous) -> None:
        """C07 敏感度。"""
        fluid, ref = self._settings(case)
        c05 = previous.get("C05")
        base_key = case.payload["base_operating_point"]
        if c05 is None or base_key not in c05.raw:
            raise ValueError("C07 需要 C05 基準運轉點。")
        base: SystemSpec = c05.raw[base_key]["spec"]

        def evaluate(spec: SystemSpec) -> dict[str, float | None]:
            """共同運轉點指標。"""
            local = CalculationTrace("C07.OP", detail=DetailLevel.SUMMARY)
            res = solve_operating_point(spec, self._props(local), local)
            if not res.values:
                return {"_success": 0.0, "_reason": res.message}
            cops = {c.boundary: c.value for c in res.cops}
            metrics: dict[str, Any] = {
                "Te_C": res.values["Te_k"] - 273.15, "Tc_C": res.values["Tc_k"] - 273.15, "Q_e_kW": res.values["Q_e_cycle_w"] / 1000,
                "P_comp_kW": res.values["P_comp_el_w"] / 1000, "COP_cycle": cops.get("循環"), "COP_unit": cops.get("主機"),
                "COP_system_partial": cops.get("系統"), "tank_net_kW": res.values["cold_tank_net_w"] / 1000,
                "T_evap_out_C": res.values["T_evap_water_out_k"] - 273.15,
            }
            if not res.success:
                metrics.update({"_success": 0.0, "_reason": res.message})
            return metrics

        comp = base.compressor

        def cmp(field_name):
            """壓縮機欄位 mutator。"""
            return lambda s, v: with_spec(s, compressor=dataclasses.replace(s.compressor, **{field_name: v}))

        def fld(field_name):
            """系統欄位 mutator。"""
            return lambda s, v: with_spec(s, **{field_name: v})

        def fcu_ua(s, v):
            """FCU UA mutator。"""
            return with_spec(s, fcu=dataclasses.replace(s.fcu, ua_w_k=v))

        def pf(s, v):
            """PF mutator（只改系統 COP 的泵電力）。"""
            s_va = registry.value("P.PUMP.S60")
            return with_spec(s, cold_pump_power_w=s_va * v, hot_pump_power_w=s_va * v if s.hot_pump_power_w else None)

        variables = [
            ScanVariable("eta_is", "等熵效率 η_is", "—", comp.eta_is, (0.55, 0.60, 0.65, 0.75, 0.80), "registry 研究掃描區間 0.5–0.85", cmp("eta_is")),
            ScanVariable("eta_v", "容積效率 η_v", "—", comp.eta_v, (0.80, 0.85, 0.90, 1.00), "registry 研究掃描區間 0.8–1.0", cmp("eta_v")),
            ScanVariable("eta_em", "機電效率 η_em", "—", comp.eta_em, (0.70, 0.75, 0.80, 0.90, 0.95), "registry 研究掃描區間 0.7–0.95", cmp("eta_em")),
            ScanVariable("UA_e", "蒸發器 UA", "W/K", base.evaporator_ua_w_k, (1000.0, 1300.0, 2000.0, 2400.0),
                         "前一版顧問文件（PR #17）意見：幾何估算可能低估約 1.5 倍；掃 ×0.63–×1.5", fld("evaporator_ua_w_k")),
            ScanVariable("UA_c", "冷凝器 UA", "W/K", base.condenser_ua_w_k, (3030.0, 3410.0, 4170.0, 4550.0), "±20 % 研究掃描", fld("condenser_ua_w_k")),
            ScanVariable("m_cw", "冰水流量", "kg/s", base.chilled_water_flow_kg_s, (0.43, 0.56), "表 8.1.1 冰水泵 40／50 Hz 流量（二手）",
                         fld("chilled_water_flow_kg_s"), range_kind="歷史量測點（二手）"),
            ScanVariable("m_hw", "熱水流量", "kg/s", base.condenser_flow_kg_s, (0.368, 0.528, 0.687), "前一版顧問文件（PR #17）熱水泵 30–50 Hz 流量假設",
                         fld("condenser_flow_kg_s")),
            ScanVariable("fcu_UA", "FCU UA", "W/K", base.fcu.ua_w_k, (1000.0, 1250.0, 1750.0, 2000.0), "registry 研究掃描區間", fcu_ua),
            ScanVariable("PF", "冰水泵功率因數（情境）", "—", registry.value("P.PUMP.PF_SCENARIO"), (0.7, 0.8, 0.9, 1.0),
                         "功率因數未量測；只影響系統 COP 分母", pf),
            ScanVariable("f", "壓縮機頻率", "Hz", base.frequency_hz, (50.0, 40.0, 30.0),
                         "50 Hz 在舊摘要範圍內；40／30 Hz 為研究外推（不代表可安全運轉）", fld("frequency_hz")),
            ScanVariable("k_rev", "每 Hz 轉速（轉差）", "—", comp.rev_per_hz, (0.95, 0.97), "感應馬達轉差 3–5 % 研究情境", cmp("rev_per_hz")),
        ]
        combos = [
            ("保守組合（η_is 0.6、η_v 0.85、UA_e 1000）", {"eta_is": 0.60, "eta_v": 0.85, "UA_e": 1000.0}),
            ("樂觀組合（η_is 0.8、η_v 1.0、UA_e 2400）", {"eta_is": 0.80, "eta_v": 1.00, "UA_e": 2400.0}),
        ]
        with trace.group("共同運轉點敏感度（基準 " + base_key + "）", "每點重新求解耦合系統"):
            op = run_sensitivity("共同運轉點", base, variables, evaluate, rank_metric="COP_unit", combinations=combos)
            trace.note("敏感度結果摘要", "；".join(f"{x['label']}: ΔCOP_unit 最大 {x['max_relative_change'] * 100:.2f} %"
                                               if x["max_relative_change"] is not None else f"{x['label']}: 無有效點"
                                               for x in op.ranking))
        c01 = previous.get("C01")
        design = None
        if c01 is not None and case.payload["base_design_point"] in c01.raw:
            d0 = c01.raw[case.payload["base_design_point"]].inputs

            def dp_eval(inp: dict[str, Any]) -> dict[str, float | None]:
                """設計點指標。"""
                local = CalculationTrace("C07.DP", detail=DetailLevel.SUMMARY)
                res = run_design_point_cycle(self._props(local), VaporCompressionInputs(
                    inp["fluid"], inp["evaporating_temperature_k"], inp["condensing_temperature_k"], inp["superheat_k"],
                    inp["subcooling_k"], inp["isentropic_efficiency"], mass_flow_kg_s=inp["mass_flow_kg_s"],
                    reference_state=inp["reference_state"]), local)
                s = res.summary()
                return {"COP_cycle": s["cop_cycle_cooling"], "Q_e_kW": s["refrigeration_capacity_w"] / 1000,
                        "W_r_kW": s["compressor_power_w"] / 1000, "T_dis_C": s["discharge_temperature_k"] - 273.15}

            def dset(key):
                """設計點 mutator。"""
                return lambda d, v: {**d, key: v}

            dvars = [
                ScanVariable("Te", "蒸發溫度 Te", "K", d0["evaporating_temperature_k"], (276.15, 277.15, 279.15, 280.15), "設計點 ±2 K", dset("evaporating_temperature_k")),
                ScanVariable("Tc", "冷凝溫度 Tc", "K", d0["condensing_temperature_k"], (323.15, 328.15, 338.15), "設計點 −10／−5／+5 K", dset("condensing_temperature_k")),
                ScanVariable("SH", "過熱度", "K", d0["superheat_k"], (3.0, 8.0, 11.1), "歷史 3 K、示範 5 K、假設額定 11.1 K", dset("superheat_k")),
                ScanVariable("SC", "過冷度", "K", d0["subcooling_k"], (3.0, 8.3), "研究掃描", dset("subcooling_k")),
                ScanVariable("eta_is", "等熵效率", "—", d0["isentropic_efficiency"], (0.6, 0.8, 1.0), "研究掃描（1.0 = 報告理想值）", dset("isentropic_efficiency")),
            ]
            with trace.group("指定設計點敏感度（基準 C01-D）", "與共同運轉點分開；不代表設備匹配"):
                design = run_sensitivity("指定設計點", d0, dvars, dp_eval, rank_metric="COP_cycle")
        outcome.results["operating_point"] = op
        outcome.results["design_point"] = design
        outcome.raw.update(outcome.results)
        if any(not p.success for p in op.points):
            outcome.warnings.append("部分敏感度點未求解成功或未通過驗收，已保留於結果表")

    # ------------------------------------------------------------ C08
    def _run_c08(self, case, registry, trace, outcome, previous) -> None:
        """C08 歷史資料比對與缺值。"""
        fluid, ref = self._settings(case)
        props = self._props(trace)
        g = registry.value
        rows: list[dict[str, Any]] = []

        def row(item, hist, model, unit, comparison, note):
            """加入比較列。"""
            diff = None if hist is None or model is None else model - hist
            rel = None if diff is None or not hist else diff / abs(hist)
            rows.append({"item": item, "historical": hist, "model": model, "unit": unit, "difference": diff,
                         "relative_difference": rel, "comparison_type": comparison, "note": note})

        with trace.group("H1 板式冷凝器設計點 UA 重算", "二手資料內部一致性"):
            ua = F.HX_UA.evaluate(trace, Q=g("P.COND.Q_DESIGN"), F=1.0, LMTD=g("P.COND.LMTD_DESIGN"))
        row("冷凝器設計 UA = Q/LMTD", 3790.0, ua, "W/K", "二手資料內部一致性（非驗證）",
            "3790 為前一版顧問文件（PR #17）錨定值；13.78 kW/3.632 K 直接計算的差異來自四捨五入與水量修正說明")
        with trace.group("H2 報告理想設計循環重現（Te 5／Tc 60、SH 3、SC 5、η_is = 1）", "與報告二手焓差比較"):
            ideal = run_design_point_cycle(props, VaporCompressionInputs(fluid, g("P.CYC.TE_HIST"), g("P.CYC.TC_HIST"), g("P.CYC.SH_HIST"),
                                                                         g("P.CYC.SC_HIST"), g("P.CMP.ETA_IS_IDEAL"), reference_state=ref), trace)
        s = ideal.summary()
        row("理想壓縮功 h2 − h1", g("P.CYC.W_HIST"), s["compressor_work_j_kg"], "J/kg", "比較（焓差與基準無關）",
            "報告使用的物性來源與版本未知；差異不代表任一方錯誤")
        row("理想排熱 h2 − h3", g("P.CYC.QC_SPEC_HIST"), s["heat_rejection_j_kg"], "J/kg", "比較", "同上")
        row("理想熱泵 COP", g("P.CYC.COPH_HIST"), s["cop_cycle_heating"], "—", "比較", "報告 4.15 依 PR #17（前一版顧問）判讀為理想等熵值（原始報告未核對），不是實機 COP")
        with trace.group("H3 ṁ = 0.072 kg/s 與設計點", "報告未提供同工況冷量 → 不可比較"):
            hist_flow = run_design_point_cycle(props, VaporCompressionInputs(fluid, g("P.CYC.TE_HIST"), g("P.CYC.TC_HIST"), g("P.CYC.SH_HIST"),
                                                                             g("P.CYC.SC_HIST"), g("P.CMP.ETA_IS_IDEAL"),
                                                                             mass_flow_kg_s=g("P.CYC.MDOT_HIST"), reference_state=ref), trace)
        row("ṁ 0.072 kg/s 對應冷量（理想循環）", None, hist_flow.summary()["refrigeration_capacity_w"], "W", "不可比較",
            "歷史資料未提供同一工況的冷量；ṁ 與 Te/Tc 是否同一工況待核對")
        with trace.group(f"H4 壓縮機額定點條件式校正（假設工況 Te {g('P.CMP.RATED_TE_ASSUMED') - 273.15:.2f}／Tc "
                         f"{g('P.CMP.RATED_TC_ASSUMED') - 273.15:.2f} °C、SH {g('P.CMP.RATED_SH_ASSUMED'):.1f} K、"
                         f"SC {g('P.CMP.RATED_SC_ASSUMED'):.1f} K、{display_number(g('P.CMP.RATED_F_ASSUMED'), 'g')} Hz）",
                         "以額定冷量反推 η_v、以額定電功率反推 η_is·η_em；這是校正，不是驗證"):
            rated = run_design_point_cycle(props, VaporCompressionInputs(fluid, g("P.CMP.RATED_TE_ASSUMED"), g("P.CMP.RATED_TC_ASSUMED"),
                                                                         g("P.CMP.RATED_SH_ASSUMED"), g("P.CMP.RATED_SC_ASSUMED"), 1.0,
                                                                         refrigeration_capacity_w=g("P.CMP.RATED_QE"), reference_state=ref), trace)
            rs = rated.summary()
            rho1 = rated.cycle.states["1"].density_kg_m3
            speed = F.CMP_SPEED.evaluate(trace, f=g("P.CMP.RATED_F_ASSUMED"), k_rev=g("P.CMP.REV_PER_HZ"))
            eta_v = F.CMP_ETAV.evaluate(trace, m_r=rs["mass_flow_kg_s"], rho_s=rho1, V_d=g("P.CMP.VD"), N=speed)
            w_isentropic = rs["compressor_power_w"]
            eta_total = F.COP_DEF.evaluate(trace, title="總效率 η_is·η_em = W_isentropic / P_el（校正）", result_symbol="eta_total",
                                           Q=w_isentropic, P=g("P.CMP.RATED_PEL"))
            trace.note("校正限制", "兩個額定數據（冷量、電功率）只能決定 η_v 與 η_is·η_em 乘積，無法分離 η_is 與 η_em；"
                       "額定工況與頻率皆為假設。以同一點重現額定值不構成獨立驗證。", warnings=["壓縮機參數僅為單點條件式校正"])
        row("容積效率 η_v（由額定冷量校正）", None, eta_v, "—", "校正（非驗證）", f"假設 N = f × k_rev（k_rev = {display_number(g('P.CMP.REV_PER_HZ'), 'g')}、f = {display_number(g('P.CMP.RATED_F_ASSUMED'), 'g')} Hz）；額定頻率不同時會改變")
        row("η_is·η_em（由額定電功率校正）", None, eta_total, "—", "校正（非驗證）", "無法分離等熵與機電效率")
        with trace.group("H5 表 8.1.1 FCU 空氣側與水側（27 °C／70 %、60 Hz）", "原樣比較"):
            fcu = fcu_specified_states(self.psychro, dry_air_flow_kg_s=g("P.T811.AIR_FLOW"), inlet_tdb_k=g("P.T811.AIR_IN_T"),
                                       inlet_rh=g("P.T811.AIR_IN_RH"), outlet_tdb_k=g("P.T811.AIR_OUT_T"), outlet_rh=g("P.T811.AIR_OUT_RH"),
                                       altitude_m=0.0, trace=trace, water_flow_kg_s=g("P.CW.FLOW_60HZ"), water_cp_j_kgk=g("P.W.CP"),
                                       water_in_k=g("P.T811.WATER_IN"), water_out_k=g("P.T811.WATER_OUT"))
        row("FCU 空氣側全熱", 5060.0, fcu.total_heat_w, "W", "比較（前一版顧問文件 PR #17 的二手計算值 5.06 kW）", "濕空氣模型差異")
        row("FCU 水側／空氣側熱量比", None, fcu.water_to_air_ratio, "—", "不可比較（資料不一致）",
            "比值約 2：量測對象、位置或同時性不明；不為吻合調整任何數值")
        with trace.group("H6 冰水泵電力（√3·V·I）", "視在功率重算；實功率未知"):
            s_va = F.ELEC_S3.evaluate(trace, V_L=g("P.PUMP.V60"), I_L=g("P.PUMP.I60"))
        row("冰水泵 √3·V·I（60 Hz）", g("P.PUMP.S60"), s_va, "VA", "二手資料內部一致性", "這是視在功率；PF 未量測，實功率未知")
        with trace.group("H7 室外換熱器有效熱導（依賴進風 35 °C 假設）", "G = Q/(T_ref,avg − T_air,in)"):
            g_out = F.HX_UA.evaluate(trace, title="有效熱導 G_out", Q=g("P.OUT.Q_RATED"), F=1.0, LMTD=(57 + 52) / 2 + 273.15 - g("P.OUT.AIR_IN_ASSUMED"),
                                     sources={"LMTD": "以 (冷媒平均 54.5 °C − 假設進風 35 °C) 代替溫差（有效熱導定義）"})
        row("室外換熱器有效熱導 G_out", 677.0, g_out, "W/K", "二手資料內部一致性", "完全取決於進風 35 °C 假設；32／38 °C 時約 587／800 W/K")
        missing = [{"parameter_id": pid, "name": registry.get(pid).name, "locator": registry.get(pid).source_locator}
                   for pid in registry.unknown_ids()]
        outcome.results["comparisons"] = rows
        outcome.results["missing_parameters"] = missing
        outcome.results["not_comparable"] = [
            "原始歷史報告未取得：所有歷史值皆為前一版顧問文件（PR #17）二手轉錄，頁碼表號待核對",
            "沒有長期運轉、啟停或控制響應實測資料，無法驗證動態行為",
            "舊模型 COP 1.2–1.7 為假設房間與假設參數下的模擬值，不作為擬合目標",
        ]
        outcome.raw["fcu"] = fcu
        outcome.raw["ideal"] = ideal
