"""WP4 冷媒存量（模型 C）：分元件、分區、單相／兩相（HEM），支援缺值與條件式範圍。

原則：
- 質量流率（kg/s）與系統存量（kg）是兩個獨立物理量；本模組只用密度 × 實際物理內容積。
- 兩相區平均密度：沿區域「乾度隨容積線性變化」（明示的分布假設）下，以 Simpson 法數值積分
  均相密度；這是情境假設，不代表已解出真實分區長度。
- 換熱器分區容積加總必須等於冷媒側有效內部容積；水側容積不可計入。
- 未知容積或相態的元件列為「未計入」；只要有未計入元件，結果狀態為 ``partial``，總量只稱
  「已知小計」，不得標為全系統總量。上下限情境只在每個未知項都有有依據的上下限時才給出。
- 同一物理邊界（``boundary_id``）不可重複計入（避免集管、接管跨元件重複）。
- 只估算指定工況的存量；不是最佳充填量，不是實機充填操作指引。
"""

from __future__ import annotations

from domain.number_format import display_number

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from . import formulas as F
from .trace import CalculationTrace, TracedValue


@dataclass(frozen=True)
class InventoryItem:
    """一個存量項目。

    kind：``single_phase``（需 density_kg_m3）、``two_phase``（需 x_in、x_out、rho_l、rho_g）、
    ``unknown``（相態或密度未知）。``volume_m3`` 為 None 表示容積未知；``volume_bounds_m3`` 為
    有依據的上下限（需 ``bounds_basis``）。
    """

    item_id: str
    component: str
    boundary_id: str
    kind: str
    volume_m3: float | None
    volume_source: str
    density_kg_m3: float | None = None
    x_in: float | None = None
    x_out: float | None = None
    rho_l: float | None = None
    rho_g: float | None = None
    volume_bounds_m3: tuple[float, float] | None = None
    bounds_basis: str = ""
    density_source: str = ""
    note: str = ""


@dataclass(frozen=True)
class InventoryLine:
    """存量計算結果的一列。"""

    item_id: str
    component: str
    kind: str
    volume_m3: float | None
    mean_density_kg_m3: float | None
    mass_kg: float | None
    counted: bool
    reason: str


@dataclass(frozen=True)
class InventoryResult:
    """存量結果。``status``：``complete``（條件式完整估算）或 ``partial``（只有已知小計）。"""

    lines: tuple[InventoryLine, ...]
    known_subtotal_kg: float
    status: str
    uncounted: tuple[str, ...]
    conditional_range_kg: tuple[float, float] | None
    statement: str
    zone_checks: tuple[tuple[str, bool, str], ...] = field(default_factory=tuple)


def mean_hem_density_linear_quality(x_in: float, x_out: float, rho_l: float, rho_g: float, n: int = 200) -> float:
    """乾度沿容積線性變化時的均相平均密度（Simpson 數值積分）。

參數：
    x_in: 區域一端乾度。
    x_out: 區域另一端乾度。
    rho_l: 飽和液密度。
    rho_g: 飽和氣密度。
    n: 偶數分段數。

回傳：
    平均密度（kg/m³）。

引發：
    ValueError：乾度超出 0–1、密度非正或 n 非正偶數時。"""
    if not (0 <= x_in <= 1 and 0 <= x_out <= 1):
        raise ValueError("乾度必須介於 0 與 1。")
    if rho_l <= 0 or rho_g <= 0:
        raise ValueError("密度必須為正。")
    if n <= 0 or n % 2:
        raise ValueError("Simpson 分段數必須為正偶數。")
    if x_in == x_out:
        return F.TP_RHO_HEM.compute(x=x_in, rho_g=rho_g, rho_l=rho_l)
    total = 0.0
    for i in range(n + 1):
        xi = x_in + (x_out - x_in) * i / n if i < n else x_out  # 終點直接取 x_out：累加可能得到 1.0000000000000002 而超出定義域
        weight = 1 if i in (0, n) else (4 if i % 2 else 2)
        total += weight * F.TP_RHO_HEM.compute(x=xi, rho_g=rho_g, rho_l=rho_l)
    return total / (3 * n)


def compute_inventory(items: Sequence[InventoryItem], trace: CalculationTrace, *,
                      zone_groups: dict[str, float] | None = None, simpson_segments: int = 200) -> InventoryResult:
    """計算分元件存量。

參數：
    items: 存量項目。
    trace: 演算紀錄。
    zone_groups: 元件名稱 → 冷媒側有效內部容積；該元件各分區容積加總必須相等。
    simpson_segments: 兩相區 Simpson 分段數。

回傳：
    InventoryResult。

引發：
    ValueError：邊界重複、分區容積不閉合或資料不一致時。"""
    seen: dict[str, str] = {}
    for item in items:
        if item.boundary_id in seen:
            raise ValueError(f"存量邊界重複：{item.boundary_id}（{seen[item.boundary_id]} 與 {item.item_id}）")
        seen[item.boundary_id] = item.item_id
    lines: list[InventoryLine] = []
    uncounted: list[str] = []
    zone_checks: list[tuple[str, bool, str]] = []
    low_total = high_total = 0.0
    bounded = True
    with trace.group("冷媒存量（模型 C）", "Σ ρ_i·V_i；兩相區以 HEM 平均密度；不使用質量流率"):
        trace.note("存量模型聲明", "只估算指定工況的冷媒存量；不是最佳充填量或實機充填指引。質量流率與存量為不同物理量。")
        if zone_groups:
            for component, total_volume in zone_groups.items():
                zones = [i for i in items if i.component == component]
                if any(z.volume_m3 is None for z in zones):
                    zone_checks.append((component, False, "有分區容積未知，無法檢查閉合"))
                    continue
                volume_sum = sum(z.volume_m3 for z in zones)  # type: ignore[misc]
                ok = math.isclose(volume_sum, total_volume, rel_tol=1e-9, abs_tol=1e-12)
                detail = f"Σ 分區容積 {display_number(volume_sum, '.10g')} m³ vs 冷媒側有效內部容積 {display_number(total_volume, '.10g')} m³"
                zone_checks.append((component, ok, detail))
                trace.check(f"{component} 分區容積閉合", ok, detail)
                if not ok:
                    raise ValueError(f"{component} 分區容積加總不等於冷媒側有效內部容積：{detail}")
        for item in items:
            density: float | None = None
            reason = ""
            if item.kind == "single_phase":
                density = item.density_kg_m3
                if density is None:
                    reason = "密度未知"
            elif item.kind == "two_phase":
                if None in (item.x_in, item.x_out, item.rho_l, item.rho_g):
                    reason = "兩相區乾度或飽和密度未知"
                else:
                    density = mean_hem_density_linear_quality(item.x_in, item.x_out, item.rho_l, item.rho_g, simpson_segments)  # type: ignore[arg-type]
                    trace.add(_two_phase_step(item, density, simpson_segments))
            elif item.kind == "unknown":
                reason = "相態／密度未知"
            else:
                raise ValueError(f"存量項目 {item.item_id} 類型不合法：{item.kind}")
            if item.volume_m3 is None:
                reason = "；".join(filter(None, [reason, "內容積未知"]))
            if reason:
                uncounted.append(f"{item.item_id}（{item.component}）：{reason}")
                lines.append(InventoryLine(item.item_id, item.component, item.kind, item.volume_m3, density, None, False, reason))
                if item.volume_bounds_m3 is not None and density is not None and item.bounds_basis:
                    low_total += density * item.volume_bounds_m3[0]
                    high_total += density * item.volume_bounds_m3[1]
                else:
                    bounded = False
                trace.note(f"未計入：{item.item_id}", f"{item.component}：{reason}", warnings=[f"存量未計入 {item.item_id}"])
                continue
            mass = F.INV_MASS.evaluate(trace, title=f"{item.component}／{item.item_id} 存量",
                                       sources={"V": item.volume_source, "rho": item.density_source or item.kind},
                                       rho=density, V=item.volume_m3)  # type: ignore[arg-type]
            low_total += mass
            high_total += mass
            lines.append(InventoryLine(item.item_id, item.component, item.kind, item.volume_m3, density, mass, True, "已計入"))
        subtotal = sum(line.mass_kg for line in lines if line.mass_kg is not None)
        status = "complete" if not uncounted else "partial"
        conditional = (low_total, high_total) if uncounted and bounded else None
        if status == "complete":
            statement = f"條件式完整估算 {display_number(subtotal, '.6g')} kg（所有宣告元件皆有值；受分區與乾度分布假設影響）"
        else:
            statement = f"已知小計 {display_number(subtotal, '.6g')} kg（不是全系統總量）；未計入 {len(uncounted)} 項"
            if conditional:
                statement += f"；依有依據的上下限情境，總量約 {display_number(conditional[0], '.6g')}–{display_number(conditional[1], '.6g')} kg（條件式）"
        step = trace.note(f"存量狀態：{'完整（條件式）' if status == 'complete' else '部分結果'}", statement,
                          warnings=[] if status == "complete" else ["存量為部分結果：已知小計不是全系統總量"])
        step.outputs.append(TracedValue("M_known", subtotal, "kg", "Σ 已計入項目"))
    return InventoryResult(tuple(lines), subtotal, status, tuple(uncounted), conditional, statement, tuple(zone_checks))


def _two_phase_step(item: InventoryItem, density: float, n: int):
    """兩相區平均密度步驟。"""
    from .trace import CalculationStep, StepKind

    return CalculationStep(
        step_id="", kind=StepKind.FORMULA, title=f"{item.component}／{item.item_id} 兩相平均密度",
        formula_id="INV.HEM_MEAN_DENSITY_LINEAR_X", formula_version="1",
        equation_latex=r"\bar\rho = \frac{1}{x_{out}-x_{in}}\int_{x_{in}}^{x_{out}} \frac{dx}{x/\rho_g + (1-x)/\rho_l}",
        equation_text="rho_bar = (1/(x_out - x_in)) ∫ 1/(x/rho_g + (1-x)/rho_l) dx（乾度沿容積線性）",
        substitution_text=f"x: {item.x_in} → {item.x_out}, ρ_l = {item.rho_l}, ρ_g = {item.rho_g}；Simpson n = {n} → ρ̄ = {display_number(density, '.12g')} kg/m³",
        inputs=[TracedValue("x_in", item.x_in, "1"), TracedValue("x_out", item.x_out, "1"),
                TracedValue("rho_l", item.rho_l, "kg/m³", item.density_source), TracedValue("rho_g", item.rho_g, "kg/m³", item.density_source)],
        outputs=[TracedValue("rho_bar", density, "kg/m³", "Simpson 數值積分")],
        unit_check="被積函數為 kg/m³，x 無因次 → 平均密度 kg/m³",
        assumptions=["均相流（滑移比 1）", "乾度沿區域容積線性變化（情境假設，非求解的分區長度）",
                     "非共沸混合冷媒以同壓力下泡點液與露點氣密度近似"],
        references=[F.TWO_PHASE_REF],
    )


# ------------------------------------------------------------------ 整台系統冷媒清冊（與簡化迴路分開）
PRESENCE_LABELS = {
    "present": "已確認存在（容積已確認）",
    "absent": "確認不存在",
    "unconfirmed": "是否存在尚未確認",
    "present_volume_unknown": "存在（依二手資料）但容積未確認",
}
VOLUME_BASIS_LABELS = {"confirmed": "已確認容積", "demo": "示範／探索容積", "unknown": "容積未知"}


@dataclass(frozen=True)
class RegisterComponent:
    """系統清冊的一個元件（不假設元件必然存在）。"""

    component_id: str
    name: str
    presence: str
    evidence: str
    in_operating_flow: str
    volume_basis: str
    item_ids: tuple[str, ...] = ()
    bounds_from: str = ""
    note: str = ""

    def __post_init__(self) -> None:
        """檢查分類代碼。

引發：
    ValueError：presence 或 volume_basis 不合法時。"""
        if self.presence not in PRESENCE_LABELS:
            raise ValueError(f"{self.component_id}：presence 不合法 {self.presence!r}")
        if self.volume_basis not in VOLUME_BASIS_LABELS:
            raise ValueError(f"{self.component_id}：volume_basis 不合法 {self.volume_basis!r}")
        if self.presence == "absent" and self.item_ids:
            raise ValueError(f"{self.component_id}：確認不存在的元件不得對應存量項目")


@dataclass(frozen=True)
class SystemInventory:
    """整台系統冷媒存量分類（第一階段為估算，不是充填量）。"""

    simplified_loop_kg: float
    simplified_loop_status: str
    known_subtotal_kg: float
    rows: tuple[dict[str, object], ...]
    uncounted: tuple[str, ...]
    bounded_range_kg: tuple[float, float] | None
    total_confirmable: bool
    data_gaps: tuple[str, ...]
    statement: str


def system_inventory(register: Sequence[RegisterComponent], simplified: InventoryResult,
                     bounds: dict[str, tuple[float, float]] | None = None) -> SystemInventory:
    """把簡化迴路存量對應到整台系統清冊，分出：簡化迴路條件式完整存量、實際系統已知（示範容積）小計、未計入元件、
有依據的條件式上下限、系統總量是否可確認、資料缺口。

只有全部元件存在與否已確認、且存在元件容積都已確認時，才可標示為全系統條件式完整估算。

參數：
    register: 系統清冊。
    simplified: 簡化迴路存量結果（C01-D 狀態點＋宣告元件）。
    bounds: 元件 → 有依據的存量上下限 kg（例如儲液器情境）。

回傳：
    SystemInventory。"""
    bounds = dict(bounds or {})
    lines = {line.item_id: line for line in simplified.lines}
    rows: list[dict[str, object]] = []
    known = 0.0
    uncounted: list[str] = []
    gaps: list[str] = []
    for comp in register:
        masses = [lines[i].mass_kg for i in comp.item_ids if i in lines and lines[i].counted and lines[i].mass_kg is not None]
        counted = comp.presence in ("present", "present_volume_unknown") and comp.volume_basis in ("confirmed", "demo") \
            and bool(comp.item_ids) and len(masses) == len(comp.item_ids)
        mass = sum(masses) if counted else None
        if counted:
            known += mass  # type: ignore[operator]
        elif comp.presence != "absent":
            uncounted.append(comp.name)
        if comp.presence == "unconfirmed":
            gaps.append(f"{comp.name}：是否存在未確認")
        if comp.presence != "absent" and comp.volume_basis != "confirmed":
            gaps.append(f"{comp.name}：{VOLUME_BASIS_LABELS[comp.volume_basis]}")
        rows.append({"component_id": comp.component_id, "name": comp.name, "presence": PRESENCE_LABELS[comp.presence],
                     "evidence": comp.evidence, "in_operating_flow": comp.in_operating_flow,
                     "volume_basis": VOLUME_BASIS_LABELS[comp.volume_basis], "mass_kg": mass, "counted": counted,
                     "bounds_kg": bounds.get(comp.component_id), "note": comp.note})
    unbounded = [r["name"] for r in rows if not r["counted"] and r["bounds_kg"] is None and r["presence"] != PRESENCE_LABELS["absent"]]
    bounded_range = None
    if not unbounded:
        lo = known + sum(b[0] for b in bounds.values())
        hi = known + sum(b[1] for b in bounds.values())
        bounded_range = (lo, hi)
    confirmable = all(c.presence in ("present", "absent") for c in register) and \
        all(c.volume_basis == "confirmed" for c in register if c.presence == "present")
    statement = (f"簡化迴路條件式存量 {display_number(simplified.known_subtotal_kg, '.4g')} kg（{simplified.status}）只代表宣告的簡化迴路；"
                 f"實際系統已知元件（示範容積）小計 {display_number(known, '.4g')} kg；未計入 {len(uncounted)} 項")
    statement += "；系統總存量可確認（條件式）" if confirmable else "；系統總存量無法確認（元件存在與容積資料不足），不是整台充填量"
    if bounded_range is None:
        statement += f"；{len(unbounded)} 項沒有有依據的上下限，無法給出系統總量範圍"
    return SystemInventory(simplified.known_subtotal_kg, simplified.status, known, tuple(rows), tuple(uncounted), bounded_range,
                           confirmable, tuple(gaps), statement)
