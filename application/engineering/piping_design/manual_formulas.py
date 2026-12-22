"""手算表的公式條目（教學寫法的 LaTeX；與 Formula Registry 的 SymPy 輸出無關，不引用它）。

R32 十六步一步一條；教材範例只有真正有符號的步驟才有 LaTeX，其餘維持文字。括號一律 ``\\left( \\right)``。
"""

from __future__ import annotations

from application.engineering.formula_image import FormulaItem

_SRC = "手算表（教學寫法）"
_DP = r"\Delta P = \Delta P_{\text{直管}} + \Delta P_{\text{彎頭}} + \Delta P_{\text{靜壓}}"

_R32 = (
    (r"P_e = P_{\mathrm{sat}}(T_e),\quad P_c = P_{\mathrm{sat}}(T_c)", "P_e = P_sat(T_e)，P_c = P_sat(T_c)"),
    (r"h_4 = h\left(P_c,\ T_c - SC_4\right)", "h₄ = h(P_c, T_c − SC₄)"),
    (r"h_8 = h\left(P_e,\ T_e + SH_8\right)", "h₈ = h(P_e, T_e + SH₈)"),
    (r"Z = z_{\text{室內機}} - z_{\text{室外機}}", "Z = z_室內機 − z_室外機"),
    (r"h_5 = h_4 - g\,Z", "h₅ = h₄ − g·Z"),
    (r"h_6 = h_7 = h_5", "h₆ = h₇ = h₅"),
    (r"\dot{m} = \dfrac{Q_e}{h_8 - h_7}", "ṁ = Q_e / (h₈ − h₇)"),
    (r"\mathrm{Re} = \dfrac{\rho\, v\, D}{\mu},\quad f_{\mathrm{Darcy}}", "Re = ρ·v·D/μ；f（Darcy）"),
    (_DP, "ΔP = ΔP_直管 + ΔP_彎頭 + ΔP_靜壓"),
    (r"SC_{\min} = \min\left(T_{\mathrm{sat}}(P) - T\right)", "SC_min = min(T_sat(P) − T)"),
    (r"P_5 = P_c - \Delta P_{\text{液管}}", "P₅ = P_c − ΔP_液管"),
    (_DP, "ΔP = ΔP_直管 + ΔP_彎頭 + ΔP_靜壓"),
    (r"h_1 = h_8 + g\,Z;\quad P_1 = P_e - \Delta P_{\text{吸氣管}}", "h₁ = h₈ + g·Z；P₁ = P_e − ΔP_吸氣管"),
    (r"s_2 = s_1;\quad h_2 = h\left(P_c,\ s_1\right)", "s₂ = s₁；h₂ = h(P_c, s₁)"),
    (r"W = \dot{m}\left(h_2 - h_1\right);\ Q_c = \dot{m}\left(h_2 - h_4\right);\ \mathrm{COP} = \dfrac{Q_e}{W}",
     "W = ṁ(h₂ − h₁)；Q_c = ṁ(h₂ − h₄)；COP = Q_e / W"),
    (r"\Delta\mathrm{COP} = \dfrac{\mathrm{COP} - \mathrm{COP}_0}{\mathrm{COP}_0}", "ΔCOP = (COP − COP₀) / COP₀"),
)

R32_FORMULAS: tuple[FormulaItem, ...] = tuple(
    FormulaItem(f"manual.r32.{i:02d}", latex, text, _SRC) for i, (latex, text) in enumerate(_R32, start=1))

_TEXTBOOK = {
    "ex192": {2: (r"v = \dfrac{\dot{m}}{\rho A}", "v = ṁ / (ρA)")},
    "ex194": {
        1: (r"\Delta P_f", "ΔP_f"),
        2: (r"\Delta P_z = \rho\, g\, Z", "ΔP_z = ρ g Z"),
        3: (r"\Delta P_f + \Delta P_z", "ΔP_f + ΔP_z"),
        4: (r"SC_{\min}", "SC_min"),
        5: (r"P_{\mathrm{sat}},\ \rho", "P_sat、ρ"),
    },
}


def formula_for(case: str, number: int, text: str) -> FormulaItem:
    """某案例某步驟的公式條目（沒有 LaTeX 的步驟只帶文字，UI 直接顯示文字）。

參數：
    case: 案例鍵（``r32``、``ex192``、``ex194``）。
    number: 步驟編號（從 1 起）。
    text: 該步驟原有的文字公式（找不到 LaTeX 時使用）。

回傳：
    FormulaItem。"""
    if case == "r32" and 1 <= number <= len(R32_FORMULAS):
        return R32_FORMULAS[number - 1]
    entry = _TEXTBOOK.get(case, {}).get(number)
    if entry is not None:
        return FormulaItem(f"manual.{case}.{number:02d}", entry[0], entry[1], "手算表（教學寫法）；教材頁碼待核對")
    return FormulaItem(f"manual.{case}.{number:02d}", "", text, "手算表（文字）")
