"""能源、量測與報價工具。金額未四捨五入，輸入價格及排放係數可追溯至案例。"""

from math import exp
from .toolkit import Field as F, Metric as M, Tool, positive as P, temp as T, series, fraction

capacity = P("kw", "製冷量", "kW", 35.16852842)
power = P("power", "主機輸入功率", "kW", 10)
usage = F("kwh", "用電量", "kWh", 200)
rt = 3.516852842
energy = "能量平衡及時間積分"
tariff = "台電 114 年 10 月 1 日簡要電價表 · 表燈住宅非時間電價"
rates = (
    (120, 1.78, 1.78),
    (330, 2.55, 2.26),
    (500, 3.80, 3.13),
    (700, 5.14, 4.24),
    (1000, 6.44, 5.27),
    (float("inf"), 8.86, 7.03),
)


def plant(_, kw, power, aux, hours):
    gross = power + aux
    return [
        M("主機 COP", kw / power),
        M("機房 COP", kw / gross),
        M("主機 EER", kw / power * 12 / rt, "BTU/(Wh)"),
        M("主機單位耗電", power * rt / kw, "kW/RT"),
        M("全機房單位耗電", gross * rt / kw, "kW/RT"),
        M("冷凝器排熱初估", kw + power, "kW", "kw"),
        M("總耗電", gross * hours, "kWh", "kwh"),
    ]


def tier_bill(total, months, summer_fraction):
    bill = left = 0
    for upper, summer, normal in rates:
        volume = min(total, upper * months) - left
        bill += volume * (summer_fraction * summer + (1 - summer_fraction) * normal)
        left += volume
        if left >= total:
            break
    return bill


def billing(_, base, kwh, months, summer, days):
    if not (28 <= days <= 31 if months == 1 else 59 <= days <= 62):
        raise ValueError("完整計費週期須為一個月 28–31 天，或兩個月 59–62 天。")
    if summer > days:
        raise ValueError("夏月天數超過計費天數。")
    initial = tier_bill(base, months, summer / days)
    after = tier_bill(base + kwh, months, summer / days)
    return [
        M("原用電流動電費", initial, "元"),
        M("含空調流動電費", after, "元"),
        M("增量電費", after - initial, "元"),
        M("新增平均每度", (after - initial) / kwh if kwh else "無新增用電", "元/kWh"),
    ]


def bins(_, rows, standby):
    load = used = unmet = hours = 0
    for i, (need, available, cop, h) in enumerate(series(rows, 4), 1):
        if min(need, available, h) < 0 or cop <= 0:
            raise ValueError(f"第 {i} 列負荷、能力、時數不可為負，COP 須為正。")
        supply = min(need, available)
        load += supply * h
        unmet += (need - supply) * h
        used += (supply / cop if supply else standby / 1000) * h
        hours += h
    if not 0 < hours <= 8784:
        raise ValueError("合計時數須大於零且不超過閏年時數。")
    return [
        M("合計時數", hours, "h"),
        M("供應冷量", load, "kWhₜₕ"),
        M("未滿足冷量", unmet, "kWhₜₕ"),
        M("耗電", used, "kWh", "kwh"),
        M("期間 COP", load / used if used else "無耗電"),
    ]


def investment(_, before, after, price, cost, annual, rate, years):
    savings = before - after
    net = savings * price - annual
    npv = sum(net / (1 + rate / 100) ** i for i in range(1, years + 1)) - cost
    return [
        M("年節電", savings, "kWh/年"),
        M("年淨節省", net, "元/年"),
        M("簡單回收期", cost / net if net > 0 else "無法回收", "年"),
        M("淨現值", npv, "元"),
    ]


def demand(_, rows, rate):
    values = series(rows, 2, 100000)
    if any(min(row) < 0 for row in values):
        raise ValueError("需量與費率不可為負。")
    peak = max(x for x, _ in values)
    cost = sum(x * p * 0.25 for x, p in values)
    return [
        M("最高 15 分鐘平均需量", peak, "kW", kind="electric"),
        M("用電量", sum(x for x, p in values) / 4, "kWh", "kwh"),
        M("時間電費", cost, "元"),
        M("需量成本估計", rate * peak, "元"),
        M("合計估計", cost + rate * peak, "元"),
    ]


def carbon(_, kwh, factor, charge, leak, gwp):
    direct = charge * leak / 100 * gwp
    return [
        M("電力間接排放", kwh * factor, "kg CO₂e"),
        M("冷媒直接排放", direct, "kg CO₂e"),
        M("期間合計", direct + kwh * factor, "kg CO₂e"),
    ]


def measured(_, rows):
    from scipy.stats import linregress

    values = series(rows, 4)
    if len(values) < 3 or len(set(x for x, *_ in values)) < 2 or any(min(row) < 0 for row in values):
        raise ValueError("請輸入三列以上非負數值，基準度日須有變化。")
    x, y, new, actual = zip(*values)
    fit = linregress(x, y)
    expected = [fit.intercept + fit.slope * t for t in new]
    if min(expected) < 0:
        raise ValueError("迴歸預測耗電為負，請檢查基準模型。")
    return [
        M("基準截距", fit.intercept, "kWh"),
        M("度日係數", fit.slope, "kWh/K·d"),
        M("決定係數 R²", fit.rvalue**2),
        M("調整後基準", sum(expected), "kWh", "before"),
        M("報告期實測", sum(actual), "kWh", "after"),
        M("節電量", sum(expected) - sum(actual), "kWh"),
        M("適用範圍", "含外推，需複核" if min(new) < min(x) or max(new) > max(x) else "基準範圍內"),
    ]


def hotwater(_, kw, power, share, inlet, target, litres):
    if target <= inlet:
        raise ValueError("目標水溫須高於入口。")
    heat = litres * 4.186 * (target - inlet) / 3600
    recovered = (kw + power) * share
    return [
        M("可利用熱量", recovered, "kW", "kw"),
        M("熱水需求", heat, "kWhₜₕ"),
        M("理想加熱時間", heat / recovered, "h"),
        M("同時冷熱利用 COP", (kw + recovered) / power),
    ]


def bill_materials(_, rows, labor, markup):
    material = 0
    lines = []
    for i, (qty, cost, waste) in enumerate(series(rows, 3, 500), 1):
        if min(qty, cost, waste) < 0:
            raise ValueError(f"第 {i} 列不得有負數。")
        sub = qty * cost * (1 + waste / 100)
        material += sub
        lines.append((i, qty * (1 + waste / 100), sub))
    return [
        M("材料費", material, "元"),
        M("含工成本", material + labor, "元"),
        M("未稅報價", (material + labor) * (1 + markup / 100), "元"),
        M.table("材料明細", (("項次", ""), ("含損數量", ""), ("小計", "元")), lines),
    ]


def dynamic(_, rows, ua, cap, initial, low, high, kw, cop):
    if high <= low:
        raise ValueError("啟動溫度須大於停止溫度。")
    t = initial
    on = False
    starts = minutes = hot = 0
    peak = t
    decay = exp(-ua / (60 * cap))
    trace = []
    for i, (out, gain) in enumerate(series(rows, 2, 8784), 1):
        if not -90 <= out <= 65 or gain < 0:
            raise ValueError(f"第 {i} 列請檢查室外溫度及內部得熱。")
        for _ in range(60):
            if t >= high and not on:
                starts += 1
                on = True
            elif t <= low:
                on = False
            t_eq = out + (gain - kw * on) / ua
            t = t_eq + (t - t_eq) * decay
            peak = max(t, peak)
            minutes += int(on)
            hot += int(t > high)
        if i <= 24:
            trace.append((i, t))
    return [
        M("耗電量", kw * minutes / 60 / cop, "kWh", "kwh"),
        M("啟動次數", starts, "次"),
        M("最高室溫", peak, "°C"),
        M("超過啟動溫度", hot, "min"),
        M("期末室溫", t, "°C"),
        M.table("前 24 小時", (("小時", ""), ("末溫", "°C")), trace),
    ]


ENERGY = (
    Tool(
        "plant",
        "主機與機房能效",
        "固定工況 COP、英制 EER 與 kW/RT。輔機另計，不推算 CSPF。",
        (capacity, power, F("aux", "輔機合計", "kW", 2), F("hours", "本期運轉時間", "h", 100)),
        plant,
        energy,
    ),
    Tool(
        "bill",
        "住宅增量電費",
        "住宅一或兩個月。跨季按天數混合單價，僅估流動費，不含其他調整。請先核對版次。",
        (
            F("base", "原有用電", "kWh", 300),
            usage,
            F("months", "完整計費月數", "月", 1, 1, 2, integer=True),
            F("summer", "其中夏月天數", "日", 30, 0, 62, integer=True),
            F("days", "計費天數", "日", 30, 1, 62, integer=True),
        ),
        billing,
        tariff,
    ),
    Tool(
        "bins",
        "部分負載與年耗電",
        "逐列使用該工況的可用能力與部分負載 COP。未提供的時段不補值。",
        (
            F(
                "rows",
                "需求、可用能力、實際 COP、時數",
                "kW, kW, COP, h",
                "3,5,4.2,800\n6,5,3.1,100\n0,5,3,7860",
            ),
            F("standby", "無供冷時待機", "W", 5),
        ),
        bins,
        energy,
    ),
    Tool(
        "demand",
        "時間電價與尖峰需量",
        "每列為連續 15 分鐘的平均功率與當期單價。需量以實測峰值計，未模擬契約條款。",
        (
            F("rows", "功率、時段單價", "kW, 元/kWh", "15,3\n23,5\n10,5\n18,3"),
            F("rate", "假設需量單價", "元/kW", 150),
        ),
        demand,
        energy,
    ),
    Tool(
        "payback",
        "節能回收期與淨現值",
        "以等額年終現金流、固定電價、零殘值估算。",
        (
            F("before", "改善前年用電", "kWh", 12000),
            F("after", "改善後年用電", "kWh", 8000),
            F("price", "平均節省單價", "元/kWh", 4),
            F("cost", "新增投資", "元", 60000),
            F("annual", "年增維護費", "元", 500, None),
            F("rate", "折現率", "%", 3),
            F("years", "年限", "年", 10, 1, 100, integer=True),
        ),
        investment,
        "折現現金流",
    ),
    Tool(
        "carbon",
        "電力與冷媒排放",
        "以下係數為示例，請依盤查年度、地區與 GWP 版本填入，逸散率與用電須同期間。",
        (
            usage,
            F("factor", "假設電力係數", "kg CO₂e/kWh", 0.5),
            F("charge", "系統冷媒量", "kg", 3),
            F("leak", "期間逸散率", "%", 5, 0, 100),
            P("gwp", "假設 GWP100", "", 1000),
        ),
        carbon,
        "活動數據乘排放係數",
    ),
    Tool(
        "mv",
        "氣候校正與節能驗證",
        "每列配對等長期間，各期使用相同度日基準。單變量線性模型，未校正產量、占用率。",
        (
            F(
                "rows",
                "基準度日、耗電、報告度日、耗電",
                "K·d, kWh, K·d, kWh",
                "100,1500,110,1320\n150,2000,140,1620\n200,2500,190,2010",
            ),
        ),
        measured,
        "最小平方法，初步篩查",
    ),
    Tool(
        "hotwater",
        "熱回收與熱水",
        "同時供冷供熱，假設水 1 kg/L，未含桶體損失與輔機。",
        (
            capacity,
            power,
            fraction("share", "熱回收率", 0.75),
            T("inlet", "入口水溫", 20),
            T("target", "目標水溫", 50),
            P("litres", "用水量", "L", 1000),
        ),
        hotwater,
        energy,
    ),
    Tool(
        "dynamic",
        "逐時室溫與啟停模擬",
        "單區顯熱模型，每小時固定外溫及內部得熱，每分鐘判斷啟停。初始停機，未模擬濕度。",
        (
            F("rows", "逐時外溫、含日射之顯熱得熱", "°C, kW", "32,1.3\n35,1.5\n33,1.1"),
            P("ua", "傳熱係數 UA", "kW/K", 0.2),
            P("cap", "有效熱容量", "kWh/K", 1),
            T("initial", "初溫", 29),
            T("low", "停止溫度", 25),
            T("high", "啟動溫度", 27),
            P("kw", "顯冷能力", "kW", 5),
            P("cop", "製冷 COP", "", 3.5),
        ),
        dynamic,
        "單熱阻單熱容 1R1C 解析步進",
    ),
    Tool(
        "bom",
        "材料清單與報價",
        "每列同一品項，數量與單價須同單位，按成本加成。",
        (
            F("rows", "數量、單價、耗損百分比", "數量, 元, %", "15,200,5\n4,100,0"),
            F("labor", "工資", "元", 2500),
            F("markup", "成本加成", "%", 15),
        ),
        bill_materials,
        "數量乘單價，未稅",
    ),
)
