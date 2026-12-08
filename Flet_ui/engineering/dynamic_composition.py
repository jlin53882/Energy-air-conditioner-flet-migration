"""第二階段動態研究的組合根：參數合併、案例檔、服務與第一階段參考運轉點。

``scripts/run_engineering_phase2.py`` 與 Flet 動態研究頁共用，確保兩個入口的計算完全相同。
第一階段的輸入檔只讀取、不修改（顯式匯入的參數快照）。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from application.engineering.cases import CaseDocument, load_registry
from application.engineering.dynamic.build import merge_parameters
from application.engineering.dynamic.cases import CaseDef, load_cases
from application.engineering.dynamic.service import DynamicService
from application.engineering.runner import EngineeringPhase1Service
from domain.engineering.trace import CalculationTrace

from .composition import REPO_ROOT, build_service, load_inputs

PHASE2_DIR = REPO_ROOT / "examples" / "engineering_phase2"


def load_phase2_inputs(directory: Path = PHASE2_DIR) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """讀取輸入。

回傳：
    (合併後的參數文件, 案例檔, 第一階段案例文件)。合併後的參數 = 第一階段參數快照＋第二階段新增參數。"""
    phase1_params, phase1_cases = load_inputs()
    phase2 = json.loads((directory / "parameters.json").read_text(encoding="utf-8"))
    cases = json.loads((directory / "scenarios.json").read_text(encoding="utf-8"))
    return merge_parameters(phase1_params, phase2), cases, phase1_cases


def build_dynamic_service(parameters: dict[str, Any], phase1: EngineeringPhase1Service | None = None) -> tuple[DynamicService, EngineeringPhase1Service]:
    """建立動態研究服務（與第一階段共用同一個熱力狀態服務）。"""
    phase1 = phase1 or build_service()
    return DynamicService(phase1.state_service, parameters), phase1


def phase1_reference_points(phase1: EngineeringPhase1Service, phase1_cases: dict[str, Any], variant_ids: set[str]) -> dict[str, dict[str, Any]]:
    """以第一階段模型實際求出參考運轉點（C05 的變體），供 D01 一致性比對。

回傳：
    變體 ID → 第一階段運轉點數值（SI）。"""
    params, _cases = load_inputs()
    case = CaseDocument.from_dict(copy.deepcopy(phase1_cases["C05"]))
    registry = load_registry(params, case)
    out: dict[str, dict[str, Any]] = {}
    for variant in case.payload["variants"]:
        if variant["variant_id"] in variant_ids:
            result = phase1.operating_point(phase1.system_spec(case, registry, variant, CalculationTrace("REF")))
            out[variant["variant_id"]] = dict(result.values)
    return out


def load_case_definitions(document: dict[str, Any]) -> list[CaseDef]:
    """展開案例檔。"""
    return load_cases(document)
