"""不帶科學記號的數字格式（畫面上不要出現 ``1.706e+04`` 這種 e 記號）。"""

from __future__ import annotations

import math
from decimal import Decimal


def plain_number(value: float, sig: int = 4) -> str:
    """至少保留 ``sig`` 位有效數字、但整數部分永不截斷的一般寫法（``17055.3`` → ``17055``、``0.000123`` → ``0.000123``）。

    和 ``f"{v:.4g}"`` 的差別：後者在 ≥ 10⁴ 或很小的數會變成 ``1.706e+04``。
    """
    if value == 0 or not math.isfinite(value):
        return "0" if value == 0 else str(value)
    magnitude = math.floor(math.log10(abs(value)))
    decimals = max(0, sig - 1 - magnitude)
    if decimals > 40:  # 極小值（< 1e-37 左右）：改用十進位展開，保留有效位數，不要顯示成 0／-0 或失真
        text = format(Decimal(f"{value:.{sig - 1}e}"), "f")
    else:
        text = f"{value:.{decimals}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def grouped(value: str) -> str:
    """整數部分加千分位（``17060`` → ``17,060``、``-1234.5`` → ``-1,234.5``）；給「顯示用」數字，不可再當輸入欄文字。"""
    head, dot, tail = value.partition(".")
    sign = "-" if head.startswith("-") else ""
    digits = head.lstrip("-")
    return f"{sign}{int(digits):,}{dot}{tail}" if digits.isdigit() else value
