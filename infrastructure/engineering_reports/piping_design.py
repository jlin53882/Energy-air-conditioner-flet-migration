"""管路設計匯出：CSV、JSON 與 PNG（一律 SI，欄位標頭含單位；與畫面顯示單位無關）。

匯出只接受「最新」結果：呼叫端須先確認結果沒有過期（``PipingDesignSession.can_export``）。
CSV 以 UTF-8 with BOM 寫出（Excel 可直接開啟），換行固定 LF。
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from domain.engineering.piping_design import MODEL_VERSION
from domain.engineering.piping_design.catalog import CATALOG_VERSION, SIZE_IDS
from domain.engineering.piping_design.heating import HeatingCombination, hot_gas_notices
from domain.engineering.piping_design.results import (
    LineSolution, ValidCombination, design_issues, design_notices, friction_threshold_k,
)
from domain.engineering.piping_design.study import StudyResult

from .figures import SERIES, TEXT, TEXT2, _save, _style, configure_fonts


HEATING_COLUMNS = ["heating_status", "heating_COP", "heating_delta_COP_percent", "heating_liquid_min_subcooling_K",
                   "hot_gas_friction_elbows_Pa", "hot_gas_max_velocity_m_s", "heating_liquid_design", "hot_gas_notice"]


def _open(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    return path.open("w", encoding="utf-8-sig", newline="")


def write_matrix_csv(study: StudyResult, path: Path) -> Path:
    """25 組矩陣 CSV（無效組合留空並寫出原因）。

參數：
    study: 研究結果。
    path: 輸出檔。

回傳：
    輸出檔路徑。"""
    header = ["liquid_size", "suction_size", "status", "COP", "delta_COP_percent", "liquid_dp_Pa", "suction_dp_Pa",
              "liquid_min_subcooling_K", "suction_max_velocity_m_s", "reason",
              "liquid_friction_elbows_Pa", "suction_friction_elbows_Pa", "liquid_dt_K", "suction_dt_K",
              "delta_power_W", "liquid_design", "suction_design", "liquid_notice", "suction_notice", "metering", "thin_dp_share"]
    if study.heating is not None:
        header += HEATING_COLUMNS
    with _open(path) as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        for liquid_id in SIZE_IDS:
            for suction_id in SIZE_IDS:
                combo = study.combination(liquid_id, suction_id)
                warm = _heating_cells(study, liquid_id, suction_id)
                if isinstance(combo, ValidCombination):
                    writer.writerow([
                        liquid_id, suction_id, "valid", combo.cycle.performance.cop, combo.delta_cop_percent,
                        combo.liquid.dp_total_pa, combo.suction.dp_total_pa,
                        "" if combo.liquid.two_phase else combo.liquid.min_margin_k,
                        combo.suction.max_velocity_m_s, "",
                        combo.liquid.dp_friction_with_elbows_pa, combo.suction.dp_friction_with_elbows_pa,
                        combo.liquid.profile[-1].friction_delta_t_k, combo.suction.profile[-1].friction_delta_t_k,
                        combo.cycle.performance.compressor_power_w - study.baseline.cycle.performance.compressor_power_w,
                        "、".join(design_issues(combo.liquid, None)) or "符合條件",
                        "、".join(design_issues(combo.suction, study.suction_limit_pa)) or "符合條件",
                        "、".join(design_notices(combo.liquid)), "、".join(design_notices(combo.suction)),
                        study.conditions.metering.value, combo.liquid.dp_share, *warm,
                    ])
                else:
                    cause = combo.cause
                    reason = getattr(cause, "message", None) or getattr(cause, "reason", "")
                    writer.writerow([liquid_id, suction_id, getattr(getattr(cause, "code", None), "value", "invalid"),
                                     "", "", "", "", "", "", reason, *([""] * 9), study.conditions.metering.value, "", *warm])
    return path


def _heating_cells(study: StudyResult, liquid_id: str, gas_id: str) -> list:
    if study.heating is None:
        return []
    combo = study.heating.combinations[(liquid_id, gas_id)]
    if not isinstance(combo, HeatingCombination):
        cause = combo.cause
        return [getattr(cause, "message", None) or getattr(cause, "reason", ""), *([""] * (len(HEATING_COLUMNS) - 1))]
    perf = combo.cycle.performance
    return ["valid", perf.cop, combo.delta_cop_percent, combo.liquid.min_margin_k, combo.gas.dp_friction_with_elbows_pa,
            combo.gas.max_velocity_m_s, "、".join(design_issues(combo.liquid, None)) or "符合條件", "、".join(hot_gas_notices(combo.gas))]


def write_profile_csv(line: LineSolution, path: Path) -> Path:
    """單一管路的沿程剖面 CSV。

參數：
    line: 全程有效的管路結果。
    path: 輸出檔。

回傳：
    輸出檔路徑。"""
    header = ["position_m", "elevation_m", "section", "pressure_Pa", "enthalpy_J_kg", "temperature_K",
              "saturation_temperature_K", "margin_K", "density_kg_m3", "viscosity_Pa_s", "velocity_m_s", "Re",
              "darcy_f", "dp_straight_cum_Pa", "dp_elbows_cum_Pa", "dp_elevation_cum_Pa", "friction_delta_t_K", "dp_total_cum_Pa", "quality",
              "dp_acceleration_cum_Pa"]
    with _open(path) as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        for s in line.profile:
            writer.writerow([s.position_m, s.elevation_m, s.section, s.pressure_pa, s.enthalpy_j_kg, s.temperature_k,
                             s.saturation_temperature_k, "" if line.two_phase else s.margin_k, s.density_kg_m3, s.viscosity_pa_s, s.velocity_m_s,
                             s.reynolds, s.darcy_factor, s.dp_straight_cum_pa, s.dp_elbows_cum_pa, s.dp_elevation_cum_pa,
                             s.friction_delta_t_k, s.dp_straight_cum_pa + s.dp_elbows_cum_pa + s.dp_elevation_cum_pa
                             + s.dp_acceleration_cum_pa, s.quality, s.dp_acceleration_cum_pa])
    return path


def result_document(study: StudyResult, liquid_id: str, suction_id: str, charge: dict[str, Any] | None = None) -> dict[str, Any]:
    """目前組合的結果 JSON 文件。

參數：
    study: 研究結果。
    liquid_id: 液管管徑 ID。
    suction_id: 吸氣管管徑 ID。
    charge: 冷媒存量資料（由應用層整理；管路模型、原廠追加與整機假設各自一節）。

回傳：
    可序列化 dict。"""
    combo = study.combination(liquid_id, suction_id)
    document: dict[str, Any] = {
        "schema": "piping-design-result/1.0", "model_version": MODEL_VERSION, "catalog_version": CATALOG_VERSION,
        "units": "SI（Pa、K、J/kg、kg/s、m、m/s、W）", "conditions": study.conditions.to_dict(),
        "baseline_cop": study.baseline.cycle.performance.cop, "selection": {"liquid": liquid_id, "suction": suction_id},
    }
    if isinstance(combo, ValidCombination):
        perf = combo.cycle.performance
        document["status"] = "valid"
        document["performance"] = {
            "mass_flow_kg_s": perf.mass_flow_kg_s, "capacity_w": perf.capacity_w, "power_w": perf.compressor_power_w,
            "heat_rejection_w": perf.heat_rejection_w, "cop": perf.cop, "delta_cop_percent": combo.delta_cop_percent,
            "energy_balance_residual_w": perf.energy_balance_residual_w,
            "delta_power_w": perf.compressor_power_w - study.baseline.cycle.performance.compressor_power_w,
            "pressure_ratio": combo.cycle.states["2"].pressure_pa / combo.cycle.states["1"].pressure_pa,
        }
        document["states"] = {
            key: _state_document(p) for key, p in combo.cycle.states.items()
        }
        for name, line in (("liquid_line", combo.liquid), ("suction_line", combo.suction)):
            limit = None if line.role == "liquid" else study.suction_limit_pa
            document[name] = {
                "friction_delta_t_k": line.profile[-1].friction_delta_t_k, "friction_limit_pa": limit,
                "friction_threshold_k": None if line.two_phase else friction_threshold_k(line.role),
                "max_dp_share": line.max_dp_share, "design_notices": list(design_notices(line)),
                "design_issues": list(design_issues(line, limit)),
                "inner_diameter_m": line.tube.inner_diameter_m, "dp_total_pa": line.dp_total_pa,
                "dp_friction_pa": line.dp_friction_pa, "dp_elbows_pa": line.dp_elbows_pa,
                "dp_elevation_pa": line.dp_elevation_pa, "min_margin_k": None if line.two_phase else line.min_margin_k,
                "min_margin_position_m": None if line.two_phase else line.min_margin_position_m, "max_velocity_m_s": line.max_velocity_m_s,
                "two_phase": line.two_phase, "dp_acceleration_pa": line.dp_acceleration_pa, "dp_share": line.dp_share,
                "outlet_quality": line.profile[-1].quality,
            }
    else:
        cause = combo.cause
        document["status"] = "invalid"
        document["invalid"] = {
            "side": combo.side, "code": getattr(getattr(cause, "code", None), "value", "unknown"),
            "message": getattr(cause, "message", None) or getattr(cause, "reason", ""),
        }
    if study.heating is not None:
        document["heating"] = _heating_document(study, liquid_id, suction_id)
    if charge is not None:
        document["refrigerant_inventory"] = charge
    return document


def _state_document(p) -> dict[str, Any]:
    return {"p_pa": p.pressure_pa, "t_k": p.temperature_k, "h_j_kg": p.enthalpy_j_kg, "s_j_kg_k": p.entropy_j_kg_k,
            "rho_kg_m3": p.density_kg_m3, "phase": p.phase, "source": p.source}


def _heating_document(study: StudyResult, liquid_id: str, gas_id: str) -> dict[str, Any]:
    combo = study.heating.combinations[(liquid_id, gas_id)]
    document: dict[str, Any] = {"baseline_cop": study.heating.baseline.performance.cop}
    if not isinstance(combo, HeatingCombination):
        cause = combo.cause
        return {**document, "status": "invalid", "side": combo.side,
                "message": getattr(cause, "message", None) or getattr(cause, "reason", "")}
    return {
        **document, "status": "valid", "performance": {**asdict(combo.cycle.performance), "delta_cop_percent": combo.delta_cop_percent,
                                                        "extra_power_w": combo.extra_power_w},
        "states": {key: _state_document(p) for key, p in combo.cycle.states.items()},
        **{name: {"dp_total_pa": line.dp_total_pa, "dp_friction_pa": line.dp_friction_pa, "dp_elbows_pa": line.dp_elbows_pa,
                  "dp_elevation_pa": line.dp_elevation_pa, "min_margin_k": line.min_margin_k, "max_velocity_m_s": line.max_velocity_m_s}
           for name, line in (("liquid_line", combo.liquid), ("hot_gas_line", combo.gas))},
        "liquid_issues": list(design_issues(combo.liquid, None)), "hot_gas_notices": list(hot_gas_notices(combo.gas)),
    }


def write_result_json(study: StudyResult, liquid_id: str, suction_id: str, path: Path, charge: dict[str, Any] | None = None) -> Path:
    """寫出結果 JSON（標準 JSON，拒絕 NaN）。

參數：
    study: 研究結果。
    liquid_id: 液管管徑 ID。
    suction_id: 吸氣管管徑 ID。
    path: 輸出檔。
    charge: 冷媒存量資料。

回傳：
    輸出檔路徑。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result_document(study, liquid_id, suction_id, charge), ensure_ascii=False, indent=2, allow_nan=False)
                    + "\n", encoding="utf-8", newline="\n")
    return path


def write_profile_png(line: LineSolution, path: Path, title: str, metric: str = "") -> Path:
    """沿程圖：``metric`` 為空時畫壓力與流速（兩軸，供匯出）；否則畫單一指標（供畫面切換）。

參數：
    line: 管路結果。
    title: 圖標題。
    path: 輸出檔。
    metric: ``pressure`` / ``margin`` / ``velocity`` / ``temperature``，空字串＝兩軸圖。

回傳：
    輸出檔路徑。"""
    if metric:
        from dataclasses import replace

        from application.engineering.piping_design.comparison import profile_spec
        from application.engineering.piping_design.presentation import Fmt

        from .piping_charts import render_chart

        spec = profile_spec(line, metric, line.role, Fmt())
        data = render_chart(replace(spec, title=title))
        if not data:
            raise ValueError("無法繪製沿程圖")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path
    import matplotlib.pyplot as plt

    configure_fonts()
    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=140)
    x = [s.position_m for s in line.profile]
    ax.plot(x, [s.pressure_pa / 1000.0 for s in line.profile], color=SERIES[0], linewidth=1.8, label="壓力（kPa）")
    _style(ax, title, "沿程位置（m）", "壓力（kPa）")
    twin = ax.twinx()
    twin.plot(x, [s.velocity_m_s for s in line.profile], color=SERIES[1], linewidth=1.8, label="流速（m/s）")
    twin.set_ylabel("流速（m/s）", color=TEXT2)
    twin.tick_params(colors=TEXT2)
    twin.spines["top"].set_visible(False)
    ax.tick_params(colors=TEXT)
    fig.legend(loc="upper center", ncol=2, frameon=False, bbox_to_anchor=(0.5, 0.97))
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    return _save(fig, path)


SWEEP_COLUMNS = (
    "point_index", "axis_label", "axis_value", "status", "reason", "liquid_size", "suction_size", "total_length_m",
    "vertical_length_m", "subcooling_K", "COP", "baseline_COP_same_thermo", "delta_COP_abs", "delta_COP_percent",
    "capacity_W", "compressor_power_W", "mass_flow_kg_s", "liquid_dp_friction_elbows_Pa", "liquid_dp_elevation_Pa",
    "liquid_dp_total_Pa", "suction_dp_friction_elbows_Pa", "suction_dp_elevation_Pa", "suction_dp_total_Pa",
    "liquid_min_subcooling_K", "liquid_min_subcooling_position_m", "suction_max_velocity_m_s", "oil_applicable",
    "riser_min_velocity_m_s", "oil_reference_m_s", "oil_min_mass_flow_kg_s", "oil_demand_ratio", "oil_reference_met",
    "liquid_dt_K", "suction_dt_K", "delta_power_W", "design_status", "design_notice", "thin_dp_share",
)


def write_sweep_csv(result: Any, path: Path) -> Path:
    """敏感度掃描 CSV（SI；每列都帶掃描模式、指紋、模型與管規版本；無效點保留並寫原因，數值留空而非 0）。

參數：
    result: SweepResult。
    path: 輸出檔。

回傳：
    輸出檔路徑。"""
    request = result.request
    meta = ["mode", "sweep_role", "fingerprint", "model_version", "catalog_version", "fluid", "oil_reference_label"]
    oil_label = {7.62: "primary_Kaisai_manual", 6.0: "ASHRAE_sensitivity", 8.0: "extended_scenario_source_unverified"}
    meta_values = [request.mode, request.role if request.mode == "diameter" else "", result.fingerprint, MODEL_VERSION,
                   CATALOG_VERSION, request.base.fluid, oil_label.get(request.oil_reference_m_s, "custom")]

    def cell(value: Any) -> Any:
        return "" if value is None else value

    with _open(path) as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow([*meta, *SWEEP_COLUMNS])
        for p in result.points:
            writer.writerow([
                *meta_values, p.index, p.label, cell(p.x), p.status, p.reason, p.liquid_id, p.suction_id, p.total_length_m,
                p.vertical_length_m, p.subcooling_k, cell(p.cop), cell(p.baseline_cop), cell(p.delta_cop),
                cell(p.delta_cop_percent), cell(p.capacity_w), cell(p.power_w), cell(p.mass_flow_kg_s),
                cell(p.liquid_dp_friction_pa), cell(p.liquid_dp_elevation_pa), cell(p.liquid_dp_total_pa),
                cell(p.suction_dp_friction_pa), cell(p.suction_dp_elevation_pa), cell(p.suction_dp_total_pa),
                cell(p.min_subcooling_k), cell(p.min_subcooling_position_m), cell(p.suction_max_velocity_m_s),
                "N/A" if p.oil_applicable is None else ("yes" if p.oil_applicable else "N/A_no_riser"),
                cell(p.riser_min_velocity_m_s), request.oil_reference_m_s, cell(p.oil_min_flow_kg_s), cell(p.oil_ratio),
                "" if p.oil_met is None else ("yes" if p.oil_met else "no"),
                cell(p.liquid_dt_k), cell(p.suction_dt_k), cell(p.delta_power_w), p.design_status, p.design_notice, cell(p.thin_dp_share),
            ])
    return path


def write_table_csv(header: list[str], rows: list[list[str]], path: Path) -> Path:
    """把已整理好的表格寫成 CSV（UTF-8 BOM、LF）；A/B 比較等摘要表使用。

參數：
    header: 欄名。
    rows: 資料列（文字）。
    path: 輸出檔。

回傳：
    輸出檔路徑。"""
    with _open(path) as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return path
