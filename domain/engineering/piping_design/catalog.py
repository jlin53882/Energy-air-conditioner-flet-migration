"""ASTM B280 盤管管規（內外徑資料）。

只有「已核對」的列可以交給求解器：``resolve_tube`` 對內徑未核對的列回傳 :class:`DataMissing`，
不會以候選值替代。內徑採 ASTM B280-23 Table 2 軟質盤管標稱值（D_i = D_o − 2t）；
這是研究採用的標稱尺寸，不是所有銅管通用內徑，也不是耐壓或施工核准。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .common import DataMissing

IN_TO_M = 0.0254
CATALOG_VERSION = "astm-b280-23-table2/2"
SOURCE_ID = "ASTM-B280-23-TABLE-2"


@dataclass(frozen=True)
class TubeCatalogEntry:
    """管規表的一列。``inner_diameter_in`` 為 None 表示內徑尚未核對。"""

    size_id: str
    fen: int
    label: str
    nominal_label: str
    outer_diameter_in: float
    inner_diameter_in: float | None
    wall_in: float | None
    verification_status: str
    source_id: str = SOURCE_ID
    notes: str = ""

    @property
    def flow_area_m2(self) -> float | None:
        """流通截面積 A = πD_i²/4（m²）；內徑未核對時為 None。

回傳：
    截面積，單位 m²。"""
        if self.inner_diameter_in is None:
            return None
        return math.pi * (self.inner_diameter_in * IN_TO_M) ** 2 / 4.0

    @property
    def outer_diameter_m(self) -> float:
        """外徑（m）。

回傳：
    外徑，單位 m。"""
        return self.outer_diameter_in * IN_TO_M


@dataclass(frozen=True)
class ResolvedTube:
    """內徑已核對、可交給求解器的管徑。"""

    size_id: str
    fen: int
    label: str
    nominal_label: str
    outer_diameter_m: float
    inner_diameter_m: float
    source_id: str
    catalog_version: str = CATALOG_VERSION

    @property
    def inner_diameter_in(self) -> float:
        """內徑（in），顯示與對照用。

回傳：
    內徑，單位 in。"""
        return self.inner_diameter_m / IN_TO_M


TUBE_CATALOG: tuple[TubeCatalogEntry, ...] = (
    TubeCatalogEntry("acr_1_4", 2, "2 分", "1/4 in", 0.250, 0.190, 0.030, "verified"),
    TubeCatalogEntry("acr_3_8", 3, "3 分", "3/8 in", 0.375, 0.311, 0.032, "verified"),
    TubeCatalogEntry("acr_1_2", 4, "4 分", "1/2 in", 0.500, 0.436, 0.032, "verified"),
    TubeCatalogEntry("acr_5_8", 5, "5 分", "5/8 in", 0.625, 0.555, 0.035, "verified"),
    TubeCatalogEntry(
        "acr_3_4", 6, "6 分", "3/4 in", 0.750, 0.680, 0.035, "verified",
        notes="ASTM B280-23 Table 2 軟質盤管：壁厚 0.035 in，內徑 0.750 − 2×0.035 = 0.680 in；"
              "交叉對照 CDA Copper Tube Handbook Table 14.2e（A 列）。不是硬質直管（壁厚 0.042 in）。",
    ),
)
SIZE_IDS: tuple[str, ...] = tuple(entry.size_id for entry in TUBE_CATALOG)
_BY_ID = {entry.size_id: entry for entry in TUBE_CATALOG}


def catalog_entry(size_id: str) -> TubeCatalogEntry:
    """依管徑 ID 取得管規列。

參數：
    size_id: 穩定管徑 ID（例如 ``acr_1_2``）。

回傳：
    TubeCatalogEntry。

引發：
    KeyError：沒有此管徑時。"""
    try:
        return _BY_ID[size_id]
    except KeyError as error:
        raise KeyError(f"未知的管徑 ID：{size_id}") from error


def resolve_tube(entry: TubeCatalogEntry) -> ResolvedTube | DataMissing:
    """把管規列轉成可求解的管徑；內徑未核對時回傳資料不足。

參數：
    entry: 管規列。

回傳：
    ResolvedTube，或 DataMissing（內徑未核對）。"""
    if entry.inner_diameter_in is None or entry.verification_status != "verified":
        return DataMissing(
            subject=entry.size_id,
            missing_fields=("inner_diameter",),
            source_id=entry.source_id,
            reason=f"{entry.label}（{entry.nominal_label}）內徑待核對，無法計算。",
            notes=entry.notes,
        )
    return ResolvedTube(
        size_id=entry.size_id,
        fen=entry.fen,
        label=entry.label,
        nominal_label=entry.nominal_label,
        outer_diameter_m=entry.outer_diameter_m,
        inner_diameter_m=entry.inner_diameter_in * IN_TO_M,
        source_id=entry.source_id,
    )


def resolve_size(size_id: str) -> ResolvedTube | DataMissing:
    """以管徑 ID 解析管規。

參數：
    size_id: 穩定管徑 ID。

回傳：
    ResolvedTube 或 DataMissing。"""
    return resolve_tube(catalog_entry(size_id))
