"""冷媒、分歧與設備。選型只依提供的表格，不推斷機型或施工許可。"""

from domain.number_format import display_number

from .toolkit import Field as F, Metric as M, Tool, positive as P, temp as T, series, fraction
from .piping_design.catalog import TUBE_CATALOG

load = P("kw", "需求冷量", "kW", 5)
mass = P("mass", "質量流率", "kg/s", 0.03)
evap = T("te", "蒸發溫度", 5)
cond = T("tc", "冷凝溫度", 45)
eff = fraction("eff", "等熵效率", 0.72)
prop = "CoolProp · DEF 基準，理論穩態循環，未計管損與馬達損失"
balance = "質量與能量守恆，固定設計點"
map_data = F(
    "rows",
    "蒸發溫度、冷凝溫度、冷量、功率",
    "°C, °C, kW, kW",
    "0,40,4.8,1.45\n0,50,4,1.65\n10,40,6.8,1.6\n10,50,5.9,1.85",
)


def compressor_table(rows):
    from scipy.interpolate import RegularGridInterpolator

    table = {}
    for i, (e, c, q, p) in enumerate(series(rows, 4, 2000), 1):
        if e >= c or min(q, p) <= 0 or (e, c) in table:
            raise ValueError(f"第 {i} 列溫度、能力、功率或重複工況錯誤。")
        table[e, c] = (q, p)
    x, y = sorted({e for e, c in table}), sorted({c for e, c in table})
    if len(x) < 2 or len(y) < 2 or len(x) * len(y) != len(table):
        raise ValueError("需要完整矩形網格，兩軸各至少兩點。")
    return x, y, RegularGridInterpolator((x, y), [[table[e, c] for c in y] for e in x])


def compressor(_, te, tc, rows):
    x, y, model = compressor_table(rows)
    if not x[0] <= te <= x[-1] or not y[0] <= tc <= y[-1]:
        raise ValueError("超出性能表範圍，禁止外推。")
    q, p = model((te, tc))
    return [
        M("可用冷量", q, "kW", "kw"),
        M("輸入功率", p, "kW", "power"),
        M("COP", q / p),
        M("冷凝散熱量", q + p, "kW"),
    ]


def joint(_, tin, tout, ke, kc, rows):
    from scipy.optimize import least_squares

    x, y, model = compressor_table(rows)

    def residual(t):
        e, c = t
        q, p = model((e, c))
        return [q - ke * (tin - e), q + p - kc * (c - tout)]

    result = least_squares(
        residual, [(x[0] + x[-1]) / 2, (y[0] + y[-1]) / 2], bounds=([x[0], y[0]], [x[-1], y[-1]]), gtol=1e-13
    )
    e, c = result.x
    if not result.success or max(abs(result.fun)) > 1e-5 or e >= tin or c <= tout:
        raise ValueError("性能表內無可驗證交點，請核對熱交換器及曲線。")
    return [
        M("蒸發溫度", e, "°C"),
        M("冷凝溫度", c, "°C"),
        M("最大熱平衡殘差", max(abs(result.fun)) * 1000, "W"),
        *compressor(_, e, c, rows),
    ]


def exchanger(_, ua, hot, cold, th, tc):
    from ht.hx import effectiveness_from_NTU

    if th <= tc:
        raise ValueError("熱側入口溫度應較高。")
    small = min(hot, cold)
    ntu = ua / small
    epsilon = effectiveness_from_NTU(ntu, small / max(hot, cold), subtype="counterflow")
    q = epsilon * small * (th - tc)
    return [
        M("NTU", ntu),
        M("有效度", epsilon),
        M("交換熱量", q, "kW", "kw"),
        M("熱側出口", th - q / hot, "°C"),
        M("冷側出口", tc + q / cold, "°C"),
    ]


def expansion(_, kw, high, low, other, lift, rho, rows):
    available = high - low - other - rho * 9.80665 * lift / 1000
    if high <= low or available <= 0:
        raise ValueError("膨脹閥可用壓差不足。")
    options = []
    for i, (a, b, capacity) in enumerate(series(rows, 3, 300), 1):
        if a < 0 or b <= a or capacity <= 0:
            raise ValueError(f"第 {i} 列壓差範圍或能力有誤。")
        if a <= available <= b and capacity >= kw:
            options.append((capacity, i))
    return [
        M("可用壓差", available, "kPa"),
        M("符合條件列號（依能力排序）", "、".join(str(i) for q, i in sorted(options)) or "無符合資料"),
    ]


def flashing(_, mass, x, rhol, rhog, mul, mug, sigma, d, length):
    from fluids.two_phase import Friedel, Muller_Steinhagen_Heck, Lockhart_Martinelli

    if rhog >= rhol or mug >= mul:
        raise ValueError("此比較要求氣相密度與黏度均小於液相。")
    kw = dict(m=mass, x=x, rhol=rhol, rhog=rhog, mul=mul * 1e-6, mug=mug * 1e-6, D=d / 1000, L=length)
    values = [Friedel(**kw, sigma=sigma / 1000), Muller_Steinhagen_Heck(**kw), Lockhart_Martinelli(**kw)]
    return [
        M(name, dp, "Pa")
        for name, dp in zip(("Friedel", "Müller-Steinhagen & Heck", "Lockhart-Martinelli"), values)
    ]


def tubes(fen):
    for tube in TUBE_CATALOG:
        if tube.fen == fen and tube.verification_status == "verified" and tube.flow_area_m2:
            return tube.flow_area_m2
    raise ValueError(f"找不到已核對的 {display_number(fen, 'g')} 分管。")


def split(_, capacity, trunk, main, rho, minimum, threshold, rows):
    branches = series(rows, 5, 100)
    total = flow = 0
    risers = below = 0
    lines = []
    for i, (q, effect, fen, length, rise) in enumerate(branches, 1):
        if min(q, effect, length) <= 0 or abs(rise) > length:
            raise ValueError(f"支路 {i} 的冷量、單位製冷量、長度或高差不合理。")
        v = q / effect / (rho * tubes(fen))
        low = v * minimum
        status = "無上升段"
        if rise > 0:
            risers += 1
            if low < threshold:
                below += 1
                status = "低於門檻"
            else:
                status = "達門檻"
        lines.append((i, q / effect, v, low, status))
        total += q
        flow += q / effect
    result = [
        M("總需求", total, "kW", "kw"),
        M("室外機能力餘裕", capacity - total, "kW"),
        M("合計質量流率", flow, "kg/s", "mass"),
        M("配置", "單一分歧盒" if trunk else "星狀直連"),
        M("配管總長（單側）", trunk + sum(r[3] for r in branches), "m"),
        M("最長路徑", trunk + max(r[3] for r in branches), "m"),
        M("低載低於門檻的上升支路", below, "支"),
        M("受檢上升支路", risers, "支"),
        M.table(
            "吸氣支路",
            (("支路", ""), ("流率", "kg/s"), ("設計", "m/s"), ("低載", "m/s"), ("上升段初篩", "")),
            lines,
        ),
    ]
    if trunk:
        result.append(M("共用吸氣管設計流速", flow / rho / tubes(main), "m/s"))
    return result


def charge(_, base, length, included, rate, maximum, rise, allowed, rows):
    if length > maximum or abs(rise) > allowed or abs(rise) > length or included > maximum:
        raise ValueError("管長、高差或免追加長度超過指定限制，停止估算追加量。")
    total = 0
    for i, (volume, void, liquid, vapor) in enumerate(series(rows, 4, 300), 1):
        if volume < 0 or not 0 <= void <= 1 or not liquid >= vapor > 0:
            raise ValueError(f"第 {i} 列容積、氣相體積率或密度錯誤。")
        total += volume / 1000 * ((1 - void) * liquid + void * vapor)
    extra = max(0, length - included) * rate / 1000
    return [
        M("所列元件理論存量", total, "kg"),
        M("依輸入規則追加", extra, "kg"),
        M("銘牌與規則合計", base + extra, "kg"),
        M("模型減規則", total - base - extra, "kg"),
    ]


def rack(_, rows):
    flow = load = enthalpy = 0
    for i, (q, hin, hout) in enumerate(series(rows, 3, 100), 1):
        if q <= 0 or hout <= hin:
            raise ValueError(f"第 {i} 列冷量及蒸發焓升須為正。")
        m = q / (hout - hin)
        flow += m
        load += q
        enthalpy += m * hout
    return [
        M("總冷量", load, "kW", "kw"),
        M("總質量流率", flow, "kg/s", "mass"),
        M("混合焓", enthalpy / flow, "kJ/kg"),
    ]


def compress(p, h, low, high, eta):
    s = p("S", "P", low, "H", h)
    return h + (p("H", "P", high, "S", s) - h) / eta


def two_stage(eng, kw, te, tc, mid, eff):
    with eng.properties("R32") as p:
        low = p("P", "T", te + 273.15, "Q", 1)
        high = p("P", "T", tc + 273.15, "Q", 0)
        mid *= 1000
        if not low < mid < high:
            raise ValueError("中間絕壓必須介於蒸發與冷凝壓力間。")
        h1 = p("H", "P", low, "Q", 1)
        h3 = p("H", "P", high, "Q", 0)
        hf = p("H", "P", mid, "Q", 0)
        hg = p("H", "P", mid, "Q", 1)
        x = (h3 - hf) / (hg - hf)
        if not 0 <= x < 1 or h1 <= hf:
            raise ValueError("閃發比例或製冷效應超出範圍。")
        m = kw * 1000 / (h1 - hf)
        h2 = compress(p, h1, low, mid, eff)
        mix = (1 - x) * h2 + x * hg
        h4 = compress(p, mix, mid, high, eff)
        a = m * (h2 - h1) / 1000
        b = m / (1 - x) * (h4 - mix) / 1000
        return [
            M("閃發比例", x),
            M("低段流率", m, "kg/s"),
            M("高段流率", m / (1 - x), "kg/s"),
            M("低段軸功率", a, "kW", kind="shaft"),
            M("高段軸功率", b, "kW", kind="shaft"),
            M("冷房 COP", kw / (a + b)),
            M("高段排氣溫度", p("T", "P", high, "H", h4) - 273.15, "°C"),
            M("冷凝放熱", m / (1 - x) * (h4 - h3) / 1000, "kW"),
        ]


def transcritical(eng, te, high, outlet, eff, mass):
    with eng.properties("CO2") as p:
        high *= 1e6
        if high <= p("Pcrit") or te + 273.15 >= p("Tcrit"):
            raise ValueError("高壓須超過臨界壓力，蒸發溫度須低於臨界溫度。")
        low = p("P", "T", te + 273.15, "Q", 1)
        h1 = p("H", "P", low, "Q", 1)
        h2 = compress(p, h1, low, high, eff)
        h3 = p("H", "P", high, "T", outlet + 273.15)
        if h1 <= h3 or h2 <= h1:
            raise ValueError("無正製冷能力或正壓縮功。")
        return [
            M("製冷能力", mass * (h1 - h3) / 1000, "kW", "kw"),
            M("軸功率", mass * (h2 - h1) / 1000, "kW", kind="shaft"),
            M("氣冷器放熱", mass * (h2 - h3) / 1000, "kW"),
            M("COP", (h1 - h3) / (h2 - h1)),
            M("排氣溫度", p("T", "P", high, "H", h2) - 273.15, "°C"),
            M.table(
                "循環狀態點",
                (("狀態", ""), ("絕壓", "MPa"), ("比焓", "kJ/kg")),
                [
                    (label, pr / 1e6, h / 1000)
                    for label, pr, h in (
                        ("1 吸氣", low, h1),
                        ("2 排氣", high, h2),
                        ("3 氣冷器出口", high, h3),
                        ("4 節流出口", low, h3),
                    )
                ],
            ),
        ]


EQUIPMENT = (
    Tool(
        "map",
        "壓縮機性能表",
        "同一機型、冷媒、轉速與過熱過冷條件。範例為假設資料。",
        (evap, cond, map_data),
        compressor,
        "SciPy · 雙線性內插，禁止外推",
    ),
    Tool(
        "joint",
        "壓縮機與兩器共同工作點",
        "假設節流閥可維持性能表條件，兩器以有效傳熱斜率估算，未求閥開度。",
        (
            T("tin", "蒸發器側介質溫度", 15),
            T("tout", "冷凝器側介質溫度", 35),
            P("ke", "蒸發器有效斜率", "kW/K", 0.55),
            P("kc", "冷凝器有效斜率", "kW/K", 0.7),
            map_data,
        ),
        joint,
        "SciPy 有界最小平方法 · 兩側能量平衡",
    ),
    Tool(
        "hx",
        "逆流熱交換器",
        "兩側定熱容量率，無相變。",
        (
            P("ua", "UA", "kW/K", 4),
            P("hot", "熱側熱容量率", "kW/K", 3),
            P("cold", "冷側熱容量率", "kW/K", 2),
            T("th", "熱側入口", 55),
            T("tc", "冷側入口", 20),
        ),
        exchanger,
        "ht.hx · ε-NTU",
    ),
    Tool(
        "expansion",
        "膨脹閥與串聯壓損",
        "正高差為液管上升。僅篩選同冷媒、同工況的已修正能力，另查閥件適用範圍。",
        (
            load,
            P("high", "高側絕壓", "kPa", 2700),
            P("low", "低側絕壓", "kPa", 950),
            F("other", "管路及附件壓降", "kPa", 80),
            F("lift", "液管高差", "m", 2, None),
            P("rho", "液體密度", "kg/m³", 950),
            F("rows", "壓差下限、上限、保證能力", "kPa, kPa, kW", "900,1800,4.5\n1200,2000,5.6"),
        ),
        expansion,
        "壓差預算及自訂樣本表",
    ),
    Tool(
        "rack",
        "多蒸發器與吸氣混合",
        "同冷媒、同焓基準，匯流至同一壓力，忽略吸氣熱漏。",
        (F("rows", "各支冷量、入口焓、出口焓", "kW, kJ/kg, kJ/kg", "4,250,420\n6,260,440"),),
        rack,
        balance,
    ),
    Tool(
        "two_stage",
        "R32 雙段與閃發噴氣",
        "飽和吸氣及冷凝出口，中壓分離出飽和蒸氣與低段排氣混合。研究用途。",
        (load, evap, cond, P("mid", "中間絕壓", "kPa", 1650), eff),
        two_stage,
        prop,
    ),
    Tool(
        "co2",
        "R744 跨臨界循環",
        "高側採氣冷器，飽和吸氣及等焓節流。研究用途，無設備耐壓判定。",
        (T("te", "蒸發溫度", -10), P("high", "氣冷器絕壓", "MPa", 9), T("outlet", "氣冷器出口", 35), eff, mass),
        transcritical,
        prop,
    ),
)
PIPES = (
    Tool(
        "split",
        "一對多與低載回油初篩",
        "共用管長為零表示星狀直連。分歧盒只算一段共用管。各支路使用相同密度與流率比例，正高差代表吸氣上升。",
        (
            P("capacity", "室外機可用冷量", "kW", 7),
            F("trunk", "共用吸氣管長", "m", 0),
            F("main", "共用管徑", "分", 5, 2, 6, integer=True),
            P("rho", "吸氣密度", "kg/m³", 25),
            fraction("minimum", "低載流率比例", 0.4),
            P("threshold", "自訂立管門檻", "m/s", 7.62),
            F(
                "rows",
                "冷量、單位製冷量、管徑、長度、淨高差",
                "kW, kJ/kg, 分, m, m",
                "2.8,180,3,8,3\n3.6,180,4,10,0",
            ),
        ),
        split,
        "既有 ASTM B280 盤管表，僅核對 2 至 6 分。非原廠回油判定",
    ),
    Tool(
        "charge",
        "元件存量與原廠追加比較",
        "氣相體積率不同於乾度。追加規則限單一線性區段，範例為假設，實機請核對型號及原廠手冊。",
        (
            P("base", "銘牌量", "kg", 0.8),
            P("length", "計算配管長度", "m", 18),
            P("maximum", "假設最大管長", "m", 25),
            F("rise", "實際高差", "m", 2, None),
            F("allowed", "此方向高差上限", "m", 10),
            F("included", "免追加長度", "m", 15),
            F("rate", "超長追加率", "g/m", 10),
            F(
                "rows",
                "容積、氣相體積率、液密度、氣密度",
                "L, 比例, kg/m³, kg/m³",
                "0.4,0,950,25\n1.2,0.8,980,25\n2,1,980,25",
            ),
        ),
        charge,
        "分區 ρV 積分與獨立原廠規則",
    ),
    Tool(
        "twophase",
        "兩相摩擦壓降比較",
        "水平光滑管、固定乾度。未計加速、高差、局部損失，請分別查核關聯式適用條件。",
        (
            mass,
            F("x", "乾度", "", 0.3, 0.00001, 0.99999),
            P("rhol", "液相密度", "kg/m³", 1050),
            P("rhog", "氣相密度", "kg/m³", 25),
            P("mul", "液相黏度", "μPa·s", 160),
            P("mug", "氣相黏度", "μPa·s", 12),
            P("sigma", "表面張力", "mN/m", 10),
            P("d", "內徑", "mm", 10),
            P("length", "實長", "m", 5),
        ),
        flashing,
        "fluids.two_phase · 三種摩擦關聯式",
    ),
)
