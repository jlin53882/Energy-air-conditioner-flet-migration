"""參數 registry、案例文件驗證、輸入指紋與綁定。"""

from __future__ import annotations

import copy
import math

import pytest

from application.engineering.cases import Bindings, CaseDocument, CaseValidationError, fingerprint, load_registry
from domain.engineering.parameters import (
    CaseKind,
    MissingParameterError,
    Parameter,
    ParameterRangeError,
    ParameterRegistry,
    SourceType,
)


def _param(**kw):
    base = dict(parameter_id="P.T", name="測試", symbol="x", si_value=1.0, si_unit="1", source_type=SourceType.ASSUMPTION,
                source_locator="測試")
    base.update(kw)
    return Parameter(**base)


def test_unknown_parameter_is_none_and_required_access_raises():
    reg = ParameterRegistry(CaseKind.THEORETICAL_DEMO, {"P.U": _param(parameter_id="P.U", si_value=None, source_type=SourceType.UNKNOWN)})
    assert reg.optional("P.U") is None and reg.unknown_ids() == ["P.U"]
    with pytest.raises(MissingParameterError):
        reg.value("P.U")


@pytest.mark.parametrize("kw, exc", [
    ({"si_value": math.nan}, ValueError),
    ({"si_value": 1.0, "source_type": SourceType.UNKNOWN}, ValueError),
    ({"lower": 0.0}, ValueError),
    ({"lower": 2.0, "bounds_basis": "測試"}, ParameterRangeError),
])
def test_invalid_parameters_rejected(kw, exc):
    with pytest.raises(exc):
        _param(**kw)


def test_with_value_never_upgrades_assumption_and_keeps_original_in_locator():
    reg = ParameterRegistry(CaseKind.THEORETICAL_DEMO, {"P.T": _param(source_type=SourceType.MANUFACTURER)})
    changed = reg.with_value("P.T", 2.0, reason="掃描")
    p = changed.get("P.T")
    assert p.si_value == 2.0 and p.source_type is SourceType.ASSUMPTION and "原值 1.0" in p.source_locator
    assert reg.get("P.T").si_value == 1.0  # 原 registry 不變


def test_global_parameters_document_loads_and_lists_known_gaps(inputs):
    reg = ParameterRegistry.from_dict(inputs[0])
    assert {"P.CMP.SHELL_VOLUME", "P.PUMP.PF", "P.FCU.FAN_POWER"} <= set(reg.unknown_ids())


def test_all_cases_validate_and_require_explicit_reference_state(inputs):
    params, cases = inputs
    for payload in cases.values():
        CaseDocument.from_dict(payload)
    bad = copy.deepcopy(cases["C01"])
    del bad["settings"]["reference_state"]
    with pytest.raises(CaseValidationError):
        CaseDocument.from_dict(bad)
    bad = copy.deepcopy(cases["C01"])
    bad["unexpected"] = 1
    with pytest.raises(CaseValidationError):
        CaseDocument.from_dict(bad)
    bad = copy.deepcopy(cases["C01"])
    bad["schema_version"] = "engineering-case/0.1"
    with pytest.raises(CaseValidationError):
        CaseDocument.from_dict(bad)


def test_case_parameters_cannot_override_global_ids(inputs):
    params, cases = inputs
    case = copy.deepcopy(cases["C02"])
    case["parameters"] = case.get("parameters", []) + [copy.deepcopy(params["parameters"][0])]
    with pytest.raises(ValueError):
        load_registry(params, CaseDocument.from_dict(case))


def test_binding_to_unregistered_parameter_rejected(inputs):
    params, cases = inputs
    reg = load_registry(params, CaseDocument.from_dict(cases["C01"]))
    with pytest.raises(CaseValidationError):
        Bindings(reg, {"x": "P.DOES.NOT.EXIST"})


def test_fingerprint_changes_with_any_input_change(inputs):
    params, cases = inputs
    base = fingerprint(params, cases["C01"])
    changed = copy.deepcopy(params)
    changed["parameters"][0]["si_value"] = changed["parameters"][0]["si_value"] + 1e-9
    assert fingerprint(changed, cases["C01"]) != base
    assert fingerprint(copy.deepcopy(params), copy.deepcopy(cases["C01"])) == base
