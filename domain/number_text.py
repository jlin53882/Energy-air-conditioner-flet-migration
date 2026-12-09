"""數值的顯示文字：不使用程式的科學記號（1e-06、1.32e+04）。

放在 domain 根目錄（不屬於任何模型）：驗證矩陣、介面、報告都可以用，不會因此匯入被驗證的模型。

介面、報告與訊息裡的數值都經過這裡：
    - 一般大小的數值（絕對值 1e-6 到 1e15）寫成普通的小數，取指定的有效位數；整數部分不會被截掉。
    - 更小或更大的數值寫成「3.2×10^-13」。
只處理顯示，不改變任何計算；匯出的 CSV／JSON 仍是完整精度的原始數值。
"""

from __future__ import annotations

import math
from decimal import Decimal

SMALLEST_PLAIN = 1e-6
LARGEST_PLAIN = 1e15


def plain(value: float, digits: int = 6) -> str:
    """把數值寫成不含 e 記號的文字。

參數：
    value: 有限的數值（非有限值照 Python 的寫法回傳，由呼叫端決定要不要先處理）。
    digits: 有效位數（至少 1）。

回傳：
    例如 plain(1e-6) = "0.000001"、plain(13198, 4) = "13198"、plain(0.000243, 2) = "0.00024"、
    plain(3.2e-13, 2) = "3.2×10^-13"。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    if not math.isfinite(value):
        return str(value)
    if value == 0:
        return "0"
    digits = max(1, int(digits))
    number = Decimal(float(value))  # 用二進位的確切值進位，與 Python 的 g 格式在一般範圍內結果相同
    exponent = number.adjusted()  # 最高位數的次方：1234 → 3、0.012 → −2
    rounded = number.quantize(Decimal(1).scaleb(exponent - digits + 1))
    if rounded == 0:
        return "0"
    exponent = rounded.adjusted()  # 進位可能多一位（9.99 → 10.0）
    if SMALLEST_PLAIN <= abs(value) < LARGEST_PLAIN:
        if exponent >= digits:  # 整數位數比有效位數多：保留全部整數位，不寫成 1.32e+04 也不補零截斷
            rounded = number.quantize(Decimal(1))
        return _strip(format(rounded, "f"))
    mantissa = rounded.scaleb(-exponent)
    return f"{_strip(format(mantissa, 'f'))}×10^{exponent}"


def _strip(text: str) -> str:
    """去掉小數點後多餘的 0。"""
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def signed(value: float, digits: int = 6) -> str:
    """同 :func:`plain`，但非負數前面加上「+」（顯示差值用）。"""
    text = plain(value, digits)
    return text if text.startswith("-") or not isinstance(value, (int, float)) or isinstance(value, bool) or value != value else "+" + text
