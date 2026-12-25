"""冷媒存量頁的輸入、計算組合與顯示文字。

三種數量分開列，不相加也不互相校正：管路模型存量、原廠追加量、整機假設存量。
輸入以使用者打的文字保存；解析在每次顯示時進行，沒有另外的草稿，因此不會有「畫面與存檔不同」的狀態。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from domain.engineering.charge import InventoryResult
from domain.engineering.piping_design.common import LIQUID_ROLE, SUCTION_ROLE
from domain.engineering.piping_design.oem_rules import (
    CUSTOM_BRAND, OEM_RULES, RULES_VERSION, OemAssessment, OemRule, assess, rule_by_key,
)
from domain.engineering.piping_design.pipe_inventory import LineInventory, component_inventory
from domain.engineering.piping_design.study import StudyResult
from domain.units import engineering_units as eu

from .plain import plain_number
from .presentation import Fmt, size_label

FIXED_NOTE = "原廠追加量不是該段管子裝的冷媒量。現場充填依原廠安裝手冊。"
UNKNOWN = "未知"
PENDING = "待核對"
VOLUME_FIELDS = (("outdoor", "室外熱交換器"), ("indoor", "室內熱交換器"), ("receiver", "儲液器"), ("compressor", "壓縮機與積液器"))
CUSTOM_FIELDS = (("max_length_m", "最長管長", "m"), ("max_height_m", "最大高差", "m"), ("min_length_m", "最短管長", "m"),
                 ("chargeless_m", "免追加長度", "m"), ("extra_g_per_m", "每公尺追加量", "g/m"))
CUSTOM_KEY = CUSTOM_BRAND
MAX_NUMBER = 100_000
"""單格輸入上限；遠大於任何實機，只為避免乘積溢位成無限大。"""
BRANDS = (*dict.fromkeys(rule.brand for rule in OEM_RULES), CUSTOM_BRAND)
_VOLUME_KEYS = frozenset(key for key, _name in VOLUME_FIELDS)
_CUSTOM_KEYS = frozenset(key for key, _name, _unit in CUSTOM_FIELDS)


@dataclass(frozen=True)
class ChargeInputs:
    """冷媒存量頁的輸入；不影響循環計算，因此不使結果過期。"""

    rule_key: str = ""
    """內建型號的識別字、``CUSTOM_KEY``，或空字串（未選）。"""
    custom: Mapping[str, str] = field(default_factory=dict)
    volumes_l: Mapping[str, str] = field(default_factory=dict)

    def with_value(self, group: str, key: str, text: str) -> ChargeInputs:
        """改一格文字；空白視為沒填。"""
        values = {**getattr(self, group), key: text}
        return replace(self, **{group: {k: v for k, v in values.items() if v.strip()}})

    def to_dict(self) -> dict[str, Any]:
        """可存檔內容；完全沒填時為空字典。"""
        values = {"rule": self.rule_key, "custom": dict(self.custom), "volumes_l": dict(self.volumes_l)}
        return {key: value for key, value in values.items() if value}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ChargeInputs:
        """讀回存檔內容。

引發：
    ValueError：欄位或型號不認得時。"""
        if not isinstance(data, Mapping):
            raise ValueError("冷媒存量輸入格式不符")
        rule, custom, volumes = data.get("rule", ""), data.get("custom", {}), data.get("volumes_l", {})
        if rule not in ("", CUSTOM_KEY) and (not isinstance(rule, str) or rule_by_key(rule) is None):
            raise ValueError(f"沒有這個原廠型號：{rule}")
        for values, keys in ((custom, _CUSTOM_KEYS), (volumes, _VOLUME_KEYS)):
            if not isinstance(values, Mapping) or not set(values) <= keys or not all(isinstance(v, str) for v in values.values()):
                raise ValueError("冷媒存量輸入格式不符")
        loaded = cls(rule, dict(custom), dict(volumes))
        if errors := loaded.errors():
            raise ValueError("冷媒存量數值無效：" + "、".join(errors))
        return loaded

    def errors(self) -> dict[str, str]:
        """逐欄錯誤；空白不是錯誤。選內建型號時，隱藏的自行輸入欄不檢查。"""
        out = {}
        custom = self.custom if self.rule_key == CUSTOM_KEY else {}
        for key, text in (*custom.items(), *self.volumes_l.items()):
            try:
                _number(text)
            except ValueError as error:
                out[key] = str(error)
        return out


def _number(text: str | None) -> float | None:
    if text is None or not text.strip():
        return None
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value < 0:
        raise ValueError("請輸入 0 以上的數值")
    if value > MAX_NUMBER:
        raise ValueError(f"數值過大，上限 {MAX_NUMBER}")
    return value


def mass_text(kilograms: float, fmt: Fmt) -> str:
    """質量顯示：SI 為 g，滿 1 kg 用 kg；IP 為 oz。"""
    if fmt.ip:
        return f"{kilograms / eu.KG_PER_LB * 16:.1f} oz"
    return f"{kilograms:.2f} kg" if kilograms >= 1 else f"{kilograms * 1000:.0f} g"


def range_text(line: LineInventory | None, fmt: Fmt) -> str:
    """存量範圍；無效管路為「未知」，不是 0。"""
    if line is None:
        return UNKNOWN
    low, high = mass_text(line.low_kg, fmt), mass_text(line.high_kg, fmt)
    return low if low == high else f"{low}～{high}"


def _total(thin: LineInventory | None, thick: LineInventory | None) -> LineInventory | None:
    if thin is None or thick is None:
        return None
    return LineInventory(thin.volume_m3 + thick.volume_m3, thin.low_kg + thick.low_kg, thin.high_kg + thick.high_kg)


def pipe_inventories(result: StudyResult, liquid_id: str, gas_id: str) -> list[tuple[str, tuple[LineInventory | None, ...]]]:
    """(模式, (細管, 粗管, 兩管合計))；冷專只有冷房。"""
    inventory = result.inventory
    cooling = inventory.cooling.get((LIQUID_ROLE, liquid_id)), inventory.cooling.get((SUCTION_ROLE, gas_id))
    out = [("冷房", (*cooling, _total(*cooling)))]
    if result.heating is not None:
        warm = inventory.heating.get((liquid_id, gas_id), (None, None))
        out.append(("暖房", (*warm, _total(*warm))))
    return out


def pipe_rows(result: StudyResult, liquid_id: str, gas_id: str, fmt: Fmt) -> list[list[str]]:
    """管路模型存量表的列。"""
    return [[mode, *(range_text(line, fmt) for line in lines)] for mode, lines in pipe_inventories(result, liquid_id, gas_id)]


# ----- 原廠規則 -----
def rules_of(brand: str) -> tuple[OemRule, ...]:
    """某品牌的內建型號。"""
    return tuple(rule for rule in OEM_RULES if rule.brand == brand)


def selected_rule(inputs: ChargeInputs, result: StudyResult, liquid_id: str, gas_id: str) -> OemRule | None:
    """目前選的規則；自行輸入時管徑與冷媒以目前研究為準，不核對。

引發：
    ValueError：自行輸入的數值無效時。"""
    if inputs.rule_key != CUSTOM_KEY:
        return rule_by_key(inputs.rule_key)
    values = {key: _number(inputs.custom.get(key)) for key, _name, _unit in CUSTOM_FIELDS}
    return OemRule(CUSTOM_BRAND, "依手邊說明書", result.conditions.fluid, liquid_id, gas_id, source="使用者輸入", **values)


@dataclass(frozen=True)
class OemReport:
    """某型號的核對結果與顯示列。"""

    rule: OemRule
    assessment: OemAssessment
    facts: tuple[tuple[str, str], ...]
    status: tuple[str, str]
    """(ok／w／er, 說明)。"""


def oem_report(inputs: ChargeInputs, result: StudyResult, liquid_id: str, gas_id: str, fmt: Fmt) -> OemReport | None:
    """核對目前配管；沒選型號時為 None。

引發：
    ValueError：自行輸入的數值無效時。"""
    rule = selected_rule(inputs, result, liquid_id, gas_id)
    if rule is None:
        return None
    c = result.conditions
    found = assess(rule, length_m=c.total_length_m, net_height_m=c.net_height_m, fluid=c.fluid, liquid_size_id=liquid_id, gas_size_id=gas_id)

    def length(value: float | None) -> str:
        return PENDING if value is None else fmt.length(value)

    pipes = "／".join(PENDING if size is None else size_label(size) for size in (rule.liquid_size_id, rule.gas_size_id))
    facts = (
        ("冷媒", rule.refrigerant or "依室外機銘牌"), ("細管／粗管", pipes), ("最長管長", length(rule.max_length_m)),
        ("最大高差", length(rule.max_height_m)), *((("最短管長", length(rule.min_length_m)),) if rule.min_length_m is not None else ()),
        ("免追加長度", length(rule.chargeless_m)), ("每公尺追加", PENDING if rule.extra_g_per_m is None else f"{plain_number(rule.extra_g_per_m)} g/m"),
        ("出處", "，".join(filter(None, (rule.source, rule.page)))))
    if found.violations:
        status = "er", "超出原廠規定，不提供追加量：" + "；".join(found.violations) + "。"
    elif found.extra_charge_g is None:
        status = "w", "原廠文件沒有完整的追加資料，不提供追加量。待核對：" + "、".join(found.pending) + "。"
    else:
        amount = mass_text(found.extra_charge_g / 1000, fmt) if found.extra_charge_g else "0"
        text = (f"原廠追加量 {amount}：超出免追加長度 {fmt.length(found.excess_length_m)}，每公尺 {plain_number(rule.extra_g_per_m)} g。"
                if found.excess_length_m else f"管長 {fmt.length(c.total_length_m)} 在免追加長度內，不需追加。")
        status = ("w" if found.pending else "ok"), text + (f"仍待核對：{'、'.join(found.pending)}。" if found.pending else "")
    return OemReport(rule, found, facts, status)


# ----- 整機假設存量 -----
def component_results(inputs: ChargeInputs, result: StudyResult) -> dict[str, InventoryResult]:
    """各工況的整機假設存量；一個容積都沒填時為空。

引發：
    ValueError：容積數值無效時。"""
    volumes = {key: _number(inputs.volumes_l.get(key)) for key, _name in VOLUME_FIELDS}
    if all(value is None for value in volumes.values()):
        return {}
    out = {"冷房": component_inventory(volumes, result.inventory.cooling_coils, True)}
    if result.inventory.heating_coils is not None:
        out["暖房"] = component_inventory(volumes, result.inventory.heating_coils, False)
    return out


def component_rows(results: Mapping[str, InventoryResult], fmt: Fmt) -> list[list[str]]:
    """元件列與小計；沒填的元件是「未知」。"""
    columns = list(results.values())
    rows = [[lines[0].component, *(UNKNOWN if line.mass_kg is None else mass_text(line.mass_kg, fmt) for line in lines)]
            for lines in zip(*(r.lines for r in columns), strict=True)]
    label = "四項合計（假設值）" if all(r.status == "complete" for r in columns) else "已知小計（不是整機總量）"
    return [*rows, [label, *(mass_text(r.known_subtotal_kg, fmt) for r in columns)]]


def charge_document(inputs: ChargeInputs, result: StudyResult, liquid_id: str, gas_id: str) -> dict[str, Any]:
    """匯出用的存量資料（SI）；三種數量各自一節。"""
    def line(value: LineInventory | None) -> dict[str, float] | None:
        return None if value is None else {"volume_m3": value.volume_m3, "low_kg": value.low_kg, "high_kg": value.high_kg}

    names = {"冷房": "cooling", "暖房": "heating"}
    report = oem_report(inputs, result, liquid_id, gas_id, Fmt())
    return {
        "note": FIXED_NOTE,
        "pipe_model": {names[mode]: dict(zip(("thin", "gas", "both"), map(line, lines), strict=True))
                       for mode, lines in pipe_inventories(result, liquid_id, gas_id)},
        "oem": None if report is None else {
            "rules_version": RULES_VERSION, "brand": report.rule.brand, "model": report.rule.model, "source": report.rule.source,
            "page": report.rule.page, "url": report.rule.url, "violations": list(report.assessment.violations),
            "pending": list(report.assessment.pending), "notes": list(report.assessment.notes),
            "excess_length_m": report.assessment.excess_length_m, "extra_charge_g": report.assessment.extra_charge_g},
        "assumed_components": {names[mode]: {"status": r.status, "known_subtotal_kg": r.known_subtotal_kg,
                                             "components": {x.item_id: x.mass_kg for x in r.lines}}
                               for mode, r in component_results(inputs, result).items()},
    }


__all__ = ["BRANDS", "CUSTOM_FIELDS", "CUSTOM_KEY", "FIXED_NOTE", "VOLUME_FIELDS", "ChargeInputs", "charge_document",
           "component_results", "component_rows", "oem_report", "pipe_rows", "rules_of"]
