"""吸氣管回油評估：只在吸氣上升段（室內機在下）適用。

- 上升段：ṁ_min = max_i(ρ_i · A · V_min)，取上升段各取樣點；除以研究質量流率 ṁ_study 得需求比例。
  門檻：主 7.62 m/s（Kaisai R32 手冊）、敏感度 6.0（ASHRAE 2026 Table 3）與 8.0 m/s（Danfoss VZF）。
- 水平段：只列 3.5–20 m/s 一般參考範圍（不篩選）。下降段：只報流速。
- 無上升段時為「不適用」（不是 0，也不是通過）。門檻是研究判定依據，不代表實機回油合規。
"""

from __future__ import annotations

import math

from .geometry import HORIZONTAL, VERTICAL
from .inputs import StudyConditions
from .results import (
    LineSolution, OilReturnAssessment, ProfileSample, SectionVelocity, ThresholdAssessment,
)


def _section_velocity(samples: list[ProfileSample], section: str, length_m: float) -> SectionVelocity | None:
    """某區段的流速統計。

參數：
    samples: 該區段的取樣點。
    section: 區段名稱。
    length_m: 區段長度。

回傳：
    SectionVelocity；沒有取樣點時為 None。"""
    if not samples or length_m <= 0:
        return None
    values = [s.velocity_m_s for s in samples]
    return SectionVelocity(section, min(values), max(values), length_m)


def assess_oil_return(solution: LineSolution, conditions: StudyConditions) -> OilReturnAssessment:
    """評估吸氣管回油條件。

參數：
    solution: 全程有效的吸氣管結果。
    conditions: 研究條件（含門檻與幾何）。

回傳：
    OilReturnAssessment。"""
    area = math.pi * solution.tube.inner_diameter_m**2 / 4.0
    vertical = [s for s in solution.profile if s.section == VERTICAL]
    horizontal = [s for s in solution.profile if s.section == HORIZONTAL]
    riser = conditions.vertical_length_m > 0 and conditions.net_height_m < 0
    horizontal_velocity = _section_velocity(horizontal, HORIZONTAL, conditions.horizontal_length_m)
    if not riser:
        descending = (
            _section_velocity(vertical, VERTICAL, conditions.vertical_length_m)
            if conditions.vertical_length_m > 0 else None
        )
        reason = "不適用：無吸氣上升段" if conditions.vertical_length_m <= 0 else "不適用：吸氣管垂直段為下降"
        return OilReturnAssessment(False, reason, 0.0, None, (), horizontal_velocity, descending)
    thresholds: list[ThresholdAssessment] = []
    for v_min in conditions.oil_thresholds_m_s:
        minimum_flow = max(s.density_kg_m3 * area * v_min for s in vertical)
        ratio = minimum_flow / solution.mass_flow_kg_s
        thresholds.append(ThresholdAssessment(v_min, ratio <= 1.0, minimum_flow, ratio))
    return OilReturnAssessment(
        True, "適用：吸氣管有上升段", conditions.vertical_length_m, min(s.velocity_m_s for s in vertical),
        tuple(thresholds), horizontal_velocity, None,
    )
