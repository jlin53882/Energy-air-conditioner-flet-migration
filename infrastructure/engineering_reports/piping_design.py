"""管路設計匯出：CSV、JSON 與 PNG（一律 SI，欄位標頭含單位；與畫面顯示單位無關）。

匯出只接受「最新」結果：呼叫端須先確認結果沒有過期（``PipingDesignSession.can_export``）。
CSV 以 UTF-8 with BOM 寫出（Excel 可直接開啟），換行固定 LF。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from domain.engineering.piping_design import MODEL_VERSION
from domain.engineering.piping_design.catalog import CATALOG_VERSION, SIZE_IDS
from domain.engineering.piping_design.results import LineSolution, ValidCombination
from domain.engineering.piping_design.study import StudyResult

from .figures import SERIES, TEXT, TEXT2, _save, _style, configure_fonts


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
              "liquid_min_subcooling_K", "suction_max_velocity_m_s", "reason"]
    with _open(path) as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        for liquid_id in SIZE_IDS:
            for suction_id in SIZE_IDS:
                combo = study.combination(liquid_id, suction_id)
                if isinstance(combo, ValidCombination):
                    writer.writerow([
                        liquid_id, suction_id, "valid", combo.cycle.performance.cop, combo.delta_cop_percent,
                        combo.liquid.dp_total_pa, combo.suction.dp_total_pa, combo.liquid.min_margin_k,
                        combo.suction.max_velocity_m_s, "",
                    ])
                else:
                    cause = combo.cause
                    reason = getattr(cause, "message", None) or getattr(cause, "reason", "")
                    writer.writerow([liquid_id, suction_id, getattr(getattr(cause, "code", None), "value", "invalid"),
                                     "", "", "", "", "", "", reason])
    return path


def write_profile_csv(line: LineSolution, path: Path) -> Path:
    """單一管路的沿程剖面 CSV。

參數：
    line: 全程有效的管路結果。
    path: 輸出檔。

回傳：
    輸出檔路徑。"""
    header = ["position_m", "elevation_m", "section", "pressure_Pa", "enthalpy_J_kg", "temperature_K",
              "saturation_temperature_K", "margin_K", "density_kg_m3", "viscosity_Pa_s", "velocity_m_s", "Re",
              "darcy_f", "dp_straight_cum_Pa", "dp_elbows_cum_Pa", "dp_elevation_cum_Pa"]
    with _open(path) as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        for s in line.profile:
            writer.writerow([s.position_m, s.elevation_m, s.section, s.pressure_pa, s.enthalpy_j_kg, s.temperature_k,
                             s.saturation_temperature_k, s.margin_k, s.density_kg_m3, s.viscosity_pa_s, s.velocity_m_s,
                             s.reynolds, s.darcy_factor, s.dp_straight_cum_pa, s.dp_elbows_cum_pa, s.dp_elevation_cum_pa])
    return path


def result_document(study: StudyResult, liquid_id: str, suction_id: str) -> dict[str, Any]:
    """目前組合的結果 JSON 文件。

參數：
    study: 研究結果。
    liquid_id: 液管管徑 ID。
    suction_id: 吸氣管管徑 ID。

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
        }
        document["states"] = {
            key: {"p_pa": p.pressure_pa, "t_k": p.temperature_k, "h_j_kg": p.enthalpy_j_kg, "s_j_kg_k": p.entropy_j_kg_k,
                  "rho_kg_m3": p.density_kg_m3, "phase": p.phase, "source": p.source}
            for key, p in combo.cycle.states.items()
        }
        for name, line in (("liquid_line", combo.liquid), ("suction_line", combo.suction)):
            document[name] = {
                "inner_diameter_m": line.tube.inner_diameter_m, "dp_total_pa": line.dp_total_pa,
                "dp_friction_pa": line.dp_friction_pa, "dp_elbows_pa": line.dp_elbows_pa,
                "dp_elevation_pa": line.dp_elevation_pa, "min_margin_k": line.min_margin_k,
                "min_margin_position_m": line.min_margin_position_m, "max_velocity_m_s": line.max_velocity_m_s,
            }
    else:
        cause = combo.cause
        document["status"] = "invalid"
        document["invalid"] = {
            "side": combo.side, "code": getattr(getattr(cause, "code", None), "value", "unknown"),
            "message": getattr(cause, "message", None) or getattr(cause, "reason", ""),
        }
    return document


def write_result_json(study: StudyResult, liquid_id: str, suction_id: str, path: Path) -> Path:
    """寫出結果 JSON（標準 JSON，拒絕 NaN）。

參數：
    study: 研究結果。
    liquid_id: 液管管徑 ID。
    suction_id: 吸氣管管徑 ID。
    path: 輸出檔。

回傳：
    輸出檔路徑。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result_document(study, liquid_id, suction_id), ensure_ascii=False, indent=2, allow_nan=False)
                    + "\n", encoding="utf-8", newline="\n")
    return path


def write_profile_png(line: LineSolution, path: Path, title: str) -> Path:
    """沿程壓力與流速圖（兩軸）。

參數：
    line: 管路結果。
    title: 圖標題。
    path: 輸出檔。

回傳：
    輸出檔路徑。"""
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
