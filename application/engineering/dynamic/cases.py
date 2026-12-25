"""第二階段研究案例 D01–D12 的定義檔讀取：把案例檔展開成一個個情境文件。

案例檔（``dynamic-cases/1.0``）只有資料：全域預設、每個案例的共同設定、變體、單參數掃描與不適用項目。
變體文件 = 預設 ← 案例共同設定 ← 變體設定（``control``、``overrides``、``initial``、``manual`` 逐欄合併，其餘整個取代）。
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .build import ScenarioError

CASES_SCHEMA_VERSION = "dynamic-cases/1.0"
CASE_IDS = tuple(f"D{i:02d}" for i in range(1, 13))
_MERGED = ("control", "overrides", "initial", "manual")
_META = ("variant_id", "label", "phase1_reference", "exploratory")


@dataclass(frozen=True)
class SweepDef:
    """單參數掃描定義。``values``：``bounds``（參數登錄的上下限）、``relative``（現值 × factors）或數值清單。"""

    target: str
    values: Any
    factors: tuple[float, ...] = ()
    basis: str = ""


@dataclass(frozen=True)
class CaseDef:
    """一個研究案例。"""

    case_id: str
    title: str
    purpose: str
    kind: str
    baseline: str | None
    variants: tuple[dict[str, Any], ...]  # 已展開的情境文件
    labels: dict[str, str]
    phase1_reference: dict[str, str]
    exploratory: frozenset[str]
    sweeps: tuple[SweepDef, ...]
    not_applicable: tuple[dict[str, str], ...]

    @property
    def variant_ids(self) -> tuple[str, ...]:
        """本案例自己的變體 ID（不含基準）。"""
        return tuple(v["scenario_id"] for v in self.variants)


def merge_doc(*layers: Mapping[str, Any]) -> dict[str, Any]:
    """由左到右合併情境設定。"""
    out: dict[str, Any] = {}
    for layer in layers:
        for key, value in layer.items():
            if key in _MERGED and isinstance(value, Mapping) and isinstance(out.get(key), Mapping):
                out[key] = {**out[key], **value}
            else:
                out[key] = copy.deepcopy(value)
    return out


def load_cases(document: Mapping[str, Any]) -> list[CaseDef]:
    """讀取案例檔。

引發：
    ScenarioError：schema 不符、案例或變體 ID 重複、基準不存在時。"""
    if document.get("schema_version") != CASES_SCHEMA_VERSION:
        raise ScenarioError(f"不支援的案例檔 schema：{document.get('schema_version')!r}")
    defaults = document.get("defaults", {})
    cases: list[CaseDef] = []
    seen: set[str] = set()
    for item in document["cases"]:
        variants, labels, refs, explore = [], {}, {}, set()
        for raw in item.get("variants", []):
            vid = raw["variant_id"]
            if vid in seen:
                raise ScenarioError(f"變體 ID 重複：{vid}")
            seen.add(vid)
            body = {k: v for k, v in raw.items() if k not in _META}
            doc = merge_doc(defaults, item.get("common", {}), body)
            doc.update({"scenario_id": vid, "title": raw.get("label", vid), "purpose": item.get("purpose", "")})
            variants.append(doc)
            labels[vid] = raw.get("label", vid)
            if raw.get("phase1_reference"):
                refs[vid] = raw["phase1_reference"]
            if raw.get("exploratory"):
                explore.add(vid)
        sweeps = tuple(SweepDef(s["target"], s["values"], tuple(s.get("factors", ())), s.get("basis", "")) for s in item.get("sweeps", []))
        cases.append(CaseDef(item["case_id"], item["title"], item.get("purpose", ""), item.get("kind", "study"), item.get("baseline"),
                             tuple(variants), labels, refs, frozenset(explore), sweeps, tuple(item.get("not_applicable", []))))
    ids = [c.case_id for c in cases]
    if len(set(ids)) != len(ids):
        raise ScenarioError("案例 ID 重複")
    for c in cases:
        if c.baseline is not None and c.baseline not in seen:
            raise ScenarioError(f"{c.case_id} 的基準 {c.baseline} 不存在")
    return cases


def find_variant(cases: list[CaseDef], variant_id: str) -> dict[str, Any]:
    """依 ID 取情境文件。"""
    for c in cases:
        for doc in c.variants:
            if doc["scenario_id"] == variant_id:
                return copy.deepcopy(doc)
    raise ScenarioError(f"找不到情境 {variant_id}")
