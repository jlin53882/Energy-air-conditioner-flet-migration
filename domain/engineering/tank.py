"""WP6 簡化水桶時間響應：完全混合、固定熱流、顯式 Euler（非完整動態模擬）。

M·cp·dT/dt = Q_in − Q_out。定熱流下 Euler 與解析線性解在浮點誤差內相同；本模組另提供
解析解比較，作為數值方法的獨立核對。溫度超出模型適用範圍（例如低於防凍下限）時停止，
不把超範圍結果當成可安全運轉。
"""

from __future__ import annotations

from domain.number_format import display_number

from dataclasses import dataclass

from . import formulas as F
from .trace import CalculationTrace


@dataclass(frozen=True)
class TankStep:
    """時間序列的一點。"""

    time_s: float
    temperature_k: float
    analytic_k: float


@dataclass(frozen=True)
class TankResponse:
    """水桶時間響應。"""

    series: tuple[TankStep, ...]
    stopped: bool
    stop_reason: str
    mass_kg: float
    max_abs_error_k: float


def tank_mass_from_volume(volume_l: float, density_kg_m3: float, trace: CalculationTrace | None) -> float:
    """容量（L）轉水質量（明示密度假設）。

參數：
    volume_l: 容量 L。
    density_kg_m3: 水密度假設。
    trace: 演算紀錄。

回傳：
    kg。"""
    return F.INV_MASS.evaluate(trace, title="水桶水質量 M = ρ·V", rho=density_kg_m3, V=volume_l / 1000.0,
                               sources={"rho": "密度假設（研究假設）", "V": "水桶容量（二手摘要）"})


def simulate_tank(*, mass_kg: float, cp_j_kgk: float, initial_k: float, q_in_w: float, q_out_w: float, dt_s: float,
                  duration_s: float, trace: CalculationTrace, min_k: float = 274.15, max_k: float = 333.15,
                  traced_steps: int = 1) -> TankResponse:
    """顯式 Euler 時間步進。

參數：
    mass_kg: 水質量。
    cp_j_kgk: 比熱。
    initial_k: 初始溫度。
    q_in_w: 輸入熱流（冷房：FCU 負載為正）。
    q_out_w: 移除熱流（冷房：蒸發器取熱）。
    dt_s: 步長。
    duration_s: 模擬時間。
    trace: 演算紀錄。
    min_k: 模型適用下限（防凍）。
    max_k: 模型適用上限。
    traced_steps: 完整寫入 trace 的前幾步（其餘數值相同、只記錄摘要）。

回傳：
    TankResponse。

引發：
    ValueError：步長或時間不為正時。"""
    if dt_s <= 0 or duration_s <= 0:
        raise ValueError("步長與模擬時間必須為正。")
    series = [TankStep(0.0, initial_k, initial_k)]
    temperature = initial_k
    steps = int(round(duration_s / dt_s))
    stopped, reason = False, "完成"
    max_err = 0.0
    with trace.group("簡化水桶時間響應（顯式 Euler）", f"{steps} 步 × Δt = {display_number(dt_s, 'g')} s；完全混合、固定熱流"):
        for n in range(1, steps + 1):
            if n <= traced_steps:
                temperature = F.TANK_EULER.evaluate(trace, title=f"第 {n} 步", T0=temperature, Q_in=q_in_w, Q_out=q_out_w,
                                                    dt=dt_s, M=mass_kg, cp=cp_j_kgk)
            else:
                temperature = F.TANK_EULER.compute(T0=temperature, Q_in=q_in_w, Q_out=q_out_w, dt=dt_s, M=mass_kg, cp=cp_j_kgk)
            t = n * dt_s
            analytic = F.TANK_ANALYTIC.compute(T0=initial_k, Q_in=q_in_w, Q_out=q_out_w, t=t, M=mass_kg, cp=cp_j_kgk)
            max_err = max(max_err, abs(temperature - analytic))
            series.append(TankStep(t, temperature, analytic))
            if not min_k <= temperature <= max_k:
                stopped = True
                reason = f"t = {display_number(t, 'g')} s 溫度 {temperature - 273.15:.3f} °C 超出模型適用範圍 {min_k - 273.15:.1f}–{max_k - 273.15:.1f} °C，停止"
                trace.note("水桶模擬停止", reason, warnings=[reason])
                break
        F.TANK_ANALYTIC.evaluate(trace, title="解析解（最終時間）", T0=initial_k, Q_in=q_in_w, Q_out=q_out_w,
                                 t=series[-1].time_s, M=mass_kg, cp=cp_j_kgk)
        trace.note("Euler 與解析解比較", f"最大 |T_Euler − T_analytic| = {display_number(max_err, '.3e')} K（定熱流下兩者理論相同，差異為浮點累積）")
    return TankResponse(tuple(series), stopped, reason, mass_kg, max_err)
