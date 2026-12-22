"""單程管路的幾何：水平段、單調垂直段、小段切分、彎頭分配與高程。

座標：沿流向位置遞增，向上為正。液管 室外機→水平→垂直→室內機；吸氣管 室內機→垂直→水平→室外機。
室外機高程為 0，室內機高程為淨高差 Z。
"""

from __future__ import annotations

from dataclasses import dataclass

from .common import LIQUID_ROLE, SUCTION_ROLE
from .inputs import StudyConditions

HORIZONTAL = "horizontal"
VERTICAL = "vertical"


@dataclass(frozen=True)
class SubSegment:
    """一個計算小段。``elbows`` 是依實際長度比例分配到本段的彎頭數（可為小數）。"""

    index: int
    section: str
    start_m: float
    length_m: float
    elevation_in_m: float
    elevation_out_m: float
    elbows: float

    @property
    def dz_m(self) -> float:
        """本段淨高差（出口 − 入口）。

回傳：
    高差，單位 m。"""
        return self.elevation_out_m - self.elevation_in_m

    @property
    def end_m(self) -> float:
        """本段終點沿程位置。

回傳：
    位置，單位 m。"""
        return self.start_m + self.length_m

    def scaled(self, fraction: float) -> SubSegment:
        """取本段開頭的一部分（事件定位與步長細分用）。

參數：
    fraction: 0–1 的長度比例。

回傳：
    縮短後的小段（彎頭與高差同比例縮放）。"""
        return SubSegment(
            self.index, self.section, self.start_m, self.length_m * fraction, self.elevation_in_m,
            self.elevation_in_m + self.dz_m * fraction, self.elbows * fraction,
        )

    def split(self) -> tuple[SubSegment, SubSegment]:
        """對半切成兩段（步長細分用）。

回傳：
    (前半, 後半)。"""
        half = self.length_m / 2
        mid_z = (self.elevation_in_m + self.elevation_out_m) / 2
        first = SubSegment(self.index, self.section, self.start_m, half, self.elevation_in_m, mid_z, self.elbows / 2)
        second = SubSegment(self.index, self.section, self.start_m + half, half, mid_z, self.elevation_out_m,
                            self.elbows / 2)
        return first, second


def section_segment_counts(conditions: StudyConditions) -> tuple[int, int]:
    """把總小段數 N 分給水平段與垂直段。

規則：N_V = round(N·r)，N_H = N − N_V；有長度的區段至少 1 段、零長度區段 0 段。

參數：
    conditions: 研究條件。

回傳：
    (水平小段數, 垂直小段數)。"""
    n = conditions.segments
    has_h = conditions.horizontal_length_m > 1e-12
    has_v = conditions.vertical_length_m > 1e-12
    if not has_v:
        return n, 0
    if not has_h:
        return 0, n
    n_v = min(max(round(n * conditions.vertical_ratio), 1), n - 1)
    return n - n_v, n_v


def build_subsegments(role: str, conditions: StudyConditions) -> tuple[SubSegment, ...]:
    """建立某一管路的所有計算小段。

參數：
    role: ``liquid`` 或 ``suction``。
    conditions: 研究條件。

回傳：
    依流向排列的小段；彎頭數總和等於 ``elbows_per_line``。"""
    n_h, n_v = section_segment_counts(conditions)
    z_net = conditions.net_height_m
    total = conditions.total_length_m
    if role == LIQUID_ROLE:
        z_start, z_end = 0.0, z_net
        order = ((HORIZONTAL, n_h, conditions.horizontal_length_m, 0.0), (VERTICAL, n_v, conditions.vertical_length_m, z_net))
    elif role == SUCTION_ROLE:
        z_start, z_end = z_net, 0.0
        order = ((VERTICAL, n_v, conditions.vertical_length_m, -z_net), (HORIZONTAL, n_h, conditions.horizontal_length_m, 0.0))
    else:
        raise ValueError(f"未知的管別：{role}")
    segments: list[SubSegment] = []
    position = 0.0
    elevation = z_start
    index = 0
    for section, count, length, rise in order:
        if count == 0:
            continue
        step = length / count
        dz = rise / count
        for _ in range(count):
            segments.append(SubSegment(
                index, section, position, step, elevation, elevation + dz,
                conditions.elbows_per_line * step / total,
            ))
            position += step
            elevation += dz
            index += 1
    if segments:
        segments[-1] = SubSegment(
            segments[-1].index, segments[-1].section, segments[-1].start_m, segments[-1].length_m,
            segments[-1].elevation_in_m, z_end, segments[-1].elbows,
        )
    return tuple(segments)
