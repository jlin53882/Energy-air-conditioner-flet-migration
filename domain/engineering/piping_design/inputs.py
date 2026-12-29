"""研究輸入（物理條件）與管徑選擇。所有數值為 canonical SI。"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace

from .common import IndoorPosition, Metering, PipingDesignInputError

DEFAULT_THRESHOLDS_M_S = (6.0, 7.62, 8.0)
PRIMARY_THRESHOLD_M_S = 7.62
HORIZONTAL_REFERENCE_M_S = (3.5, 20.0)


MAX_ROUTE_SEGMENTS = 20
DEFAULT_ELBOWS = 4


@dataclass(frozen=True)
class RouteSegment:
    """配管路徑的一段（由室外機往室內機；細管與粗管走同一條路徑）。"""

    length_m: float
    dz_m: float = 0.0
    """本段高差，往室內機方向向上為正。"""
    elbows: float = 0
    """本段彎頭數，損失用共同的 Le/D 計算。"""
    loss_k: float = 0.0
    """本段其他零件（閥、接頭）的局部損失係數合計 ΣK，以管內動壓計。"""


@dataclass(frozen=True)
class HeatingDuty:
    """暖房工況；配管、冷媒與等熵效率和冷房共用。室內機是冷凝器，節流在室外機。"""

    capacity_w: float = 6000.0
    """暖房能力 Qh：指定值，不是機器在某外氣溫度下能給的熱量。"""
    evaporating_temperature_k: float = 275.15
    """室外側蒸發溫度（混合冷媒為露點）。"""
    condensing_temperature_k: float = 318.15
    """室內側冷凝溫度（混合冷媒為泡點）。"""
    superheat_k: float = 5.0
    subcooling_k: float = 5.0

    def validate(self) -> None:
        """檢查輸入合理性；訊息以「暖房」開頭，供欄位提示。

引發：
    PipingDesignInputError：任何欄位不合理時。"""
        numbers = {"Qh": self.capacity_w, "Te": self.evaporating_temperature_k, "Tc": self.condensing_temperature_k,
                   "SH": self.superheat_k, "SC": self.subcooling_k}
        for name, value in numbers.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise PipingDesignInputError(f"暖房 {name} 請輸入數值")
        if self.capacity_w <= 0:
            raise PipingDesignInputError("暖房 Qh 必須大於 0")
        if self.evaporating_temperature_k <= 0 or self.evaporating_temperature_k >= self.condensing_temperature_k:
            raise PipingDesignInputError("暖房 Te 必須是有效溫度且低於 Tc")
        if self.superheat_k < 0:
            raise PipingDesignInputError("暖房 SH 不可為負")
        if self.subcooling_k < 0:
            raise PipingDesignInputError("暖房 SC 不可為負")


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
    route: tuple[RouteSegment, ...] = ()
    """多段路徑；空的表示「一段水平加一段垂直」。有值時總長、高差、彎頭數與室內機位置都由它推得（見 ``with_route``）。"""
    heating: HeatingDuty | None = None
    """暖房工況；None 表示冷專機或沒有此欄位的舊案例，只計算冷房。"""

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
        if self.route:
            return math.fsum(s.dz_m for s in self.route)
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
        if self.route:
            self._validate_route()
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
        if self.heating is not None:
            if self.metering != Metering.OUTDOOR:
                raise PipingDesignInputError("暖房只支援膨脹閥在室外機")
            self.heating.validate()

    def _validate_route(self) -> None:
        if len(self.route) > MAX_ROUTE_SEGMENTS:
            raise PipingDesignInputError(f"管路最多 {MAX_ROUTE_SEGMENTS} 段")
        if isinstance(self.segments, int) and self.segments < len(self.route):
            raise PipingDesignInputError("計算分段數不可少於管路段數")
        for number, part in enumerate(self.route, 1):
            for value in (part.length_m, part.dz_m, part.elbows, part.loss_k):
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise PipingDesignInputError(f"第 {number} 段請輸入數值")
            if part.length_m <= 0:
                raise PipingDesignInputError(f"第 {number} 段長度必須大於 0")
            if abs(part.dz_m) > part.length_m * (1 + 1e-9):
                raise PipingDesignInputError(f"第 {number} 段高差不可超過該段長度")
            if part.elbows < 0 or part.loss_k < 0:
                raise PipingDesignInputError(f"第 {number} 段彎頭數與 ΣK 不可為負")
        derived = with_route(self, self.route)
        same = (math.isclose(derived.total_length_m, self.total_length_m, rel_tol=1e-9)
                and math.isclose(derived.vertical_length_m, self.vertical_length_m, rel_tol=1e-9, abs_tol=1e-9)
                and derived.elbows_per_line == self.elbows_per_line and derived.indoor_position == self.indoor_position)
        if not same:
            raise PipingDesignInputError("管路各段與總長、垂直長度、彎頭數或室內機位置不一致")

    def to_dict(self) -> dict[str, object]:
        """可序列化（JSON）的欄位字典。

回傳：
    dict；列舉轉為字串、元組轉為清單。"""
        data = asdict(self)
        data["indoor_position"] = self.indoor_position.value
        data["oil_thresholds_m_s"] = list(self.oil_thresholds_m_s)
        data["metering"] = self.metering.value
        data["route"] = [asdict(part) for part in self.route]
        if self.heating is None:
            del data["heating"]  # 冷專案例的內容與指紋不因新增暖房而改變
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
        values["route"] = tuple(RouteSegment(**part) for part in values.get("route", ()))
        duty = values.get("heating")
        values["heating"] = None if duty is None else HeatingDuty(**duty)
        return cls(**values)


def with_route(conditions: StudyConditions, route: tuple[RouteSegment, ...]) -> StudyConditions:
    """套用多段路徑，並同步總長、垂直長度（各段高差絕對值合計）、彎頭數與室內機位置。

參數：
    conditions: 其餘條件。
    route: 由室外機往室內機的各段；空的表示改回一段水平加一段垂直（彎頭數回到預設）。

回傳：
    新的條件（尚未檢查合理性）。"""
    if not route:
        return replace(conditions, route=(), elbows_per_line=DEFAULT_ELBOWS) if conditions.route else conditions
    return replace(
        conditions, route=route, total_length_m=math.fsum(s.length_m for s in route),
        vertical_length_m=math.fsum(abs(s.dz_m) for s in route), elbows_per_line=math.fsum(s.elbows for s in route),
        indoor_position=IndoorPosition.ABOVE if math.fsum(s.dz_m for s in route) >= 0 else IndoorPosition.BELOW,
    )


@dataclass(frozen=True)
class PipeSelection:
    """目前案例的兩管管徑（穩定管徑 ID）。"""

    liquid_size_id: str = "acr_1_4"
    suction_size_id: str = "acr_1_2"
