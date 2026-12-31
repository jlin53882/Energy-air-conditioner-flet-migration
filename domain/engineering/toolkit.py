"""工程工具共用的欄位契約與數值邊界。所有欄位明示單位，核心不讀取 UI。"""

from __future__ import annotations

from domain.number_format import display_number

import csv
from threading import RLock
from dataclasses import dataclass
from math import isfinite
from typing import Callable


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    unit: str
    default: float | str
    low: float | None = 0
    high: float | None = None
    positive: bool = False
    integer: bool = False

    def value(self, raw):
        if isinstance(self.default, str):
            if not isinstance(raw, str) or not raw.strip() or len(raw) > 1_500_000:
                raise ValueError(f"{self.label} 需要有效資料，最多 150 萬字。")
            return raw.strip()
        try:
            x = float(raw)
        except (ValueError, TypeError, OverflowError):
            raise ValueError(f"{self.label} 請輸入數值。") from None
        if not isfinite(x) or isinstance(raw, bool):
            raise ValueError(f"{self.label} 請輸入有限數值。")
        if self.positive and x <= 0:
            raise ValueError(f"{self.label} 必須大於 0。")
        if self.low is not None and x < self.low:
            raise ValueError(f"{self.label} 不可低於 {self.low}。")
        if self.high is not None and x > self.high:
            raise ValueError(f"{self.label} 不可高於 {self.high}。")
        if self.integer:
            if not x.is_integer():
                raise ValueError(f"{self.label} 請輸入整數。")
            return int(x)
        return x


@dataclass(frozen=True)
class Tool:
    key: str
    title: str
    basis: str
    fields: tuple[Field, ...]
    compute: Callable
    source: str


@dataclass(frozen=True)
class Metric:
    label: str
    value: float | str
    unit: str = ""
    key: str = ""  # 供明確授權的跨工具欄位傳值使用

    kind: str = ""
    columns: tuple[tuple[str, str], ...] = ()
    rows: tuple[tuple[float | str, ...], ...] = ()

    @classmethod
    def table(cls, label, columns, rows, empty="無資料"):
        # 只有完整數值進入換算，絕不反向解析四捨五入過的文字。
        records = tuple(tuple(row) for row in rows)
        for row in records:
            if len(row) != len(columns) or any(not isinstance(x, str) and not isfinite(x) for x in row):
                raise ValueError(f"{label} 明細欄數或數值錯誤。")
        lines = [" / ".join(x if isinstance(x, str) else display_number(x, '.7g') for x in row) for row in records]
        return cls(label, "\n".join(lines) or empty, columns=tuple(columns), rows=records)

    def __post_init__(self):
        if not isinstance(self.value, str) and not isfinite(self.value):
            raise ValueError(f"{self.label} 超出可計算範圍。")


def series(text: str, columns: int, limit=10000):
    """數值表可直接貼試算表，保留錯誤列號。"""
    result = []
    for line, source in enumerate(text.splitlines(), 1):
        try:
            row = next(csv.reader([source.replace("\t", ",")], strict=True))
        except csv.Error:
            raise ValueError(f"第 {line} 列 CSV 格式錯誤或欄位過長。") from None
        if not row:
            continue
        if len(result) >= limit:
            raise ValueError(f"最多 {limit} 筆資料。")
        try:
            values = tuple(float(x) for x in row)
        except ValueError:
            raise ValueError(f"第 {line} 列有非數值欄位，請移除標題。") from None
        if len(values) != columns or not all(isfinite(v) for v in values):
            raise ValueError(f"第 {line} 列應有 {columns} 個有限數值。")
        result.append(values)
    if not result:
        raise ValueError("請至少輸入一列。")
    return result


def positive(key, label, unit, default):
    return Field(key, label, unit, default, positive=True)


def fraction(key, label, default):
    return Field(key, label, "0–1", default, 0, 1, positive=True)


def temp(key, label, default):
    return Field(key, label, "°C", default, -100, 150)


def air_state(t, rh, pressure):
    """PsychroLib 純 SI 使用。呼叫者保證不在單位切換期間交錯。"""
    import psychrolib as psy

    with _air_lock:
        if psy.GetUnitSystem() != psy.SI:
            psy.SetUnitSystem(psy.SI)
        if psy.GetSatVapPres(t) * rh / 100 >= pressure:
            raise ValueError("水蒸氣分壓必須低於大氣壓。")
        return psy.CalcPsychrometricsFromRelHum(t, rh / 100, pressure)


_air_lock = RLock()
