"""公式量綱檢查（以 SymPy 運算式樹走訪，不依賴 sympy.physics.units 的數值代換）。

``sympy.physics.units`` 以單位量代入時，``T_in − T_out`` 這類同單位差值會相消為 0，
無法檢查量綱；這裡改以 (M, L, T, Θ, I) 指數向量走訪運算式：

- 加減：所有項的量綱必須相同；
- 乘除與數值次方：指數相加／相乘；
- exp、log 等函數：引數必須無因次，結果無因次；
- 純數值無因次。
"""

from __future__ import annotations

from collections.abc import Mapping

import sympy as sp

Dim = tuple[int, int, int, int, int]  # M, L, T, Θ, I
DIMENSIONLESS: Dim = (0, 0, 0, 0, 0)

UNIT_DIMENSIONS: dict[str, Dim] = {
    "1": DIMENSIONLESS,
    "kg/kg": DIMENSIONLESS,
    "K": (0, 0, 0, 1, 0),
    "kg": (1, 0, 0, 0, 0),
    "s": (0, 0, 1, 0, 0),
    "1/s": (0, 0, -1, 0, 0),
    "m": (0, 1, 0, 0, 0),
    "m²": (0, 2, 0, 0, 0),
    "m³": (0, 3, 0, 0, 0),
    "m³/rev": (0, 3, 0, 0, 0),  # rev 為無因次計數
    "m/s": (0, 1, -1, 0, 0),
    "m/s²": (0, 1, -2, 0, 0),
    "m³/s": (0, 3, -1, 0, 0),
    "kg/s": (1, 0, -1, 0, 0),
    "kg/m³": (1, -3, 0, 0, 0),
    "kg/(m²·s)": (1, -2, -1, 0, 0),
    "J": (1, 2, -2, 0, 0),
    "J/kg": (0, 2, -2, 0, 0),
    "J/(kg·K)": (0, 2, -2, -1, 0),
    "W": (1, 2, -3, 0, 0),
    "VA": (1, 2, -3, 0, 0),
    "W/K": (1, 2, -3, -1, 0),
    "Pa": (1, -1, -2, 0, 0),
    "Pa·s": (1, -1, -1, 0, 0),
    "V": (1, 2, -3, 0, -1),
    "A": (0, 0, 0, 0, 1),
    # 第二階段動態模型
    "K/s": (0, 0, -1, 1, 0),
    "J/K": (1, 2, -2, -1, 0),
    "Hz/K": (0, 0, -1, -1, 0),
    "Hz/s": (0, 0, -2, 0, 0),
}


class DimensionError(ValueError):
    """公式量綱不一致。"""


def unit_dimension(unit: str) -> Dim:
    """回傳單位字串的量綱向量。

參數：
    unit: 單位字串（必須在 :data:`UNIT_DIMENSIONS` 中）。

回傳：
    量綱向量。

引發：
    KeyError：未登錄的單位。"""
    return UNIT_DIMENSIONS[unit]


def expression_dimension(expr: sp.Expr, symbol_dims: Mapping[sp.Symbol, Dim]) -> Dim:
    """計算運算式的量綱。

參數：
    expr: SymPy 運算式。
    symbol_dims: 每個符號的量綱。

回傳：
    量綱向量。

引發：
    DimensionError：加減項量綱不同、函數引數非無因次或次方非數值時。"""
    if expr.is_Number or expr in (sp.pi, sp.E):
        return DIMENSIONLESS
    if isinstance(expr, sp.Symbol):
        return symbol_dims[expr]
    if isinstance(expr, sp.Add):
        dims = {expression_dimension(arg, symbol_dims) for arg in expr.args}
        if len(dims) != 1:
            raise DimensionError(f"加減項量綱不一致：{expr}（{sorted(dims)}）")
        return dims.pop()
    if isinstance(expr, sp.Mul):
        total = [0, 0, 0, 0, 0]
        for arg in expr.args:
            for index, value in enumerate(expression_dimension(arg, symbol_dims)):
                total[index] += value
        return tuple(total)  # type: ignore[return-value]
    if isinstance(expr, sp.Pow):
        base_dim = expression_dimension(expr.base, symbol_dims)
        exponent = expr.exp
        if base_dim == DIMENSIONLESS:
            if expression_dimension(exponent, symbol_dims) != DIMENSIONLESS:
                raise DimensionError(f"指數必須無因次：{expr}")
            return DIMENSIONLESS
        if not exponent.is_Rational:
            raise DimensionError(f"有因次底數的指數必須是有理數：{expr}")
        scaled = [value * exponent for value in base_dim]
        if any(not sp.Rational(value).is_integer for value in scaled):
            raise DimensionError(f"次方後量綱不是整數指數：{expr}")
        return tuple(int(value) for value in scaled)  # type: ignore[return-value]
    if isinstance(expr, sp.Function):
        for arg in expr.args:
            if expression_dimension(arg, symbol_dims) != DIMENSIONLESS:
                raise DimensionError(f"函數引數必須無因次：{expr}")
        return DIMENSIONLESS
    raise DimensionError(f"不支援的運算式型別：{type(expr).__name__}")
