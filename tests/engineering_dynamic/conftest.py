"""第二階段動態模型測試共用 fixture：真實 CoolProp、合併後的參數與案例檔（session 範圍）。"""

from __future__ import annotations

import copy

import pytest

from Flet_ui.engineering.dynamic_composition import (
    build_dynamic_service,
    load_case_definitions,
    load_phase2_inputs,
    phase1_reference_points,
)

BASE = {"schema_version": "dynamic-scenario/1.0", "scenario_id": "T", "duration_s": 600, "dt_s": 30, "fcu_model": "wet", "room": True,
        "internal_sensible_w": 2000, "moisture_gain_kg_s": 2.4e-4, "control": {"room_thermostat": True}}
# 沒有壓縮機、沒有 FCU 的水桶：只剩環境熱交換與泵熱（解析解用）
TANK_ONLY = {"schema_version": "dynamic-scenario/1.0", "scenario_id": "TANK", "duration_s": 3600, "dt_s": 60, "fcu_model": "dry",
             "room": False, "manual": {"compressor_on": False, "fcu_on": False, "cold_pump_hz": 0, "hot_pump_hz": 0},
             "initial": {"cold_tank_k": 278.15, "hot_tank_k": 333.15}}


@pytest.fixture(scope="session")
def inputs():
    """(合併參數, 案例檔, 第一階段案例)。"""
    return load_phase2_inputs()


@pytest.fixture(scope="session")
def services(inputs):
    """(DynamicService, 第一階段 service)。"""
    return build_dynamic_service(copy.deepcopy(inputs[0]))


@pytest.fixture(scope="session")
def dyn(services):
    """動態研究服務。"""
    return services[0]


@pytest.fixture(scope="session")
def cases(inputs):
    """D01–D12 案例定義。"""
    return load_case_definitions(inputs[1])


@pytest.fixture(scope="session")
def phase1_refs(services, inputs, cases):
    """第一階段 C05 參考運轉點。"""
    return phase1_reference_points(services[1], inputs[2], {r for c in cases for r in c.phase1_reference.values()})


@pytest.fixture(scope="session")
def base_run(dyn):
    """10 分鐘的定頻冷房基準（濕盤管＋房間）。"""
    return dyn.run(BASE)


def doc(**changes):
    """由基準情境改幾個欄位。"""
    out = copy.deepcopy(BASE)
    for key, value in changes.items():
        if key == "control":
            out["control"] = {**out["control"], **value}
        else:
            out[key] = value
    return out
