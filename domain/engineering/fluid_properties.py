"""由工況推導物性。所有工程工具共用同一份輸入契約，舊案例仍直接傳入物性。"""

from domain.number_format import display_number

from dataclasses import replace
from math import isfinite
from .toolkit import Field as F, Metric as M, positive as P, series

REFRIGERANTS = ("R32", "R410A", "R134a", "R290")
FLUID = F("prop_fluid", "冷媒", "", "R32")
AIR = (
    F("prop_temp", "乾球溫度", "°C", 20, -50, 80),
    F("prop_rh", "相對濕度", "%", 50, 0, 100),
    F("prop_p", "大氣絕壓", "kPa", 101.325, 60, 120),
)
WATER = (
    F("prop_temp", "代表水溫", "°C", 20, 0.1, 150),
    F("prop_p", "水側絕壓", "kPa", 101.325, 1, 5000),
)
# 原手填欄位、對應工況、適用條件。每組工況以明確欄位集合區分。
PROFILES = {
    "duct": (("rho", "nu"), AIR, "濕空氣，以實際風量計算 Re = V Dh / ν。"),
    "round": (("rho", "nu"), AIR, "濕空氣，以內徑計算 Re = V D / ν。"),
    "supply": (("rho",), AIR, "密度與比熱均以每公斤濕空氣為基準。"),
    "water": (("density", "cp"), WATER, "以平均水溫估算純水密度及比熱。"),
    "pipe": (("density", "visc"), WATER, "以液態純水計算各管徑 Re 與摩擦損失。"),
    "pump": (("density",), WATER, "純水，壓力採代表工況。"),
    "valve": (("density",), WATER, "純水，壓力採閥前絕壓。"),
    "tower": (("density", "latent"), WATER, "純水，汽化潛熱採代表水溫下的飽和值。"),
    "npsh": (
        ("density", "vapor"),
        WATER[:1],
        "純水，以液面絕壓和水溫求液體密度及飽和蒸氣壓。",
    ),
    "tank": (
        ("cold", "hot"),
        (
            F("prop_temp", "冷態水溫", "°C", 20, 0.1, 150),
            F("prop_hot", "熱態水溫", "°C", 80, 0.1, 150),
        ),
        "純水，冷、熱態分別使用冷態及熱態絕壓。",
    ),
    "split": (
        ("rho",),
        (
            FLUID,
            P("prop_p", "共用吸氣絕壓", "kPa", 950),
            F("prop_sh", "吸氣過熱度", "K", 5, 0, 100),
        ),
        "從露點加過熱度，估算共用吸氣密度。",
    ),
    "expansion": (
        ("rho",),
        (FLUID, F("prop_sc", "高側過冷度", "K", 5, 0, 80)),
        "從高側泡點扣除過冷度，採用高側液體密度。",
    ),
    "twophase": (
        ("rhol", "rhog", "mul", "mug", "sigma"),
        (FLUID, P("prop_p", "飽和絕壓", "kPa", 950)),
        "同一壓力下分別取飽和液與飽和蒸氣，表面張力取液側。",
    ),
    "charge": (
        ("rows",),
        (
            FLUID,
            F(
                "rows",
                "容積、氣相體積率、飽和絕壓",
                "L, 比例, kPa",
                "0.4,0,2700\n1.2,0.8,950\n2,1,950",
            ),
        ),
        "各區以同壓飽和液及蒸氣近似，過冷或過熱區請改用手動密度。",
    ),
}


def automatic(tool):
    keys, conditions, note = PROFILES[tool.key]
    fields = []
    for f in tool.fields:
        if f.key == keys[0]:
            fields.extend(conditions)
        elif f.key not in keys:
            fields.append(f)
    basis = tool.basis if tool.key != "supply" else "等風量配置，不含射程與噪音。"
    return replace(
        tool,
        fields=tuple(fields),
        basis=basis + note,
        source=tool.source + " · CoolProp",
    )


class _ConditionError(ValueError):
    """保留針對輸入工況的具體診斷。"""


def _water(p, key, v):
    def liquid(t, pressure):
        a = ("T", t + 273.15)
        vapor = p("P", *a, "Q", 0)
        if pressure * 1000 <= vapor:
            raise _ConditionError("水側絕壓須高於該水溫的飽和蒸氣壓，請核對水溫與絕壓。")
        return (*a, "P", pressure * 1000), vapor

    t = v["prop_temp"]
    if key == "tank":
        if v["prop_hot"] <= t:
            raise _ConditionError("熱態水溫須高於冷態水溫。")
        cold, _ = liquid(t, v["initial"])
        hot, _ = liquid(v["prop_hot"], v["final"])
        return {"cold": p("D", *cold), "hot": p("D", *hot)}
    state, vapor = liquid(t, v["pressure_abs"] if key == "npsh" else v["prop_p"])
    out = {"density": p("D", *state)}
    if key == "water":
        out["cp"] = p("C", *state) / 1000
    elif key == "pipe":
        out["visc"] = p("V", *state) * 1000
    elif key == "npsh":
        out["vapor"] = vapor / 1000
    elif key == "tower":
        out["latent"] = (p("H", "T", t + 273.15, "Q", 1) - p("H", "T", t + 273.15, "Q", 0)) / 1000
    return out


def _refrigerant(p, key, v, details):
    # 物性庫可能在三相點外或溫度超界時仍回傳有限外插值。先查同一流體的模型邊界。
    low, high = p("ptriple"), p("pcrit")
    t_min, t_max = p("Tmin"), p("Tmax")
    fluid = v["prop_fluid"]

    def saturation_pressure(kpa, prefix=""):
        pressure = kpa * 1000
        if not low <= pressure < high:
            raise _ConditionError(
                f"{prefix}{fluid} 物性超界。飽和絕壓須符合 {display_number(low / 1000, '.8g')} ≤ P < {display_number(high / 1000, '.8g')} kPa。"
            )
        return pressure

    if key == "charge":
        rows = []
        trace = []
        for i, (litres, void, pressure) in enumerate(v["rows"], 1):
            pa = saturation_pressure(pressure, f"元件 {i}，")
            try:
                liquid, gas = (p("D", "P", pa, "Q", q) for q in (0, 1))
            except (ValueError, ArithmeticError, RuntimeError) as exc:
                raise _ConditionError(f"元件 {i} 的飽和絕壓超出此冷媒可用範圍。") from exc
            rows.append(f"{litres},{void},{liquid},{gas}")
            trace.append((i, pressure / 1000, liquid, gas))
        details.append(
            M.table(
                "元件採用物性",
                (
                    ("元件", ""),
                    ("飽和絕壓", "MPa"),
                    ("液相密度", "kg/m³"),
                    ("氣相密度", "kg/m³"),
                ),
                trace,
            )
        )
        return {"rows": "\n".join(rows)}
    pressure = saturation_pressure(v["high"] if key == "expansion" else v["prop_p"])
    liquid = ("P", pressure, "Q", 0)
    gas = ("P", pressure, "Q", 1)
    if key == "twophase":
        return {
            "rhol": p("D", *liquid),
            "rhog": p("D", *gas),
            "mul": p("V", *liquid) * 1e6,
            "mug": p("V", *gas) * 1e6,
            "sigma": p("I", *liquid) * 1000,
        }
    state, delta = (liquid, -v["prop_sc"]) if key == "expansion" else (gas, v["prop_sh"])
    temp = p("T", *state) + delta
    label = "高側液溫" if key == "expansion" else "吸氣溫度"
    if not t_min <= temp <= t_max:
        raise _ConditionError(
            f"{fluid} {label} {display_number(temp - 273.15, '.4g')} °C 超出物性模型溫度範圍 "
            f"{display_number(t_min - 273.15, '.6g')} 至 {display_number(t_max - 273.15, '.6g')} °C。"
        )
    details.append(M(label, temp - 273.15, "°C"))
    return {"rho": p("D", "P", pressure, "T", temp) if delta else p("D", *state)}


def resolve(eng, tool, values):
    """回傳數值模型需要的參數及可追溯的物性，無法求解時禁止套用範例。"""
    key = tool.key
    keys, conditions, _ = PROFILES[key]
    if key == "charge":
        values = {**values, "rows": series(values["rows"], 3, 300)}
    air = conditions == AIR
    fluid = values.get("prop_fluid", "濕空氣" if air else "Water")
    details = [M("物性來源", f"CoolProp · {fluid}")]
    try:
        if air:
            density, mu, cp = eng.humid_air(values["prop_temp"], values["prop_rh"], values["prop_p"])
            props = {"rho": density}
            if key == "supply":
                props["air_cp"] = cp
                details.append(M("濕空氣比熱", cp, "kJ/(kg·K)"))
            else:
                props["nu"] = mu / density
                details.append(M("動力黏度 μ", mu * 1e6, "μPa·s"))
        else:
            with eng.properties(fluid) as p:
                props = _water(p, key, values) if fluid == "Water" else _refrigerant(p, key, values, details)
    except _ConditionError:
        raise
    except (ValueError, ArithmeticError, RuntimeError) as exc:
        raise ValueError(f"無法取得 {fluid} 物性，請檢查溫度、絕壓與相態，或改用手動輸入。") from exc
    if any(not isfinite(x) or x <= 0 for name, x in props.items() if name != "rows"):
        raise ValueError("物性不在可用範圍內。")
    for f in tool.fields:
        if f.key in keys and f.key != "rows":
            details.append(M(f.label, props[f.key], f.unit, kind="absolute" if f.unit == "kPa" else ""))
    if key == "pipe":
        details.append(M("運動黏度 ν", props["visc"] / 1000 / props["density"], "m²/s"))
    for f in conditions:
        if f.key not in ("rows", "prop_fluid"):
            details.append(M(f.label, values[f.key], f.unit, kind="absolute" if f.unit == "kPa" else ""))
    return {
        **{k: v for k, v in values.items() if not k.startswith("prop_")},
        **props,
    }, details
