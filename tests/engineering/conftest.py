"""工程模型測試共用 fixture：真實 CoolProp 物性服務與一次完整 C01–C08 執行（session 範圍，約 1 分鐘）。"""

from __future__ import annotations

import copy

import pytest

from Flet_ui.engineering.composition import build_service, load_inputs, run_phase1


@pytest.fixture(scope="session")
def service():
    """application service（真實 CoolProp）。"""
    return build_service()


@pytest.fixture(scope="session")
def inputs():
    """版本化範例輸入（每次取用請 deepcopy）。"""
    return load_inputs()


@pytest.fixture(scope="session")
def full_run(service, inputs):
    """完整執行一次 C01–C08 與驗證矩陣。"""
    params, cases = copy.deepcopy(inputs[0]), copy.deepcopy(inputs[1])
    _svc, outcomes, rows, registry = run_phase1(params, cases, service=service)
    return {"params": params, "cases": cases, "outcomes": outcomes, "rows": rows, "registry": registry}


@pytest.fixture()
def props(service):
    """附 trace 的物性服務。"""
    from domain.engineering.properties import TracedPropertyProvider
    from domain.engineering.trace import CalculationTrace

    trace = CalculationTrace("T")
    return TracedPropertyProvider(service.state_service, trace), trace
