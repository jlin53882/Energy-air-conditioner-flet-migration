"""外部工程套件轉接器。進入實際計算時才載入 python-hvac 與其相依套件。"""

from __future__ import annotations

import sys
from functools import lru_cache

from domain.thermodynamics.reference_state import ReferenceStateService


@lru_cache(maxsize=1)
def _flow():
    if sys.version_info >= (3, 13):
        raise ValueError("此項需 python-hvac，請使用 Python 3.12 執行。")
    with ReferenceStateService().lock:
        from hvac import Quantity
        from hvac.fluid_flow import Rectangular, PumpCurve, SystemCurve
    return Quantity, Rectangular, PumpCurve, SystemCurve


class HvacEngines:
    @staticmethod
    def rectangle(width_m, height_m):
        quantity, rectangle, _, _ = _flow()
        shape = rectangle.create(height=quantity(height_m, "m"), width=quantity(width_m, "m"))
        return (
            shape.area.to("m**2").m,
            shape.hydraulic_diameter.to("m").m,
            shape.equivalent_diameter.to("m").m,
        )

    @staticmethod
    def operating_point(q_max, shutoff, end_pressure, static, loss_at_max):
        """二次曲線，Pa、m³/s。限制在使用者給定區間。"""
        from scipy.optimize import brentq

        q, _, pump, system = _flow()
        machine = pump.create(
            [
                q(shutoff, "Pa"),
                q(0, "Pa*s/m**3"),
                q((end_pressure - shutoff) / q_max**2, "Pa*s**2/m**6"),
            ]
        )
        network = system.create(q(loss_at_max / q_max**2, "Pa*s**2/m**6"), dP_tot=q(static, "Pa"))

        def difference(flow):
            rate = q(flow, "m**3/s")
            return (machine.pump_pressure(rate) - network.pressure_loss(rate)).to("Pa").m

        if difference(0) <= 0 or difference(q_max) > 1e-7:
            raise ValueError("給定流量範圍內沒有正流量工作點，請確認設備曲線和系統阻力。")
        rate = q_max if abs(difference(q_max)) < 1e-7 else brentq(difference, 0, q_max, xtol=1e-14)
        return rate, network.pressure_loss(q(rate, "m**3/s")).to("Pa").m

    @staticmethod
    def people(count, sensible, latent):
        q, *_ = _flow()
        with ReferenceStateService().lock:
            from hvac.cooling_load_calc.internal_heat_gains import PeopleHeatGain
        # 穩態總顯熱合併輻射與對流，無時間延遲。
        item = PeopleHeatGain.create("zone", q(sensible, "W"), q(latent, "W"), 0, lambda _: count)
        conv, rad, water = item.Q_dot(0)
        return (conv + rad).to("W").m, water.to("W").m

    @staticmethod
    def humid_air(temp_c, rh_percent, pressure_kpa):
        """每公斤濕空氣基準，回傳 kg/m³、Pa·s、kJ/(kg·K)。"""
        from CoolProp.CoolProp import HAPropsSI

        args = ("T", temp_c + 273.15, "P", pressure_kpa * 1000, "R", rh_percent / 100)
        with ReferenceStateService().lock:
            return (
                1 / HAPropsSI("Vha", *args),
                HAPropsSI("M", *args),
                HAPropsSI("Cha", *args) / 1000,
            )

    @staticmethod
    def properties(fluid):
        """在整個循環持有同一物性基準，結束時還原已知的原設定。"""
        from contextlib import contextmanager
        from CoolProp.CoolProp import PropsSI

        service = ReferenceStateService()

        @contextmanager
        def scope():
            with service.lock:
                before = service.current(fluid)
                with service.calculation_scope(fluid, "DEF"):
                    try:
                        yield lambda name, *args: PropsSI(name, *args, fluid)
                    finally:
                        if before and before != "DEF":
                            service.set(fluid, before)

        return scope()
