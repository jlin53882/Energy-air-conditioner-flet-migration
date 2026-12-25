"""單程管路的幾何（兩段式或多段路徑）：水平段、單調垂直段、小段切分、彎頭分配與高程。

座標：沿流向位置遞增，向上為正。冷房液管與暖房熱氣管 室外機→水平→垂直→室內機；吸氣管與暖房液管 室內機→垂直→水平→室外機。
室外機高程為 0，室內機高程為淨高差 Z。
"""

from __future__ import annotations

from dataclasses import dataclass

from .common import HEATING_LIQUID_ROLE, OUTWARD_ROLES, SUCTION_ROLE
from .inputs import RouteSegment, StudyConditions

_INWARD_ROLES = (SUCTION_ROLE, HEATING_LIQUID_ROLE)
HORIZONTAL = "horizontal"
VERTICAL = "vertical"
RISER = "riser"
DROP = "drop"
"""多段路徑依流向分成水平、上升與下降段；兩段式沿用 ``vertical``。"""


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
    loss_k: float = 0.0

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
            self.loss_k * fraction,
        )

    def split(self) -> tuple[SubSegment, SubSegment]:
        """對半切成兩段（步長細分用）。

回傳：
    (前半, 後半)。"""
        half = self.length_m / 2
        mid_z = (self.elevation_in_m + self.elevation_out_m) / 2
        first = SubSegment(self.index, self.section, self.start_m, half, self.elevation_in_m, mid_z, self.elbows / 2,
                           self.loss_k / 2)
        second = SubSegment(self.index, self.section, self.start_m + half, half, mid_z, self.elevation_out_m,
                            self.elbows / 2, self.loss_k / 2)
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


def _route_counts(route: tuple[RouteSegment, ...], segments: int) -> list[int]:
    """依長度把小段數分給各段：每段至少 1 個，合計等於 ``segments``（最大餘數法）。"""
    total = sum(part.length_m for part in route)
    spare = segments - len(route)
    shares = [spare * part.length_m / total for part in route]
    counts = [1 + int(share) for share in shares]
    order = sorted(range(len(route)), key=lambda i: int(shares[i]) - shares[i])
    for i in order[:segments - sum(counts)]:
        counts[i] += 1
    return counts


def _route_subsegments(role: str, conditions: StudyConditions) -> tuple[SubSegment, ...]:
    """多段路徑：往室內的管別照路徑順序，往室外的反向（高差變號）。"""
    if role not in (*OUTWARD_ROLES, *_INWARD_ROLES):
        raise ValueError(f"未知的管別：{role}")
    parts = list(zip(conditions.route, _route_counts(conditions.route, conditions.segments), strict=True))
    sign, elevation = 1.0, 0.0
    if role in _INWARD_ROLES:
        parts.reverse()
        sign, elevation = -1.0, conditions.net_height_m
    result: list[SubSegment] = []
    position = 0.0
    for part, count in parts:
        rise = sign * part.dz_m
        section = HORIZONTAL if rise == 0 else RISER if rise > 0 else DROP
        for i in range(count):
            result.append(SubSegment(
                len(result), section, position + part.length_m * i / count, part.length_m / count,
                elevation + rise * i / count, elevation + rise * (i + 1) / count, part.elbows / count, part.loss_k / count,
            ))
        position += part.length_m
        elevation += rise
    return tuple(result)


def build_subsegments(role: str, conditions: StudyConditions) -> tuple[SubSegment, ...]:
    """建立某一管路的所有計算小段。

參數：
    role: 管別（見 ``common`` 的四種）。
    conditions: 研究條件。

回傳：
    依流向排列的小段；彎頭數總和等於 ``elbows_per_line``。"""
    if conditions.route:
        return _route_subsegments(role, conditions)
    n_h, n_v = section_segment_counts(conditions)
    z_net = conditions.net_height_m
    total = conditions.total_length_m
    if role in OUTWARD_ROLES:
        z_start, z_end = 0.0, z_net
        order = ((HORIZONTAL, n_h, conditions.horizontal_length_m, 0.0), (VERTICAL, n_v, conditions.vertical_length_m, z_net))
    elif role in _INWARD_ROLES:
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
