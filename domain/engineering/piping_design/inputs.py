"""研究輸入（物理條件）與管徑選擇。所有數值為 canonical SI。"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from .common import IndoorPosition, Metering, PipingDesignInputError

DEFAULT_THRESHOLDS_M_S = (6.0, 7.62, 8.0)
PRIMARY_THRESHOLD_M_S = 7.62
HORIZONTAL_REFERENCE_M_S = (3.5, 20.0)


@dataclass(frozen=True)
class StudyConditions:
    """研究的物理條件；改變任一欄位都會使結果失效。

    ``vertical_length_m`` 與 ``total_length_m`` 為權威資料，垂直比例是衍生值。
    ``indoor_position`` 決定淨高差 Z = z_室內機 − z_室外機 的正負。
    """

    fluid: str = "R32"
    capacity_w: float = 5000.0
    evaporating_temperature_k: float = 280.15
    condensing_temperature_k: float = 318.15
    superheat_k: float = 5.0
    subcooling_k: float = 5.0
    isentropic_efficiency: float = 1.0
    total_length_m: float = 15.0
    vertical_length_m: float = 5.0
    indoor_position: IndoorPosition = IndoorPosition.ABOVE
    segments: int = 200
    roughness_m: float = 1.5e-6
    elbows_per_line: int = 4
    elbow_le_over_d: float = 30.0
    reference_state: str = "DEF"
    oil_thresholds_m_s: tuple[float, ...] = DEFAULT_THRESHOLDS_M_S
    metering: Metering = Metering.INDOOR
    """膨脹閥位置。預設室內，讓沒有此欄位的舊案例維持原本的算法；新案例由組合根設為室外。"""

    @property
    def horizontal_length_m(self) -> float:
        """水平段實際長度。

回傳：
    總長減垂直長度，單位 m。"""
        return self.total_length_m - self.vertical_length_m

    @property
    def vertical_ratio(self) -> float:
        """垂直比例（衍生值，0–1）。

回傳：
    垂直長度／總長。"""
        return self.vertical_length_m / self.total_length_m

    @property
    def net_height_m(self) -> float:
        """淨高差 Z = z_室內機 − z_室外機（室內機在上為正）。

回傳：
    淨高差，單位 m。"""
        if self.vertical_length_m <= 0:
            return 0.0
        return self.vertical_length_m if self.indoor_position == IndoorPosition.ABOVE else -self.vertical_length_m

    def validate(self) -> None:
        """檢查輸入的物理合理性；臨界溫度等物性邊界由求解時的物性服務判定。

回傳：
    無。

引發：
    PipingDesignInputError：任何欄位不合理時（訊息可直接顯示於欄位）。"""
        numbers = {
            "Qe": self.capacity_w, "Te": self.evaporating_temperature_k, "Tc": self.condensing_temperature_k,
            "SH₈": self.superheat_k, "SC₄": self.subcooling_k, "ηis": self.isentropic_efficiency,
            "L": self.total_length_m, "垂直長度": self.vertical_length_m, "粗糙度": self.roughness_m,
            "Le/D": self.elbow_le_over_d,
        }
        for name, value in numbers.items():
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                raise PipingDesignInputError(f"{name} 請輸入數值")
        if not self.fluid.strip():
            raise PipingDesignInputError("請輸入冷媒名稱")
        if self.capacity_w <= 0:
            raise PipingDesignInputError("Qe 必須大於 0")
        if self.evaporating_temperature_k <= 0 or self.condensing_temperature_k <= 0:
            raise PipingDesignInputError("Te、Tc 必須是有效的絕對溫度")
        if self.evaporating_temperature_k >= self.condensing_temperature_k:
            raise PipingDesignInputError("Te 必須低於 Tc")
        if self.superheat_k < 0:
            raise PipingDesignInputError("SH₈ 不可為負")
        if self.subcooling_k < 0:
            raise PipingDesignInputError("SC₄ 不可為負（0 表示飽和液，視為飽和邊界）")
        if not 0 < self.isentropic_efficiency <= 1:
            raise PipingDesignInputError("ηis 必須介於 0（不含）與 1 之間")
        if self.total_length_m <= 0:
            raise PipingDesignInputError(
                "管長需大於 0。無管路參考請到「案例與報告」選用（管長、等效長度、高差三項皆為 0）"
            )
        if not 0 <= self.vertical_length_m <= self.total_length_m:
            raise PipingDesignInputError("垂直長度必須介於 0 與總長之間")
        if self.roughness_m < 0 or self.elbow_le_over_d < 0 or self.elbows_per_line < 0:
            raise PipingDesignInputError("粗糙度、彎頭數與 Le/D 不可為負")
        if not isinstance(self.segments, int) or self.segments < 2:
            raise PipingDesignInputError("分段數必須是 2 以上的整數")
        if not self.oil_thresholds_m_s or any(v <= 0 for v in self.oil_thresholds_m_s):
            raise PipingDesignInputError("回油門檻必須是正數")

    def to_dict(self) -> dict[str, object]:
        """可序列化（JSON）的欄位字典。

回傳：
    dict；列舉轉為字串、元組轉為清單。"""
        data = asdict(self)
        data["indoor_position"] = self.indoor_position.value
        data["oil_thresholds_m_s"] = list(self.oil_thresholds_m_s)
        data["metering"] = self.metering.value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> StudyConditions:
        """由 :meth:`to_dict` 的字典還原。

參數：
    data: 欄位字典。

回傳：
    StudyConditions。"""
        values = dict(data)
        values["indoor_position"] = IndoorPosition(values["indoor_position"])
        values["oil_thresholds_m_s"] = tuple(values["oil_thresholds_m_s"])
        values["metering"] = Metering(values.get("metering", Metering.INDOOR))
        return cls(**values)


@dataclass(frozen=True)
class PipeSelection:
    """目前案例的兩管管徑（穩定管徑 ID）。"""

    liquid_size_id: str = "acr_1_4"
    suction_size_id: str = "acr_1_2"
