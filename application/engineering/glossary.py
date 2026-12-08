"""工程術語與參數說明 registry（UI、報告、演算紀錄共用；唯一來源）。

兩層結構：

- ``TERMS``：工程術語（ID → :class:`GlossaryEntry`），含中文／英文名稱、符號、單位、物理定義、計算目的、
  相關公式（**以 SymPy Formula Registry 的 formula_id 連結**，顯示時取 registry 的 LaTeX，不另寫一份公式）、
  增減影響、適用條件、常見誤解、文獻與人工驗證建議；合理範圍不在此重寫，而是連結工程假設紀錄
  （``assumption_ids``），顯示時取假設紀錄的範圍與範圍依據。
- ``FIELDS``：結果欄位鍵（例如 ``Te_k``）→（顯示名稱, 術語 ID）。程式欄位與 JSON 不改名，只透過此表顯示中文。

本模組只有資料與查詢，不做工程計算。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from domain.engineering import formulas as _F

from . import glossary_core as _core

FORMULAS: dict[str, _F.Formula] = {f.formula_id: f for f in vars(_F).values() if isinstance(f, _F.Formula)}


@dataclass(frozen=True)
class GlossaryEntry:
    """一個工程術語或參數的說明。"""

    term_id: str
    zh: str
    en: str
    symbol: str
    unit: str
    category: str
    definition: str
    purpose: str
    formula_ids: tuple[str, ...] = ()
    formula_text: str = ""
    inputs: str = ""
    outputs: str = ""
    increase: str = ""
    decrease: str = ""
    conditions: str = ""
    misconceptions: str = ""
    references: str = ""
    verification: str = ""
    assumption_ids: tuple[str, ...] = ()
    parameter_ids: tuple[str, ...] = ()
    equipment: str = ""
    limits: str = ""
    not_applicable: tuple[tuple[str, str], ...] = ()  # (欄位, 不適用理由)
    advanced: bool = False  # True：只在完整工程模式的術語表列出

    @property
    def title(self) -> str:
        """「中文名稱 符號」。

回傳：
            字串。"""
        return f"{self.zh} {self.symbol}".strip()

    def formulas(self) -> list[tuple[str, str, str]]:
        """連結公式（formula_id, 標題, LaTeX），取自 SymPy Formula Registry。

回傳：
            清單。"""
        return [(fid, FORMULAS[fid].title, FORMULAS[fid].display_latex or "") for fid in self.formula_ids if fid in FORMULAS]


CATEGORIES = ("冷凍循環", "壓縮機", "熱交換器", "水泵與水側", "FCU 與濕空氣", "管路設計", "冷媒存量", "穩態數值求解", "研究分析", "結果狀態")

_TEXTBOOK_CYCLE = "Çengel & Boles《Thermodynamics》冷凍循環章（一般教科書背景，非本次核對的文獻依據；章節未核對）"
_TEXTBOOK_HX = "Incropera et al.《Fundamentals of Heat and Mass Transfer》熱交換器章（一般教科書背景，非本次核對的文獻依據；章節未核對）"
_TEXTBOOK_FLUID = "White《Fluid Mechanics》管流章（一般教科書背景，非本次核對的文獻依據；章節未核對）"
_ASHRAE_PSY = "ASHRAE Handbook—Fundamentals, Psychrometrics（未取得原文）；EnergyPlus Engineering Reference（REF-ENERGYPLUS-COILS）"
_COOLPROP = "Lemmon（2003）狀態方程式經 CoolProp 計算（REF-LEMMON2003、REF-COOLPROP2014）"


def _e(term_id: str, zh: str, en: str, symbol: str, unit: str, category: str, definition: str, purpose: str, **kw: Any) -> GlossaryEntry:
    for key in ("formula_ids", "assumption_ids", "parameter_ids"):
        if key in kw and isinstance(kw[key], str):
            kw[key] = (kw[key],)
        elif key in kw:
            kw[key] = tuple(kw[key])
    return GlossaryEntry(term_id, zh, en, symbol, unit, category, definition, purpose, **kw)


_ENTRIES: tuple[GlossaryEntry, ...] = (
    # ------------------------------------------------------------------ 冷凍循環
    _e("TE", "蒸發溫度", "evaporating temperature", "Te", "°C", "冷凍循環",
       "冷媒在蒸發壓力下相變吸熱的基準飽和溫度。本模型對 R410A（近共沸混合冷媒）以蒸發壓力下的露點溫度定義 Te。",
       "Te 決定蒸發壓力、吸氣密度、壓縮比、冷媒質量流率與冷凍循環 COP。",
       formula_ids=("CYC.PRESSURE_RATIO",), inputs="C01 由參數指定；C05 由蒸發器與壓縮機的能量平衡聯立求解。",
       outputs="蒸發壓力、吸氣狀態、冷量、壓縮比、COP。",
       increase="在冷凝條件與其他因素固定時，Te 較高通常使壓縮比下降、吸氣密度上升，冷量與循環 COP 傾向改善；"
                "但仍受換熱溫差、冰水溫度需求與設備性能限制，不能宣稱 Te 越高一定越好。",
       decrease="Te 較低使壓縮比上升、吸氣密度下降，冷量與 COP 傾向降低；接近 0 °C 時需注意蒸發器水側結冰風險。",
       conditions="飽和狀態；R410A 溫度滑移約 0.1 K，露點與泡點差異小但不為零。",
       misconceptions="蒸發溫度不是冰水出水溫度，也不是壓縮機吸氣溫度（吸氣溫度 = Te + 過熱度）。",
       references=_COOLPROP + "；" + _TEXTBOOK_CYCLE,
       verification="以 Te 查 R410A 飽和表（V01 物性表比較）核對蒸發壓力；實機以吸氣壓力換算飽和溫度比較。"),
    _e("TC", "冷凝溫度", "condensing temperature", "Tc", "°C", "冷凍循環",
       "冷媒在冷凝壓力下相變放熱的基準飽和溫度。本模型以冷凝壓力下的泡點溫度定義 Tc。",
       "Tc 決定冷凝壓力、壓縮比、壓縮功與排熱量；與熱水或室外空氣溫度共同決定冷凝器換熱。",
       formula_ids=("CYC.PRESSURE_RATIO",), inputs="C01 指定；C05 由冷凝器與壓縮機能量平衡求解。",
       outputs="冷凝壓力、排氣與液管狀態、壓縮功、COP。",
       increase="Tc 上升使壓縮比與比壓縮功增加、冷凍效果下降，冷房 COP 傾向下降；熱水溫度需求越高，Tc 通常越高。",
       decrease="Tc 下降有利冷房 COP，但受冷凝側熱源溫度與換熱能力限制。",
       conditions="飽和狀態；排熱側溫度必須低於 Tc 才能放熱。",
       misconceptions="冷凝溫度不是熱水出水溫度，也不是排氣溫度（排氣為過熱蒸氣，溫度高於 Tc）。",
       references=_COOLPROP, verification="以 Tc 查飽和表核對冷凝壓力；實機以排氣側壓力換算。"),
    _e("PE", "蒸發壓力", "evaporating pressure", "Pe", "kPa（絕對壓力）", "冷凍循環",
       "蒸發溫度對應的飽和（露點）壓力，以絕對壓力表示。", "決定吸氣狀態與壓縮比。",
       formula_ids=("CYC.PRESSURE_RATIO",), outputs="吸氣密度、壓縮比。",
       increase="Pe 上升（Te 上升）使吸氣密度與質量流率增加。", decrease="Pe 下降使吸氣密度與質量流率下降。",
       conditions="絕對壓力；壓力錶讀值為表壓，需加大氣壓力。",
       misconceptions="壓力錶讀值是表壓；與物性表比較前必須換成絕對壓力。", references=_COOLPROP,
       verification="V01 以製造商飽和表比較 5 °C、10 °C 露點壓力。"),
    _e("PC", "冷凝壓力", "condensing pressure", "Pc", "kPa（絕對壓力）", "冷凍循環",
       "冷凝溫度對應的飽和（泡點）壓力，以絕對壓力表示。", "決定排氣壓力與壓縮比。",
       formula_ids=("CYC.PRESSURE_RATIO",), increase="Pc 上升使壓縮比與壓縮功上升。", decrease="Pc 下降使壓縮功下降。",
       conditions="絕對壓力。", misconceptions="同上，表壓與絕對壓力不可混用。", references=_COOLPROP,
       verification="V01 以製造商飽和表比較 50 °C、60 °C 泡點壓力。"),
    _e("SH", "過熱度", "superheat", "SH", "K", "冷凍循環",
       "壓縮機吸氣溫度高於蒸發露點溫度的量：SH = T1 − Te。", "確保壓縮機吸入氣體、決定吸氣狀態（密度、焓）。",
       inputs="參數 P.CYC.SH_DEMO 等（示範值）。", outputs="吸氣密度、比焓、排氣溫度。",
       increase="過熱度上升使吸氣密度下降（質量流率下降）、排氣溫度上升；蒸發器部分面積用於過熱。",
       decrease="過熱度過低有液擊風險（模型不模擬液擊）。",
       conditions="模型以固定 SH 計算，不模擬膨脹閥控制。", misconceptions="過熱度是溫差（K），不是吸氣溫度本身。",
       references="AREP #11 試驗條件 SH 20 °F（只作範圍上限，A-SH）", verification="實測吸氣溫度與吸氣壓力換算的飽和溫度相減。",
       assumption_ids=("A-SH",)),
    _e("SC", "過冷度", "subcooling", "SC", "K", "冷凍循環",
       "冷凝器出口液體溫度低於冷凝泡點溫度的量：SC = Tc − T3。", "決定膨脹前液體焓，影響冷凍效果與液管閃發風險。",
       increase="過冷度增加使節流後乾度下降、單位質量冷凍效果上升；冷凝器部分面積用於過冷。",
       decrease="過冷度不足時液管壓降可能造成閃發（兩相進入膨脹閥）。",
       conditions="模型以固定 SC 計算。", misconceptions="過冷度是溫差，不是液管溫度本身。",
       references="AREP #11 試驗條件 SC 15 °F（只作範圍上限，A-SC）", verification="實測液管溫度與冷凝壓力換算的泡點溫度相減。",
       assumption_ids=("A-SC",)),
    _e("H", "比焓", "specific enthalpy", "h", "kJ/kg", "冷凍循環",
       "單位質量流體所攜帶的能量（內能 + 流動功）。", "冷量、壓縮功、排熱都由狀態點間的焓差計算。",
       formula_ids=("CYC.QE_SPECIFIC", "CYC.W_SPECIFIC", "CYC.QC_SPECIFIC"),
       conditions="焓的絕對值依參考基準（ASHRAE、IIR 等）而不同，但焓差與基準無關。",
       misconceptions="不同物性表的焓值可能相差一個常數；比較前要先確認參考基準（V01 檢查）。", references=_COOLPROP,
       verification="以飽和表查同一基準的焓核對；比較焓差而不是焓的絕對值。"),
    _e("S", "比熵", "specific entropy", "s", "kJ/(kg·K)", "冷凍循環",
       "狀態函數，用於定義等熵壓縮（理想壓縮）終點。", "由吸氣熵與排氣壓力求等熵排氣焓 h2s。",
       formula_ids=("CYC.H2_ISENTROPIC",), misconceptions="熵的絕對值同樣依參考基準而定。", references=_COOLPROP,
       verification="以物性表在排氣壓力下以相同熵內插 h2s。"),
    _e("RHO", "密度", "density", "ρ", "kg/m³", "冷凍循環",
       "單位體積質量。", "吸氣密度決定壓縮機質量流率；液相與氣相密度決定冷媒存量。",
       formula_ids=("CMP.MASS_FLOW", "INV.MASS"), misconceptions="兩相區的平均密度依空隙率模型而定，不是單一物性。",
       references=_COOLPROP, verification="V01 以飽和表比較 5 °C 飽和氣密度與 40 °C 飽和液密度。"),
    _e("X", "乾度", "vapor quality", "x", "—", "冷凍循環",
       "兩相混合物中氣相的質量分率（0 = 飽和液，1 = 飽和氣）。", "描述節流後蒸發器入口狀態與兩相存量。",
       formula_ids=("EXP.QUALITY_PURE",), misconceptions="質量乾度 x 不等於體積上的氣相比例（空隙率 α）。",
       references=_COOLPROP, verification="以槓桿法則 x = (h − h_l)/(h_g − h_l) 核對（V10）。"),
    _e("MDOT_R", "冷媒質量流率", "refrigerant mass flow rate", "ṁ_r", "kg/s", "冷凍循環",
       "單位時間流經壓縮機的冷媒質量。", "把單位質量的冷凍效果、壓縮功換成功率（W）。",
       formula_ids=("CMP.MASS_FLOW", "GEN.RATE_FROM_SPECIFIC"), inputs="吸氣密度、排氣容積、轉速、容積效率。",
       outputs="冷量、壓縮功率、排熱量。", increase="流率上升使冷量與耗電同時上升。", decrease="流率下降使冷量下降。",
       misconceptions="質量流率（kg/s）與系統冷媒充填量（kg）是不同物理量。", references=_TEXTBOOK_CYCLE,
       verification="V04：ρ_suc × V_d × N × η_v 手算。"),
    _e("QE_SPEC", "單位質量冷凍效果", "specific refrigerating effect", "q_e", "kJ/kg", "冷凍循環",
       "每 kg 冷媒在蒸發器吸收的熱量：q_e = h1 − h4。", "乘以質量流率得到冷量。", formula_ids=("CYC.QE_SPECIFIC",),
       increase="過冷度增加或 Tc 降低使 q_e 上升。", references=_TEXTBOOK_CYCLE, verification="V02 以狀態點焓差手算。"),
    _e("W_SPEC", "單位質量壓縮功", "specific compression work", "w", "kJ/kg", "冷凍循環",
       "每 kg 冷媒在壓縮機獲得的焓升：w = h2 − h1（冷媒側）。", "乘以質量流率得到冷媒側壓縮功率。", formula_ids=("CYC.W_SPECIFIC",),
       increase="壓縮比上升或等熵效率下降使 w 上升。", misconceptions="冷媒側壓縮功不等於壓縮機電功率（差額為機電損失）。",
       references=_TEXTBOOK_CYCLE, verification="V02、V03。"),
    _e("QE", "蒸發器冷凍能力", "evaporator capacity", "Q_e", "kW", "冷凍循環",
       "蒸發器中冷媒每單位時間吸收的熱量：Q_e = ṁ_r·q_e。", "主機冷量與 COP 分子。",
       formula_ids=("GEN.RATE_FROM_SPECIFIC", "HX.Q_FROM_EPS"), outputs="主機 COP、冰水側溫降。",
       misconceptions="蒸發器冷量不等於房間實際得到的冷量（FCU 交付冷量另計，並受乾盤管模型限制）。",
       references=_TEXTBOOK_CYCLE, verification="冷媒側 ṁ·Δh 與水側 ṁ_w·c_p·ΔT 兩者比較（V06、V07）。"),
    _e("QC", "冷凝器排熱量", "condenser heat rejection", "Q_c", "kW", "冷凍循環",
       "冷凝器中冷媒每單位時間放出的熱量：Q_c = ṁ_r·(h2 − h3)。", "熱水側可回收的熱量與暖房 COP 分子。",
       formula_ids=("CYC.QC_SPECIFIC", "GEN.RATE_FROM_SPECIFIC"),
       misconceptions="Q_c ≈ Q_e + W_r（冷媒側）；與電功率比較時需注意壓縮機損失的去向假設。",
       references=_TEXTBOOK_CYCLE, verification="V08；能量殘差 R = Q_c − Q_e − W_r（V19）。"),
    _e("PR", "壓縮比", "pressure ratio", "PR", "—", "冷凍循環",
       "排氣與吸氣絕對壓力之比：PR = Pc/Pe。", "壓縮比越大，壓縮功越大、容積效率通常越低。", formula_ids=("CYC.PRESSURE_RATIO",),
       misconceptions="必須用絕對壓力，用表壓會高估壓縮比。", references=_TEXTBOOK_CYCLE, verification="以 Pc、Pe 直接相除。"),
    _e("COP_CYCLE", "冷凍循環 COP", "cycle coefficient of performance", "COP_cycle", "—", "冷凍循環",
       "冷凍效果與冷媒側壓縮功之比：q_e/w。", "只描述熱力循環本身，不含馬達、泵、風機等損失。",
       formula_ids=("COP.SPECIFIC",), misconceptions="循環 COP 不是主機 COP，更不是系統 COP。", references=_TEXTBOOK_CYCLE,
       verification="以狀態點焓手算（V20）。"),
    _e("COP_UNIT", "主機 COP", "unit COP", "COP_unit", "—", "冷凍循環",
       "蒸發器冷量 ÷ 主機邊界內的電功率：水冷運轉只有壓縮機電功率；氣冷運轉另含室外風機（未知時為部分邊界）。", "評估壓縮機與循環的整體效率。",
       formula_ids=("COP.DEFINITION",), misconceptions="主機 COP 不是完整系統 COP；「主機 COP = 循環 COP × η_em」只在主機分母只有壓縮機電功率、分子相同時成立。",
       references="COP 定義式（定義）", verification="V20；確認分母包含哪些功率項。"),
    _e("COP_SYSTEM", "系統 COP", "system COP", "COP_sys", "—", "冷凍循環",
       "FCU 交付冷量 ÷（壓縮機 + 水泵 + 風機 + 其他）電功率。本模型分子僅為乾盤管顯熱。",
       "評估使用端得到的冷量與總耗電。", formula_ids=("COP.DEFINITION",),
       misconceptions="任一功率項未知時為「部分邊界」：分子與運轉條件相同、未計入功率為正值時，部分邊界值會高於完整邊界值，不可當完整系統 COP；乾盤管不適用時分子也不是總冷房能力，無法判斷相對實際總 COP 的偏差方向。",
       references="COP 定義式", verification="列出分母各功率項來源；未知項不得以 0 代入。"),
    _e("COP_DUAL", "雙效 COP", "dual-effect COP", "COP_dual", "—", "冷凍循環",
       "同時利用的冷量與熱量之和 ÷ 總電功率。", "雙效熱泵同時供冷與供熱時的總效益指標。", formula_ids=("COP.DEFINITION",),
       conditions="冷量與熱量都必須是有效、有限且為正的利用量；否則標為不適用。",
       misconceptions="雙效 COP 會比單效 COP 大，不代表設備效率提高，只是分子計入兩種利用。", references="COP 定義式",
       verification="核對熱量是否真的被利用（熱水桶淨熱）。"),
    _e("RESID_CYCLE", "冷媒循環能量殘差", "cycle energy residual", "R", "W", "冷凍循環",
       "R = Q_c − Q_e − W_r。理想穩態循環應為 0。", "檢查狀態點與流率是否一致。", formula_ids=("CYC.ENERGY_RESIDUAL",),
       misconceptions="殘差接近 0 只表示能量帳一致，不代表模型參數正確。", references="熱力學第一定律",
       verification="V19。"),
    # ------------------------------------------------------------------ 壓縮機
    _e("VD", "排氣容積", "displacement per revolution", "V_d", "cm³/rev", "壓縮機",
       "壓縮機每轉理論吸入的體積。", "與轉速相乘得到理論排氣量。", formula_ids=("CMP.MASS_FLOW",),
       references="本機 49 cm³/rev（規格書，二手轉錄）", verification="原廠型錄或銘牌。"),
    _e("V_THEO", "理論排氣量", "theoretical swept volume flow", "V̇_th", "m³/s", "壓縮機",
       "V̇_th = V_d·N：不考慮餘隙與洩漏時每秒吸入體積。", "乘以吸氣密度與容積效率得到質量流率。",
       formula_ids=("CMP.MASS_FLOW",), misconceptions="理論排氣量不是實際吸氣量；差異由容積效率表示。"),
    _e("V_SUC", "實際吸氣體積流率", "actual suction volume flow", "V̇_suc", "m³/s", "壓縮機",
       "實際吸入的體積流率 = η_v·V̇_th = ṁ_r/ρ_suc。", "連結質量流率與吸氣狀態。", formula_ids=("CMP.MASS_FLOW",)),
    _e("RHO_SUC", "吸氣密度", "suction density", "ρ_suc", "kg/m³", "壓縮機",
       "壓縮機吸氣口（蒸發壓力、Te + SH）冷媒蒸氣密度。", "決定相同體積流率下的質量流率。",
       formula_ids=("CMP.MASS_FLOW",), increase="Te 上升或過熱度下降使吸氣密度上升。", references=_COOLPROP),
    _e("N", "壓縮機轉速", "compressor speed", "N", "rev/s", "壓縮機",
       "每秒機械轉數 N = f·k_rev。", "與排氣容積相乘得到理論排氣量。", formula_ids=("CMP.SPEED",),
       misconceptions="運轉頻率（Hz）不一定等於轉速（rev/s）；馬達極數與滑差由 k_rev 表示。"),
    _e("FREQ", "運轉頻率", "operating frequency", "f", "Hz", "壓縮機",
       "變頻器輸出頻率。", "換算轉速。", formula_ids=("CMP.SPEED",),
       conditions="本模型只在確認範圍內使用；類比效率資料只有單一轉速，不能推導變頻特性。"),
    _e("KREV", "轉速修正係數", "speed per frequency", "k_rev", "rev/(s·Hz)", "壓縮機",
       "每 Hz 對應的機械轉速。", "頻率 → 轉速。", formula_ids=("CMP.SPEED",),
       references="AREP #11 §2b 類比推估（A-CMP-KREV）", assumption_ids=("A-CMP-KREV",), parameter_ids=("P.CMP.REV_PER_HZ",),
       verification="實測轉速或取得馬達極數與滑差。"),
    _e("ETA_IS", "壓縮機等熵效率", "isentropic efficiency", "η_is", "—", "壓縮機",
       "相同吸氣狀態與排氣壓力下，理想等熵焓升與實際冷媒焓升之比：η_is = (h2s − h1)/(h2 − h1)。",
       "由等熵排氣焓求實際排氣焓與冷媒側壓縮功。", formula_ids=("CYC.H2_ISENTROPIC",),
       increase="η_is 上升使比壓縮功下降、排氣溫度下降、COP 上升。", decrease="η_is 下降使壓縮功與排氣溫度上升。",
       misconceptions="等熵效率不是馬達效率，也不是容積效率；目前數值為相似型號文獻的類比推估，不是本機實測效率。",
       references="ORNL AREP #11 表 A1（REF-ORNL-AREP11）；第五份報告 §8 擬合研究", assumption_ids=("A-CMP-ETA-IS",),
       parameter_ids=("P.CMP.ETA_IS_DEMO",), verification="以排氣溫度與吸排氣壓力反算（V03 方法）；需本機量測。"),
    _e("ETA_V", "容積效率", "volumetric efficiency", "η_v", "—", "壓縮機",
       "實際吸入質量 ÷（吸氣密度 × 理論排氣量）。", "由理論排氣量求質量流率。", formula_ids=("CMP.MASS_FLOW", "CMP.ETAV_CALIBRATION"),
       increase="η_v 上升使質量流率與冷量上升。", decrease="壓縮比上升通常使 η_v 下降（餘隙再膨脹、洩漏）。",
       misconceptions="容積效率與等熵效率是不同損失機制。", references="ORNL AREP #11（類比推估）", assumption_ids=("A-CMP-ETA-V",),
       parameter_ids=("P.CMP.ETA_V_DEMO",), verification="實測冷媒質量流率與吸氣狀態反算。"),
    _e("ETA_EM", "機電總效率", "electromechanical efficiency", "η_em", "—", "壓縮機",
       "冷媒側壓縮功率 ÷ 壓縮機輸入電功率。", "由冷媒側功率求電功率。", formula_ids=("CMP.ELECTRIC_POWER",),
       misconceptions="包含馬達、機械摩擦與變頻器（若量測點在其前）損失；不是等熵效率。",
       references="ORNL AREP #11（類比推估）", assumption_ids=("A-CMP-ETA-EM",), parameter_ids=("P.CMP.ETA_EM_DEMO",),
       verification="功率計量測輸入電功率並與 ṁ·(h2 − h1) 比較。"),
    _e("W_R", "冷媒側壓縮功率", "refrigerant-side compression power", "W_r", "kW", "壓縮機",
       "W_r = ṁ_r·(h2 − h1)：冷媒實際獲得的能量。", "能量平衡與電功率計算。", formula_ids=("GEN.RATE_FROM_SPECIFIC",),
       misconceptions="不是電功率；電功率 = W_r/η_em。"),
    _e("P_EL", "壓縮機輸入電功率", "compressor electric power", "P_el", "kW", "壓縮機",
       "壓縮機從電源取得的實功率。", "COP 分母。", formula_ids=("CMP.ELECTRIC_POWER",),
       misconceptions="電功率與冷媒側功率之差為壓縮機損失，其去向（排入冷媒或環境）是模型假設。",
       verification="以功率計量測（不是電壓 × 電流）。"),
    _e("T_DIS", "排氣溫度", "discharge temperature", "T2", "°C", "壓縮機",
       "壓縮機出口過熱蒸氣溫度。", "檢查壓縮機運轉限制、反算等熵效率。", formula_ids=("CYC.H2_ISENTROPIC",),
       increase="壓縮比上升或 η_is 下降使排氣溫度上升。", misconceptions="排氣溫度高於冷凝溫度是正常的。",
       verification="實測排氣管溫度（注意保溫與量測點位置）。"),
    _e("CMP_LOSS", "壓縮機損失", "compressor loss", "Q_loss", "kW", "壓縮機",
       "P_el − W_r：未成為冷媒焓升的功率。", "說明電功率與冷媒側功率的差額去向。", formula_ids=("CMP.LOSS",),
       misconceptions="損失熱的去向（排入吸氣、殼體散熱）在本模型是假設。"),
    # ------------------------------------------------------------------ 熱交換器
    _e("U", "總熱傳係數", "overall heat transfer coefficient", "U", "W/(m²·K)", "熱交換器",
       "單位面積、單位溫差的熱傳量；1/U 為兩側對流熱阻與壁面、污垢熱阻之和。", "與面積相乘得到 UA。",
       misconceptions="U 會隨流量、相態與污垢變化，不是固定常數。", references=_TEXTBOOK_HX),
    _e("A_HX", "熱交換面積", "heat transfer area", "A", "m²", "熱交換器", "有效熱交換面積。", "UA = U·A。",
       references="板式換熱器面積為二手轉述（R096M 1.53 m²、R050 0.714 m²）"),
    _e("UA", "整體熱傳能力（有效 UA）", "overall conductance", "UA", "W/K", "熱交換器",
       "總熱傳係數 U 與有效熱交換面積 A 的乘積。", "描述換熱器在指定溫差及流動條件下的換熱能力；在適用條件下 Q = UA·ΔT_lm。",
       formula_ids=("HX.UA_FROM_LMTD", "HX.Q_FROM_UA_LMTD", "HX.NTU"),
       inputs="水側流量、冷媒流量、進出口溫度、面積、熱傳係數。", outputs="NTU、有效度、熱量、Te／Tc。",
       increase="UA 上升使接近溫差縮小：蒸發器 Te 上升、冷凝器 Tc 下降，COP 傾向改善。",
       decrease="UA 下降（例如結垢、流量下降）使接近溫差擴大。",
       conditions="本模型固定 UA，不反映流量、相態及熱傳係數隨工況變化。",
       misconceptions="單點反推的 UA 只代表該工況；不同流量下的 UA 不能直接沿用。",
       references=_TEXTBOOK_HX + "；第五份報告 §9 UA 研究", assumption_ids=("A-EVAP-UA", "A-COND-UA"),
       parameter_ids=("P.EVAP.UA", "P.COND.UA"), verification="由實測水量、進出水溫與飽和溫度以 Q/ΔT_lm 反算（V09 方法）。"),
    _e("LMTD", "對數平均溫差", "log mean temperature difference", "ΔT_lm", "K", "熱交換器",
       "ΔT_lm = (ΔT1 − ΔT2)/ln(ΔT1/ΔT2)，ΔT1、ΔT2 為兩端溫差。", "Q = UA·F·ΔT_lm。", formula_ids=("HX.LMTD",),
       conditions="兩端溫差必須同號且不為零；一側等溫相變時 F = 1。", misconceptions="不是進出口平均溫差的算術平均。",
       references=_TEXTBOOK_HX, verification="V09 手算。"),
    _e("NTU", "熱傳單元數", "number of transfer units", "NTU", "—", "熱交換器",
       "NTU = UA/C_min：換熱器相對於流體熱容量率的大小。", "ε-NTU 法計算有效度。", formula_ids=("HX.NTU",),
       references=_TEXTBOOK_HX),
    _e("EPS", "熱交換器有效度", "effectiveness", "ε", "—", "熱交換器",
       "實際熱量 ÷ 最大可能熱量。一側等溫相變：ε = 1 − exp(−NTU)。", "由進口溫度直接求熱量。",
       formula_ids=("HX.EPS_PHASE_CHANGE", "HX.EPS_COUNTERFLOW", "HX.Q_FROM_EPS"),
       misconceptions="有效度接近 1 表示接近溫差很小，不代表熱量大。", references=_TEXTBOOK_HX),
    _e("C_RATE", "熱容量率", "heat capacity rate", "C", "W/K", "熱交換器", "C = ṁ·c_p。", "NTU 與溫升計算。",
       formula_ids=("HX.CAPACITY_RATE",), references=_TEXTBOOK_HX),
    _e("PHASE_HX", "相變熱交換", "phase-change heat transfer", "—", "—", "熱交換器",
       "冷媒在換熱器內蒸發或冷凝，溫度近似不變。", "使冷媒側可視為等溫（C_r = 0）。", formula_ids=("HX.EPS_PHASE_CHANGE",),
       conditions="R410A 溫度滑移約 0.1 K；過熱與過冷區未分區。"),
    _e("ZONE_DSH", "去過熱區", "desuperheating zone", "—", "—", "熱交換器", "冷凝器入口處排氣過熱蒸氣降溫至飽和的區段。",
       "冷媒存量分區與分區換熱。", misconceptions="本模型共同運轉點不分區（等溫 ε-NTU），分區只用於存量容積比例假設。",
       assumption_ids=("A-COND-FTP",), advanced=True),
    _e("ZONE_COND", "冷凝區", "condensing zone", "—", "—", "熱交換器", "冷凝器內兩相冷凝的區段。", "存量分區。",
       assumption_ids=("A-COND-FTP",), advanced=True),
    _e("ZONE_SC", "過冷區", "subcooling zone", "—", "—", "熱交換器", "冷凝器出口處液體降溫至過冷的區段。", "存量分區。",
       assumption_ids=("A-COND-FTP",), advanced=True),
    _e("ZONE_TP", "兩相區", "two-phase zone", "—", "—", "熱交換器", "氣液共存的區段（蒸發器大部分、冷凝器中段）。", "存量分區。",
       assumption_ids=("A-EVAP-FTP", "A-COND-FTP"), advanced=True),
    _e("APPROACH", "換熱器端溫差", "approach temperature", "ΔT_app", "K", "熱交換器",
       "二次側出口與冷媒飽和溫度之差。", "判斷換熱器是否接近極限。",
       misconceptions="端溫差很小可能表示 UA 偏大或流量偏小，需搭配熱量判讀。"),
    # ------------------------------------------------------------------ 水泵與水側
    _e("MDOT_W", "水側質量流率", "water mass flow rate", "ṁ_w", "kg/s", "水泵與水側", "單位時間流經換熱器的水質量。",
       "決定水側溫升與熱容量率。", formula_ids=("PMP.MASS_FLOW", "HX.CAPACITY_RATE"),
       conditions="本模型水量為指定值（參數），不是由泵曲線與管路阻抗求解。", parameter_ids=("P.CW.FLOW_60HZ", "P.HW.FLOW_RATED"),
       verification="以流量計量測；L/min × 密度 ÷ 60000 換算 kg/s。"),
    _e("VDOT_W", "體積流率", "volumetric flow rate", "V̇", "m³/s（L/min）", "水泵與水側", "單位時間流過的體積。", "揚程、流速與水力功率計算。",
       formula_ids=("PMP.MASS_FLOW", "PIP.VELOCITY")),
    _e("HEAD", "水泵揚程", "pump head", "H", "m", "水泵與水側", "泵對單位重量流體提供的能量，以液柱高度表示。", "水力功率。",
       formula_ids=("PMP.HEAD", "PMP.HYDRAULIC_POWER"), conditions="揚程需與同一流量對應（泵曲線）；目前為額定值。"),
    _e("P_HYD", "水力功率", "hydraulic power", "P_hyd", "W", "水泵與水側", "P_hyd = ρ·g·V̇·H：流體實際獲得的功率。",
       "與實功率比較得到水泵總效率。", formula_ids=("PMP.HYDRAULIC_POWER",), misconceptions="水力功率不是耗電量。"),
    _e("ETA_PUMP", "水泵總效率", "pump overall efficiency", "η_pump", "—", "水泵與水側", "水力功率 ÷ 輸入實功率（含馬達、變頻器）。",
       "由水力功率求耗電。", formula_ids=("PMP.ELECTRIC_POWER",), assumption_ids=("A-PUMP-ETA",), parameter_ids=("P.PUMP.ETA",),
       misconceptions="未知時不得假設為 1；本模型保留未知。", verification="量測流量、揚程與實功率。"),
    _e("S_VA", "視在功率", "apparent power", "S", "VA", "水泵與水側", "三相 S = √3·V_L·I_L。", "電流量測只能得到視在功率。",
       formula_ids=("ELEC.APPARENT_3PH",), misconceptions="視在功率 VA ≠ 實功率 W；電壓 × 電流不是耗電量。"),
    _e("P_REAL", "實功率", "real power", "P", "W", "水泵與水側", "P = √3·V_L·I_L·PF：真正消耗的電功率。", "COP 分母。",
       formula_ids=("ELEC.REAL_3PH", "ELEC.REAL_FROM_APPARENT"), misconceptions="PF 未量測時實功率未知，不能以 PF = 1 補值。",
       verification="以功率計量測（V11 維持待驗證）。"),
    _e("PF", "功率因數", "power factor", "PF", "—", "水泵與水側", "實功率 ÷ 視在功率（0–1）。", "由視在功率換算實功率。",
       formula_ids=("ELEC.REAL_FROM_APPARENT",), assumption_ids=("A-PF", "A-PUMP-PF"), parameter_ids=("P.PUMP.PF_SCENARIO", "P.PUMP.PF"),
       misconceptions="情境 PF（0.85）是探索假設，不是量測值。", verification="功率計直接讀取 PF。"),
    _e("DT_W", "水側進出口溫差", "water temperature difference", "ΔT_w", "K", "水泵與水側", "換熱器進出水溫差。",
       "水側熱量 Q = ṁ_w·c_p·ΔT_w。", formula_ids=("HX.SENSIBLE_WATER", "HX.OUTLET_TEMPERATURE"),
       verification="同時量測進出水溫與流量；溫差小時溫度計誤差影響大。"),
    _e("CP_W", "水比熱", "specific heat of water", "c_p", "J/(kg·K)", "水泵與水側", "單位質量水升高 1 K 所需熱量。", "水側熱量與熱容量。",
       formula_ids=("HX.SENSIBLE_WATER",), references="IAPWS-95（REF-IAPWS95）", assumption_ids=("A-W-CP",), parameter_ids=("P.W.CP",)),
    _e("TANK_C", "水桶熱容量", "tank heat capacity", "m·c_p", "J/K", "水泵與水側", "水桶水量 × 比熱：每升溫 1 K 所需熱量。",
       "決定水桶溫度變化速率。", formula_ids=("TANK.EULER_STEP", "TANK.ANALYTIC_CONSTANT_FLUX")),
    _e("TANK_NET", "水桶淨熱量", "tank net heat flow", "Q_net", "kW", "水泵與水側",
       "流入水桶的熱量總和（正值表示水桶吸熱）。", "判斷水桶溫度變化方向：dT/dt = Q_net/(m·c_p)。",
       formula_ids=("TANK.EULER_STEP",),
       increase="正值：水桶吸收淨熱，溫度有上升趨勢。", decrease="負值：水桶失去淨熱，溫度有下降趨勢；接近零：在容許誤差內可能接近熱平衡。",
       misconceptions="準穩態設備運轉點的水桶淨熱不為零，不代表模型錯誤；整體穩態才要求淨熱為零。"),
    # ------------------------------------------------------------------ FCU 與濕空氣
    _e("TDB", "乾球溫度", "dry-bulb temperature", "T_db", "°C", "FCU 與濕空氣", "一般溫度計量得的空氣溫度。", "顯熱計算。",
       references=_ASHRAE_PSY),
    _e("TWB", "濕球溫度", "wet-bulb temperature", "T_wb", "°C", "FCU 與濕空氣", "濕球溫度計（蒸發冷卻）讀值，反映空氣濕度。",
       "由乾、濕球溫度決定空氣狀態。", references=_ASHRAE_PSY),
    _e("TDP", "露點溫度", "dew-point temperature", "T_dp", "°C", "FCU 與濕空氣", "空氣在等壓下冷卻開始結露的溫度。",
       "判斷盤管是否結露：盤管表面低於露點即可能結露。", conditions="本模型以進水溫度 < 進風露點保守判定為可能結露。",
       references="REF-ENERGYPLUS-COILS", assumption_ids=("A-FCU-DRYCOIL",)),
    _e("RH", "相對濕度", "relative humidity", "RH", "%", "FCU 與濕空氣", "水蒸氣分壓 ÷ 同溫飽和蒸氣壓。", "決定空氣狀態。",
       references=_ASHRAE_PSY),
    _e("W_HUM", "含濕量", "humidity ratio", "W", "kg/kg 乾空氣", "FCU 與濕空氣", "每 kg 乾空氣含水蒸氣質量。", "潛熱與凝結水計算。",
       formula_ids=("AIR.CONDENSATE",), references=_ASHRAE_PSY),
    _e("H_AIR", "空氣焓值", "moist air enthalpy", "h_a", "kJ/kg 乾空氣", "FCU 與濕空氣", "每 kg 乾空氣的濕空氣焓。", "全熱 = ṁ_da·Δh。",
       formula_ids=("AIR.TOTAL_HEAT",), references=_ASHRAE_PSY),
    _e("Q_SENS", "顯熱能力", "sensible capacity", "Q_s", "kW", "FCU 與濕空氣", "只改變空氣溫度的熱量。", "乾盤管只有顯熱。",
       formula_ids=("AIR.SENSIBLE_HEAT",)),
    _e("Q_LAT", "潛熱能力", "latent capacity", "Q_l", "kW", "FCU 與濕空氣", "使水蒸氣凝結（除濕）的熱量。", "濕盤管時不可忽略。",
       formula_ids=("AIR.LATENT_HEAT",), misconceptions="乾盤管模型的潛熱為零；濕盤管工況下會低估總冷房能力。"),
    _e("Q_TOT_AIR", "全熱能力", "total capacity", "Q_t", "kW", "FCU 與濕空氣", "顯熱 + 潛熱。", "冷房總能力。", formula_ids=("AIR.TOTAL_HEAT",)),
    _e("SHR", "顯熱比", "sensible heat ratio", "SHR", "—", "FCU 與濕空氣", "顯熱 ÷ 全熱。", "判斷除濕比例。"),
    _e("CONDENSATE", "凝結水量", "condensate rate", "ṁ_cond", "kg/s", "FCU 與濕空氣", "ṁ_da·(W_in − W_out)。", "潛熱的質量依據。",
       formula_ids=("AIR.CONDENSATE",)),
    _e("DRY_COIL", "乾盤管", "dry coil", "—", "—", "FCU 與濕空氣", "盤管表面全部高於露點，沒有結露，只有顯熱交換。",
       "本模型 FCU 共同運轉點使用乾盤管 ε-NTU。", conditions="進水溫度 ≥ 進風露點才在適用範圍內（保守判定）。",
       misconceptions="乾盤管不適用時，FCU 冷量只代表顯熱、不是總冷房能力；數值收斂不代表適用。",
       references="REF-ENERGYPLUS-COILS", assumption_ids=("A-FCU-DRYCOIL", "A-FCU-UA")),
    _e("WET_COIL", "濕盤管", "wet coil", "—", "—", "FCU 與濕空氣", "盤管表面低於露點而結露，同時有顯熱與潛熱交換，需以焓差法計算。",
       "冷房除濕工況。", conditions="濕盤管模型屬第二階段；本階段只揭露適用範圍。", references="REF-ENERGYPLUS-COILS"),
    _e("AIR_WATER_BAL", "空氣側與水側能量平衡", "air-water energy balance", "—", "—", "FCU 與濕空氣",
       "空氣失去的全熱應等於水側得到的熱量（扣除凝結水焓）。", "檢查 FCU 量測或模型一致性。",
       formula_ids=("AIR.TOTAL_HEAT", "AIR.CONDENSATE_ENTHALPY", "HX.SENSIBLE_WATER"), verification="V12。"),
    # ------------------------------------------------------------------ 管路設計
    _e("D_IN", "管路內徑", "inner diameter", "D", "mm", "管路設計", "管內流通直徑。", "決定截面積、流速與壓降。",
       formula_ids=("PIP.AREA",), increase="內徑增加使流速與壓降下降、內容積與存量上升；吸氣立管流速過低不利回油。"),
    _e("D_OUT", "外徑", "outer diameter", "D_o", "mm", "管路設計", "銅管標稱外徑（內徑 = 外徑 − 2 × 壁厚）。", "選管。", advanced=True),
    _e("AREA_PIPE", "截面積", "flow area", "A", "m²", "管路設計", "A = πD²/4。", "流速。", formula_ids=("PIP.AREA",)),
    _e("L_ACT", "實際管長", "actual length", "L", "m", "管路設計", "管段實際長度。", "摩擦壓降與內容積。", formula_ids=("PIP.DP_FRICTION", "PIP.VOLUME"),
       assumption_ids=("A-SUC-L",), misconceptions="實際管長尚未量測，目前為示範情境。"),
    _e("L_EQ", "等效管長", "equivalent length", "L_eq", "m", "管路設計", "把彎頭、閥件換算成同壓降的直管長度。", "簡化局部損失計算。",
       misconceptions="本模型以 ΣK 計算局部損失；內容積只用實際管長，不用等效管長。"),
    _e("VEL", "流速", "mean velocity", "V", "m/s", "管路設計", "V = ṁ/(ρA)。", "壓降、回油與噪音判斷。", formula_ids=("PIP.VELOCITY",)),
    _e("VISC", "黏度", "viscosity", "μ／ν", "Pa·s／m²/s", "管路設計", "動力黏度 μ（Pa·s）與動黏度 ν = μ/ρ（m²/s）描述流體內摩擦。",
       "雷諾數計算。", formula_ids=("PIP.REYNOLDS", "TP.MCADAMS_VISCOSITY"), references=_COOLPROP),
    _e("RE", "雷諾數", "Reynolds number", "Re", "—", "管路設計", "Re = ρVD/μ：慣性力與黏性力之比。",
       "判斷層流（Re < 2300）或紊流，選擇摩擦係數式。", formula_ids=("PIP.REYNOLDS",), references=_TEXTBOOK_FLUID),
    _e("ROUGH", "相對粗糙度", "relative roughness", "ε/D", "—", "管路設計", "管壁粗糙高度 ÷ 內徑。", "紊流摩擦係數。",
       assumption_ids=("A-ROUGH-CU", "A-ROUGH-STEEL"), references="REF-BENTLEY-ROUGH"),
    _e("F_DARCY", "Darcy 摩擦係數", "Darcy friction factor", "f", "—", "管路設計", "直管摩擦壓降係數（層流 64/Re；紊流 Colebrook）。",
       "直管壓降。", formula_ids=("PIP.FRICTION_LAMINAR", "PIP.DP_FRICTION"), misconceptions="Darcy f 是 Fanning f 的 4 倍。",
       references=_TEXTBOOK_FLUID),
    _e("K_MINOR", "局部損失係數", "minor loss coefficient", "K", "—", "管路設計", "彎頭、閥件、分歧造成的壓降係數。", "局部壓降。",
       formula_ids=("PIP.DP_MINOR",), assumption_ids=("A-SUC-K",)),
    _e("DP_F", "直管摩擦壓降", "frictional pressure drop", "Δp_f", "kPa", "管路設計", "Δp = f(L/D)(ρV²/2)。", "管路總壓降主要部分。",
       formula_ids=("PIP.DP_FRICTION",)),
    _e("DP_MINOR", "局部壓降", "minor pressure drop", "Δp_K", "kPa", "管路設計", "Δp = ΣK·ρV²/2。", "管件損失。", formula_ids=("PIP.DP_MINOR",)),
    _e("DP_Z", "靜壓變化", "elevation pressure change", "Δp_z", "kPa", "管路設計", "ρgΔz：高低差造成的壓力差。", "立管與液管閃發判斷。",
       formula_ids=("PIP.DP_ELEVATION",)),
    _e("DT_SAT", "飽和溫度損失", "saturation temperature penalty", "ΔT_sat", "K", "管路設計",
       "壓降造成的飽和溫度下降（吸氣管壓降 → 吸氣飽和溫度降低）。", "把壓降換成對循環的影響量級。",
       misconceptions="實際系統中吸氣管壓降會降低冷量與 COP；但本模型的管路壓降不回饋循環，所以 ΔT_sat 只提供量級，不改變模型的 COP 結果。"),
    _e("OIL_RETURN", "回油條件", "oil return", "—", "—", "管路設計", "吸氣立管需足夠流速才能把冷凍油帶回壓縮機。", "選管下限。",
       assumption_ids=("A-SUC-OIL",), misconceptions="最低回油流速依管徑與冷媒而定，本階段來源未取得（保留未知）。"),
    _e("PHASE_FLOW", "單相流與兩相流", "single-/two-phase flow", "—", "—", "管路設計",
       "液管、吸氣管、排氣管為單相；膨脹後至蒸發器為兩相。兩相以均相流（HEM）估算。", "選擇壓降模型。",
       formula_ids=("TP.HEM_DENSITY", "TP.DP_ACCELERATION"), misconceptions="均相流假設氣液同速，壓降為條件式估算。"),
    # ------------------------------------------------------------------ 冷媒存量
    _e("V_COMP", "元件內容積", "component internal volume", "V", "L", "冷媒存量", "元件冷媒側內部體積。", "存量 = ρ × V。",
       formula_ids=("INV.MASS", "PIP.VOLUME"), assumption_ids=("A-BPHE-EVAP-V", "A-BPHE-COND-V", "A-SHELL-V")),
    _e("M_INV", "冷媒質量存量", "refrigerant inventory", "m", "kg", "冷媒存量", "元件內冷媒質量 Σρ·V。", "估算充填量量級。",
       formula_ids=("INV.MASS",), misconceptions="冷媒存量（kg）不是質量流率（kg/s）；估算值不能直接用於實際設備充填操作。"),
    _e("M_TOTAL", "系統總充填量", "system charge", "m_total", "kg", "冷媒存量", "整台系統所有元件、管路、油中溶解冷媒的總質量。",
       "實際充填參考。", misconceptions="目前只有簡化迴路的條件式估算與已知小計；整台系統總量無法確認。"),
    _e("RHO_V", "氣相密度", "vapor density", "ρ_g", "kg/m³", "冷媒存量", "飽和氣密度。", "兩相與氣相存量。", references=_COOLPROP),
    _e("RHO_L", "液相密度", "liquid density", "ρ_l", "kg/m³", "冷媒存量", "飽和液密度（遠大於氣相）。",
       "液管與過冷區存量；液態冷媒存量密度高，因此液相區域主導總存量。", references=_COOLPROP),
    _e("RHO_TP", "兩相平均密度", "two-phase mean density", "ρ_tp", "kg/m³", "冷媒存量", "ρ = αρ_g + (1 − α)ρ_l。", "兩相區存量。",
       formula_ids=("TP.MIXTURE_DENSITY", "TP.HEM_DENSITY")),
    _e("ALPHA", "空隙率", "void fraction", "α", "—", "冷媒存量", "截面（或體積）中氣相所佔比例。", "兩相平均密度。",
       formula_ids=("TP.VOID_FRACTION_HEM",), misconceptions="空隙率 α 是體積比例，質量乾度 x 是質量比例；同一 x 下 α 通常大得多。",
       assumption_ids=("A-VOID-HEM",)),
    _e("SLIP", "滑移比", "slip ratio", "S", "—", "冷媒存量", "氣相速度 ÷ 液相速度。", "空隙率模型差異來源。",
       misconceptions="均相流（HEM）假設 S = 1，通常高估空隙率、低估兩相存量。", assumption_ids=("A-VOID-HEM",)),
    _e("HEM", "均相流模型", "homogeneous equilibrium model", "HEM", "—", "冷媒存量", "假設氣液同速且熱力平衡。", "兩相密度與壓降。",
       formula_ids=("TP.VOID_FRACTION_HEM", "TP.HEM_DENSITY"), assumption_ids=("A-VOID-HEM",)),
    _e("ZONE_RATIO", "換熱器分區容積比例", "zone volume fraction", "—", "—", "冷媒存量", "換熱器容積分配給過熱、兩相、過冷區的比例。",
       "分區存量。", assumption_ids=("A-EVAP-FTP", "A-COND-FTP"), misconceptions="比例為探索假設，未由換熱模型求得。"),
    _e("KNOWN_SUB", "已知存量小計", "known subtotal", "—", "kg", "冷媒存量", "只加總容積與狀態皆已知元件的存量。", "部分結果。",
       misconceptions="已知小計不是系統總量。"),
    _e("COND_EST", "條件式完整估算", "conditional complete estimate", "—", "kg", "冷媒存量", "所有容積都以示範或假設值補齊時的估算。",
       "量級參考。", misconceptions="條件式：所列假設成立時才成立；不是實際充填量。"),
    _e("UNCOUNTED", "未計入元件", "uncounted components", "—", "—", "冷媒存量", "容積未知或是否存在未確認的元件。", "揭露完整性。"),
    # ------------------------------------------------------------------ 穩態數值求解
    _e("OP_POINT", "共同運轉點", "matched operating point", "—", "—", "穩態數值求解",
       "壓縮機、蒸發器、冷凝器在相同 Te、Tc 下同時滿足各自方程式的狀態。", "C05 的主要結果。",
       misconceptions="共同運轉點是設備之間的匹配，不代表整個水桶系統已達穩態。"),
    _e("QUASI", "準穩態", "quasi-steady", "—", "—", "穩態數值求解", "水桶溫度視為固定邊界時的設備穩態運轉點。", "C05-WQ、C05-AQ。",
       misconceptions="準穩態下水桶淨熱不為零是正常的；水桶溫度仍會隨時間變化。"),
    _e("STEADY", "整體穩態", "overall steady state", "—", "—", "穩態數值求解", "水桶溫度也成為未知數，要求水桶淨熱為零。", "C05-WS、C05-AS。",
       misconceptions="整體穩態依賴負載模型假設（例如示範熱負載 UA）。"),
    _e("BC", "邊界條件", "boundary conditions", "—", "—", "穩態數值求解", "模型外部指定的溫度、流量等。", "決定問題的已知量。"),
    _e("DOF", "自由度", "degrees of freedom", "—", "—", "穩態數值求解", "未知數個數 − 獨立方程式個數；需為 0 才有確定解。", "檢查問題是否適定。"),
    _e("GUESS", "初始猜測值", "initial guess", "—", "—", "穩態數值求解", "非線性求解器開始迭代的起點。", "非線性方程可能有多解或不收斂，需從合理起點開始。",
       misconceptions="不同初值得到相同解才較有把握；只有一組有效解時不能確認唯一性。"),
    _e("NONLINEAR", "非線性聯立方程式", "nonlinear system", "—", "—", "穩態數值求解", "未知數之間以物性與指數函數相關聯的方程組。", "以 SciPy 數值求解。"),
    _e("RESIDUAL", "方程式殘差", "equation residual", "R", "W", "穩態數值求解", "把目前猜測值代入方程式後的不平衡量（例如蒸發器能量平衡差）。",
       "殘差趨近零表示方程式被滿足。", misconceptions="殘差小只表示方程式被滿足，不表示方程式或參數正確。"),
    _e("R_EVAP", "蒸發器能量平衡殘差", "evaporator balance residual", "R_evap", "W", "穩態數值求解",
       "冷媒側冷量與水側（ε-NTU）熱量之差。", "C05 收斂判據之一。"),
    _e("R_COND", "冷凝器能量平衡殘差", "condenser balance residual", "R_cond", "W", "穩態數值求解",
       "冷媒側排熱與二次側熱量之差。", "C05 收斂判據之一。"),
    _e("CONVERGE", "數值收斂", "numerical convergence", "—", "—", "穩態數值求解", "求解器找到使殘差小於容許誤差的解。", "數值結果可用的必要條件。",
       misconceptions="收斂不代表工程模型有效：仍需通過物理驗收與適用範圍檢查。"),
    _e("TOL", "容許誤差", "tolerance", "—", "W", "穩態數值求解", "判定收斂或驗收的殘差上限。", "收斂判斷。"),
    _e("MULTISTART", "多初值求解", "multi-start solving", "—", "—", "穩態數值求解", "從多組初值求解並比較結果。", "檢查解的唯一性。"),
    _e("ACCEPT", "物理驗收", "physical acceptance", "—", "—", "穩態數值求解",
       "數值解另需滿足：數值有限、殘差在容許值內、Te < Tc、冷量與壓縮功為正、桶溫在範圍內。", "排除數學上收斂但物理不合理的解。"),
    _e("APPLICABILITY", "模型適用範圍", "model applicability", "—", "—", "穩態數值求解", "模型假設成立的條件（例如乾盤管、頻率確認範圍）。",
       "區分「數值收斂」與「工程上可用」。", misconceptions="超出適用範圍的結果只能作為探索情境。"),
    # ------------------------------------------------------------------ 研究分析
    _e("SENS", "敏感度分析", "sensitivity analysis", "—", "—", "研究分析", "改變輸入參數並觀察輸出變化。", "找出結果最依賴哪些假設，作為實驗優先順序依據。",
       misconceptions="高敏感度不代表設備故障，也不代表更換設備就能得到相同百分比的節能。"),
    _e("OAT", "單參數掃描", "one-at-a-time scan", "OAT", "—", "研究分析", "一次只改一個參數，其餘固定在基準值。", "簡單、可解讀。",
       misconceptions="不含參數交互作用。"),
    _e("BASE", "基準案例", "base case", "—", "—", "研究分析", "所有參數取基準值的案例（C05-WQ）。", "比較基準。"),
    _e("BOUNDS", "參數上下限", "parameter bounds", "—", "—", "研究分析", "掃描範圍：類比設備量測分布或研究假設範圍。", "敏感度計算。",
       misconceptions="範圍不是統計信賴區間。"),
    _e("REL_CHANGE", "相對變化率", "relative change", "—", "%", "研究分析", "|y(上限) − y(下限)| ÷ |y(基準)|。", "跨參數比較。",
       misconceptions="不同物理量的百分比不可直接混合排序；本專案依輸出分組排序。"),
    _e("ABS_CHANGE", "絕對變化量", "absolute change", "—", "依輸出", "研究分析", "y(上限) − y(下限)。", "溫度類輸出（Te、Tc）以絕對變化表示較有意義。"),
    _e("UNCERTAINTY", "不確定性", "uncertainty", "—", "—", "研究分析", "參數真值未知的程度。", "決定敏感度範圍與實驗優先。",
       misconceptions="本專案的範圍是工程判斷，不是統計不確定度。"),
    _e("ANALOG", "類比推估", "analog estimate", "—", "—", "研究分析", "取自相似設備量測的數值。", "缺本機資料時提供合理量級。",
       misconceptions="類比資料不是本機原廠性能，也不是實測。"),
    _e("EXPLORATORY", "探索性研究情境", "exploratory scenario", "—", "—", "研究分析", "沒有可靠來源、只供研究掃描的假設值。", "允許模型先運作。",
       misconceptions="不得冒充實機資料。"),
    _e("PRIORITY", "實驗優先順序", "experiment priority", "—", "—", "研究分析", "依敏感度與依據強弱排序的量測建議。", "規劃第二階段量測。"),
    _e("IDENT", "參數辨識", "parameter identification", "—", "—", "研究分析", "由量測資料反推模型參數。", "第二階段。"),
    _e("CALIB", "模型校正", "model calibration", "—", "—", "研究分析", "調整參數使模型重現量測。", "C08 歷史比對中的校正。",
       misconceptions="用同一點校正再重現該點不算驗證。"),
    _e("MANUAL", "人工驗證", "manual verification", "—", "—", "研究分析", "使用者依演算步驟親自核對公式與數值並記錄。", "研究可信度。",
       misconceptions="系統不會自動把人工核對標為完成。"),
    _e("FIELD_VERIFY", "實機驗證", "field verification", "—", "—", "研究分析", "以本機量測資料比對模型。", "最終驗證。",
       misconceptions="本階段尚未完成實機驗證。"),
    # ------------------------------------------------------------------ 結果狀態
    _e("ST_SUCCESS", "成功", "success", "", "", "結果狀態", "數值收斂並通過目前模型的物理檢查。", "告訴使用者此結果可以進一步解讀（仍需看適用範圍與驗證狀態）。", misconceptions="成功不等於已實機驗證。"),
    _e("ST_PARTIAL", "部分結果", "partial", "", "", "結果狀態", "部分項目已算出，另有項目未知、未計入或超出適用範圍。", "提醒使用者數值不完整，不能當成完整系統量。"),
    _e("ST_FAILED", "求解失敗", "failed", "", "", "結果狀態", "數值求解或輸入驗證失敗，不產生可信性能結論。", "避免把未收斂或無效輸入的數值當成結論。"),
    _e("ST_UNDEFINED", "不適用／無法定義", "undefined", "", "", "結果狀態", "數學上無法定義（例如分子或分母不為正）。", "區分「無法定義」與「數值為 0」，避免誤用。"),
    _e("ST_STALE", "參數已變更，需重新計算", "stale", "", "", "結果狀態", "輸入改變後原結果已失效。", "避免顯示與目前參數不一致的舊結果。"),
    _e("ST_OUTSIDE", "超出模型適用範圍", "outside applicability", "", "", "結果狀態", "數值可算出，但模型假設不成立；只作探索情境。", "提醒數學解存在但工程假設不成立，只能作探索情境。"),
    _e("P_STATE", "狀態點壓力", "state pressure", "p", "kPa", "冷凍循環", "冷媒在某一狀態點的絕對壓力。",
       "與溫度（單相）或乾度（兩相）一起決定比焓、比熵、密度。", references=_COOLPROP,
       verification="讀壓力錶（表壓 + 101.325 kPa 換成絕對壓力）後與報告比較；低壓側應接近 Pe，高壓側應接近 Pc。"),
    _e("T_STATE", "狀態點溫度", "state temperature", "T", "°C", "冷凍循環", "冷媒在某一狀態點的溫度。",
       "與壓力一起決定單相狀態；兩相區溫度即飽和溫度。", references=_COOLPROP,
       verification="以貼管溫度計量測並加保溫；與報告比較時注意管壁與流體的溫差。"),
    _e("QC_SPEC", "單位質量排熱量", "specific heat rejection", "q_c", "kJ/kg", "冷凍循環", "每 kg 冷媒在冷凝器放出的熱量：q_c = h2 − h3。",
       "乘以 ṁ_r 得冷凝器排熱量；穩態時 q_c = q_e + w。", formula_ids=("CYC.QC_SPECIFIC",), references=_COOLPROP,
       verification="取 h2、h3（J/kg）相減，除以 1000 得 kJ/kg；並核對 q_c ≈ q_e + w。"),
    _e("T_SEC", "二次側溫度", "secondary-side temperature", "T", "°C", "水泵與水側",
       "換熱器二次側（水或空氣）進出口的絕對溫度；溫差另以 ΔT 表示。", "決定換熱溫差、水側熱量與桶溫變化。",
       formula_ids=("HX.SENSIBLE_WATER",), verification="以校正過的溫度計量進出口溫度；比較時注意絕對溫度只比溫差（K）。"),
    _e("T_TANK", "水桶溫度與溫度變化", "tank temperature", "T_tank", "°C", "水泵與水側",
       "完全混合水桶的溫度、溫度變化率與時間步進結果。", "判斷水桶升溫或降溫及達到目標溫度的時間尺度。",
       formula_ids=("TANK.EULER_STEP", "TANK.ANALYTIC_CONSTANT_FLUX"),
       verification="dT/dt = Q_net ÷ (M c_p)；乘以 3600 得 K/h，與報告比較。"),
    _e("MDOT_AIR", "乾空氣質量流量與比熱", "dry-air mass flow", "ṁ_da", "kg/s", "FCU 與濕空氣",
       "通過盤管的乾空氣質量流量（以及計算顯熱用的濕空氣比熱）。", "空氣側顯熱、潛熱與凝結水量都以乾空氣流量計算。",
       formula_ids=("AIR.SENSIBLE_HEAT", "AIR.CP_MOIST"), references=_ASHRAE_PSY,
       verification="風量（m³/h）÷ 3600 × 空氣密度 ÷ (1 + W) 得乾空氣 kg/s；與參數比較。"),
    _e("AIR_STATE", "濕空氣狀態量", "psychrometric state", "—", "—", "FCU 與濕空氣",
       "海拔（大氣壓力）、水蒸氣分壓、飽和分壓、飽和含濕量與比容等濕空氣狀態量。", "由乾球溫度與濕度求含濕量、焓與露點。",
       references=_ASHRAE_PSY, verification="以濕空氣線圖或 ASHRAE 公式在相同大氣壓力下查值比較。"),
    _e("ST_CONDITIONAL", "條件式研究結果", "conditional", "", "", "結果狀態", "所列假設成立時才成立的結果。", "提醒結果只在所列假設成立時有效。"),
)

_ENTRIES = _ENTRIES + tuple(_e(**dict(d)) for d in _core.NEW_TERMS)


def _enrich(entry: GlossaryEntry) -> GlossaryEntry:
    extra = dict(_core.CORE_ENRICH.get(entry.term_id, {}))
    na = extra.pop("na", {})
    if not na and entry.category == "結果狀態":
        na = {"increase": "結果狀態是標示，不是數值，沒有增加或減少的意義。", "decrease": "結果狀態是標示，不是數值，沒有增加或減少的意義。"}
    if na:
        extra["not_applicable"] = tuple(na.items())
    return replace(entry, **extra) if extra else entry


_ENTRIES = tuple(_enrich(e) for e in _ENTRIES)
TERMS: dict[str, GlossaryEntry] = {e.term_id: e for e in _ENTRIES}
CORE_TERM_IDS = _core.CORE_TERM_IDS

# 結果欄位鍵 → (顯示名稱, 術語 ID)。程式欄位不改名；顯示一律經此表。
FIELDS: dict[str, tuple[str, str]] = {
    "Te_k": ("蒸發溫度 Te", "TE"), "Tc_k": ("冷凝溫度 Tc", "TC"), "m_r_kg_s": ("冷媒質量流率 ṁ_r", "MDOT_R"),
    "Q_e_cycle_w": ("蒸發器冷凍能力 Q_e（冷媒側）", "QE"), "Q_c_cycle_w": ("冷凝器排熱量 Q_c（冷媒側）", "QC"),
    "Q_e_hx_w": ("蒸發器水側熱量", "QE"), "Q_c_hx_w": ("冷凝器二次側熱量", "QC"), "W_r_w": ("冷媒側壓縮功率 W_r", "W_R"),
    "P_evap_pa": ("蒸發壓力 Pe", "PE"), "P_cond_pa": ("冷凝壓力 Pc", "PC"),
    "R_evap": ("蒸發器能量平衡殘差 R_evap", "R_EVAP"), "R_cond": ("冷凝器能量平衡殘差 R_cond", "R_COND"),
    "P_comp_el_w": ("壓縮機輸入電功率 P_el", "P_EL"), "Q_fcu_w": ("FCU 有效冷量（乾盤管顯熱）", "Q_SENS"),
    "pressure_ratio": ("壓縮比 PR", "PR"), "T_discharge_k": ("排氣溫度 T2", "T_DIS"), "eta_v": ("容積效率 η_v", "ETA_V"),
    "eta_is": ("等熵效率 η_is", "ETA_IS"), "eta_em": ("機電總效率 η_em", "ETA_EM"),
    "frequency_hz": ("運轉頻率 f", "FREQ"), "evap_effectiveness": ("蒸發器有效度 ε_e", "EPS"), "cond_effectiveness": ("冷凝器有效度 ε_c", "EPS"),
    "cold_tank_net_w": ("冰水桶淨熱量", "TANK_NET"), "hot_tank_net_w": ("熱水桶淨熱量", "TANK_NET"),
    "cold_tank_dTdt_K_per_h": ("冰水桶溫度變化率", "T_TANK"), "hot_tank_dTdt_K_per_h": ("熱水桶溫度變化率", "T_TANK"),
    "T_cold_tank_k": ("冰水桶溫度", "T_TANK"), "T_cond_in_k": ("冷凝器進水／進風溫度", "T_SEC"), "T_cond_out_k": ("冷凝器出水／出風溫度", "T_SEC"),
    "T_evap_water_in_k": ("蒸發器進水溫度", "T_SEC"), "T_evap_water_out_k": ("蒸發器出水溫度", "T_SEC"), "T_fcu_water_out_k": ("FCU 出水溫度", "T_SEC"),
    "T_fcu_air_out_k": ("FCU 出風溫度", "TDB"), "T_cw_after_pump_k": ("冰水泵後水溫", "T_SEC"),
    "Q_cold_pump_heat_w": ("冰水泵發熱進入水側", "TANK_NET"), "Q_cold_tank_ambient_w": ("冰水桶環境得熱", "TANK_NET"),
    "Q_hot_load_w": ("熱水側示範負載", "TANK_NET"), "Q_hot_tank_loss_w": ("熱水桶散熱", "TANK_NET"),
    "q_e_j_kg": ("單位質量冷凍效果 q_e", "QE_SPEC"), "w_r_j_kg": ("單位質量壓縮功 w", "W_SPEC"),
    "fcu_dry_coil_valid": ("乾盤管模型適用性", "DRY_COIL"),
    "evaporating_pressure_pa": ("蒸發壓力 Pe", "PE"), "condensing_pressure_pa": ("冷凝壓力 Pc", "PC"),
    "refrigerating_effect_j_kg": ("單位質量冷凍效果 q_e", "QE_SPEC"), "compressor_work_j_kg": ("單位質量壓縮功 w", "W_SPEC"),
    "heat_rejection_j_kg": ("單位質量排熱 q_c", "QC_SPEC"), "cop_cycle_cooling": ("冷凍循環 COP（冷）", "COP_CYCLE"),
    "cop_cycle_heating": ("冷凍循環 COP（熱）", "COP_CYCLE"), "mass_flow_kg_s": ("質量流率", "MDOT_R"),
    "refrigeration_capacity_w": ("冷凍能力", "QE"), "compressor_power_w": ("冷媒側壓縮功率", "W_R"), "heat_rejection_w": ("排熱量", "QC"),
    "suction_volume_flow_m3_s": ("實際吸氣體積流率", "V_SUC"), "discharge_temperature_k": ("排氣溫度", "T_DIS"),
    "evaporator_inlet_temperature_k": ("蒸發器入口溫度", "TE"), "energy_residual_w": ("冷媒循環能量殘差", "RESID_CYCLE"),
    "velocity_m_s": ("流速 V", "VEL"), "reynolds": ("雷諾數 Re", "RE"), "regime": ("流態", "RE"), "friction_factor": ("Darcy 摩擦係數 f", "F_DARCY"),
    "dp_friction_pa": ("直管摩擦壓降", "DP_F"), "dp_minor_pa": ("局部壓降", "DP_MINOR"), "dp_elevation_pa": ("靜壓變化（高差）", "DP_Z"),
    "dp_total_pa": ("總壓降", "DP_TOTAL"), "dp_acceleration_pa": ("加速壓降", "PHASE_FLOW"),
    "saturation_temperature_drop_k": ("飽和溫度損失 ΔT_sat", "DT_SAT"), "area_m2": ("截面積", "AREA_PIPE"), "volume_m3": ("內容積", "V_COMP"),
    "mass_kg": ("冷媒質量", "M_INV"), "ua_w_k": ("整體熱傳能力 UA", "UA"), "capacity_rate_w_k": ("二次側熱容量率 C", "C_RATE"),
    "ntu": ("熱傳單元數 NTU", "NTU"), "effectiveness": ("有效度 ε", "EPS"), "heat_w": ("熱量", "QE"),
    "secondary_inlet_k": ("二次側進口溫度", "T_SEC"), "secondary_outlet_k": ("二次側出口溫度", "T_SEC"),
    "refrigerant_temperature_k": ("冷媒飽和溫度", "TE"), "approach_k": ("換熱器端溫差", "APPROACH"),
    "electric_power_w": ("輸入電功率", "P_EL"), "refrigerant_power_w": ("冷媒側功率", "W_R"), "loss_to_ambient_w": ("壓縮機損失", "CMP_LOSS"),
    "speed_rev_s": ("壓縮機轉速 N", "N"), "suction_density_kg_m3": ("吸氣密度 ρ_suc", "RHO_SUC"), "suction_enthalpy_j_kg": ("吸氣比焓 h1", "H"),
    "discharge_enthalpy_j_kg": ("排氣比焓 h2", "H"), "isentropic_discharge_enthalpy_j_kg": ("等熵排氣比焓 h2s", "ETA_IS"),
    "within_confirmed_range": ("在確認範圍內", "APPLICABILITY"), "head_m": ("揚程 H", "HEAD"), "hydraulic_power_w": ("水力功率", "P_HYD"),
    "apparent_power_va": ("視在功率 S", "S_VA"), "real_power_w": ("實功率 P", "P_REAL"),
    "electric_power_from_efficiency_w": ("由效率推得之電功率", "ETA_PUMP"), "volume_flow_m3_s": ("體積流率", "VDOT_W"),
    "inlet_enthalpy_j_kg": ("入口比焓", "H"), "outlet_pressure_pa": ("膨脹閥出口壓力（蒸發壓力）", "PE"), "outlet_temperature_k": ("膨脹閥出口溫度（蒸發壓力下飽和）", "TE"),
    "outlet_quality": ("出口乾度 x", "X"), "lever_rule_quality": ("槓桿法則乾度", "X"), "total_heat_w": ("全熱", "Q_TOT_AIR"),
    "sensible_heat_w": ("顯熱", "Q_SENS"), "latent_heat_w": ("潛熱", "Q_LAT"), "condensate_kg_s": ("凝結水量", "CONDENSATE"),
    "water_side_heat_w": ("水側熱量", "AIR_WATER_BAL"), "water_to_air_ratio": ("水側／空氣側熱量比", "AIR_WATER_BAL"),
    "coil_condition": ("盤管狀態", "DRY_COIL"), "known_subtotal_kg": ("已知存量小計", "KNOWN_SUB"), "status": ("狀態", "ST_PARTIAL"),
    "statement": ("結論", "ST_CONDITIONAL"), "lmtd_k": ("對數平均溫差 ΔT_lm", "LMTD"), "correction_factor": ("修正係數 F", "LMTD"),
    "inlet_quality": ("入口乾度", "X"), "outlet_quality_tp": ("出口乾度", "X"), "reliable": ("可靠", "PHASE_FLOW"), "message": ("說明", "ST_CONDITIONAL"),
    "alpha": ("空隙率 α", "ALPHA"), "rho_mix": ("兩相平均密度", "RHO_TP"), "mean_density_kg_m3": ("平均密度", "RHO_TP"),
    "inner_diameter_m": ("管路內徑", "D_IN"), "length_m": ("實際管長", "L_ACT"),
    # 濕空氣狀態（psychrolib 欄位）
    "Altitude": ("海拔高度（決定大氣壓力）", "AIR_STATE"), "P": ("大氣壓力", "AIR_STATE"), "Pw": ("水蒸氣分壓", "AIR_STATE"),
    "Pws_db": ("乾球溫度下飽和水蒸氣分壓", "AIR_STATE"), "Pws_wd": ("露點溫度下飽和水蒸氣分壓", "TDP"), "W": ("含濕量 W", "W_HUM"),
    "Ws": ("飽和含濕量", "AIR_STATE"), "Wss": ("濕球溫度下飽和含濕量", "TWB"), "H": ("空氣焓值", "H_AIR"), "V": ("濕空氣比容", "AIR_STATE"),
    "Tdb": ("乾球溫度", "TDB"), "Twb": ("濕球溫度", "TWB"), "Tdp": ("露點溫度", "TDP"), "RH": ("相對濕度", "RH"),
    "air_cp_j_kgk": ("空氣比熱", "MDOT_AIR"), "air_dew_point_k": ("進風露點溫度", "TDP"), "air_flow_kg_s": ("乾空氣質量流量", "MDOT_AIR"),
    "dry_air_flow_kg_s": ("乾空氣質量流量", "MDOT_AIR"), "air_in_k": ("進風乾球溫度", "T_SEC"),
    "condensate_enthalpy_flow_w": ("凝結水帶走的焓流", "CONDENSATE"), "coil_heat_net_w": ("盤管淨熱量", "AIR_WATER_BAL"),
    # 冷媒狀態點
    "pressure_pa": ("狀態點壓力", "P_STATE"), "temperature_k": ("狀態點溫度", "T_STATE"), "enthalpy_j_kg": ("比焓 h", "H"),
    "entropy_j_kgk": ("比熵 s", "S"), "density_kg_m3": ("密度 ρ", "RHO"), "quality": ("乾度 x", "X"), "x": ("乾度 x", "X"),
    "superheat_k": ("過熱度 SH", "SH"), "subcooling_k": ("過冷度 SC", "SC"), "freeze_warning_k": ("結冰警戒溫度", "TE"),
    "displacement_m3_rev": ("排氣容積 V_d", "VD"), "rev_per_hz": ("每赫茲轉速", "KREV"),
    # 換熱器、水側、水桶
    "evaporator_ua_w_k": ("蒸發器 UA", "UA"), "condenser_ua_w_k": ("冷凝器 UA", "UA"), "condenser_design_ua_w_k": ("冷凝器設計 UA", "UA"),
    "cold_tank_ua_w_k": ("冰水桶散熱 UA", "UA"), "hot_tank_ua_w_k": ("熱水桶散熱 UA", "UA"), "hot_load_ua_w_k": ("熱負載 UA（示範）", "UA"),
    "chilled_water_flow_kg_s": ("冰水質量流率", "MDOT_W"), "condenser_flow_kg_s": ("冷凝器二次側質量流率", "MDOT_W"),
    "water_flow": ("水質量流率", "MDOT_W"), "condenser_inlet_k": ("冷凝器二次側進口溫度", "T_SEC"),
    "condenser_cp_j_kgk": ("冷凝器二次側比熱", "CP_W"), "water_cp_j_kgk": ("水比熱", "CP_W"), "tank_mass_kg": ("水桶水量", "TANK_C"),
    "cold_tank_k": ("冰水桶溫度", "T_TANK"), "T_cold_k": ("冰水桶溫度", "T_TANK"), "T_hot_k": ("熱水桶溫度", "T_TANK"),
    "ambient_k": ("環境溫度（邊界條件）", "BC"), "hot_load_sink_k": ("熱負載排放溫度（邊界條件）", "BC"),
    "cold_pump_heat_w": ("冰水泵加入水中的熱量", "TANK_NET"), "hot_pump_heat_w": ("熱水泵加入水中的熱量", "TANK_NET"),
    "cold_pump_power_w": ("冰水泵電功率", "P_REAL"), "hot_pump_power_w": ("熱水泵電功率", "P_REAL"), "demo_water_heat_w": ("示範水側熱量", "QE"),
    # COP 功率項
    "fan_power_w": ("風機電功率", "COP_SYSTEM"), "outdoor_fan_power_w": ("室外風機電功率", "COP_SYSTEM"),
    "other_power_w": ("其他電功率", "COP_SYSTEM"), "value_w": ("功率項數值", "COP_SYSTEM"), "numerator_w": ("COP 分子（有效熱量）", "COP_UNIT"),
    "boundary": ("COP 邊界", "COP_UNIT"), "proxy_numerator": ("分子為代理值（超出適用範圍）", "DRY_COIL"),
    # 求解
    "R_cold_tank": ("冰水桶能量平衡殘差", "RESIDUAL"), "R_hot_tank": ("熱水桶能量平衡殘差", "RESIDUAL"),
    "residual_norm": ("殘差範數", "RESIDUAL"), "residual_scaled": ("相對殘差", "RESIDUAL"), "scale_w": ("殘差尺度", "RESIDUAL"),
    "acceptance_w": ("驗收容許殘差", "ACCEPT"), "accepted": ("通過物理驗收", "ACCEPT"), "feasible": ("物理可行", "ACCEPT"),
    "success": ("求解器回報成功", "CONVERGE"), "nfev": ("函數評估次數", "CONVERGE"), "selected": ("被選用的解", "MULTISTART"),
    "applicability": ("工程適用性", "APPLICABILITY"), "mode": ("求解模式", "OP_POINT"),
    # 管路與存量
    "dp_f": ("摩擦壓降", "DP_F"), "dp_z": ("高差壓降", "DP_Z"), "dp_a": ("加速壓降", "PHASE_FLOW"),
    "p_in_pa": ("管段入口壓力", "DP_TOTAL"), "p_out_pa": ("管段出口壓力", "DP_TOTAL"), "phase": ("相態", "PHASE_FLOW"),
    "phase2": ("相態", "PHASE_FLOW"), "alpha_x0": ("入口空隙率", "ALPHA"), "alpha_x1": ("出口空隙率", "ALPHA"),
    "rho_h": ("均相流密度", "RHO_TP"), "rho_hem": ("均相流密度", "RHO_TP"), "suction_max_length_m": ("吸氣管最大管長", "L_ACT"),
    "simplified_loop_kg": ("簡化迴路存量", "KNOWN_SUB"), "counted": ("已計入", "KNOWN_SUB"), "presence": ("元件存在狀態", "UNCOUNTED"),
    "in_operating_flow": ("在運轉流路中", "UNCOUNTED"), "volume_basis": ("容積依據", "V_COMP"),
    "bounded_range_kg": ("有界估算範圍", "COND_EST"), "bounds_kg": ("估算上下限", "COND_EST"),
    "conditional_range_kg": ("條件式估算範圍", "COND_EST"), "total_confirmable": ("總量可確認", "COND_EST"),
    # C06–C08 研究、水桶、歷史比對
    "COP_cycle": ("冷凍循環 COP", "COP_CYCLE"), "COP_unit": ("主機 COP", "COP_UNIT"), "COP_system_partial": ("系統 COP（部分邊界）", "COP_SYSTEM"),
    "P_comp_kW": ("壓縮機輸入電功率", "P_EL"), "Q_e_kW": ("蒸發器冷凍能力", "QE"), "W_r_kW": ("冷媒側壓縮功率", "W_R"),
    "T_dis_C": ("排氣溫度", "T_DIS"), "T_evap_out_C": ("蒸發器出水溫度", "T_SEC"), "Te_C": ("蒸發溫度", "TE"), "Tc_C": ("冷凝溫度", "TC"),
    "UA_e": ("蒸發器 UA", "UA"), "tank_net_kW": ("水桶淨熱量", "TANK_NET"), "q_in_w": ("水桶輸入熱量", "TANK_NET"),
    "q_out_w": ("水桶輸出熱量", "TANK_NET"), "time_s": ("時間", "T_TANK"), "analytic_k": ("解析解溫度", "T_TANK"),
    "max_abs_error_k": ("最大絕對誤差（溫度）", "T_TANK"), "stopped": ("提前停止", "T_TANK"), "stop_reason": ("停止原因", "T_TANK"),
    "base": ("基準值", "BASE"), "min": ("下限", "BOUNDS"), "max": ("上限", "BOUNDS"), "range_kind": ("範圍種類", "BOUNDS"),
    "max_relative_change": ("最大相對變化", "REL_CHANGE"), "valid_points": ("有效點數", "SENS"), "failed_points": ("失敗點數", "SENS"),
    "metric": ("指標", "SENS"), "variable": ("變數", "SENS"), "historical": ("歷史值", "CALIB"), "model": ("模型值", "CALIB"),
    "difference": ("差值", "ABS_CHANGE"), "relative_difference": ("相對差", "REL_CHANGE"), "comparison_type": ("比較類型", "CALIB"),
}

# 結果中的識別碼與說明文字（不是物理量，顯示時用原文；完整性檢查列為「非物理量欄位」而非缺漏）
META_KEYS: dict[str, str] = {k: "識別碼、名稱或說明文字，不是物理量" for k in (
    "component", "component_id", "diameter_label", "error", "evidence", "fluid", "index", "item_id", "key", "kind", "kind_note", "label",
    "lever_rule_note", "mass_flow_vs_inventory_note", "method", "name", "not_c05", "note", "reason", "reference_state", "role", "scenario",
    "segment_id", "selected_label", "simplified_loop_status", "source", "source_case", "condenser_side", "numerator_label", "cop_effect",
    "cycle_pressure_drop", "reject_reason", "basis", "item", "locator", "parameter_id", "unit")}
META_KEYS["value"] = "通用數值欄位：意義由所屬項目（例如 COP 邊界列）決定，顯示時沿用該項目的名稱"


def result_field_keys(results: Iterable[Any]) -> list[str]:
    """實際結果（JSON 相容 dict）中的所有葉節點欄位鍵，排除 META_KEYS。

參數：
    results: 案例結果 dict 的集合。

回傳：
    排序後的鍵清單。"""
    keys: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, (dict, list)):
                    walk(v)
                elif isinstance(k, str) and k not in META_KEYS:
                    keys.add(k)
        elif isinstance(node, list):
            for x in node:
                walk(x)

    for r in results:
        walk(r)
    return sorted(keys)

STATUS_TERMS = {"success": "ST_SUCCESS", "partial": "ST_PARTIAL", "failed": "ST_FAILED", "undefined": "ST_UNDEFINED", "stale": "ST_STALE",
                "outside": "ST_OUTSIDE", "conditional": "ST_CONDITIONAL"}

# 案例說明（保留原始 ID，搭配中文名稱與用途）
CASE_GUIDE: dict[str, tuple[str, str]] = {
    "C01": ("指定設計點冷凍循環", "了解基本冷凍循環與各狀態點熱力性質（Te、Tc 由使用者指定，不求解）"),
    "C02": ("獨立設備模型", "分別計算與驗證壓縮機、換熱器、膨脹、水泵、FCU 各自的模型"),
    "C03": ("管路工程設計", "以 C01 設計點計算冷媒與水側管路的管徑、流速、壓降與內容積（未耦合循環）"),
    "C04": ("冷媒存量估算", "計算各元件冷媒存量、已知小計與條件式估算，並列出整台系統清冊"),
    "C05": ("系統共同運轉點", "聯立求解壓縮機、蒸發器、冷凝器的共同 Te、Tc，計算各邊界 COP"),
    "C06": ("水桶簡化時間響應", "以 C05 淨熱量推算水桶溫度隨時間變化（完全混合、固定熱流）"),
    "C07": ("參數敏感度分析", "單參數掃描：分析參數變動對 COP、冷量等輸出的影響"),
    "C08": ("歷史資料比較", "與歷史設計值、量測值比對，區分校正與驗證並列出缺值"),
}
VARIANT_GUIDE: dict[str, tuple[str, str]] = {
    "C05-WQ": ("水冷準穩態", "冷凝排熱到熱水桶；水桶溫度固定為邊界（設備運轉點，水桶淨熱可不為零）"),
    "C05-WS": ("水冷整體穩態", "冷凝排熱到熱水桶；水桶溫度也是未知數，要求水桶淨熱為零（依示範負載假設）"),
    "C05-AQ": ("氣冷準穩態", "冷凝排熱到室外空氣（室外換熱器）；冰水桶溫度固定為邊界"),
    "C05-AS": ("氣冷整體穩態", "冷凝排熱到室外空氣；冰水桶溫度為未知數，要求淨熱為零"),
}


def field_label(key: str) -> str | None:
    """結果欄位的中文顯示名稱（未登錄時 None）。

參數：
    key: 欄位鍵。

回傳：
    字串或 None。"""
    item = FIELDS.get(key)
    return item[0] if item else None


def term_for_field(key: str) -> GlossaryEntry | None:
    """結果欄位對應的術語。

參數：
    key: 欄位鍵。

回傳：
    GlossaryEntry 或 None。"""
    item = FIELDS.get(key)
    return TERMS.get(item[1]) if item else None


# 參數 ID 規則 → 術語（參數本身沒有直接連結術語時使用；依序比對，前綴或片段吻合即採用）
PARAMETER_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("C06.T0", ("TANK_C",)), ("C06.Q", ("TANK_NET",)), ("C06.D", ("TANK_C",)), ("C06.MIN_T", ("TANK_C",)),
    ("P.CYC.TE", ("TE",)), ("P.CYC.TC", ("TC",)), ("P.CYC.MDOT", ("MDOT_R",)), (".SH_", ("SH",)), (".SC_", ("SC",)),
    ("P.CYC.COPH", ("COP_CYCLE",)), ("P.CYC.W_", ("W_R",)), ("P.CYC.QC", ("QC",)),
    ("ETA_IS", ("ETA_IS",)), ("ETA_V", ("ETA_V",)), ("ETA_EM", ("ETA_EM",)), ("REV_PER_HZ", ("KREV", "N")), ("P.CMP.FREQ", ("FREQ",)),
    ("P.CMP.F_M", ("FREQ", "APPLICABILITY")), ("P.CMP.VD", ("VD",)), ("P.CMP.RATED", ("ANALOG", "QE", "P_EL")), ("SHELL_VOLUME", ("V_COMP", "UNCOUNTED")),
    ("P.W.CP", ("CP_W",)), ("P.W.RHO", ("VDOT_W", "MDOT_W")), (".FLOW", ("MDOT_W", "VDOT_W", "C_RATE")), ("P.TANK.VOLUME", ("TANK_C",)),
    ("P.TANK.UA", ("TANK_NET",)), ("P.AMB.T", ("TANK_NET", "BC")), (".T_QUASI", ("QUASI", "BC")), ("P.HOT.LOAD", ("TANK_NET", "BC")),
    ("P.FREEZE", ("TE",)), ("P.EVAP.UA", ("UA", "NTU")), ("P.COND.UA", ("UA", "NTU")), ("P.COND.LMTD", ("LMTD", "CALIB")),
    ("P.COND.Q", ("QC", "CALIB")), ("P.OUT.UA", ("UA", "NTU")), ("P.OUT.AIR", ("C_RATE",)), ("P.OUT.Q", ("QC",)), ("FAN_POWER", ("COP_SYSTEM", "COP_UNIT")),
    ("P.AIR.CP", ("C_RATE",)), ("P.FCU.UA", ("UA", "DRY_COIL")), ("P.FCU.AIR_RH", ("RH", "TDP", "DRY_COIL")), ("P.FCU.AIR", ("TDB", "C_RATE")),
    ("P.FCU.CP", ("C_RATE",)), ("P.T811.AIR_IN_RH", ("RH", "TDP")), ("P.T811.AIR_OUT_RH", ("RH", "Q_LAT")), ("P.T811.AIR", ("TDB", "Q_SENS")),
    ("P.T811.WATER", ("DT_W",)), ("P.PUMP.PF", ("PF", "P_REAL")), ("P.PUMP.ETA", ("ETA_PUMP",)), ("HEAD_RATED", ("HEAD", "P_HYD")),
    ("P.PUMP.V60", ("S_VA",)), ("P.PUMP.I60", ("S_VA",)), ("P.PUMP.S60", ("S_VA", "P_REAL")),
    ("C03.ROUGH", ("ROUGH", "F_DARCY")), ("C03.MAXDP", ("DT_SAT", "DP_F")), ("C03.MAXV", ("VEL",)), ("C03.MINV", ("VEL", "OIL_RETURN")),
    (".D", ("D_IN", "VEL", "AREA_PIPE")), (".L", ("L_ACT", "DP_F")), (".K", ("K_MINOR", "DP_MINOR")),
    (".DZ", ("DP_Z",)), ("C03.V.RHO", ("RHO",)), ("C03.V.M", ("MDOT_R",)), ("C03.V.F", ("F_DARCY",)),
    ("C04.HEM", ("HEM", "ALPHA")), ("C04.RECEIVER", ("UNCOUNTED", "M_INV")), ("F_TP", ("ZONE_RATIO", "ZONE_TP")), ("F_DSH", ("ZONE_RATIO", "ZONE_DSH")),
    ("C04.", ("M_INV",)),
    ("C02.T_EVAP", ("TE",)), ("C02.DEMO", ("MDOT_W", "DT_W")), ("C02.TC", ("TC",)),
)


def terms_for_parameter(parameter_id: str) -> list[GlossaryEntry]:
    """參數 ID 連結的術語（先用術語本身的 parameter_ids，否則依 PARAMETER_RULES 比對）。

參數：
    parameter_id: 參數 ID。

回傳：
    清單（可能為空）。"""
    direct = [e for e in TERMS.values() if parameter_id in e.parameter_ids]
    if direct:
        return direct
    for pattern, term_ids in PARAMETER_RULES:
        # 短的「.X」規則只比對結尾（管段 .D／.L／.K），其餘比對片段
        hit = parameter_id.endswith(pattern) if pattern.startswith(".") and len(pattern) <= 3 else pattern in parameter_id
        if hit:
            return [TERMS[t] for t in term_ids if t in TERMS]
    return []


def search(text: str = "", category: str = "", *, include_advanced: bool = True) -> list[GlossaryEntry]:
    """依關鍵字（中文、英文、符號）與分類篩選術語。

參數：
    text: 關鍵字。
    category: 分類（空字串 = 全部）。
    include_advanced: 是否含進階術語。

回傳：
    清單。"""
    t = text.strip().lower()
    out = []
    for e in _ENTRIES:
        if category and e.category != category:
            continue
        if not include_advanced and e.advanced:
            continue
        if t and not any(t in s.lower() for s in (e.zh, e.en, e.symbol, e.term_id, e.definition)):
            continue
        out.append(e)
    return out


def linked_ranges(entry: GlossaryEntry, book: Any) -> list[dict[str, Any]]:
    """術語連結的工程假設之數值、範圍與範圍依據（合理範圍的唯一來源是假設紀錄）。

參數：
    entry: 術語。
    book: AssumptionBook（None 時回傳空清單）。

回傳：
    清單（assumption_id、name、basis、value、range、range_basis、status）。"""
    if book is None:
        return []
    out = []
    for aid in entry.assumption_ids:
        rec = book.records.get(aid)
        if rec is None:
            continue
        rng = None if rec.range_low is None else (rec.range_low, rec.range_high)
        out.append({"assumption_id": aid, "name": rec.name, "basis": rec.basis_label, "value": rec.value, "value_text": rec.value_text,
                    "range": rng, "range_basis": rec.range_basis or "無有依據的範圍", "status": rec.status_label,
                    "future_verification": rec.future_verification})
    return out


def entry_document(entry: GlossaryEntry, book: Any = None) -> dict[str, Any]:
    """術語的完整說明（UI 對話框與報告共用）。

參數：
    entry: 術語。
    book: AssumptionBook 或 None。

回傳：
    dict（各欄位為已組好的繁體中文文字）。"""
    return {
        "title": entry.title, "en": entry.en, "symbol": entry.symbol, "unit": entry.unit, "category": entry.category,
        "definition": entry.definition, "purpose": entry.purpose, "formulas": entry.formulas(), "formula_text": entry.formula_text,
        "inputs": entry.inputs, "outputs": entry.outputs, "increase": entry.increase, "decrease": entry.decrease,
        "conditions": entry.conditions, "misconceptions": entry.misconceptions, "references": entry.references,
        "verification": entry.verification, "ranges": linked_ranges(entry, book), "parameter_ids": list(entry.parameter_ids),
        "equipment": entry.equipment, "limits": entry.limits, "not_applicable": dict(entry.not_applicable),
        "fields": sorted(k for k, (_l, tid) in FIELDS.items() if tid == entry.term_id),
    }


def unknown_fields(keys: Iterable[str]) -> list[str]:
    """尚未登錄中文名稱的欄位（測試與完整模式提示用）。

參數：
    keys: 欄位鍵。

回傳：
    清單。"""
    return sorted({k for k in keys if k not in FIELDS})


# 核心術語的 16 個必要欄位（顯示名稱 → 取值函式）
CORE_FIELDS: tuple[tuple[str, str], ...] = (
    ("zh", "中文名稱"), ("en", "英文名稱"), ("symbol", "符號"), ("unit", "單位"), ("definition", "物理定義"), ("purpose", "用途"),
    ("formula", "公式"), ("equipment", "相關設備"), ("io", "輸入／輸出"), ("increase", "增加的影響"), ("decrease", "減少的影響"),
    ("conditions", "適用條件"), ("misconceptions", "常見誤解"), ("verification", "人工驗證建議"), ("references", "來源"),
    ("limits", "限制"),
)
_GAP_FIELDS = (("definition", "定義"), ("purpose", "用途"), ("increase", "增加的影響"), ("decrease", "減少的影響"),
               ("verification", "人工驗證建議"), ("references", "來源"))
_FORBIDDEN = ("越大越好", "越小越好", "越高越好", "越低越好")


def _field_value(e: GlossaryEntry, name: str) -> str:
    if name == "formula":
        return "、".join(e.formula_ids) or e.formula_text
    if name == "io":
        return "；".join(x for x in (e.inputs, e.outputs) if x)
    return str(getattr(e, name) or "")


def field_status(e: GlossaryEntry, name: str) -> tuple[str, str]:
    """術語某欄位的狀態。

參數：
    e: 術語。
    name: CORE_FIELDS 的欄位名。

回傳：
    ("filled" | "not_applicable" | "missing", 內容或不適用理由)。"""
    na = dict(e.not_applicable)
    if name in na:
        return "not_applicable", na[name]
    v = _field_value(e, name).strip()
    return ("filled", v) if v else ("missing", "")


def completeness_report(result_keys: Iterable[str] = ()) -> dict[str, Any]:
    """術語完整性檢查（以實際資料盤點，不用寫死的數量）。

參數：
    result_keys: 結果中實際出現、會顯示給使用者的欄位鍵。

回傳：
    dict：visible_fields、mapped_fields、unmapped_fields、core（每個核心術語缺漏欄位）、
    gaps（所有術語缺定義／用途／增減影響／驗證建議／來源）、not_applicable（明示不適用的欄位與理由）、
    forbidden（含「越大越好」等無條件說法的術語）、missing_core_terms。"""
    keys = sorted(set(result_keys))
    mapped = [k for k in keys if k in FIELDS]
    core = {}
    missing_core = [t for t in CORE_TERM_IDS if t not in TERMS]
    for tid in CORE_TERM_IDS:
        e = TERMS.get(tid)
        if e is None:
            continue
        miss = [label for name, label in CORE_FIELDS if field_status(e, name)[0] == "missing"]
        if miss:
            core[tid] = miss
    gaps: dict[str, list[str]] = {}
    for e in _ENTRIES:
        miss = [label for name, label in _GAP_FIELDS if field_status(e, name)[0] == "missing"]
        if miss:
            gaps[e.term_id] = miss
    na = [(e.term_id, name, reason) for e in _ENTRIES for name, reason in e.not_applicable]
    forbidden = sorted({e.term_id for e in _ENTRIES for name, _l in CORE_FIELDS
                        for sentence in re.split(r"[。；;]", _field_value(e, name))
                        if any(w in sentence for w in _FORBIDDEN) and not _negated(sentence)})
    return {"total_terms": len(_ENTRIES), "core_terms": len(CORE_TERM_IDS), "core_complete": len(CORE_TERM_IDS) - len(core) - len(missing_core),
            "visible_fields": len(keys), "mapped_fields": len(mapped), "unmapped_fields": [k for k in keys if k not in FIELDS],
            "core": core, "missing_core_terms": missing_core, "gaps": gaps, "not_applicable": na, "forbidden": forbidden}


def _negated(text: str) -> bool:
    # 「不能宣稱 Te 越高一定越好」這類否定句不算無條件說法
    return any(w in text for w in ("不能", "不代表", "不是", "並非", "不宜"))


def completeness_markdown(report: Mapping[str, Any]) -> list[str]:
    """完整性檢查結果的 Markdown 行（UI 與報告共用文字）。

參數：
    report: completeness_report() 結果。

回傳：
    行清單。"""
    lines = [f"- 術語總數：{report['total_terms']}；核心術語：{report['core_terms']}，16 欄位完整：{report['core_complete']}",
             f"- 結果中實際顯示的欄位：{report['visible_fields']}；已對應中文名稱與術語：{report['mapped_fields']}；"
             f"未對應：{len(report['unmapped_fields'])}" + (f"（{'、'.join(report['unmapped_fields'])}）" if report["unmapped_fields"] else ""),
             f"- 明示「不適用」並附理由的欄位：{len(report['not_applicable'])} 處"]
    if report["core"]:
        lines += [f"- 核心術語缺漏：{tid}（{'、'.join(m)}）" for tid, m in report["core"].items()]
    else:
        lines.append("- 核心術語沒有缺漏欄位。")
    if report["missing_core_terms"]:
        lines.append("- 核心清單中尚未登錄的術語：" + "、".join(report["missing_core_terms"]))
    by_field: dict[str, list[str]] = {}
    for tid, miss in report["gaps"].items():
        for m in miss:
            by_field.setdefault(m, []).append(tid)
    for label, tids in by_field.items():
        lines.append(f"- 其他術語缺「{label}」：{len(tids)} 個（{'、'.join(tids[:12])}{'…' if len(tids) > 12 else ''}）")
    if report["forbidden"]:
        lines.append("- 含無條件「越大越好」等說法：" + "、".join(report["forbidden"]))
    return lines


def glossary_rows(categories: Iterable[str] = CATEGORIES, *, include_advanced: bool = True) -> list[list[str]]:
    """術語對照表列（分類、中文、符號、英文、單位、定義）。

參數：
    categories: 分類。
    include_advanced: 是否含進階術語。

回傳：
    列清單。"""
    cats = list(categories)
    return [[e.category, e.zh, e.symbol or "—", e.en, e.unit or "—", e.definition] for e in _ENTRIES
            if e.category in cats and (include_advanced or not e.advanced)]


def check_registry(formula_ids: Mapping[str, Any] = FORMULAS, assumption_ids: Iterable[str] | None = None) -> list[str]:
    """一致性檢查：術語連結的公式與假設必須存在；欄位必須指向已登錄術語。

參數：
    formula_ids: 公式 registry。
    assumption_ids: 假設 ID（None 時不檢查）。

回傳：
    問題清單（空 = 一致）。"""
    problems = []
    known = set(assumption_ids) if assumption_ids is not None else None
    for e in _ENTRIES:
        problems += [f"{e.term_id}：公式 {fid} 不在 Formula Registry" for fid in e.formula_ids if fid not in formula_ids]
        if known is not None:
            problems += [f"{e.term_id}：假設 {aid} 不存在" for aid in e.assumption_ids if aid not in known]
        if e.category not in CATEGORIES:
            problems.append(f"{e.term_id}：分類 {e.category} 不合法")
    problems += [f"欄位 {k}：術語 {tid} 不存在" for k, (_l, tid) in FIELDS.items() if tid not in TERMS]
    problems += [f"參數規則 {pat}：術語 {t} 不存在" for pat, tids in PARAMETER_RULES for t in tids if t not in TERMS]
    if len(TERMS) != len(_ENTRIES):
        problems.append("術語 ID 重複")
    return problems


@dataclass(frozen=True)
class TabGuide:
    """分頁說明（此頁可以做什麼、首次先看什麼、最重要的數值、下一步）。"""

    purpose: str
    first: str
    key_values: str
    next_tab: str
    extra: tuple[str, ...] = field(default_factory=tuple)


# 主要操作按鈕名稱（UI 與操作導引共用；測試檢查兩者一致）
BUTTONS = {
    "run_all": "計算待更新案例",
    "force_all": "強制全部重算",
    "cancel": "取消計算",
    "run_analysis": "計算 C06–C08",
    "run_uncertainty": "執行不確定參數敏感度",
    "export": "匯出報告（MD + PDF）",
    "save": "存檔",
    "save_as": "另存為代號",
    "apply_param": "套用修改",
    "apply_run": "套用並重算",
    "compare_full": "完整比較與解讀",
    "record_check": "記錄核對",
    "set_baseline": "設為比較基準",
    "reset_baseline": "重新設定比較基準",
    "clear_baseline": "清除比較基準",
    "export_comparison": "匯出比較報告（MD + PDF）",
}

TAB_GUIDES: dict[str, TabGuide] = {
    "overview": TabGuide(
        "看整個系統：設備、流程、八個案例的狀態與關鍵結果。",
        f"第一次使用：按導覽列右側的「{BUTTONS['run_all']}」，等候八個案例算完（約數十秒）。",
        "有效結果數、C05 四個變體的冷量、排熱、壓縮機電功率與各 COP；模型狀態摘要。",
        "到「穩態求解」看完整運轉點，或到「計算驗證」看驗證矩陣。",
        ("「有效結果 8/8」只代表計算完成且與目前參數一致，不代表已完成物理驗證或實機驗證。",)),
    "whatif": TabGuide(
        "在同一畫面選參數、改數值、重算 C05，並看修改前後的差異（不改計算模型）。",
        "左側搜尋或用分類找到參數；中間看用途與影響範圍，填新值與理由後按「套用並重算」。",
        "右側的基準與修改後數值、變化百分比，以及每列是否可直接比較。",
        f"要看完整差異與工程解讀，按「{BUTTONS['compare_full']}」；其他案例仍需按導覽列的「{BUTTONS['run_all']}」。",
        ("數值增加不代表實機改善；修改後的結果尚未重算時顯示待重算，不顯示舊值。",
         "勾選改為未知後套用，相關結果會標為部分結果或資料缺口；新值空白不會套用。")),
    "parameters": TabGuide(
        "查看參數表：每個參數的來源等級（A–F）、適用工況、範圍與出處。",
        "先用分類與來源篩選，找出來源為 E（研究假設）或 F（未知）的參數；這些是結果不確定性的主要來源。",
        "參數值、單位、來源等級、確認範圍。",
        "要修改數值，點選表中的一列，會切到「試算」頁修改。",
        ("參數表是唯讀的；修改只會使相依案例標示「參數已變更，需重新計算」，不會自動重算。",)),
    "equipment": TabGuide(
        "C01 指定設計點冷凍循環與 C02 獨立設備模型：壓縮機、換熱器、膨脹閥、水泵、FCU 各自的計算。",
        "先看 C01 狀態點表（壓力、溫度、比焓），再看 C02 各設備的輸入、輸出與適用條件。",
        "C01 的 COP、壓縮比、排氣溫度；C02 各設備的熱量、功率、有效度。",
        "到「管路設計」看管徑與壓降，或到「穩態求解」看設備耦合後的共同運轉點。"),
    "piping": TabGuide(
        "C03 管路工程設計：冷媒與水側管路的流速、雷諾數、壓降、飽和溫度降與內容積。",
        f"需要時按導覽列右側的「{BUTTONS['run_all']}」，再看各管段流速是否在建議範圍、吸氣管飽和溫度降是否過大。",
        "流速、總壓降、飽和溫度降 ΔT_sat、管路內容積。",
        "管路內容積會用在「冷媒存量」（C04）。",
        ("C03 以 C01 設計點計算，尚未與 C05 循環耦合：管路壓降沒有回饋到 C05 的蒸發／冷凝壓力。",)),
    "charge": TabGuide(
        "C04 冷媒存量：依各區段內容積與密度估算簡化迴路的冷媒質量。",
        f"需要時按導覽列右側的「{BUTTONS['run_all']}」，再看哪些項目已列入、哪些尚未列入。",
        "已列入小計、各區段質量、未列入項目。",
        "到「研究分析」看哪些參數對結果最敏感。",
        ("簡化迴路已列入小計不是整機充填量；不能用來決定實際充填。",)),
    "steady": TabGuide(
        "C05 穩態求解：壓縮機、換熱器、水泵與 FCU 耦合後的共同運轉點（四個變體）。",
        f"需要時按導覽列右側的「{BUTTONS['run_all']}」，再先在 A 區看收斂狀態與 Te、Tc，之後看 B 區能量流向與 C 區解讀。",
        "Te、Tc、冷量、排熱、壓縮機電功率、各 COP、水桶淨熱與溫升率。",
        "到「計算驗證」確認能量平衡與獨立驗算是否通過。",
        ("「數值收斂」只代表方程組有解；工程適用性（例如乾盤管假設）需另看適用範圍狀態。",)),
    "verification": TabGuide(
        "計算驗證：16 項驗證矩陣、公式與 SymPy 推導、演算紀錄，以及人工核對紀錄。",
        "依序看：驗證摘要 → 未通過或待驗證項目 → 物性表比較 → 公式 → 演算紀錄。",
        "通過／未通過／待驗證數量、各驗證類別、人工核對進度。",
        f"人工逐筆核對演算紀錄後按「{BUTTONS['record_check']}」；系統不會代填人工核對。",
        ("CoolProp 是物性計算工具，不是實驗資料；物性表比較使用同一狀態方程式的另一套實作，屬於實作一致性檢查。",)),
    "analysis": TabGuide(
        "研究分析：C06 水桶簡化時間響應、C07 參數敏感度、C08 歷史資料比較，以及不確定參數敏感度、壓縮機類比擬合與 UA 研究。",
        f"按「{BUTTONS['run_analysis']}」，再按「{BUTTONS['run_uncertainty']}」看哪些未知參數影響最大。",
        "水桶溫升率、各參數對冷量、電功率、COP 的相對變化與排序、建議優先量測的參數。",
        f"按「{BUTTONS['export']}」匯出五份工程報告。",
        ("敏感度是模型對參數的反應，不是節能量或改善效果。",)),
}

# 操作導引（UI 總覽頁與文件共用）
OPERATION_GUIDE: tuple[tuple[str, str], ...] = (
    ("進入頁面", "側欄「工程建模與驗證」；頁面上方狀態列有顯示模式（基礎解讀／完整工程），導覽列右側有主要計算按鈕。"),
    ("第一次計算", f"按「{BUTTONS['run_all']}」：依相依關係計算 C01–C08，背景執行，可切換分頁。"),
    ("修改參數", f"到「試算」選參數，填新值與理由，按「{BUTTONS['apply_run']}」重算讀取此參數的案例；其他相依案例變成「參數已變更，需重新計算」。"),
    ("重新計算", f"按「{BUTTONS['run_all']}」只算失效或未算的案例；要全部重算按「{BUTTONS['force_all']}」。"),
    ("取消", f"計算中按「{BUTTONS['cancel']}」：會在目前案例完成後停止，已完成的結果保留。"),
    ("看結果", "系統總覽 → 穩態求解（A 摘要、B 能量流向、C 解讀；完整工程模式另有 D 求解紀錄）。"),
    ("確認可信度", "計算驗證：先看摘要，再看未通過與待驗證項目；人工核對需自行逐筆記錄。"),
    ("看敏感度", f"研究分析：按「{BUTTONS['run_analysis']}」與「{BUTTONS['run_uncertainty']}」。"),
    ("比較修改前後", "修改參數時系統自動保留修改前最後一次有效結果；重新計算後，在「穩態求解」看修改前後摘要，"
                    f"在「研究分析」的「參數與結果比較」看完整差異、圖表與工程解讀。也可先按「{BUTTONS['set_baseline']}」固定研究基準，"
                    "再連續修改不同參數與同一基準比較。"),
    ("匯出報告", f"研究分析：按「{BUTTONS['export']}」，產生五份 Markdown 與 PDF 報告。"),
    ("保存", f"系統總覽：按「{BUTTONS['save']}」或「{BUTTONS['save_as']}」；顯示模式、參數與人工核對紀錄一起保存。"),
)
