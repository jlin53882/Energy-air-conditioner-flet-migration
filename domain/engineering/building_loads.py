"""建築、濕空氣與低溫庫日負荷。熱流流入空間為正。"""

from math import log, pi
from .toolkit import Field as F, Metric as M, Tool, positive as P, temp as T, air_state, series

PSY = "PsychroLib · ASHRAE Fundamentals ch.1，按每公斤乾空氣"
BAL = "穩態能量平衡，設計假設由使用者確認"
pressure = P("pressure", "大氣絕壓", "Pa", 101325)


def rh(k, n, v):
    return F(k, n, "%", v, 0, 100, positive=True)


outdoor = (T("outside", "室外乾球", 35), rh("ro", "室外濕度", 60))
indoor = (T("inside", "室內乾球", 26), rh("ri", "室內濕度", 50))
air = P("air", "入口實際風量", "m³/h", 300)
rt = 3.516852842


def state(_, t, h, pressure):
    w, wb, dp, pw, enthalpy, v, sat = air_state(t, h, pressure)
    return [
        M("濕球", wb, "°C"),
        M("露點", dp, "°C"),
        M("含濕量", w * 1000, "g/kg乾空氣"),
        M("比焓", enthalpy / 1000, "kJ/kg乾空氣"),
        M("比容", v, "m³/kg乾空氣"),
        M("水蒸氣分壓", pw, "Pa", kind="absolute"),
    ]


def air_delta(outside, ro, inside, ri, pressure, air):
    a, b = air_state(outside, ro, pressure), air_state(inside, ri, pressure)
    m = air / a[5] / 3600
    total = m * (a[4] - b[4]) / 1000
    sensible = m * (1.006 + 1.86 * a[0]) * (outside - inside)
    return m, total, sensible, m * (a[0] - b[0]) * 3600


def coil(_, outside, ro, inside, ri, pressure, air, factor):
    m, total, sensible, water = air_delta(outside, ro, inside, ri, pressure, air)
    return [
        M("空氣側全熱差", total, "kW", "kw"),
        M("顯熱差", sensible, "kW"),
        M("潛熱差", total - sensible, "kW"),
        M("乾空氣流率", m, "kg/s"),
        M("除濕量", max(0, water), "kg/h"),
        M("需加濕量", max(0, -water), "kg/h"),
        M("排水設計流量初估", max(0, water) * factor / 60, "L/min"),
    ]


def recovery(_, outside, ro, inside, ri, pressure, air, sensible, latent, fan, cop, hours):
    from psychrolib import GetMoistAirEnthalpy, GetRelHumFromHumRatio

    a, b = air_state(outside, ro, pressure), air_state(inside, ri, pressure)
    t = outside - sensible * (outside - inside)
    w = a[0] - latent * (a[0] - b[0])
    humidity = GetRelHumFromHumRatio(t, w, pressure)
    if humidity > 1.000001:
        raise ValueError("預測出口過飽和，需加入凝結模型。")
    saved = (a[4] - GetMoistAirEnthalpy(t, w)) * air / a[5] / 3.6e6
    return [
        M("新風出口", t, "°C"),
        M("出口相對濕度", humidity * 100, "%"),
        M("減少冷負荷", saved, "kW"),
        M("淨節電（負值為增耗）", (saved / cop - fan / 1000) * hours, "kWh"),
    ]


def quick(_, ping, intensity, extra):
    area = ping * 400 / 121
    load = (area * intensity + extra) / 1000
    return [
        M("面積", area, "m²", "area"),
        M("冷房初估", load, "kW", "kw"),
        M("冷凍噸", load / rt, "RT"),
        M("冷房能力", load / rt * 12000, "BTU/h"),
    ]


def rooms(eng, outside, ro, inside, ri, pressure, rows, ps, pl):
    cool = warm = supply = latent = 0
    lines = []
    for i, (ua, solar, plug, n, fresh) in enumerate(series(rows, 5, 200), 1):
        if min(ua, solar, plug, n, fresh) < 0 or not n.is_integer():
            raise ValueError(f"第 {i} 列請輸入非負值，人數須為整數。")
        sensible_p, latent_p = eng.people(n, ps, pl)
        _, total, sen, _ = air_delta(outside, ro, inside, ri, pressure, fresh)
        qs = (ua * (outside - inside) + solar + plug + sensible_p) / 1000 + sen
        ql = latent_p / 1000 + total - sen
        cool += max(qs + ql, 0)
        warm += max(-qs, 0)
        supply += max(qs, 0)
        latent += ql
        lines.append((i, qs, ql, qs + ql))
    return [
        M("正全熱合計", cool, "kW", "kw"),
        M("正顯熱合計", supply, "kW", "sensible"),
        M("淨潛熱", latent, "kW"),
        M("需補顯熱", warm, "kW"),
        M.table("逐室負荷", (("房間", ""), ("顯熱", "kW"), ("潛熱", "kW"), ("淨全熱", "kW")), lines),
    ]


def insulation(_, outside, ro, pressure, surface, od, thick, k, film, length):
    dew = air_state(outside, ro, pressure)[2]
    r = od / 2000
    outer = r + thick / 1000
    convection = 1 / (2 * pi * outer * film)
    gain = (outside - surface) / (log(outer / r) / (2 * pi * k) + convection)
    t = outside - gain * convection
    return [
        M("露點", dew, "°C"),
        M("外表面溫度", t, "°C"),
        M("露點餘裕", t - dew, "K"),
        M("結露判斷", "有風險" if t <= dew else "高於露點"),
        M("單位管長得熱", gain, "W/m"),
        M("全段得熱", gain * length, "W"),
    ]


def product(_, mass, start, end, freeze, cp, latent, ice, package, pack_cp, storage, resp):
    if end > start:
        raise ValueError("終溫不可高於入庫溫度。")
    above = mass * cp * max(0, start - max(end, freeze)) / 3600
    phase = mass * latent / 3600 if end < freeze <= start else 0
    below = mass * ice * max(0, min(start, freeze) - end) / 3600
    pack = package * pack_cp * (start - end) / 3600
    breath = storage * resp * 24 / 1000
    return [
        M("凍結前顯熱", above, "kWh"),
        M("凍結潛熱", phase, "kWh"),
        M("凍結後顯熱", below, "kWh"),
        M("包材", pack, "kWh"),
        M("呼吸熱", breath, "kWh"),
        M("每日貨物總負荷", above + phase + below + pack + breath, "kWh/d", "product"),
    ]


def cold(
    _,
    outside,
    ro,
    inside,
    ri,
    pressure,
    rows,
    volume,
    product,
    equipment,
    defrost,
    cycles,
    duration,
    share,
    hours,
    margin,
):
    if hours + cycles * duration / 60 > 24 + 1e-8:
        raise ValueError("製冷與除霜時數合計超過一天。")
    wall = 0
    for area, u, t in series(rows, 3, 200):
        if min(area, u) <= 0:
            raise ValueError("面積、U 值須為正。")
        wall += area * u * (t - inside) * 24 / 1000
    _, door, _, moisture = air_delta(outside, ro, inside, ri, pressure, volume)
    frost = max(0, moisture) if inside < 0 else 0
    freeze = frost * (333.5 + 2.1 * max(-inside, 0)) / 3600
    melt = defrost * cycles * duration / 60 * share
    total = wall + door + freeze + product + equipment + melt
    return [
        M("圍護淨得熱", wall, "kWh/d"),
        M("滲風焓差", door, "kWh/d"),
        M("結霜量上限", frost, "kg/d"),
        M("凍結與冰降溫", freeze, "kWh/d"),
        M("除霜回熱", melt, "kWh/d"),
        M("每日淨得熱", total, "kWh/d"),
        M("需求製冷能力", max(0, total) * (1 + margin / 100) / hours, "kW", "kw"),
    ]


def weather(_, base, rows):
    values = series(rows, 3)
    last = None
    cool = heat = 0
    for i, (hour, t, h) in enumerate(values, 1):
        if (
            not hour.is_integer()
            or (last is not None and hour != last + 1)
            or not -90 <= t <= 65
            or not 0 < h <= 100
        ):
            raise ValueError(f"第 {i} 列缺時、重複或氣象值超出範圍。")
        last = hour
        cool += max(t - base, 0)
        heat += max(base - t, 0)
    _, t, h = max(values, key=lambda x: x[1])
    return [
        M("有效時數", len(values), "h"),
        M("最高乾球", t, "°C", "outside"),
        M("該時濕度", h, "%", "ro"),
        M("冷房度時", cool, "K·h"),
        M("暖房度時", heat, "K·h"),
    ]


BUILDING = (
    Tool(
        "quick",
        "坪數與冷房能力",
        "以自訂負荷密度初估。日射、外氣及人員請另用逐室工具。",
        (P("ping", "面積", "坪", 8), P("intensity", "負荷密度", "W/m²", 130), F("extra", "另加負荷", "W", 0)),
        quick,
        "1 坪 = 400/121 m² · 美制冷凍噸",
    ),
    Tool(
        "weather",
        "逐時氣象與度時",
        "請輸入同站同時區的連續小時序號。最高點僅代表樣本。",
        (
            T("base", "平衡點", 24),
            F("rows", "小時序號、乾球、相對濕度", "h, °C, %", "1,27,75\n2,29,72\n3,32,60"),
        ),
        weather,
        "逐時乾球與平衡點差值累計",
    ),
    Tool(
        "rooms",
        "逐室冷暖負荷",
        "每列一室，共用室內外設計點。UA 含窗牆，日射另計。顯熱供暖未含加濕。",
        (
            *outdoor,
            *indoor,
            pressure,
            F("ps", "每人顯熱", "W", 75),
            F("pl", "每人潛熱", "W", 55),
            F(
                "rows",
                "UA、日射、照明設備、人數、外氣",
                "W/K, W, W, 人, m³/h",
                "85,700,300,4,120\n55,200,100,2,60",
            ),
        ),
        rooms,
        "python-hvac PeopleHeatGain · " + PSY,
    ),
    Tool(
        "state",
        "乾濕球、露點與比焓",
        "由乾球、濕度及當地絕壓計算。",
        (T("t", "乾球", 26), rh("h", "相對濕度", 50), pressure),
        state,
        PSY,
    ),
    Tool(
        "coil",
        "現場冷量、加除濕與排水",
        "送回風或盤管前後量測。正值為製冷，忽略排水顯熱，水取 1 kg/L。",
        (
            T("outside", "入口乾球", 35),
            rh("ro", "入口濕度", 60),
            T("inside", "出口乾球", 26),
            rh("ri", "出口濕度", 50),
            pressure,
            air,
            F("factor", "排水裕量倍數", "", 1.5, 1),
        ),
        coil,
        PSY,
    ),
    Tool(
        "recovery",
        "全熱交換節能",
        "兩側乾空氣等質量流率，夏季冷房，分別指定溫度與含濕量效率。",
        (
            *outdoor,
            *indoor,
            pressure,
            air,
            F("sensible", "溫度效率", "", 0.7, 0, 1),
            F("latent", "濕度效率", "", 0.6, 0, 1),
            F("fan", "新增風機功率", "W", 80),
            P("cop", "冷房 COP", "", 3.5),
            P("hours", "運轉時數", "h", 1600),
        ),
        recovery,
        PSY,
    ),
    Tool(
        "insulate",
        "保溫厚度與防結露",
        "管外壁已知溫度，圓筒穩態導熱，未計接縫與熱橋。",
        (
            *outdoor,
            pressure,
            T("surface", "裸管壁溫", 5),
            P("od", "管外徑", "mm", 15.88),
            F("thick", "保溫厚度", "mm", 15),
            P("k", "導熱係數", "W/(m·K)", 0.036),
            P("film", "外表面綜合熱傳係數", "W/(m²·K)", 9),
            P("length", "管長", "m", 10),
        ),
        insulation,
        PSY + " · 圓筒熱阻",
    ),
)
COLD = (
    Tool(
        "product",
        "貨物降溫、凍結與呼吸熱",
        "終溫低於凍結點才計整段相變。呼吸熱請依品種及庫溫設定，無呼吸時填 0。",
        (
            P("mass", "每日入庫量", "kg", 1000),
            T("start", "入庫溫度", 20),
            T("end", "終溫", 5),
            T("freeze", "凍結點", -1),
            P("cp", "凍結前比熱", "kJ/(kg·K)", 3.8),
            F("latent", "有效凍結潛熱", "kJ/kg", 250),
            P("ice", "凍結後比熱", "kJ/(kg·K)", 1.9),
            F("package", "每日包材", "kg", 20),
            P("pack_cp", "包材比熱", "kJ/(kg·K)", 1.6),
            F("storage", "平均庫存", "t", 2),
            F("resp", "呼吸熱", "W/t", 15),
        ),
        product,
        BAL,
    ),
    Tool(
        "cold",
        "冷庫日負荷與選機需求",
        "滲風輸入每日換入的室外空氣總體積。低於 0°C 時假設析水全凍結，除霜只加回傳入庫內的熱量。",
        (
            *outdoor,
            T("inside", "庫溫", 5),
            rh("ri", "庫內濕度", 85),
            pressure,
            F("rows", "各面積、U 值、鄰側溫度", "m², W/(m²·K), °C", "60,0.3,35\n15,0.4,22"),
            F("volume", "每日滲風", "m³/d", 200),
            F("product", "貨物總負荷", "kWh/d", 17),
            F("equipment", "人員照明及風扇", "kWh/d", 4),
            F("defrost", "除霜功率", "kW", 3),
            F("cycles", "每日除霜", "次", 2, integer=True),
            F("duration", "每次除霜", "min", 20),
            F("share", "除霜回熱比例", "", 0.3, 0, 1),
            F("hours", "有效製冷時間", "h/d", 16, 0, 24, positive=True),
            F("margin", "能力裕量", "%", 10),
        ),
        cold,
        BAL + " · " + PSY,
    ),
)
