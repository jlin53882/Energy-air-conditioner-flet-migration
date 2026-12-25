"""第二階段動態模型的公式目錄（沿用第一階段 :class:`Formula`：同一物件負責數值、顯示、量綱檢查與演算紀錄）。

第一階段的 ``CATALOG`` 不變；這裡只放時間積分、集總熱容、房間熱濕平衡與整段能源指標。
"""

from __future__ import annotations

from ..formulas import FIRST_LAW, PSY_REF, Formula, _nonnegative, _positive, _s, _v

ODE_REF = "常微分方程的顯式單步法（Euler、Heun／改良 Euler；Burden & Faires《Numerical Analysis》初值問題章，章節待核對）"
DEF_PERIOD = "定義式（整段期間能量比；分子分母使用同一有效時間範圍）"

# ---------------------------------------------------------------- 集總熱容與變化率
M_v = _v("M", "M", "kg", "質量")
cp_v = _v("cp", "c_p", "J/(kg·K)", "比熱")
C_v = _v("C", "C", "J/K", "熱容量")
Qnet_v = _v("Q_net", r"\dot Q_{net}", "W", "淨熱流（進入為正）")
rate_T = _v("r", r"\dot T", "K/s", "溫度變化率")
HEAT_CAPACITY = Formula("DYN.HEAT_CAPACITY", "1", "集總熱容量 C = M·cp", C_v, (M_v, cp_v), _s("M") * _s("cp"), "{M} × {cp}",
                        FIRST_LAW, assumptions=("完全混合（溫度均勻）",), domain_checks=(_positive("M", "cp"),))
TEMPERATURE_RATE = Formula("DYN.TEMPERATURE_RATE", "1", "集總熱容溫度變化率", rate_T, (Qnet_v, C_v), _s("Q_net") / _s("C"),
                           "{Q_net} / {C}", FIRST_LAW, original_text="C·dT/dt = ΣQ_in − ΣQ_out",
                           domain_checks=(_positive("C"),))

# ---------------------------------------------------------------- 熱流項
UA_v = _v("UA", "UA", "W/K", "熱導")
Ta_v = _v("T_a", "T_a", "K", "高溫側（熱流來源）溫度")
Tb_v = _v("T_b", "T_b", "K", "低溫側（熱流去向）溫度")
Q_v = _v("Q", r"\dot Q", "W", "熱流")
UA_HEAT = Formula("DYN.UA_HEAT", "1", "熱導傳熱 Q = UA·(T_a − T_b)", Q_v, (UA_v, Ta_v, Tb_v), _s("UA") * (_s("T_a") - _s("T_b")),
                  "{UA} × ({T_a} − {T_b})", FIRST_LAW, domain_checks=(_nonnegative("UA"),))
m_v = _v("m", r"\dot m", "kg/s", "質量流率")
STREAM_HEAT = Formula("DYN.STREAM_HEAT", "1", "流體帶入的顯熱 Q = ṁ·cp·(T_a − T_b)", Q_v, (m_v, cp_v, Ta_v, Tb_v),
                      _s("m") * _s("cp") * (_s("T_a") - _s("T_b")), "{m} × {cp} × ({T_a} − {T_b})", FIRST_LAW,
                      domain_checks=(_nonnegative("m"), _positive("cp")))

# ---------------------------------------------------------------- 房間含濕量
mw_v = _v("m_w", r"\dot m_w", "kg/s", "水蒸氣淨質量流率（進入為正）")
Mda_v = _v("M_da", "M_{da}", "kg", "等效乾空氣質量（含吸放濕緩衝）")
rate_W = _v("r_W", r"\dot W", "1/s", "含濕量變化率")
HUMIDITY_RATE = Formula("DYN.HUMIDITY_RATE", "1", "房間含濕量變化率", rate_W, (mw_v, Mda_v), _s("m_w") / _s("M_da"),
                        "{m_w} / {M_da}", PSY_REF, original_text="M_da·dW/dt = Σṁ_w,in − Σṁ_w,out（水蒸氣質量守恆）",
                        domain_checks=(_positive("M_da"),))
mda_v = _v("m_da", r"\dot m_{da}", "kg/s", "乾空氣質量流率")
Wa_v = _v("W_a", "W_a", "kg/kg", "進入空氣含濕量")
Wb_v = _v("W_b", "W_b", "kg/kg", "室內含濕量")
VENT_MOISTURE = Formula("DYN.VENT_MOISTURE", "1", "換氣帶入的水蒸氣 ṁ_w = ṁ_da·(W_a − W_b)", mw_v, (mda_v, Wa_v, Wb_v),
                        _s("m_da") * (_s("W_a") - _s("W_b")), "{m_da} × ({W_a} − {W_b})", PSY_REF,
                        domain_checks=(_nonnegative("m_da"),))

# ---------------------------------------------------------------- 時間積分
x0_T = _v("T0", "T_n", "K", "本步開始溫度")
x1_T = _v("T1", "T_{n+1}", "K", "本步結束溫度")
r1_T = _v("r1", r"\dot T_1", "K/s", "步初變化率")
r2_T = _v("r2", r"\dot T_2", "K/s", "預測點變化率")
dt_v = _v("dt", r"\Delta t", "s", "時間步長")
EULER_T = Formula("DYN.EULER_T", "1", "顯式 Euler（溫度）", x1_T, (x0_T, r1_T, dt_v), _s("T0") + _s("dt") * _s("r1"),
                  "{T0} + {dt} × {r1}", ODE_REF, domain_checks=(_positive("dt"),))
HEUN_T = Formula("DYN.HEUN_T", "1", "Heun 兩段法（溫度）", x1_T, (x0_T, r1_T, r2_T, dt_v),
                 _s("T0") + _s("dt") * (_s("r1") + _s("r2")) / 2, "{T0} + {dt} × ({r1} + {r2}) / 2", ODE_REF,
                 assumptions=("預測點 T* = T_n + Δt·Ṫ_1；控制輸出在本步內保持不變",), domain_checks=(_positive("dt"),))
x0_W = _v("W0", "W_n", "kg/kg", "本步開始含濕量")
x1_W = _v("W1", "W_{n+1}", "kg/kg", "本步結束含濕量")
r1_W = _v("r1", r"\dot W_1", "1/s", "步初變化率")
r2_W = _v("r2", r"\dot W_2", "1/s", "預測點變化率")
EULER_W = Formula("DYN.EULER_W", "1", "顯式 Euler（含濕量）", x1_W, (x0_W, r1_W, dt_v), _s("W0") + _s("dt") * _s("r1"),
                  "{W0} + {dt} × {r1}", ODE_REF, domain_checks=(_positive("dt"),))
HEUN_W = Formula("DYN.HEUN_W", "1", "Heun 兩段法（含濕量）", x1_W, (x0_W, r1_W, r2_W, dt_v),
                 _s("W0") + _s("dt") * (_s("r1") + _s("r2")) / 2, "{W0} + {dt} × ({r1} + {r2}) / 2", ODE_REF,
                 domain_checks=(_positive("dt"),))
E0_v = _v("E0", "E_n", "J", "本步開始累積能量")
E1_v = _v("E1", "E_{n+1}", "J", "本步結束累積能量")
P1_v = _v("P1", "P_1", "W", "步初功率或熱流")
P2_v = _v("P2", "P_2", "W", "預測點功率或熱流")
ENERGY_STEP = Formula("DYN.ENERGY_STEP", "1", "累積能量一步（與狀態積分相同權重）", E1_v, (E0_v, P1_v, P2_v, dt_v),
                      _s("E0") + _s("dt") * (_s("P1") + _s("P2")) / 2, "{E0} + {dt} × ({P1} + {P2}) / 2", ODE_REF,
                      original_text="E = ∫P dt；Euler 時 P2 = P1", domain_checks=(_positive("dt"),))

# ---------------------------------------------------------------- 整段指標
Eu_v = _v("E_useful", "E_{useful}", "J", "期間有效冷量或熱量")
Ee_v = _v("E_el", "E_{el}", "J", "期間輸入電能")
cop_v = _v("COP", "COP", "1", "期間性能係數")
COP_PERIOD = Formula("COP.PERIOD", "1", "整段期間 COP = 有效能量 ÷ 輸入電能", cop_v, (Eu_v, Ee_v), _s("E_useful") / _s("E_el"),
                     "{E_useful} / {E_el}", DEF_PERIOD,
                     assumptions=("分子與分母在同一有效時間範圍積分", "停機時段的耗電仍計入分母；不對瞬時 COP 做時間平均"),
                     domain_checks=(_positive("E_el"),))
T_first = _v("T_a", "T_{end}", "K", "期末溫度")
T_last = _v("T_b", "T_{start}", "K", "期初溫度")
dE_v = _v("dE", r"\Delta E", "J", "儲能變化")
STORAGE_CHANGE = Formula("DYN.STORAGE_CHANGE", "1", "集總熱容儲能變化 ΔE = C·(T_end − T_start)", dE_v, (C_v, T_first, T_last),
                         _s("C") * (_s("T_a") - _s("T_b")), "{C} × ({T_a} − {T_b})", FIRST_LAW, domain_checks=(_positive("C"),))

CATALOG: tuple[Formula, ...] = tuple(value for value in list(globals().values()) if isinstance(value, Formula))
