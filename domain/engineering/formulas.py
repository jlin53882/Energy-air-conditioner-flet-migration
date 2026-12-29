"""第一階段工程公式目錄（單一來源：數值計算、LaTeX 顯示、量綱檢查與 SymPy 合法移項）。

每個 :class:`Formula` 以 SymPy 運算式定義「結果 = 右式」；數值計算由同一運算式經
``sympy.lambdify``（math 模組）產生，或對分段／隱式關係（LMTD 等溫差極限、Colebrook）使用
明確標示的 Python 函式。:meth:`Formula.evaluate` 是工程模型取得數值的唯一入口：它檢查輸入
（有限值、定義域）、計算、檢查結果有限，並把公式、代入與結果寫入 Calculation Trace。

公式來源欄位只列可追溯的基本定律或教科書章節名稱；未逐頁核對者標示「章節待核對」，
不編造頁碼、DOI 或引文。

SymPy 的 ``solve`` 只用於列出合法的移項方向（:meth:`Formula.solve_for`），並檢查分母
為零與多解；它不提供逐步推導，報告不把移項結果宣稱為 SymPy 內部求解步驟。
"""

from __future__ import annotations

from domain.number_text import equals
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

import sympy as sp

from .dimensions import DimensionError, expression_dimension, unit_dimension
from .trace import CalculationStep, CalculationTrace, StepKind, TracedValue, format_full


class FormulaDomainError(ValueError):
    """公式輸入超出定義域（例如分母為零、對數引數非正）或結果非有限值。"""


@dataclass(frozen=True)
class Variable:
    """公式變數。``name`` 是 Python／SymPy 名稱，``latex`` 是顯示符號。"""

    name: str
    latex: str
    unit: str
    description: str

    @property
    def symbol(self) -> sp.Symbol:
        """SymPy 符號（實數）。

回傳：
            Symbol。"""
        return sp.Symbol(self.name, real=True)


DomainCheck = tuple[Callable[[Mapping[str, float]], bool], str]


@dataclass(frozen=True)
class Formula:
    """一條工程關係式。"""

    formula_id: str
    version: str
    title: str
    result: Variable
    variables: tuple[Variable, ...]
    expr: sp.Expr
    substitution: str
    reference: str
    original_text: str = ""
    assumptions: tuple[str, ...] = ()
    domain_checks: tuple[DomainCheck, ...] = ()
    numeric: Callable[..., float] | None = None
    display_latex: str = ""
    nonnegative_result: bool = False
    _compiled: list = field(default_factory=list, compare=False, repr=False)
    # 與數值無關的顯示字串（LaTeX、純文字、量綱檢查說明）只依公式定義而定，算一次後重複使用
    _static: dict = field(default_factory=dict, compare=False, repr=False)

    # ----- 符號表示 -----
    @property
    def symbols(self) -> dict[str, sp.Symbol]:
        """變數名稱對應 SymPy 符號（含結果）。

回傳：
            dict。"""
        return {v.name: v.symbol for v in (*self.variables, self.result)}

    @property
    def equation(self) -> sp.Eq:
        """SymPy 方程式「結果 = 右式」。

回傳：
            Eq。"""
        return sp.Eq(self.result.symbol, self.expr, evaluate=False)

    @property
    def latex(self) -> str:
        """LaTeX（以變數顯示符號呈現）。

回傳：
            字串。"""
        if self.display_latex:
            return self.display_latex
        if "latex" not in self._static:
            names = {v.symbol: v.latex for v in (*self.variables, self.result)}
            self._static["latex"] = sp.latex(self.equation, symbol_names=names)
        return self._static["latex"]

    @property
    def text(self) -> str:
        """純文字方程式。

回傳：
            字串。"""
        if "text" not in self._static:
            self._static["text"] = f"{self.result.name} = {sp.sstr(self.expr)}"
        return self._static["text"]

    def dimension_check(self) -> str:
        """以量綱向量檢查「結果」與「右式」一致，回傳可讀的檢查說明。

回傳：
            檢查說明。

引發：
            DimensionError：量綱不一致時。"""
        if "dimension" in self._static:
            return self._static["dimension"]
        dims = {v.symbol: unit_dimension(v.unit) for v in self.variables}
        rhs = expression_dimension(self.expr, dims)
        lhs = unit_dimension(self.result.unit)
        if rhs != lhs:
            raise DimensionError(f"{self.formula_id} 量綱不一致：右式 {rhs}，結果 {lhs}（{self.result.unit}）")
        parts = " , ".join(f"{v.name}[{v.unit}]" for v in self.variables)
        self._static["dimension"] = f"{parts} → {self.result.name}[{self.result.unit}]（量綱向量 M,L,T,Θ,I = {lhs}，一致）"
        return self._static["dimension"]

    def solve_for(self, name: str) -> dict[str, object]:
        """以 SymPy 求出把方程式改寫為某變數的合法形式，並列出定義域條件。

參數：
            name: 要求解的變數名稱（可為結果或任一輸入）。

回傳：
            {"solutions": [latex...], "conditions": [文字...], "unique": bool}。"""
        symbol = self.symbols[name]
        solutions = sp.solve(self.equation, symbol, dict=False)
        names = {v.symbol: v.latex for v in (*self.variables, self.result)}
        conditions: list[str] = []
        for solution in solutions:
            denominator = sp.denom(sp.together(solution))
            if denominator != 1:
                conditions.append(f"{sp.sstr(denominator)} ≠ 0")
        return {
            "solutions": [sp.latex(sp.Eq(symbol, s, evaluate=False), symbol_names=names) for s in solutions],
            "conditions": conditions,
            "unique": len(solutions) == 1,
        }

    # ----- 數值 -----
    def _function(self) -> Callable[..., float]:
        """取得數值函式（lambdify 結果快取）。

回傳：
            callable。"""
        if self.numeric is not None:
            return self.numeric
        if not self._compiled:
            args = [v.symbol for v in self.variables]
            self._compiled.append(sp.lambdify(args, self.expr, modules="math"))
        compiled = self._compiled[0]
        names = [v.name for v in self.variables]
        return lambda **kw: compiled(*(kw[n] for n in names))

    def compute(self, **values: float) -> float:
        """只計算數值（含輸入與定義域檢查），不寫 trace。

參數：
            values: 每個變數的 SI 數值。

回傳：
            結果。

引發：
            FormulaDomainError：輸入缺漏、非有限、超出定義域或結果非有限時。"""
        missing = [v.name for v in self.variables if v.name not in values]
        if missing:
            raise FormulaDomainError(f"{self.formula_id} 缺少輸入：{', '.join(missing)}")
        extra = set(values) - {v.name for v in self.variables}
        if extra:
            raise FormulaDomainError(f"{self.formula_id} 有未定義的輸入：{', '.join(sorted(extra))}")
        for v in self.variables:
            value = values[v.name]
            if value is None or isinstance(value, bool) or not math.isfinite(float(value)):
                raise FormulaDomainError(f"{self.formula_id}：{v.description}（{v.name}）不是有限數值：{value!r}")
        floats = {k: float(x) for k, x in values.items()}
        for predicate, message in self.domain_checks:
            if not predicate(floats):
                raise FormulaDomainError(f"{self.formula_id}（{self.title}）：{message}")
        try:
            result = float(self._function()(**floats))
        except (ZeroDivisionError, ValueError, OverflowError) as exc:
            raise FormulaDomainError(f"{self.formula_id}（{self.title}）無法計算：{exc}") from exc
        if not math.isfinite(result):
            raise FormulaDomainError(f"{self.formula_id}（{self.title}）結果非有限值。")
        if self.nonnegative_result and result < 0:
            raise FormulaDomainError(f"{self.formula_id}（{self.title}）結果為負值 {result}，超出物理範圍。")
        return result

    def evaluate(
        self,
        trace: CalculationTrace | None,
        *,
        title: str | None = None,
        purpose: str = "",
        sources: Mapping[str, str] | None = None,
        result_symbol: str | None = None,
        assumptions: Sequence[str] = (),
        warnings: Sequence[str] = (),
        **values: float,
    ) -> float:
        """計算並把演算步驟寫入 trace（工程模型取得公式數值的唯一入口）。

參數：
            trace: 演算紀錄；None 或 :class:`NullTrace` 時只計算。
            title: 步驟標題（預設為公式標題）。
            purpose: 計算目的。
            sources: 變數名稱 → 來源說明（參數 ID、上一步驟等）。
            result_symbol: 結果在 trace 中的顯示符號（預設為結果變數名稱）。
            assumptions: 本次使用的額外假設。
            warnings: 本次警示。
            values: 每個變數的 SI 數值。

回傳：
            結果。"""
        result = self.compute(**values)
        if trace is None or not trace.enabled:  # 快速模式：數值相同，只是不建立演算步驟
            return result
        sources = dict(sources or {})
        substituted = self.substitution.format(**{k: format_full(float(v)) for k, v in values.items()})
        trace.add(
            CalculationStep(
                step_id="",
                kind=StepKind.FORMULA,
                title=title or self.title,
                purpose=purpose,
                formula_id=self.formula_id,
                formula_version=self.version,
                equation_latex=self.latex,
                equation_text=self.text,
                rearranged_text=self.original_text,
                substitution_text=f"{result_symbol or self.result.name} = {substituted} {equals(result, 12)} {self.result.unit}",
                inputs=[
                    TracedValue(v.name, float(values[v.name]), v.unit, sources.get(v.name, ""), v.description)
                    for v in self.variables
                ],
                outputs=[TracedValue(result_symbol or self.result.name, result, self.result.unit, self.formula_id, self.result.description)],
                unit_check=self.dimension_check(),
                assumptions=[*self.assumptions, *assumptions],
                references=[self.reference],
                warnings=list(warnings),
            )
        )
        return result


def _v(name: str, latex: str, unit: str, description: str) -> Variable:
    """建立變數。"""
    return Variable(name, latex, unit, description)


def _s(name: str) -> sp.Symbol:
    """與 Variable.symbol 相同設定的符號。"""
    return sp.Symbol(name, real=True)


def _positive(*names: str) -> DomainCheck:
    """建立「變數必須大於 0」的定義域檢查。"""
    return (lambda v: all(v[n] > 0 for n in names), f"{'、'.join(names)} 必須大於 0")


def _nonnegative(*names: str) -> DomainCheck:
    """建立「變數不可為負」的定義域檢查。"""
    return (lambda v: all(v[n] >= 0 for n in names), f"{'、'.join(names)} 不可為負")


FIRST_LAW = "熱力學第一定律，穩態開放系統能量平衡（Çengel & Boles《Thermodynamics: An Engineering Approach》第 5 章，章節待核對）"
CYCLE_REF = "單級蒸氣壓縮冷凍循環（Çengel & Boles 第 11 章；ASHRAE Handbook—Fundamentals 冷凍循環章，章節待核對）"
HX_REF = "熱交換器 LMTD 與 ε-NTU 法（Incropera et al.《Fundamentals of Heat and Mass Transfer》第 11 章，章節待核對）"
PIPE_REF = "Darcy-Weisbach 管流壓降與 Moody 圖（White《Fluid Mechanics》第 6 章，章節待核對）"
TWO_PHASE_REF = "均相流模型（HEM；Collier & Thome《Convective Boiling and Condensation》均相流章節，章節待核對）"
PUMP_REF = "泵浦水力功率與揚程定義（White《Fluid Mechanics》第 11 章，章節待核對）"
ELEC_REF = "平衡三相電功率 P = √3·V_L·I_L·PF，視在功率 S = √3·V_L·I_L（電機基本原理，章節待核對）"
PSY_REF = "濕空氣能量與質量平衡（ASHRAE Handbook—Fundamentals, Psychrometrics 章，章節待核對）"
DEF_REF = "定義式"

# ---------------------------------------------------------------- 通用與循環
h1, h2, h2s, h3, h4 = (_v(n, tex, "J/kg", d) for n, tex, d in (
    ("h1", "h_1", "壓縮機吸氣比焓"), ("h2", "h_2", "實際排氣比焓"), ("h2s", "h_{2s}", "等熵排氣比焓"),
    ("h3", "h_3", "冷凝器出口比焓"), ("h4", "h_4", "膨脹後比焓"),
))
eta_is = _v("eta_is", r"\eta_{is}", "1", "壓縮機等熵效率")

CYC_H2 = Formula(
    "CYC.H2_ISENTROPIC", "1", "實際排氣比焓（等熵效率定義）",
    h2, (h1, h2s, eta_is), _s("h1") + (_s("h2s") - _s("h1")) / _s("eta_is"),
    "{h1} + ({h2s} − {h1}) / {eta_is}", CYCLE_REF,
    original_text="η_is = (h2s − h1) / (h2 − h1) → h2 = h1 + (h2s − h1)/η_is",
    assumptions=("壓縮機絕熱（等熵效率定義下的冷媒側功）",),
    domain_checks=((lambda v: 0 < v["eta_is"] <= 1, "等熵效率必須介於 0（不含）與 1"),
                   (lambda v: v["h2s"] > v["h1"], "等熵排氣焓必須大於吸氣焓")),
)
CYC_H4 = Formula(
    "CYC.H4_THROTTLE", "1", "等焓節流", h4, (h3,), _s("h3"), "{h3}", CYCLE_REF,
    assumptions=("穩態、絕熱、無軸功、動能與位能變化可忽略的節流",),
)
q_e = _v("q_e", "q_e", "J/kg", "單位質量冷凍效果")
w_r = _v("w_r", "w_r", "J/kg", "單位質量壓縮功（冷媒側）")
q_c = _v("q_c", "q_c", "J/kg", "單位質量排熱")
CYC_QE = Formula("CYC.QE_SPECIFIC", "1", "單位質量冷凍效果", q_e, (h1, h4), _s("h1") - _s("h4"),
                 "{h1} − {h4}", CYCLE_REF, nonnegative_result=True)
CYC_WR = Formula("CYC.W_SPECIFIC", "1", "單位質量壓縮功", w_r, (h2, h1), _s("h2") - _s("h1"),
                 "{h2} − {h1}", CYCLE_REF, nonnegative_result=True)
CYC_QC = Formula("CYC.QC_SPECIFIC", "1", "單位質量排熱", q_c, (h2, h3), _s("h2") - _s("h3"),
                 "{h2} − {h3}", CYCLE_REF, nonnegative_result=True)

m_r = _v("m_r", r"\dot m_r", "kg/s", "冷媒質量流率")
q_spec = _v("q", "q", "J/kg", "單位質量熱量或功")
Q_rate = _v("Q", r"\dot Q", "W", "熱流率或功率")
GEN_RATE = Formula("GEN.RATE_FROM_SPECIFIC", "1", "熱流率 = 質量流率 × 單位質量量",
                   Q_rate, (m_r, q_spec), _s("m_r") * _s("q"), "{m_r} × {q}", FIRST_LAW)
GEN_MDOT = Formula("GEN.MDOT_FROM_RATE", "1", "質量流率 = 熱流率 ÷ 單位質量量",
                   m_r, (Q_rate, q_spec), _s("Q") / _s("q"), "{Q} / {q}", FIRST_LAW,
                   original_text="Q = ṁ·q → ṁ = Q/q", domain_checks=(_positive("q"),))

cop = _v("COP", "COP", "1", "性能係數")
P_in = _v("P", "P", "W", "輸入功率")
COP_DEF = Formula("COP.DEFINITION", "1", "性能係數 COP = 有效熱量 ÷ 輸入功率", cop, (Q_rate, P_in),
                  _s("Q") / _s("P"), "{Q} / {P}", DEF_REF, domain_checks=(_positive("P"),))
q_x = _v("q_x", "q_x", "J/kg", "單位質量冷凍效果或排熱")
COP_SPEC = Formula("COP.SPECIFIC", "1", "循環 COP（單位質量）", cop, (q_x, w_r), _s("q_x") / _s("w_r"),
                   "{q_x} / {w_r}", CYCLE_REF, domain_checks=(_positive("w_r"),))

p_d = _v("P_d", "P_d", "Pa", "排氣絕對壓力")
p_s = _v("P_s", "P_s", "Pa", "吸氣絕對壓力")
pr = _v("PR", "PR", "1", "壓縮比")
CYC_PR = Formula("CYC.PRESSURE_RATIO", "1", "壓縮比（絕對壓力）", pr, (p_d, p_s), _s("P_d") / _s("P_s"),
                 "{P_d} / {P_s}", DEF_REF, domain_checks=(_positive("P_d", "P_s"),),
                 assumptions=("必須使用絕對壓力，不可用表壓",))
Qc_v = _v("Q_c", r"\dot Q_c", "W", "排熱量")
Qe_v = _v("Q_e", r"\dot Q_e", "W", "冷凍能力")
W_v = _v("W", r"\dot W", "W", "冷媒側壓縮功率")
R_v = _v("R", "R", "W", "能量殘差")
CYC_RESID = Formula("CYC.ENERGY_RESIDUAL", "1", "冷媒循環能量殘差", R_v, (Qc_v, Qe_v, W_v),
                    _s("Q_c") - _s("Q_e") - _s("W"), "{Q_c} − {Q_e} − {W}", FIRST_LAW,
                    assumptions=("絕熱冷媒循環控制體（無殼體散熱、無管路熱損）",))

# ---------------------------------------------------------------- 壓縮機
freq = _v("f", "f", "1/s", "驅動電源頻率（Hz）")
k_rev = _v("k_rev", "k_{rev}", "1", "每 Hz 對應的機械轉速（rev/s per Hz）")
N_v = _v("N", "N", "1/s", "壓縮機轉速（rev/s）")
CMP_SPEED = Formula("CMP.SPEED", "1", "壓縮機轉速", N_v, (freq, k_rev), _s("f") * _s("k_rev"),
                    "{f} × {k_rev}", "感應馬達同步轉速 n_s = 2f/p（極數 p）；轉差另計（電機基本原理，章節待核對）",
                    domain_checks=(_nonnegative("f"), _positive("k_rev")))
rho_s = _v("rho_s", r"\rho_s", "kg/m³", "吸氣密度")
V_d = _v("V_d", "V_d", "m³/rev", "每轉排氣容積")
eta_v = _v("eta_v", r"\eta_v", "1", "容積效率")
CMP_MDOT = Formula("CMP.MASS_FLOW", "1", "壓縮機質量流率", m_r, (rho_s, V_d, N_v, eta_v),
                   _s("rho_s") * _s("V_d") * _s("N") * _s("eta_v"), "{rho_s} × {V_d} × {N} × {eta_v}",
                   "正位移壓縮機容積流量定義（Stoecker & Jones《Refrigeration and Air Conditioning》壓縮機章，章節待核對）",
                   domain_checks=(_positive("rho_s", "V_d"), _nonnegative("N"),
                                  (lambda v: 0 < v["eta_v"] <= 1, "容積效率必須介於 0（不含）與 1")))
CMP_ETAV = Formula("CMP.ETAV_CALIBRATION", "1", "由質量流率反推容積效率（校正，非驗證）", eta_v,
                   (m_r, rho_s, V_d, N_v), _s("m_r") / (_s("rho_s") * _s("V_d") * _s("N")),
                   "{m_r} / ({rho_s} × {V_d} × {N})", DEF_REF,
                   original_text="ṁ = ρ_s·V_d·N·η_v → η_v = ṁ/(ρ_s·V_d·N)",
                   domain_checks=(_positive("rho_s", "V_d", "N"),))
eta_em = _v("eta_em", r"\eta_{em}", "1", "冷媒功率到電功率的機電總效率（機械×馬達×驅動）")
P_el = _v("P_el", "P_{el}", "W", "電功率")
CMP_PEL = Formula("CMP.ELECTRIC_POWER", "1", "壓縮機電功率", P_el, (W_v, eta_em), _s("W") / _s("eta_em"),
                  "{W} / {eta_em}", DEF_REF,
                  original_text="η_em = W_r / P_el（W_r 已由等熵效率決定，η_em 不可再含等熵損失）",
                  domain_checks=((lambda v: 0 < v["eta_em"] <= 1, "機電效率必須介於 0（不含）與 1"),
                                 _nonnegative("W")))
Q_loss = _v("Q_loss", r"\dot Q_{loss}", "W", "電功率中未進入冷媒的部分（馬達、驅動損失，排至環境）")
CMP_LOSS = Formula("CMP.LOSS", "1", "壓縮機損失功率去向", Q_loss, (P_el, W_v), _s("P_el") - _s("W"),
                   "{P_el} − {W}", FIRST_LAW, assumptions=("損失以熱散至機房環境，不加熱冷媒（與絕熱壓縮假設一致）",))

# ---------------------------------------------------------------- 熱交換器
m_w = _v("m_w", r"\dot m_w", "kg/s", "水質量流率")
cp_w = _v("cp", "c_p", "J/(kg·K)", "比熱")
T_in = _v("T_in", "T_{in}", "K", "進口溫度")
T_out = _v("T_out", "T_{out}", "K", "出口溫度")
HX_WATER = Formula("HX.SENSIBLE_WATER", "1", "水側顯熱熱量", Q_rate, (m_w, cp_w, T_in, T_out),
                   _s("m_w") * _s("cp") * (_s("T_in") - _s("T_out")), "{m_w} × {cp} × ({T_in} − {T_out})",
                   FIRST_LAW, assumptions=("液態水比熱視為定值", "無相變、無熱損"),
                   domain_checks=(_nonnegative("m_w"), _positive("cp")))
Q_heat = _v("Q", r"\dot Q", "W", "熱流率（由流體移除為正）")
HX_TOUT = Formula("HX.OUTLET_TEMPERATURE", "1", "由熱量求出口溫度", T_out, (T_in, Q_heat, m_w, cp_w),
                  _s("T_in") - _s("Q") / (_s("m_w") * _s("cp")), "{T_in} − {Q} / ({m_w} × {cp})", FIRST_LAW,
                  original_text="Q = ṁ·cp·(T_in − T_out) → T_out = T_in − Q/(ṁ·cp)",
                  domain_checks=(_positive("m_w", "cp"),))
dT1 = _v("dT1", r"\Delta T_1", "K", "端點溫差 1")
dT2 = _v("dT2", r"\Delta T_2", "K", "端點溫差 2")
lmtd = _v("LMTD", r"\Delta T_{lm}", "K", "對數平均溫差")


def _lmtd(dT1: float, dT2: float) -> float:
    """LMTD；兩端溫差相對差小於十億分之一 時取極限值（算術平均），避免 0/0。"""
    if abs(dT1 - dT2) <= 1e-9 * max(abs(dT1), abs(dT2)):
        return 0.5 * (dT1 + dT2)
    return (dT1 - dT2) / math.log(dT1 / dT2)


HX_LMTD = Formula("HX.LMTD", "1", "對數平均溫差", lmtd, (dT1, dT2),
                  (_s("dT1") - _s("dT2")) / sp.log(_s("dT1") / _s("dT2")),
                  "({dT1} − {dT2}) / ln({dT1} / {dT2})", HX_REF,
                  assumptions=("兩端溫差相等時使用極限 ΔT_lm = ΔT",),
                  domain_checks=((lambda v: v["dT1"] > 0 and v["dT2"] > 0,
                                  "端點溫差必須皆為正（非正值表示溫度交叉或配置不適用）"),),
                  numeric=lambda dT1, dT2: _lmtd(dT1, dT2))
UA_v = _v("UA", "UA", "W/K", "總熱傳導")
F_v = _v("F", "F", "1", "LMTD 修正因子")
HX_UA = Formula("HX.UA_FROM_LMTD", "1", "由熱量與 LMTD 反推 UA", UA_v, (Q_rate, F_v, lmtd),
                _s("Q") / (_s("F") * _s("LMTD")), "{Q} / ({F} × {LMTD})", HX_REF,
                original_text="Q = UA·F·ΔT_lm → UA = Q/(F·ΔT_lm)",
                domain_checks=(_positive("F", "LMTD"),))
HX_Q_LMTD = Formula("HX.Q_FROM_UA_LMTD", "1", "由 UA 與 LMTD 求熱量", Q_rate, (UA_v, F_v, lmtd),
                    _s("UA") * _s("F") * _s("LMTD"), "{UA} × {F} × {LMTD}", HX_REF)
C_v = _v("C", "C", "W/K", "熱容量率")
HX_CAP = Formula("HX.CAPACITY_RATE", "1", "熱容量率", C_v, (m_w, cp_w), _s("m_w") * _s("cp"),
                 "{m_w} × {cp}", DEF_REF, domain_checks=(_positive("m_w", "cp"),))
Cmin = _v("C_min", "C_{min}", "W/K", "最小熱容量率")
NTU_v = _v("NTU", "NTU", "1", "傳熱單元數")
HX_NTU = Formula("HX.NTU", "1", "NTU", NTU_v, (UA_v, Cmin), _s("UA") / _s("C_min"), "{UA} / {C_min}", HX_REF,
                 domain_checks=(_positive("C_min"), _nonnegative("UA")))
eps_v = _v("eps", r"\varepsilon", "1", "有效度")
HX_EPS_PHASE = Formula("HX.EPS_PHASE_CHANGE", "1", "有效度（一側等溫相變，C_r = 0）", eps_v, (NTU_v,),
                       1 - sp.exp(-_s("NTU")), "1 − exp(−{NTU})", HX_REF,
                       assumptions=("一側為等溫相變（C_max → ∞，C_r = 0）；R410A 溫度滑移約 0.1 K 視為可忽略",
                                    "未分區：蒸發器過熱區、冷凝器去過熱／過冷區併入同一有效 UA"),
                       domain_checks=(_nonnegative("NTU"),))
Cr_v = _v("C_r", "C_r", "1", "熱容量率比 C_min/C_max")


def _eps_counterflow(NTU: float, C_r: float) -> float:
    """逆流有效度；C_r = 1 用極限式 NTU/(1+NTU)。"""
    if abs(1.0 - C_r) < 1e-12:
        return NTU / (1.0 + NTU)
    e = math.exp(-NTU * (1.0 - C_r))
    return (1.0 - e) / (1.0 - C_r * e)


HX_EPS_CF = Formula("HX.EPS_COUNTERFLOW", "1", "有效度（理想逆流）", eps_v, (NTU_v, Cr_v),
                    (1 - sp.exp(-_s("NTU") * (1 - _s("C_r")))) / (1 - _s("C_r") * sp.exp(-_s("NTU") * (1 - _s("C_r")))),
                    "(1 − exp(−{NTU}·(1 − {C_r}))) / (1 − {C_r}·exp(−{NTU}·(1 − {C_r})))", HX_REF,
                    assumptions=("C_r = 1 時使用極限 ε = NTU/(1+NTU)",),
                    domain_checks=(_nonnegative("NTU"), (lambda v: 0 <= v["C_r"] <= 1, "C_r 必須介於 0 與 1")),
                    numeric=lambda NTU, C_r: _eps_counterflow(NTU, C_r))
dTmax = _v("dT_max", r"\Delta T_{max}", "K", "最大可能溫差（熱流體進口 − 冷流體進口）")
HX_Q_EPS = Formula("HX.Q_FROM_EPS", "1", "ε-NTU 熱量", Q_rate, (eps_v, Cmin, dTmax),
                   _s("eps") * _s("C_min") * _s("dT_max"), "{eps} × {C_min} × {dT_max}", HX_REF,
                   domain_checks=((lambda v: 0 <= v["eps"] <= 1, "有效度必須介於 0 與 1"),))

# ---------------------------------------------------------------- 膨脹裝置
h_v = _v("h", "h", "J/kg", "比焓")
hf_v = _v("h_f", "h_f", "J/kg", "飽和液比焓")
hg_v = _v("h_g", "h_g", "J/kg", "飽和氣比焓")
x_v = _v("x", "x", "1", "乾度（氣相質量分率）")
EXP_QUALITY = Formula("EXP.QUALITY_PURE", "1", "乾度（純物質槓桿法則，獨立示範）", x_v, (h_v, hf_v, hg_v),
                      (_s("h") - _s("h_f")) / (_s("h_g") - _s("h_f")), "({h} − {h_f}) / ({h_g} − {h_f})",
                      "槓桿法則（Çengel & Boles 第 3 章，章節待核對）",
                      assumptions=("僅適用於同一壓力與溫度下之飽和液／氣；混合冷媒（溫度滑移）應以物性引擎相平衡計算",),
                      domain_checks=((lambda v: v["h_g"] > v["h_f"], "h_g 必須大於 h_f"),))

# ---------------------------------------------------------------- 水泵與電力
rho_v = _v("rho", r"\rho", "kg/m³", "密度")
Vdot = _v("V_dot", r"\dot V", "m³/s", "體積流量")
PMP_MDOT = Formula("PMP.MASS_FLOW", "1", "質量流率", m_w, (rho_v, Vdot), _s("rho") * _s("V_dot"),
                   "{rho} × {V_dot}", DEF_REF, domain_checks=(_positive("rho"), _nonnegative("V_dot")))
dP_v = _v("dP", r"\Delta P", "Pa", "壓差")
g_v = _v("g", "g", "m/s²", "重力加速度")
H_v = _v("H", "H", "m", "揚程")
PMP_HEAD = Formula("PMP.HEAD", "1", "揚程", H_v, (dP_v, rho_v, g_v), _s("dP") / (_s("rho") * _s("g")),
                   "{dP} / ({rho} × {g})", PUMP_REF, domain_checks=(_positive("rho", "g"),))
P_h = _v("P_h", "P_h", "W", "水力功率")
PMP_PH = Formula("PMP.HYDRAULIC_POWER", "1", "水力功率", P_h, (rho_v, g_v, Vdot, H_v),
                 _s("rho") * _s("g") * _s("V_dot") * _s("H"), "{rho} × {g} × {V_dot} × {H}", PUMP_REF)
eta_p = _v("eta_p", r"\eta_{p}", "1", "泵浦總效率（水力功率／電功率）")
PMP_PEL = Formula("PMP.ELECTRIC_POWER", "1", "泵浦電功率", P_el, (P_h, eta_p), _s("P_h") / _s("eta_p"),
                  "{P_h} / {eta_p}", PUMP_REF,
                  domain_checks=((lambda v: 0 < v["eta_p"] <= 1, "效率必須介於 0（不含）與 1"),))
V_line = _v("V_L", "V_L", "V", "線電壓")
I_line = _v("I_L", "I_L", "A", "線電流")
S_v = _v("S", "S", "VA", "視在功率")
PF_v = _v("PF", "PF", "1", "功率因數")
ELEC_S3 = Formula("ELEC.APPARENT_3PH", "1", "三相視在功率", S_v, (V_line, I_line),
                  sp.sqrt(3) * _s("V_L") * _s("I_L"), "√3 × {V_L} × {I_L}", ELEC_REF,
                  assumptions=("平衡三相；√3·V·I 為視在功率（VA），不是實功率",),
                  domain_checks=(_nonnegative("V_L", "I_L"),))
ELEC_P3 = Formula("ELEC.REAL_3PH", "1", "三相實功率", P_el, (V_line, I_line, PF_v),
                  sp.sqrt(3) * _s("V_L") * _s("I_L") * _s("PF"), "√3 × {V_L} × {I_L} × {PF}", ELEC_REF,
                  assumptions=("平衡三相、正弦；變頻器輸出含諧波時 PF 應為量測總功率因數",),
                  domain_checks=((lambda v: 0 < v["PF"] <= 1, "功率因數必須介於 0（不含）與 1"),))
ELEC_P_FROM_S = Formula("ELEC.REAL_FROM_APPARENT", "1", "實功率 = 視在功率 × 功率因數", P_el, (S_v, PF_v),
                        _s("S") * _s("PF"), "{S} × {PF}", ELEC_REF,
                        assumptions=("PF 未量測時只能是研究情境，結果不得標為實測實功率",),
                        domain_checks=((lambda v: 0 < v["PF"] <= 1, "功率因數必須介於 0（不含）與 1"), _nonnegative("S")))

# ---------------------------------------------------------------- 濕空氣 FCU
m_da = _v("m_da", r"\dot m_{da}", "kg/s", "乾空氣質量流率")
h_in = _v("h_in", "h_{in}", "J/kg", "進風比焓（每 kg 乾空氣）")
h_out = _v("h_out", "h_{out}", "J/kg", "出風比焓（每 kg 乾空氣）")
AIR_TOTAL = Formula("AIR.TOTAL_HEAT", "1", "空氣側全熱", Q_rate, (m_da, h_in, h_out),
                    _s("m_da") * (_s("h_in") - _s("h_out")), "{m_da} × ({h_in} − {h_out})", PSY_REF,
                    assumptions=("以乾空氣質量為基準；未扣凝結水焓（另列）",))
W_in = _v("W_in", "W_{in}", "kg/kg", "進風含濕量")
W_out = _v("W_out", "W_{out}", "kg/kg", "出風含濕量")
m_cond = _v("m_cond", r"\dot m_{cond}", "kg/s", "凝結水量")
AIR_COND = Formula("AIR.CONDENSATE", "1", "凝結水量", m_cond, (m_da, W_in, W_out),
                   _s("m_da") * (_s("W_in") - _s("W_out")), "{m_da} × ({W_in} − {W_out})", PSY_REF)
h_wc = _v("h_cond", "h_{cond}", "J/kg", "凝結水比焓")
Q_cond = _v("Q_cw", r"\dot Q_{cw}", "W", "凝結水帶走焓流")
AIR_COND_ENTH = Formula("AIR.CONDENSATE_ENTHALPY", "1", "凝結水焓流", Q_cond, (m_cond, h_wc),
                        _s("m_cond") * _s("h_cond"), "{m_cond} × {h_cond}", PSY_REF)
cp_ma = _v("cp_ma", "c_{p,ma}", "J/(kg·K)", "濕空氣比熱（每 kg 乾空氣）")
AIR_SENS = Formula("AIR.SENSIBLE_HEAT", "1", "空氣側顯熱", Q_rate, (m_da, cp_ma, T_in, T_out),
                   _s("m_da") * _s("cp_ma") * (_s("T_in") - _s("T_out")), "{m_da} × {cp_ma} × ({T_in} − {T_out})",
                   PSY_REF, assumptions=("c_p,ma = c_pa + W·c_pv 取進風含濕量（近似）",))
cpa_v = _v("cp_a", "c_{pa}", "J/(kg·K)", "乾空氣比熱")
cpv_v = _v("cp_v", "c_{pv}", "J/(kg·K)", "水蒸氣比熱")
W_v_air = _v("W", "W", "kg/kg", "含濕量")
AIR_CPMA = Formula("AIR.CP_MOIST", "1", "濕空氣比熱（每 kg 乾空氣）", cp_ma, (cpa_v, W_v_air, cpv_v),
                   _s("cp_a") + _s("W") * _s("cp_v"), "{cp_a} + {W} × {cp_v}", PSY_REF)
Qt_v = _v("Q_total", r"\dot Q_t", "W", "全熱")
Qs_v = _v("Q_sens", r"\dot Q_s", "W", "顯熱")
AIR_LAT = Formula("AIR.LATENT_HEAT", "1", "空氣側潛熱（全熱 − 顯熱）", Q_rate, (Qt_v, Qs_v),
                  _s("Q_total") - _s("Q_sens"), "{Q_total} − {Q_sens}", PSY_REF,
                  assumptions=("潛熱定義為全熱與顯熱之差，兩者使用同一乾空氣基準",))

# ---------------------------------------------------------------- 管路
D_v = _v("D", "D_i", "m", "管內徑")
L_v = _v("L", "L", "m", "實際長度")
A_v = _v("A", "A", "m²", "流通截面積")
Vol_v = _v("V", "V", "m³", "內容積")
vel = _v("v", "v", "m/s", "平均流速")
mu_v = _v("mu", r"\mu", "Pa·s", "動力黏度")
Re_v = _v("Re", "Re", "1", "雷諾數")
f_v = _v("f_D", "f_D", "1", "Darcy 摩擦係數")
K_v = _v("K", r"\Sigma K", "1", "局部損失係數總和")
PIP_AREA = Formula("PIP.AREA", "1", "圓管截面積", A_v, (D_v,), sp.pi * _s("D") ** 2 / 4, "π × {D}² / 4",
                   "幾何", domain_checks=(_positive("D"),))
PIP_VOL = Formula("PIP.VOLUME", "1", "管段內容積（實際長度）", Vol_v, (A_v, L_v), _s("A") * _s("L"),
                  "{A} × {L}", "幾何", assumptions=("使用實際物理長度；等效長度不可用於容積",),
                  domain_checks=(_nonnegative("L"),))
PIP_VEL = Formula("PIP.VELOCITY", "1", "平均流速", vel, (m_r, rho_v, A_v), _s("m_r") / (_s("rho") * _s("A")),
                  "{m_r} / ({rho} × {A})", "質量守恆", domain_checks=(_positive("rho", "A"),))
PIP_RE = Formula("PIP.REYNOLDS", "1", "雷諾數", Re_v, (rho_v, vel, D_v, mu_v), _s("rho") * _s("v") * _s("D") / _s("mu"),
                 "{rho} × {v} × {D} / {mu}", PIPE_REF, domain_checks=(_positive("mu"),))
PIP_FLAM = Formula("PIP.FRICTION_LAMINAR", "1", "層流 Darcy 摩擦係數", f_v, (Re_v,), 64 / _s("Re"),
                   "64 / {Re}", PIPE_REF, assumptions=("Re < 2300 完全發展層流；Darcy 係數（= 4 × Fanning）",),
                   domain_checks=(_positive("Re"),))
PIP_DPF = Formula("PIP.DP_FRICTION", "1", "直管摩擦壓降（Darcy-Weisbach）", dP_v, (f_v, L_v, D_v, rho_v, vel),
                  _s("f_D") * (_s("L") / _s("D")) * _s("rho") * _s("v") ** 2 / 2, "{f_D} × ({L} / {D}) × {rho} × {v}² / 2",
                  PIPE_REF, assumptions=("單相、等截面、沿程物性固定",))
PIP_DPK = Formula("PIP.DP_MINOR", "1", "局部損失壓降", dP_v, (K_v, rho_v, vel), _s("K") * _s("rho") * _s("v") ** 2 / 2,
                  "{K} × {rho} × {v}² / 2", PIPE_REF, assumptions=("管件以 K 值計入，不再另以等效長度重複計入",))
dz = _v("dz", r"\Delta z", "m", "出口高程 − 進口高程")
PIP_DPZ = Formula("PIP.DP_ELEVATION", "1", "高差靜壓差（出口高為正）", dP_v, (rho_v, g_v, dz),
                  _s("rho") * _s("g") * _s("dz"), "{rho} × {g} × {dz}", PIPE_REF)
M_v = _v("M", "M", "kg", "質量")
INV_MASS = Formula("INV.MASS", "1", "存量 = 密度 × 物理內容積", M_v, (rho_v, Vol_v), _s("rho") * _s("V"),
                   "{rho} × {V}", DEF_REF, assumptions=("質量流率與存量是不同物理量；此處只用密度與實際內容積",),
                   domain_checks=(_nonnegative("rho", "V"),))

# ---------------------------------------------------------------- 兩相（HEM）
rho_l = _v("rho_l", r"\rho_l", "kg/m³", "飽和液密度")
rho_g = _v("rho_g", r"\rho_g", "kg/m³", "飽和氣密度")
alpha_v = _v("alpha", r"\alpha", "1", "空隙率（氣相體積分率）")


def _alpha_hem(x: float, rho_l: float, rho_g: float) -> float:
    """均相流空隙率；x = 0、1 端點直接回傳 0、1（避免除零）。"""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    return 1.0 / (1.0 + ((1.0 - x) / x) * (rho_g / rho_l))


TP_ALPHA = Formula("TP.VOID_FRACTION_HEM", "1", "均相流空隙率", alpha_v, (x_v, rho_l, rho_g),
                   1 / (1 + ((1 - _s("x")) / _s("x")) * (_s("rho_g") / _s("rho_l"))),
                   "1 / (1 + ((1 − {x}) / {x}) × ({rho_g} / {rho_l}))", TWO_PHASE_REF,
                   assumptions=("均相流：氣液速度相同（滑移比 S = 1）", "x = 0 → α = 0；x = 1 → α = 1（端點極限）"),
                   domain_checks=((lambda v: 0 <= v["x"] <= 1, "乾度必須介於 0 與 1"), _positive("rho_l", "rho_g")),
                   numeric=lambda x, rho_l, rho_g: _alpha_hem(x, rho_l, rho_g))
TP_RHO_MIX = Formula("TP.MIXTURE_DENSITY", "1", "兩相混合密度（空隙率加權）", rho_v, (alpha_v, rho_g, rho_l),
                     _s("alpha") * _s("rho_g") + (1 - _s("alpha")) * _s("rho_l"),
                     "{alpha} × {rho_g} + (1 − {alpha}) × {rho_l}", TWO_PHASE_REF,
                     domain_checks=((lambda v: 0 <= v["alpha"] <= 1, "空隙率必須介於 0 與 1"),))
TP_RHO_HEM = Formula("TP.HEM_DENSITY", "1", "均相流密度（比容加權，與空隙率式等價）", rho_v, (x_v, rho_g, rho_l),
                     1 / (_s("x") / _s("rho_g") + (1 - _s("x")) / _s("rho_l")),
                     "1 / ({x} / {rho_g} + (1 − {x}) / {rho_l})", TWO_PHASE_REF,
                     domain_checks=((lambda v: 0 <= v["x"] <= 1, "乾度必須介於 0 與 1"), _positive("rho_l", "rho_g")))
mu_l = _v("mu_l", r"\mu_l", "Pa·s", "飽和液黏度")
mu_g = _v("mu_g", r"\mu_g", "Pa·s", "飽和氣黏度")
TP_MU = Formula("TP.MCADAMS_VISCOSITY", "1", "均相流黏度（McAdams）", mu_v, (x_v, mu_g, mu_l),
                1 / (_s("x") / _s("mu_g") + (1 - _s("x")) / _s("mu_l")), "1 / ({x} / {mu_g} + (1 − {x}) / {mu_l})",
                "McAdams 均相黏度定義（Collier & Thome 均相流章節，章節待核對）",
                domain_checks=((lambda v: 0 <= v["x"] <= 1, "乾度必須介於 0 與 1"), _positive("mu_l", "mu_g")))
G_v = _v("G", "G", "kg/(m²·s)", "質量通量")
rho_in = _v("rho_in", r"\rho_{in}", "kg/m³", "進口均相密度")
rho_out = _v("rho_out", r"\rho_{out}", "kg/m³", "出口均相密度")
TP_DPACC = Formula("TP.DP_ACCELERATION", "1", "加速壓降（均相）", dP_v, (G_v, rho_in, rho_out),
                   _s("G") ** 2 * (1 / _s("rho_out") - 1 / _s("rho_in")), "{G}² × (1 / {rho_out} − 1 / {rho_in})",
                   TWO_PHASE_REF, domain_checks=(_positive("rho_in", "rho_out"),))
PIP_MFLUX = Formula("PIP.MASS_FLUX", "1", "質量通量", G_v, (m_r, A_v), _s("m_r") / _s("A"), "{m_r} / {A}",
                    DEF_REF, domain_checks=(_positive("A"),))

# ---------------------------------------------------------------- 水桶
T0_v = _v("T0", "T_0", "K", "初始溫度")
T1_v = _v("T1", "T_1", "K", "下一步溫度")
Qin_v = _v("Q_in", r"\dot Q_{in}", "W", "輸入熱流")
Qout_v = _v("Q_out", r"\dot Q_{out}", "W", "移除熱流")
dt_v = _v("dt", r"\Delta t", "s", "時間步長")
Mt_v = _v("M", "M", "kg", "水質量")
TANK_EULER = Formula("TANK.EULER_STEP", "1", "完全混合水桶顯式 Euler 一步", T1_v, (T0_v, Qin_v, Qout_v, dt_v, Mt_v, cp_w),
                     _s("T0") + (_s("Q_in") - _s("Q_out")) * _s("dt") / (_s("M") * _s("cp")),
                     "{T0} + ({Q_in} − {Q_out}) × {dt} / ({M} × {cp})", FIRST_LAW,
                     original_text="M·cp·dT/dt = Q_in − Q_out → T[n+1] = T[n] + (Q_in − Q_out)·Δt/(M·cp)",
                     assumptions=("完全混合（桶內溫度均勻）", "熱流在步長內視為定值"),
                     domain_checks=(_positive("dt", "M", "cp"),))
t_v = _v("t", "t", "s", "時間")
Tt_v = _v("T_t", "T(t)", "K", "時間 t 的溫度")
TANK_ANALYTIC = Formula("TANK.ANALYTIC_CONSTANT_FLUX", "1", "定熱流解析解", Tt_v, (T0_v, Qin_v, Qout_v, t_v, Mt_v, cp_w),
                        _s("T0") + (_s("Q_in") - _s("Q_out")) * _s("t") / (_s("M") * _s("cp")),
                        "{T0} + ({Q_in} − {Q_out}) × {t} / ({M} × {cp})", FIRST_LAW,
                        domain_checks=(_positive("M", "cp"), _nonnegative("t")))

CATALOG: tuple[Formula, ...] = tuple(
    value for value in list(globals().values()) if isinstance(value, Formula)
)


def catalog_by_id() -> dict[str, Formula]:
    """公式 ID → Formula。

回傳：
    dict。"""
    return {formula.formula_id: formula for formula in CATALOG}


def colebrook_friction(Re: float, rel_roughness: float, trace: CalculationTrace | None = None, *,
                       tolerance: float = 1e-12, max_iterations: int = 50) -> float:
    """Colebrook-White 隱式式求 Darcy 摩擦係數（固定點迭代，初值取 Haaland 顯式近似）。

    1/√f = −2 log10( (ε/D)/3.7 + 2.51/(Re √f) )

參數：
    Re: 雷諾數（> 4000 為紊流適用範圍；呼叫端負責轉捩區策略）。
    rel_roughness: 相對粗糙度 ε/D。
    trace: 演算紀錄。
    tolerance: 1/√f 相對變化的收斂門檻。
    max_iterations: 最大迭代次數。

回傳：
    Darcy 摩擦係數。

引發：
    FormulaDomainError：Re 非正、粗糙度為負或未收斂時。"""
    if not (math.isfinite(Re) and Re > 0) or not (math.isfinite(rel_roughness) and rel_roughness >= 0):
        raise FormulaDomainError("Colebrook：Re 必須為正、相對粗糙度不可為負。")
    haaland = -1.8 * math.log10((rel_roughness / 3.7) ** 1.11 + 6.9 / Re)
    inv = haaland
    history = [inv]
    converged = False
    for _ in range(max_iterations):
        new = -2.0 * math.log10(rel_roughness / 3.7 + 2.51 * inv / Re)
        history.append(new)
        if abs(new - inv) <= tolerance * abs(new):
            inv = new
            converged = True
            break
        inv = new
    if not converged:
        raise FormulaDomainError(f"Colebrook 迭代 {max_iterations} 次未收斂（Re={Re}, ε/D={rel_roughness}）。")
    f = 1.0 / inv**2
    if trace is not None:
        trace.add(CalculationStep(
            step_id="", kind=StepKind.FORMULA, title="紊流 Darcy 摩擦係數（Colebrook-White）",
            formula_id="PIP.FRICTION_COLEBROOK", formula_version="1",
            equation_latex=r"\frac{1}{\sqrt{f_D}} = -2\log_{10}\left(\frac{\varepsilon/D}{3.7} + \frac{2.51}{Re\sqrt{f_D}}\right)",
            equation_text="1/sqrt(f) = -2 log10((eps/D)/3.7 + 2.51/(Re sqrt(f)))",
            rearranged_text="隱式：以 y = 1/√f 固定點迭代 y_{k+1} = −2 log10((ε/D)/3.7 + 2.51·y_k/Re)；初值為 Haaland 近似",
            substitution_text=f"Re = {format_full(Re)}, ε/D = {format_full(rel_roughness)} → f_D = {format_full(f)}",
            inputs=[TracedValue("Re", Re, "1"), TracedValue("eps_D", rel_roughness, "1", description="相對粗糙度")],
            outputs=[TracedValue("f_D", f, "1", "PIP.FRICTION_COLEBROOK", "Darcy 摩擦係數")],
            unit_check="Re、ε/D、f_D 皆無因次",
            assumptions=["紊流（Re > 4000）、完全發展、單相", "Darcy 係數（= 4 × Fanning）"],
            references=[PIPE_REF + "；Colebrook (1939) 原式，期刊頁碼待核對"],
            data={"iterations_1_over_sqrt_f": history, "converged": converged, "tolerance": tolerance},
        ))
    return f
