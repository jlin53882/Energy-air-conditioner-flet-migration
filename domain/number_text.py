"""數值的顯示文字：不使用程式的科學記號（1e-06、1.32e+04），也不寫成「3.2×10^-13」。

放在 domain 根目錄（不屬於任何模型）：驗證矩陣、介面、報告都可以用，不會因此匯入被驗證的模型。

介面、報告與訊息裡的數值都經過這裡：
    - 數值寫成普通的小數，取指定的有效位數；整數部分不會被截掉。
    - 絕對值小於十億分之一（1e-9）的數值寫成「≈0」：這個專案的量（W、K、Pa、kg/s……）
      到這個大小只剩浮點運算的雜訊，例如能量平衡殘差 2.7e-11 W；寫出確切值反而難讀。
    - 句子裡的「符號 = 值」用 :func:`equals`，接近 0 時寫成「符號 ≈ 0」。
    - 比例（相對容許值等）可用 :func:`ratio` 寫成「十億分之一」。
只處理顯示，不改變任何計算；匯出的 CSV／JSON 仍是完整精度的原始數值。
"""

from __future__ import annotations

import math
from decimal import Decimal

SMALLEST_PLAIN = 1e-9
NEAR_ZERO = "≈0"


def plain(value: float, digits: int = 6) -> str:
    """把數值寫成不含科學記號的文字。

參數：
    value: 有限的數值（非有限值照 Python 的寫法回傳，由呼叫端決定要不要先處理）。
    digits: 有效位數（至少 1）。

回傳：
    例如 plain(1e-6) = "0.000001"、plain(13198, 4) = "13198"、plain(0.000243, 2) = "0.00024"、
    plain(8.15e-7, 3) = "0.000000815"、plain(3.2e-13, 2) = "≈0"。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    if not math.isfinite(value):
        return str(value)
    if value == 0:
        return "0"
    if abs(value) < SMALLEST_PLAIN:
        return NEAR_ZERO
    digits = max(1, int(digits))
    number = Decimal(float(value))  # 用二進位的確切值進位，與 Python 的 g 格式在一般範圍內結果相同
    exponent = number.adjusted()  # 最高位數的次方：1234 → 3、0.012 → −2
    rounded = number.quantize(Decimal(1).scaleb(exponent - digits + 1))
    if rounded == 0:
        return "0"
    if rounded.adjusted() >= digits:  # 整數位數比有效位數多：保留全部整數位，不寫成 1.32e+04 也不補零截斷
        rounded = number.quantize(Decimal(1))
    return _strip(format(rounded, "f"))


def _strip(text: str) -> str:
    """去掉小數點後多餘的 0。"""
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def signed(value: float, digits: int = 6) -> str:
    """同 :func:`plain`，但非負數前面加上「+」（顯示差值用）。"""
    text = plain(value, digits)
    if text == NEAR_ZERO or not isinstance(value, (int, float)) or isinstance(value, bool) or value != value:
        return text
    return text if text.startswith("-") else "+" + text


def equals(value: float, digits: int = 6) -> str:
    """句子裡「符號 = 值」的寫法：一般寫「= 1.23」；接近 0 寫「≈ 0」，避免出現「= ≈0」。"""
    text = plain(value, digits)
    return "≈ 0" if text == NEAR_ZERO else f"= {text}"


_DIGITS = "一二三四五六七八九"
_PLACES = {1: "十", 2: "百", 3: "千", 4: "萬", 5: "十萬", 6: "百萬", 7: "千萬", 8: "億", 9: "十億", 10: "百億", 11: "千億", 12: "兆"}


def ratio(value: float, digits: int = 6) -> str:
    """比例的中文寫法：1e-9 → 「十億分之一」、5e-3 → 「千分之五」。

一位數乘以 10 的負次方（十分之一到兆分之九）用中文；其他值照 :func:`plain` 寫成小數。"""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 < value < 1:
        for power, place in _PLACES.items():
            scaled = value * 10.0 ** power
            whole = round(scaled)
            if 1 <= whole <= 9 and math.isclose(scaled, whole, rel_tol=1e-9):
                return f"{place}分之{_DIGITS[whole - 1]}"
    return plain(value, digits)
