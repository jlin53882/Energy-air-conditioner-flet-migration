"""管路設計共用常數、列舉與「資料不足」型別。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

GRAVITY = 9.80665
"""重力加速度（m/s²），與既有 ``domain.engineering.piping`` 一致。"""

ENTHALPY_TOLERANCE_J_KG = 1.0
"""飽和邊界的數值判定帶（J/kg）；只是數值容差，不是工程安全過冷度。"""

LIQUID_ROLE = "liquid"
SUCTION_ROLE = "suction"
HEATING_LIQUID_ROLE = "heating_liquid"
"""暖房的細管：過冷液由室內機流回室外機。"""
HOT_GAS_ROLE = "hot_gas"
"""暖房的粗管：高壓排氣由室外機流向室內機。"""
LIQUID_ROLES = (LIQUID_ROLE, HEATING_LIQUID_ROLE)
"""管內必須全程過冷的管別。"""
OUTWARD_ROLES = (LIQUID_ROLE, HOT_GAS_ROLE)
"""由室外機流向室內機的管別；其餘反向。"""


class IndoorPosition(StrEnum):
    """室內機相對室外機的位置。"""

    ABOVE = "above"
    BELOW = "below"


class Metering(StrEnum):
    """冷房時膨脹閥的位置，決定細管內是兩相（室外）或過冷液（室內）。"""

    INDOOR = "indoor"
    OUTDOOR = "outdoor"


class FailureCode(StrEnum):
    """沿程推進與循環組裝的失敗或邊界原因。"""

    LIQUID_FLASH = "liquid_flash"
    SATURATION_LIMIT = "saturation_limit"
    SUCTION_NOT_VAPOR = "suction_not_vapor"
    NONPOSITIVE_PRESSURE = "nonpositive_pressure"
    INVALID_EXPANSION_PRESSURE = "invalid_expansion_pressure"
    CHOKED_FLOW = "choked_flow"
    PROPERTY_OUT_OF_RANGE = "property_out_of_range"
    NUMERICAL_FAILURE = "numerical_failure"
    DATA_MISSING = "data_missing"


class PipingDesignInputError(ValueError):
    """研究輸入不合理（欄位提示用，不會進入計算）。"""


@dataclass(frozen=True)
class DataMissing:
    """資料不足：缺少必要欄位，禁止以假值或候選值繼續計算。

    ``subject`` 是缺資料的對象（例如管徑 ID），``missing_fields`` 列出缺的欄位，
    ``source_id`` 指向資料來源，``notes`` 說明待核對事項。
    """

    subject: str
    missing_fields: tuple[str, ...]
    source_id: str
    reason: str
    notes: str = ""

    @property
    def code(self) -> FailureCode:
        """對應的失敗代碼。

回傳：
    FailureCode.DATA_MISSING。"""
        return FailureCode.DATA_MISSING


class StudyCancelled(Exception):
    """使用者取消研究；已完成的管路結果保留，未計算的組合不得標成有效或失敗。"""
