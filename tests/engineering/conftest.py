"""工程模型測試共用 fixture：真實 CoolProp 物性服務與一次完整 C01–C08 執行（session 範圍，約 1 分鐘）。"""

from __future__ import annotations

import copy

import pytest

from domain.thermodynamics.state_service import ThermodynamicStateService
from Flet_ui.engineering.composition import build_service, load_inputs, run_phase1

# 輸送性質查詢不指定 reference state；只有以這些與基準無關的性質為已知條件時才重用。
_REFERENCE_FREE = {"P", "T", "D", "Q"}


@pytest.fixture(scope="package", autouse=True)
def reused_property_queries():
    """``tests/engineering`` 內，完全相同的 CoolProp 查詢只算一次；離開此資料夾即還原，不影響其他測試。

    每個不同的查詢仍由真實 CoolProp 計算，輸入必須逐位元相同才會重用，且回傳複本；失敗的查詢不保存。
    ``CURRENT`` 取決於當下的全域基準，一律重算；重用時仍把全域基準設成該次要求，與真實查詢的副作用相同。
    """
    real_state = ThermodynamicStateService.calculate_state_si
    real_transport = ThermodynamicStateService.transport_properties_si
    states, transports = {}, {}

    def calculate_state_si(self, fluid, known_si, reference_state="DEF"):
        policy = str(getattr(reference_state, "value", reference_state)).strip().upper()
        if policy == "CURRENT":
            return real_state(self, fluid, known_si, reference_state)
        key = (fluid, tuple(map(tuple, known_si)), policy)
        if key not in states:
            states[key] = real_state(self, fluid, known_si, reference_state)
        elif self.reference_state.current(fluid) != policy:
            with self.reference_state.calculation_scope(fluid, policy):
                pass
        return dict(states[key])

    def transport_properties_si(self, fluid, known_si):
        known = tuple(map(tuple, known_si))
        if not {code for code, _value in known} <= _REFERENCE_FREE:
            return real_transport(self, fluid, known_si)
        key = (fluid, known)
        if key not in transports:
            transports[key] = real_transport(self, fluid, known_si)
        return dict(transports[key])

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ThermodynamicStateService, "calculate_state_si", calculate_state_si)
        patch.setattr(ThermodynamicStateService, "transport_properties_si", transport_properties_si)
        yield real_state, real_transport


@pytest.fixture(scope="package")
def service(reused_property_queries):
    """application service（真實 CoolProp）。"""
    return build_service()


@pytest.fixture(scope="session")
def inputs():
    """版本化範例輸入（每次取用請 deepcopy）。"""
    return load_inputs()


@pytest.fixture(scope="package")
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


class MemoryStore:
    """記憶體 JSON 文件存取（含 names）。"""

    def __init__(self):
        self.docs = {}

    def read(self, name):
        return copy.deepcopy(self.docs.get(name))

    def write(self, name, document):
        self.docs[name] = copy.deepcopy(dict(document))

    def names(self, prefix=""):
        return sorted(n for n in self.docs if n.startswith(prefix))


class ImmediateRunner:
    """同步執行器（測試用）：立即執行並回呼。"""

    def __init__(self):
        self.submitted = 0

    def submit(self, work, on_done):
        from Flet_ui.ui.calculation_runner import run_work

        self.submitted += 1
        on_done(run_work(work))


@pytest.fixture()
def make_session(service, inputs, full_run):
    """建立工作階段。``real=False``：執行函式直接回傳 full_run 的結果（不重算）；``real=True``：真實增量計算。

    ``reuse_c07=True``（搭配 ``real=True``）：C07 敏感度掃描沿用 full_run 的結果，其餘案例照常重算。C07 約占完整計算
    時間的九成；只有不檢查 C07 數值的測試可以使用（改過參數後，沿用的 C07 仍是原始輸入的數值）。
    """
    from application.engineering.session import EngineeringSession
    from application.engineering.verification import build_verification

    reference = [r for r in full_run["rows"] if r.verification_id == "V01"]

    def factory(*, real=False, reuse_c07=False, export_fn=None, figure_fn=None, figure_deps=None):
        params, cases = copy.deepcopy(inputs[0]), copy.deepcopy(inputs[1])
        calls = []

        def run(p, c, case_ids, previous, progress, cancelled):
            calls.append(tuple(case_ids))
            if not real:
                return {k: full_run["outcomes"][k] for k in case_ids}
            reused = reuse_c07 and "C07" in case_ids
            wanted = tuple(k for k in case_ids if not (reused and k == "C07"))
            outcomes = service.run_cases(p, c, wanted, previous, progress=progress, cancelled=cancelled)
            if reused and not (cancelled and cancelled()):
                outcomes["C07"] = full_run["outcomes"]["C07"]
            return outcomes

        session = EngineeringSession(params, cases, run, lambda outs, _cases: build_verification(outs, list(reference)),
                                     export_fn or (lambda *a, **k: {"run_dir": "x", "reports": {}, "figures": {}, "warnings": []}),
                                     MemoryStore(), figure_fn=figure_fn, figure_deps=figure_deps or {})
        session.run_calls = calls
        return session

    return factory
