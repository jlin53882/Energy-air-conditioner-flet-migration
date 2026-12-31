"""風管與水系統。以 SI 計算，英制僅用於風管介面。"""

from math import pi
from .toolkit import Field as F, positive as P, fraction, Metric as M, Tool, series
from .piping import darcy_friction

CFM = 0.3048**3 / 60
G = 9.80665
DUCT = "ASHRAE Fundamentals ch.21 Duct Design · Darcy–Weisbach / Colebrook"
WATER = "Darcy–Weisbach · 伯努力方程式，定物性"
CURVE = "python-hvac · PumpCurve / SystemCurve，二次曲線近似"
airflow = P("air", "風量", "m³/h", 2500)
water = P("water", "水量", "m³/h", 17.2)
rho = P("rho", "空氣密度", "kg/m³", 1.204)
density = P("density", "水密度", "kg/m³", 998)
eff = fraction("eff", "總效率", 0.6)
length = P("length", "實長", "m", 15)
loss = F("loss", "局部阻力 ΣK", "", 1.2)
rough = F("rough", "絕對粗糙度", "mm", 0.09)
heat = P("kw", "熱負荷", "kW", 100)
cp = P("cp", "比熱", "kJ/(kg·K)", 4.186)


def ventilation(_, area, height, ach, n, person, per_area, exhaust):
    volume = area * height
    by_ach = volume * ach
    fresh = (n * person + per_area * area) * 3.6
    target = max(by_ach, fresh, exhaust)
    return [
        M("空間容積", volume, "m³"),
        M("換氣需求", by_ach, "m³/h"),
        M("人員及面積需求", fresh, "m³/h"),
        M("取大值", target, "m³/h", "air"),
        M("實際換氣次數", target / volume, "次/h"),
    ]


def supply(_, kw, delta, rho, face, velocity, free, air_cp=1.006):
    from math import ceil

    rate = kw / (rho * air_cp * delta)
    n = ceil(rate / (face * free * velocity))
    return [
        M("送風量", rate * 3600, "m³/h", "air"),
        M("送風量", rate / CFM, "CFM", "cfm"),
        M("最少風口", n, "個"),
        M("每口風量", rate * 3600 / n, "m³/h"),
        M("有效面風速", rate / (n * face * free), "m/s"),
    ]


def friction(v, dh, density, nu, rough):
    if rough / 1000 >= dh:
        raise ValueError("粗糙度須小於水力直徑。")
    re = v * dh / nu
    f, mode = darcy_friction(re, rough / 1000 / dh, None)
    return re, f, mode, f * density * v * v / (2 * dh)


def rect(eng, cfm, height, width, ratio, speed, limit, rho, nu, rough, length, loss):
    def evaluate(w):
        a, dh, de = eng.rectangle(w * 0.0254, height * 0.0254)
        v = cfm * CFM / a
        re, f, mode, grad = friction(v, dh, rho, nu, rough)
        return v / 0.00508, grad * 30.48 / 249.08891, dh, de, re, f, mode, grad

    def valid(w, v, dp):
        return max(w / height, height / w) <= ratio and v <= speed * (1 + 1e-12) and dp <= limit * (1 + 1e-12)

    v, dp, dh, de, re, f, mode, grad = evaluate(width)
    local = loss * rho * (v * 0.00508) ** 2 / 2
    choices = []
    for w in range(2, int(height * ratio) + 1, 2):
        vel, drop, *_ = evaluate(w)
        if valid(w, vel, drop):
            choices.append((w, vel, drop))
    return [
        M("指定尺寸", "符合" if valid(width, v, dp) else "超出限制"),
        M("實際風速", v, "FPM"),
        M("摩擦損失", dp, "inWG/100 ft"),
        M("摩擦梯度", grad, "Pa/m"),
        M("水力直徑 Dh", dh * 1000, "mm"),
        M("等摩擦圓徑 De", de * 1000, "mm"),
        M("雷諾數 Re", re),
        M("Darcy f · " + mode, f),
        M("局部損失", local, "Pa"),
        M("此段總壓降", local + grad * length, "Pa", "pressure"),
        M("本段風量", cfm * CFM * 3600, "m³/h", "air"),
        M("最小可行寬度（偶數英吋）", choices[0][0] if choices else "無解", "in"),
        M.table(
            "可行風管尺寸",
            (("寬度", "in"), ("實際風速", "FPM"), ("摩擦梯度", "inWG/100 ft")),
            choices,
            "請調整限制",
        ),
    ]


def circular(_, air, diameter, rho, nu, rough, length, loss):
    d = diameter / 1000
    v = air / 3600 / (pi * d * d / 4)
    re, f, mode, grad = friction(v, d, rho, nu, rough)
    local = loss * rho * v * v / 2
    return [
        M("風速", v, "m/s"),
        M("雷諾數 Re", re),
        M("Darcy f · " + mode, f),
        M("摩擦梯度", grad, "Pa/m"),
        M("局部損失", local, "Pa"),
        M("總壓降", grad * length + local, "Pa", "pressure"),
        M("風量", air, "m³/h", "air"),
    ]


def paths(_, common, rows):
    branches = series(rows, 3, 200)
    if any(q <= 0 or min(dp, end) < 0 for q, dp, end in branches):
        raise ValueError("流量須為正，壓降不得為負。")
    drops = [dp + end for q, dp, end in branches]
    critical = max(drops)
    return [
        M("合計流量", sum(q for q, *_ in branches), "m³/h", "flow"),
        M("需求壓差", common + critical, "Pa", "pressure"),
        M("最不利支路", drops.index(critical) + 1),
        M.table(
            "支路平衡",
            (("支路", ""), ("需補阻力", "Pa")),
            [(i, critical - x) for i, x in enumerate(drops, 1)],
        ),
    ]


def drive(_, air, pressure, eff, hours):
    shaft = air / 3600 * pressure / 1000
    return [
        M("空氣功率", shaft, "kW", kind="shaft"),
        M("輸入功率", shaft / eff, "kW", "power"),
        M("耗電量", shaft / eff * hours, "kWh", "kwh"),
    ]


def curve(eng, flow, zero, end, static, resist, eff):
    if zero <= end:
        raise ValueError("關閉壓差須大於末端壓差。")
    rate, dp = eng.operating_point(flow / 3600, zero, end, static, resist)
    return [
        M("交點流量", rate * 3600, "m³/h", "flow"),
        M("交點總壓差", dp, "Pa", "pressure"),
        M("輸入功率", dp * rate / 1000 / eff, "kW", "power"),
    ]


def filters(_, air, face, clean, dirty, eff, hours):
    if dirty < clean:
        raise ValueError("終阻力不可小於初阻力。")
    return [
        M("面風速", air / 3600 / face, "m/s"),
        M("髒污增加功率", air * (dirty - clean) / 3.6e6 / eff, "kW", kind="electric"),
        M(
            "全期維持終阻力的額外耗電上限",
            air * (dirty - clean) / 3.6e6 / eff * hours,
            "kWh",
            "kwh",
        ),
    ]


def sheet(_, width, height, length, gauge, metal, waste, spacing):
    from math import ceil

    area = 2 * (width + height) / 1000 * length
    return [
        M("展開面積", area, "m²"),
        M("含耗損面積", area * (1 + waste / 100), "m²"),
        M("含耗損板重", area * (1 + waste / 100) * gauge / 1000 * metal, "kg"),
        M("中間補強處數（兩端已有支撐）", ceil(length / spacing) - 1, "處"),
    ]


def balance(_, supply, ret, exhaust, inward, out):
    net = supply + inward - ret - exhaust - out
    return [
        M("淨流入", net, "m³/h"),
        M("達平衡所需", "增加排出" if net > 0 else "增加送入" if net < 0 else "平衡"),
        M("補償量", abs(net), "m³/h"),
    ]


def water_flow(_, kw, delta, density, cp):
    rate = kw / cp / delta
    return [
        M("質量流率", rate, "kg/s"),
        M("體積流量", rate / density * 3600, "m³/h", "water"),
        M("體積流量", rate / density * 60000, "L/min"),
    ]


def pipes(_, water, density, visc, rough, length, loss, velocity, gradient, rows):
    from fluids.friction import Clamond

    out = []
    choice = None
    for (mm,) in sorted(series(rows, 1, 200)):
        if mm <= 0:
            raise ValueError("內徑必須大於 0。")
        d = mm / 1000
        v = water / 3600 / (pi * d * d / 4)
        re, f, mode, grad = friction(v, d, density, visc / 1000 / density, rough)
        if re > 4000:
            grad = Clamond(re, rough / mm) * density * v * v / 2 / d
        ok = grad <= gradient and v <= velocity
        dp = grad * length + loss * density * v * v / 2
        out.append((mm, v, grad, dp, re, mode, "可" if ok else "超限"))
        if ok and choice is None:
            choice = [
                M("最小可行內徑", mm, "mm"),
                M("該管段總壓降", dp, "Pa", "pressure"),
                M("水量", water, "m³/h", "water"),
            ]
    return (choice or [M("選徑結果", "無解，請調整管規或限制")]) + [
        M.table(
            "候選水管",
            (
                ("內徑", "mm"),
                ("速度", "m/s"),
                ("摩擦梯度", "Pa/m"),
                ("壓降", "Pa"),
                ("雷諾數 Re", ""),
                ("流態", ""),
                ("判定", ""),
            ),
            out,
        )
    ]


def pump(_, water, density, pressure, rise, eff):
    dp = pressure + density * G * rise
    return [
        M("總揚程", dp / density / G, "m"),
        M("輸入功率", water / 3.6e6 * dp / eff, "kW", "power"),
        M("系統壓差", dp, "Pa"),
    ]


def suction(_, pressure_abs, vapor, density, level, drag, required):
    available = (pressure_abs - vapor) * 1000 / density / G + level - drag
    return [M("NPSHa", available, "m"), M("相對 NPSHr 餘裕", available - required, "m")]


def tank(_, volume, cold, hot, pre, initial, final):
    if hot >= cold or not pre <= initial < final:
        raise ValueError("熱態密度須較低，絕壓需滿足預充 ≤ 冷態 < 熱態。")
    increase = volume * (cold / hot - 1)
    return [
        M("膨脹水量", increase, "L"),
        M("理想桶容積下限", increase / (pre * (1 / initial - 1 / final)), "L"),
    ]


def valve(_, water, density, drop, rest):
    return [
        M("需求 Kv", water * ((density / 1000) / (drop / 100)) ** 0.5, "m³/h"),
        M("閥權度", drop / (drop + rest)),
    ]


def tower(_, kw, water, latent, cycles, drift, density):
    evaporation = kw / latent * 3600 / density
    carry = water * drift / 100
    blow = max(0, evaporation / (cycles - 1) - carry)
    return [
        M("蒸發", evaporation, "m³/h"),
        M("飛散", carry, "m³/h"),
        M("排污", blow, "m³/h"),
        M("補水", evaporation + carry + blow, "m³/h"),
        M("實際濃縮倍數", 1 + evaporation / (carry + blow)),
    ]


hours = F("hours", "運轉時間", "h", 2000)
nu = P("nu", "運動黏度", "m²/s", 1 / 66400)
area = P("area", "地板面積", "m²", 40)
stage = F("pressure", "總壓降", "Pa", 450)
AIR = (
    Tool(
        "vent",
        "換氣與外氣量",
        "換氣、人員加面積、補排風三者取大。需求係數由設計者指定。",
        (
            area,
            P("height", "淨高", "m", 3),
            F("ach", "換氣次數", "次/h", 4),
            F("n", "人數", "人", 6, integer=True),
            F("person", "每人外氣", "L/s", 5),
            F("per_area", "單位面積外氣", "L/(s·m²)", 0.3),
            F("exhaust", "補排氣量", "m³/h", 150),
        ),
        ventilation,
        "體積守恆，非特定法規判定",
    ),
    Tool(
        "supply",
        "顯熱送風與風口",
        "等風量配置，乾空氣定比熱 1.006，不含射程與噪音。",
        (
            P("kw", "顯熱", "kW", 8),
            P("delta", "送回風溫差", "K", 10),
            rho,
            P("face", "單口面積", "m²", 0.12),
            P("velocity", "允許風速", "m/s", 3),
            fraction("free", "有效面積率", 0.7),
        ),
        supply,
        "顯熱平衡 Q = ρ V cp ΔT",
    ),
    Tool(
        "duct",
        "矩形風管選徑",
        "以實際面積及 Dh 算摩擦，De 僅供換算。固定高度，掃描偶數英吋寬度。",
        (
            P("cfm", "風量", "CFM", 1500),
            F("height", "固定高度", "in", 12, 1, 120),
            P("width", "比較寬度", "in", 18),
            F("ratio", "最大寬高比", "", 4, 1, 8),
            P("speed", "風速上限", "FPM", 1500),
            P("limit", "摩擦上限", "inWG/100 ft", 0.1),
            rho,
            nu,
            rough,
            length,
            loss,
        ),
        rect,
        DUCT + " · python-hvac Rectangular",
    ),
    Tool(
        "round",
        "圓風管與局部阻力",
        "ΣK 限同一速度基準，變徑請分段。",
        (airflow, P("diameter", "內徑", "mm", 400), rho, nu, rough, length, loss),
        circular,
        DUCT,
    ),
    Tool(
        "branches",
        "並聯支路平衡",
        "風路、水路各自使用。共用段只計一次，輸入各支路設計流及壓降。",
        (
            F("common", "共用段", "Pa", 150),
            F(
                "rows",
                "每列填流量、支路損失、末端損失",
                "m³/h, Pa, Pa",
                "800,70,50\n1200,90,60",
            ),
        ),
        paths,
        "並聯路徑等壓差，固定分配",
    ),
    Tool(
        "fan",
        "風機功率與用電",
        "輸入風機需要克服的總壓差，效率包含傳動與馬達。",
        (airflow, stage, eff, hours),
        drive,
        "P = V Δp / η",
    ),
    Tool(
        "curve",
        "風機與泵浦工作點",
        "設備壓差隨流量平方遞減，系統為靜壓差加平方阻力。只求已知範圍。",
        (
            P("flow", "曲線末端流量", "m³/h", 3600),
            P("zero", "關閉壓差", "Pa", 500),
            F("end", "末端壓差", "Pa", 150),
            F("static", "靜壓差", "Pa", 100),
            P("resist", "末端流量下動壓損失", "Pa", 300),
            eff,
        ),
        curve,
        CURVE,
    ),
    Tool(
        "filter",
        "濾網面速與髒污能耗",
        "固定流量，實際壓降請依濾網曲線。",
        (
            airflow,
            P("face", "濾網面積", "m²", 0.6),
            F("clean", "初阻力", "Pa", 60),
            F("dirty", "終阻力", "Pa", 180),
            eff,
            hours,
        ),
        filters,
        "風機功率差",
    ),
    Tool(
        "sheet",
        "板材與補強量",
        "矩形直段，板厚及補強間距須另查適用規範。未含法蘭及配件。",
        (
            P("width", "寬", "mm", 500),
            P("height", "高", "mm", 300),
            length,
            P("gauge", "板厚", "mm", 0.6),
            P("metal", "板材密度", "kg/m³", 7850),
            F("waste", "耗損", "%", 8),
            P("spacing", "補強間距", "m", 1.2),
        ),
        sheet,
        "幾何展開與質量",
    ),
    Tool(
        "balance",
        "特殊空間風量平衡",
        "正值代表多餘送入量。壓差仍需量測或漏風曲線。",
        tuple(
            F(k, n, "m³/h", v)
            for k, n, v in zip(
                ("supply", "ret", "exhaust", "inward", "out"),
                ("送風", "回風", "排氣", "轉入", "轉出"),
                (1000, 700, 250, 0, 0),
            )
        ),
        balance,
        "定密度體積平衡",
    ),
)
WATER_TOOLS = (
    Tool(
        "water",
        "冰水與冷卻水流量",
        "冷卻水請輸入冷凝散熱量。",
        (heat, P("delta", "供回水溫差", "K", 5), density, cp),
        water_flow,
        "Q = ṁ cp ΔT",
    ),
    Tool(
        "pipe",
        "水管選徑與壓降",
        "依實際內徑排序，紊流採 fluids Clamond，轉捩區內插。",
        (
            water,
            density,
            P("visc", "動力黏度", "mPa·s", 1.3),
            rough,
            length,
            loss,
            P("velocity", "流速上限", "m/s", 2),
            P("gradient", "摩擦上限", "Pa/m", 250),
            F("rows", "候選內徑，每列一個", "mm", "40\n52\n65\n80\n100"),
        ),
        pipes,
        WATER,
    ),
    Tool(
        "pump",
        "泵浦揚程與功率",
        "閉路淨高差填 0，另計最不利環路總阻力。",
        (water, density, stage, F("rise", "淨靜揚程", "m", 0), eff),
        pump,
        WATER,
    ),
    Tool(
        "npsh",
        "泵浦吸入餘裕",
        "使用絕壓。液面低於泵時高差為負，另依原廠確認安全裕量。",
        (
            P("pressure_abs", "液面絕壓", "kPa", 101.325),
            P("vapor", "飽和蒸氣壓", "kPa", 2.34),
            density,
            F("level", "液面相對泵中心", "m", 1, None),
            F("drag", "吸入損失", "m", 0.8),
            P("required", "NPSHr", "m", 3),
        ),
        suction,
        WATER,
    ),
    Tool(
        "tank",
        "密閉膨脹桶",
        "氣囊等溫、絕對壓力，未含備用容積及設計裕量。",
        (
            P("volume", "冷態水容積", "L", 1000),
            P("cold", "冷態密度", "kg/m³", 998),
            P("hot", "熱態密度", "kg/m³", 972),
            P("pre", "預充絕壓", "kPa", 180),
            P("initial", "冷態絕壓", "kPa", 200),
            P("final", "熱態絕壓", "kPa", 400),
        ),
        tank,
        "質量守恆與 Boyle 定律",
    ),
    Tool(
        "valve",
        "水閥 Kv 與閥權度",
        "液態水，非臨界且無汽蝕。",
        (
            water,
            density,
            P("drop", "閥壓降", "kPa", 20),
            F("rest", "其餘可變流量段壓降", "kPa", 40),
        ),
        valve,
        "Kv 以 1 bar 水壓降定義",
    ),
    Tool(
        "tower",
        "冷卻塔補水",
        "以潛熱移除輸入熱量。飛散超過所需排水時，排污取零。",
        (
            heat,
            water,
            P("latent", "汽化潛熱", "kJ/kg", 2430),
            F("cycles", "目標濃縮倍數", "", 4, 1.001),
            F("drift", "飛散率", "%", 0.005, 0, 100),
            density,
        ),
        tower,
        "穩態水量與溶解固體平衡",
    ),
)
