"""輸入表單：把使用者在目前顯示單位下輸入的文字，轉成 :class:`StudyConditions`（或逐欄錯誤）。

SI／IP 只是輸入與顯示的單位；內部一律 SI。解析失敗時回傳逐欄訊息，不丟出例外，也不修改目前條件。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any

from domain.engineering.piping_design.common import IndoorPosition, PipingDesignInputError
from domain.engineering.piping_design.inputs import RouteSegment, StudyConditions, with_route
from domain.units import engineering_units as eu

from .plain import plain_number
from .presentation import UnitSystem


@dataclass(frozen=True)
class FieldSpec:
    """一個輸入欄位：鍵、標籤與兩種單位的標示。"""

    key: str
    label: str
    unit_si: str
    unit_ip: str
    hint: str = ""


FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("capacity", "冷凍能力 Qe", "kW", "BTU/h"),
    FieldSpec("te", "蒸發溫度 Te", "°C", "°F"),
    FieldSpec("tc", "冷凝溫度 Tc", "°C", "°F", "Tc 須低於冷媒臨界溫度"),
    FieldSpec("sh", "蒸發器出口過熱度 SH₈", "K", "°F(Δ)"),
    FieldSpec("sc", "冷凝器出口過冷度 SC₄", "K", "°F(Δ)"),
    FieldSpec("length", "單程總長 L", "m", "ft"),
    FieldSpec("vertical", "垂直段長度", "m", "ft", "垂直比例由垂直長度與總長推得"),
)


def unit_of(spec: FieldSpec, system: UnitSystem) -> str:
    """欄位的單位標示。

參數：
    spec: 欄位。
    system: 單位系統。

回傳：
    單位字串。"""
    return spec.unit_ip if system == UnitSystem.IP else spec.unit_si


def _to_display(key: str, c: StudyConditions, ip: bool) -> float:
    if key == "capacity":
        return eu.w_to_btu_h(c.capacity_w) if ip else c.capacity_w / 1000.0
    if key == "te":
        return eu.kelvin_to_fahrenheit(c.evaporating_temperature_k) if ip else eu.kelvin_to_celsius(c.evaporating_temperature_k)
    if key == "tc":
        return eu.kelvin_to_fahrenheit(c.condensing_temperature_k) if ip else eu.kelvin_to_celsius(c.condensing_temperature_k)
    if key == "sh":
        return eu.delta_k_to_delta_f(c.superheat_k) if ip else c.superheat_k
    if key == "sc":
        return eu.delta_k_to_delta_f(c.subcooling_k) if ip else c.subcooling_k
    if key == "length":
        return eu.m_to_ft(c.total_length_m) if ip else c.total_length_m
    return eu.m_to_ft(c.vertical_length_m) if ip else c.vertical_length_m


def _from_display(key: str, value: float, ip: bool) -> float:
    if key == "capacity":
        return value * eu.W_PER_BTU_H if ip else value * 1000.0
    if key == "te" or key == "tc":
        return eu.fahrenheit_to_kelvin(value) if ip else eu.celsius_to_kelvin(value)
    if key in ("sh", "sc"):
        return eu.delta_f_to_delta_k(value) if ip else value
    return eu.ft_to_m(value) if ip else value


def to_form(conditions: StudyConditions, system: UnitSystem) -> dict[str, str]:
    """條件 → 表單文字（目前單位）。

參數：
    conditions: 條件。
    system: 單位系統。

回傳：
    欄位鍵 → 文字。"""
    ip = system == UnitSystem.IP
    return {spec.key: plain_number(_to_display(spec.key, conditions, ip)) for spec in FIELDS}


def _base_si(key: str, c: StudyConditions) -> float:
    return {"capacity": c.capacity_w, "te": c.evaporating_temperature_k, "tc": c.condensing_temperature_k,
            "sh": c.superheat_k, "sc": c.subcooling_k, "length": c.total_length_m, "vertical": c.vertical_length_m}[key]


def parse_form(values: dict[str, str], system: UnitSystem, base: StudyConditions, position: IndoorPosition,
               dirty: frozenset[str] | None = None, route: tuple[RouteSegment, ...] = ()) -> tuple[StudyConditions | None, dict[str, str]]:
    """表單文字 → 條件；有任何錯誤時回傳 (None, 逐欄錯誤)。

參數：
    values: 欄位鍵 → 使用者輸入文字。
    system: 目前單位系統。
    base: 其餘欄位（粗糙度、分段數…）沿用的條件。
    position: 室內機位置。
    dirty: 使用者實際編輯過的欄位；其餘欄位直接沿用 ``base`` 的 SI 值（避免 IP 顯示取捨造成數值漂移、
        讓結果無端過期）。None 表示全部欄位都解析。
    route: 多段路徑；有值時取代總長、垂直長度與室內機位置。

回傳：
    (條件或 None, 欄位錯誤)。"""
    ip = system == UnitSystem.IP
    errors: dict[str, str] = {}
    numbers: dict[str, float] = {}
    for spec in FIELDS:
        if (dirty is not None and spec.key not in dirty) or (route and spec.key in ("length", "vertical")):
            numbers[spec.key] = _base_si(spec.key, base)
            continue
        raw = values.get(spec.key, "").strip()
        try:
            number = float(raw)
        except ValueError:
            errors[spec.key] = "請輸入數值"
            continue
        if not math.isfinite(number):
            errors[spec.key] = "請輸入有限的數值"
            continue
        numbers[spec.key] = _from_display(spec.key, number, ip)
    if errors:
        return None, errors
    candidate = replace(
        with_route(base, ()), capacity_w=numbers["capacity"], evaporating_temperature_k=numbers["te"],
        condensing_temperature_k=numbers["tc"], superheat_k=numbers["sh"], subcooling_k=numbers["sc"],
        total_length_m=numbers["length"], vertical_length_m=numbers["vertical"], indoor_position=position,
    )
    try:
        candidate = with_route(candidate, route)
        candidate.validate()
    except PipingDesignInputError as error:
        message = str(error)
        key = next((k for k, hints in _ERROR_FIELDS.items() if any(h in message for h in hints)), "capacity")
        return None, {key: message}
    return candidate, {}


_ERROR_FIELDS = {
    "route": ("段",),
    "capacity": ("Qe",), "te": ("Te",), "tc": ("Tc",), "sh": ("SH",), "sc": ("SC",),
    "vertical": ("垂直",), "length": ("管長", "總長"),
}


def convert_value(key: str, text: str, old: UnitSystem, new: UnitSystem) -> str | None:
    """把一個草稿欄位的文字由舊單位換成新單位（不經任何物性查詢）。

參數：
    key: 欄位鍵。
    text: 使用者輸入文字。
    old: 舊單位系統。
    new: 新單位系統。

回傳：
    新單位的文字；文字不是有限數值時為 None（呼叫端保留原文字，不誤轉）。"""
    try:
        number = float(text)
    except ValueError:
        return None
    if not math.isfinite(number):
        return None
    si = _from_display(key, number, old == UnitSystem.IP)
    return plain_number(_display_of_si(key, si, new == UnitSystem.IP), 6)


def _display_of_si(key: str, si_value: float, ip: bool) -> float:
    if key == "capacity":
        return eu.w_to_btu_h(si_value) if ip else si_value / 1000.0
    if key in ("te", "tc"):
        return eu.kelvin_to_fahrenheit(si_value) if ip else eu.kelvin_to_celsius(si_value)
    if key in ("sh", "sc"):
        return eu.delta_k_to_delta_f(si_value) if ip else si_value
    return eu.m_to_ft(si_value) if ip else si_value


ROUTE_COLUMNS = (("length", "長度"), ("dz", "高差（往室內向上為正）"), ("elbows", "彎頭數"), ("loss_k", "其他零件 ΣK"))


def _route_row(part: RouteSegment, ip: bool) -> dict[str, Any]:
    """一段的可編輯文字；``si`` 記住顯示文字對應的原值，沒改過的格子提交時用原值，不受顯示位數影響。"""
    values = {"length": part.length_m, "dz": part.dz_m, "elbows": part.elbows, "loss_k": part.loss_k}
    row: dict[str, Any] = {key: plain_number(_display_of_si("length", v, ip) if key in ("length", "dz") else v, 6)
                           for key, v in values.items()}
    row["si"] = {key: (row[key], v) for key, v in values.items()}
    return row


def route_rows(conditions: StudyConditions, system: UnitSystem) -> list[dict[str, Any]]:
    """把目前路徑轉成可編輯的列；兩段式展開成水平段與垂直段（彎頭依長度比例分配，取整數）。"""
    parts = conditions.route
    if not parts:
        total, vertical = conditions.total_length_m, conditions.vertical_length_m
        lengths = [(v, dz) for v, dz in ((total - vertical, 0.0), (vertical, conditions.net_height_m)) if v > 0]
        first = round(conditions.elbows_per_line * lengths[0][0] / total)
        turns = (first, conditions.elbows_per_line - first)
        parts = tuple(RouteSegment(v, dz, n) for (v, dz), n in zip(lengths, turns, strict=False))
    ip = system == UnitSystem.IP
    return [_route_row(p, ip) for p in parts]


def _original(row: dict[str, Any], key: str) -> float | None:
    text, value = row.get("si", {}).get(key, (None, None))
    return value if text == row[key] else None


def convert_route_rows(rows: list[dict[str, Any]], old: UnitSystem, new: UnitSystem) -> list[dict[str, Any]]:
    """切換單位時換算長度與高差；沒改過的格子由原值重新顯示，無法解析的文字原樣保留。"""
    ip = new == UnitSystem.IP
    result = []
    for row in rows:
        fresh = {**row, "si": dict(row.get("si", {}))}
        for key in ("length", "dz"):
            value = _original(row, key)
            if value is None:
                fresh[key] = convert_value("length", row[key], old, new) or row[key]
                fresh["si"].pop(key, None)
            else:
                fresh[key] = plain_number(_display_of_si("length", value, ip), 6)
                fresh["si"][key] = (fresh[key], value)
        result.append(fresh)
    return result


def parse_route(rows: list[dict[str, Any]], system: UnitSystem) -> tuple[tuple[RouteSegment, ...], str]:
    """路徑表文字 → (各段, 錯誤訊息)；有錯時各段為空。"""
    ip = system == UnitSystem.IP
    parts = []
    if not rows:
        return (), "多段管路至少要有 1 段"
    for number, row in enumerate(rows, 1):
        try:
            values = {key: float(row[key]) for key, _label in ROUTE_COLUMNS}
        except ValueError:
            return (), f"第 {number} 段請輸入數值"
        if not all(math.isfinite(v) for v in values.values()):
            return (), f"第 {number} 段請輸入有限的數值"
        for key in values:
            original = _original(row, key)
            if original is not None:
                values[key] = original
            elif key in ("length", "dz"):
                values[key] = _from_display("length", values[key], ip)
        if abs(float(row["dz"])) == float(row["length"]) > 0:  # 畫面上相等就是垂直段，不讓單位換算的尾數變成高差大於長度
            if _original(row, "dz") is None:
                values["dz"] = math.copysign(values["length"], values["dz"])
            elif _original(row, "length") is None:
                values["length"] = abs(values["dz"])
        parts.append(RouteSegment(values["length"], values["dz"], values["elbows"], values["loss_k"]))
    return tuple(parts), ""


@dataclass(frozen=True)
class RoutePreview:
    """路徑草稿的預覽（SI）。"""

    conditions: StudyConditions
    points: list[tuple[float, float]]
    """各段端點的 (水平投影累計, 高程)，由室外機起算。"""

    def text(self, fmt) -> str:
        """總長、淨高差、彎頭與零件合計。"""
        c = self.conditions
        net = c.net_height_m
        return (f"總長 {fmt.length(c.total_length_m)}、淨高差 {'+' if net >= 0 else '−'}{fmt.length(abs(net))}、"
                f"彎頭 {plain_number(c.elbows_per_line, 6)} 個、ΣK {plain_number(sum(s.loss_k for s in c.route), 6)}")


def route_preview(rows: list[dict[str, Any]], system: UnitSystem) -> RoutePreview | None:
    """路徑表的預覽；文字無效或不合理時為 None。"""
    route, error = parse_route(rows, system)
    if error:
        return None
    conditions = with_route(StudyConditions(), route)
    try:
        conditions.validate()
    except PipingDesignInputError:
        return None
    points = [(0.0, 0.0)]
    for part in route:
        x, z = points[-1]
        points.append((x + math.sqrt(max(part.length_m**2 - part.dz_m**2, 0.0)), z + part.dz_m))
    return RoutePreview(conditions, points)


def geometry_preview(values: dict[str, str], system: UnitSystem, position: IndoorPosition) -> dict[str, float] | None:
    """依草稿文字預覽幾何（SI）：水平長、垂直長、垂直比例與帶號淨高差。

參數：
    values: 草稿文字。
    system: 單位系統。
    position: 室內機位置。

回傳：
    dict（horizontal_m、vertical_m、ratio、net_height_m）；文字無效或不合理時為 None。"""
    ip = system == UnitSystem.IP
    try:
        length = _from_display("length", float(values["length"]), ip)
        vertical = _from_display("vertical", float(values["vertical"]), ip)
    except (KeyError, ValueError):
        return None
    if not (math.isfinite(length) and math.isfinite(vertical)) or length <= 0 or not 0 <= vertical <= length:
        return None
    net = 0.0 if vertical == 0 else (vertical if position == IndoorPosition.ABOVE else -vertical)
    return {"horizontal_m": length - vertical, "vertical_m": vertical, "ratio": vertical / length, "net_height_m": net}


def vertical_text_from_ratio(values: dict[str, str], system: UnitSystem, percent: float) -> str | None:
    """由垂直比例（%）與草稿總長求垂直長度文字（目前單位）。

參數：
    values: 草稿文字。
    system: 單位系統。
    percent: 0–100。

回傳：
    垂直長度文字；總長無效時為 None。"""
    try:
        length = float(values["length"])
    except (KeyError, ValueError):
        return None
    if not math.isfinite(length) or length <= 0:
        return None
    return plain_number(length * percent / 100.0, 6)


def slider_percent(ratio: float, step: int = 5) -> int:
    """垂直比例（0–1）→ 滑桿位置（百分比，取到最近的 step）。

參數：
    ratio: 垂直比例。
    step: 滑桿間距（%）。

回傳：
    0–100 的整數。"""
    return min(100, max(0, round(ratio * 100.0 / step) * step))
