"""COP 邊界定義：循環、主機、系統、雙效。

- 每個 COP 明確列出分子（哪個熱量、是否代理口徑）與分母包含的功率項；
- 任一必要功率項未知時，狀態為 ``partial``：只給「已知項邊界」數值並列出未含項目，不宣稱完整邊界；
- 分母為 0 或不適用時為 ``undefined``，數值為 None（不輸出 NaN/Inf）；
- 功率項：``None`` = 未知（列入缺失項）；``0.0`` = 已確認為零或明確設定為零的研究情境；正數 = 已知或假設功率；
  負數、NaN、Inf 為不合理輸入，直接拒絕；
- ``complete`` 只代表計算邊界內每一功率項都有數值，不代表這些功率經過實測；
- 變頻器損失只能計入一次（由呼叫端在功率項目定義中保證，本模組檢查名稱重複）。
"""

from __future__ import annotations

from domain.number_format import display_number

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from . import formulas as F
from .trace import CalculationTrace


@dataclass(frozen=True)
class PowerTerm:
    """分母功率項。``value_w``：None 未知；0.0 已確認為零或明確設定為零；正數為已知或假設功率。"""

    name: str
    value_w: float | None
    source: str

    def __post_init__(self) -> None:
        """拒絕負值與非有限值。

引發：
    ValueError：功率為負、NaN 或 Inf 時。"""
        if self.value_w is not None and (not math.isfinite(self.value_w) or self.value_w < 0.0):
            raise ValueError(f"功率項 {self.name} 數值不合理：{self.value_w!r} W（須為有限且 ≥ 0，未知請用 None）")


@dataclass(frozen=True)
class CopResult:
    """COP 結果。"""

    boundary: str
    numerator_label: str
    numerator_w: float
    value: float | None
    status: str  # complete | partial | undefined
    included: tuple[str, ...]
    missing: tuple[str, ...]
    statement: str
    proxy_numerator: bool = False
    terms: tuple[PowerTerm, ...] = field(default_factory=tuple)


def compute_cop(boundary: str, *, numerator_label: str, numerator_w: float, terms: Sequence[PowerTerm],
                trace: CalculationTrace | None, proxy_numerator: bool = False) -> CopResult:
    """計算指定邊界的 COP。

參數：
    boundary: 邊界名稱（循環／主機／系統／雙效）。
    numerator_label: 分子說明。
    numerator_w: 有效熱量（W）。
    terms: 分母功率項。
    trace: 演算紀錄。
    proxy_numerator: 分子是否為代理口徑（例如以蒸發器冷量代替實際交付負載）。

回傳：
    CopResult。

引發：
    ValueError：功率項名稱重複（避免重複計入變頻器等）時。"""
    names = [t.name for t in terms]
    if len(names) != len(set(names)):
        raise ValueError(f"{boundary}：功率項重複 {names}")
    if not math.isfinite(numerator_w) or numerator_w <= 0.0:
        statement = f"{boundary} COP 未定義：分子 {numerator_label} = {numerator_w!r} W（須為有限正值）"
        if trace is not None:
            trace.note(f"{boundary} COP", statement, warnings=[statement])
        return CopResult(boundary, numerator_label, numerator_w, None, "undefined",
                         tuple(t.name for t in terms if t.value_w is not None), tuple(t.name for t in terms if t.value_w is None),
                         statement, proxy_numerator, tuple(terms))
    known = [t for t in terms if t.value_w is not None]
    missing = tuple(t.name for t in terms if t.value_w is None)
    denominator = sum(t.value_w for t in known)  # type: ignore[misc]
    if not known or denominator <= 0:
        statement = f"{boundary} COP 未定義：已知分母功率為 {display_number(denominator, 'g')} W"
        if trace is not None:
            trace.note(f"{boundary} COP", statement, warnings=[statement])
        return CopResult(boundary, numerator_label, numerator_w, None, "undefined", tuple(t.name for t in known), missing,
                         statement, proxy_numerator, tuple(terms))
    value = F.COP_DEF.evaluate(trace, title=f"{boundary} COP", result_symbol=f"COP_{boundary}",
                               sources={"Q": numerator_label, "P": " + ".join(t.name for t in known)},
                               Q=numerator_w, P=denominator)
    status = "complete" if not missing else "partial"
    statement = f"{boundary} COP = {value:.4f}（分子：{numerator_label}；分母：{' + '.join(t.name for t in known)}）"
    zero = [t.name for t in known if t.value_w == 0.0]
    if zero:
        statement += f"；以 0 W 計入：{'、'.join(zero)}（已確認為零或明確設定的情境）"
    if missing:
        statement += f"；未含未知項：{'、'.join(missing)}，僅為部分邊界"
    else:
        statement += "；邊界完整（不代表各功率已實測）"
    if proxy_numerator:
        statement += "；分子為代理口徑"
    if trace is not None:
        trace.note(f"{boundary} COP 邊界", statement, warnings=[statement] if status != "complete" else [])
    return CopResult(boundary, numerator_label, numerator_w, value, status, tuple(t.name for t in known), missing,
                     statement, proxy_numerator, tuple(terms))


def dual_effect_cop(*, cooling_useful_w: float | None, heating_useful_w: float | None, terms: Sequence[PowerTerm],
                    trace: CalculationTrace | None, proxy_numerator: bool = False) -> CopResult:
    """雙效 COP：(Q_cool,useful + Q_heat,useful)/P_total；只有冷熱都有效使用時才計算。

參數：
    cooling_useful_w: 有效冷量（未使用為 None）。
    heating_useful_w: 有效熱量（未使用或排至環境為 None）。
    terms: 功率項。
    trace: 演算紀錄。
    proxy_numerator: 有效冷量只是代理值（例如乾盤管適用範圍外的顯熱）。

回傳：
    CopResult（冷熱任一未被有效使用、非有限或不為正時為 undefined；排至環境的廢熱不得作為 heating_useful_w）。"""
    reason = None
    if cooling_useful_w is None or heating_useful_w is None:
        reason = "冷量與熱量未同時被有效使用（例如排熱至室外空氣）"
    elif not (math.isfinite(cooling_useful_w) and math.isfinite(heating_useful_w)):
        reason = f"有效冷量或熱量非有限值（Q_cool = {cooling_useful_w!r}、Q_heat = {heating_useful_w!r}）"
    elif cooling_useful_w <= 0.0 or heating_useful_w <= 0.0:
        reason = (f"有效冷量與熱量都必須為正（Q_cool = {display_number(cooling_useful_w, 'g')} W、Q_heat = {display_number(heating_useful_w, 'g')} W）；"
                  "零或負負載不構成雙效利用")
    if reason is not None:
        statement = f"雙效 COP 不適用：{reason}"
        if trace is not None:
            trace.note("雙效 COP", statement)
        return CopResult("雙效", "冷+熱有效量", 0.0, None, "undefined", (), tuple(t.name for t in terms), statement,
                         terms=tuple(terms))
    label = "Q_cool,useful + Q_heat,useful" + ("（Q_cool 為乾盤管適用範圍外的顯熱代理值）" if proxy_numerator else "")
    return compute_cop("雙效", numerator_label=label, numerator_w=cooling_useful_w + heating_useful_w, terms=terms, trace=trace,
                       proxy_numerator=proxy_numerator)
