"""管路模型存量：指定工況下兩支連接管內的冷媒質量，m = ∫ρA ds。

兩相細管同時給兩個估計：均相流（HEM，氣液同速）偏低，Zivi 滑移偏高；兩者都未經家用小管徑實驗驗證。
無效的管路沒有存量（None），不是 0。這不是充填量，也不能用來修正原廠追加量。
"""

from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass

from domain.engineering.charge import InventoryItem, InventoryResult, compute_inventory
from domain.engineering.trace import CalculationTrace

from .properties import FluidModel
from .results import LineSolution, ProfileSample

LITRE_M3 = 1e-3
SLIP_INTERVALS = 20
"""兩相管只在這麼多等分點查飽和密度；密度沿程平緩，滑移模型本身的誤差遠大於取樣誤差。"""


@dataclass(frozen=True)
class LineInventory:
    """單一管路的內容積與存量範圍（單相時上下限相同）。"""

    volume_m3: float
    low_kg: float
    high_kg: float


def zivi_density(quality: float, rho_liquid: float, rho_vapor: float) -> float:
    """Zivi 空隙率 α = 1/(1 + (1−x)/x·(ρ氣/ρ液)^(2/3)) 對應的平均密度。"""
    if quality <= 0:
        return rho_liquid
    void = 1.0 / (1.0 + (1.0 - quality) / quality * (rho_vapor / rho_liquid) ** (2.0 / 3.0))
    return void * rho_vapor + (1.0 - void) * rho_liquid


def _integrate(profile: tuple[ProfileSample, ...], densities: list[float], area: float) -> float:
    return area * math.fsum((b.position_m - a.position_m) * (x + y) / 2.0
                            for a, b, x, y in zip(profile, profile[1:], densities, densities[1:], strict=False))


def _slip_samples(profile: tuple[ProfileSample, ...]) -> tuple[ProfileSample, ...]:
    """取樣點：沿長度與沿壓降各等分一次，局部大損失（短段大 ΣK）前後都會取到。"""
    distance = [s.position_m - profile[0].position_m for s in profile]
    drop = [0.0]
    for a, b in zip(profile, profile[1:], strict=False):
        drop.append(drop[-1] + abs(b.pressure_pa - a.pressure_pa))
    chosen = {0, len(profile) - 1}
    for scale in (distance, drop):
        for k in range(1, SLIP_INTERVALS):
            index = bisect_left(scale, scale[-1] * k / SLIP_INTERVALS)
            chosen |= {max(index - 1, 0), index}
    return tuple(profile[i] for i in sorted(chosen))


def line_inventory(model: FluidModel, line: LineSolution) -> LineInventory:
    """沿程積分一條有效管路的存量。

參數：
    model: 解出此管路的物性模型（兩相段要查飽和密度，已有快取）。
    line: 全程有效的管路。

回傳：
    LineInventory。"""
    area = math.pi * line.tube.inner_diameter_m**2 / 4.0
    low = _integrate(line.profile, [s.density_kg_m3 for s in line.profile], area)
    high = low
    if line.two_phase:
        points = _slip_samples(line.profile)
        slip = []
        for sample in points:
            sat = model.saturation(sample.pressure_pa)
            slip.append(zivi_density(sample.quality or 0.0, sat.rho_liquid_kg_m3, sat.rho_vapor_kg_m3))
        high = _integrate(points, slip, area)
    return LineInventory(area * (line.profile[-1].position_m - line.profile[0].position_m), low, high)


@dataclass(frozen=True)
class CoilPhases:
    """某工況下兩個熱交換器的端點乾度與飽和密度。"""

    condenser_densities: tuple[float, float]
    """冷凝壓力的 (飽和液, 飽和氣) 密度。"""
    evaporator_densities: tuple[float, float]
    evaporator_inlet_quality: float


@dataclass(frozen=True)
class StudyInventory:
    """一次研究中所有有效管路的存量；無效管路不在表中。"""

    cooling: dict[tuple[str, str], LineInventory]
    """(管別, 管徑 ID) → 存量。"""
    heating: dict[tuple[str, str], tuple[LineInventory, LineInventory]]
    """(細管 ID, 粗管 ID) → (細管, 粗管) 存量。"""
    cooling_coils: CoilPhases
    heating_coils: CoilPhases | None


def coil_phases(model: FluidModel, condensing_pa: float, evaporating_pa: float, inlet_enthalpy: float) -> CoilPhases:
    """由兩個飽和壓力與蒸發器入口比焓取得端點乾度與飽和密度。"""
    high, low = model.saturation(condensing_pa), model.saturation(evaporating_pa)
    quality = (inlet_enthalpy - low.h_liquid_j_kg) / (low.h_vapor_j_kg - low.h_liquid_j_kg)
    return CoilPhases((high.rho_liquid_kg_m3, high.rho_vapor_kg_m3), (low.rho_liquid_kg_m3, low.rho_vapor_kg_m3),
                      min(max(quality, 0.0), 1.0))


def component_inventory(volumes_l: dict[str, float | None], phases: CoilPhases, cooling: bool) -> InventoryResult:
    """整機假設存量：只用使用者填的容積，空白列為未知，不當成 0。

假設熱交換器整段兩相、乾度隨容積線性變化；儲液器與壓縮機分別當作充滿冷凝壓力的飽和液、蒸發壓力的飽和氣。

參數：
    volumes_l: ``outdoor``、``indoor``、``receiver``、``compressor`` → 冷媒側內容積（L）或 None。
    phases: 工況。
    cooling: 冷房時室外是冷凝器；暖房時相反。

回傳：
    InventoryResult（有未知項目時只是已知小計）。"""
    def coil(key: str, name: str, condenser: bool) -> InventoryItem:
        liquid, vapor = phases.condenser_densities if condenser else phases.evaporator_densities
        ends = (1.0, 0.0) if condenser else (phases.evaporator_inlet_quality, 1.0)
        return InventoryItem(key, name, key, "two_phase", _cubic(volumes_l.get(key)), "使用者輸入", x_in=ends[0], x_out=ends[1],
                             rho_l=liquid, rho_g=vapor)

    items = [
        coil("outdoor", "室外熱交換器", cooling), coil("indoor", "室內熱交換器", not cooling),
        InventoryItem("receiver", "儲液器", "receiver", "single_phase", _cubic(volumes_l.get("receiver")), "使用者輸入",
                      density_kg_m3=phases.condenser_densities[0]),
        InventoryItem("compressor", "壓縮機與積液器", "compressor", "single_phase", _cubic(volumes_l.get("compressor")),
                      "使用者輸入", density_kg_m3=phases.evaporator_densities[1]),
    ]
    return compute_inventory(items, CalculationTrace("piping-components", "整機假設存量"))


def _cubic(litres: float | None) -> float | None:
    return None if litres is None else litres * LITRE_M3
