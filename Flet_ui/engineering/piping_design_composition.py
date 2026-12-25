"""冷凍循環與冷媒管路設計的組合根：建立研究、案例儲存、匯出與驗算服務。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]


def build_piping_design(store: Any, output_root: Path | None = None) -> tuple[Any, Any]:
    """建立研究工作階段與應用服務。

參數：
    store: JSON 文件儲存（存檔／載入案例用）。
    output_root: 匯出根目錄（預設 outputs/piping_design）。

回傳：
    (PipingDesignSession, PipingServices)。"""
    from CoolProp.CoolProp import PropsSI

    from .formula_service import formula_service

    from application.engineering.piping_design.cases import CaseStore
    from application.engineering.piping_design.services import PipingServices, Writers
    from application.engineering.piping_design.session import PipingDesignSession
    from domain.engineering.piping_design.common import Metering
    from domain.engineering.piping_design.inputs import HeatingDuty
    from domain.thermodynamics.state_service import ThermodynamicStateService
    from domain.units.converter import CanonicalUnitConverter
    from infrastructure.engineering_reports import piping_charts as charts
    from infrastructure.engineering_reports import piping_design as exports
    from infrastructure.engineering_reports.piping_thermo_chart import render_thermo_diagram

    provider = ThermodynamicStateService(CanonicalUnitConverter())
    writers = Writers(exports.write_matrix_csv, exports.write_profile_csv, exports.write_result_json, exports.write_profile_png,
                      charts.render_chart, charts.render_sections, exports.write_sweep_csv,
                      render_thermo_diagram, exports.write_table_csv)
    services = PipingServices(provider, PropsSI, CaseStore(store), writers, output_root or REPO_ROOT / "outputs" / "piping_design",
                             formula_service())
    session = PipingDesignSession(provider)
    session.with_conditions(metering=Metering.OUTDOOR, heating=HeatingDuty())  # 家用分離式：膨脹閥多在室外機，新案例預設冷暖機
    return session, services
