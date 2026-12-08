"""第一階段追加規格：COP／模型狀態解讀（§7.1）、修改前後比較（§7.2）、術語完整性（§7.3）。"""

from __future__ import annotations

import copy

import pytest

from application.engineering import comparison as CMP
from application.engineering import glossary as G
from application.engineering import interpretation as I
from application.engineering.runner import to_jsonable


@pytest.fixture(scope="module")
def results(full_run):
    return {cid: to_jsonable(o.results) for cid, o in full_run["outcomes"].items()}


def _cop(item, boundary):
    return next(c for c in item["result"]["cops"] if c["boundary"] == boundary)


# ------------------------------------------------------------------ §7.1 COP 與模型狀態解讀
def test_water_cooled_unit_cop_relation_only_when_it_holds(results):
    item = results["C05"]["C05-WQ"]
    it = I.interpret_cop("C05-WQ", item)
    unit, cyc = _cop(item, "主機"), _cop(item, "循環")
    eta_em = item["spec"]["compressor"]["eta_em"]
    assert unit["status"] == "complete"
    assert unit["value"] == pytest.approx(cyc["value"] * eta_em, rel=1e-9)
    assert any("主機 COP = 循環 COP × η_em" in r for r in it.relations)


def test_air_cooled_unit_cop_with_unknown_fan_is_partial_and_no_eta_relation(results):
    item = results["C05"]["C05-AQ"]
    it = I.interpret_cop("C05-AQ", item)
    unit = _cop(item, "主機")
    assert unit["status"] == "partial" and unit["value"] is not None
    assert "部分邊界" in it.summary and "P_fan,out" in it.summary and "若這些功率為正值" in it.summary
    assert not any("主機 COP = 循環 COP × η_em" in r for r in it.relations)
    assert any("不能直接用「循環 COP × η_em」" in r for r in it.relations)


def test_fan_included_makes_unit_cop_complete(results):
    item = copy.deepcopy(results["C05"]["C05-AQ"])
    unit = _cop(item, "主機")
    for t in unit["terms"]:
        if t["value_w"] is None:
            t["value_w"] = 300.0
    unit["missing"], unit["status"] = [], "complete"
    it = I.interpret_cop("C05-AQ", item)
    assert "都有數值" in it.summary and "部分邊界" not in it.summary
    assert any("不能直接用「循環 COP × η_em」" in r for r in it.relations)  # 分母另含風機，仍不能直接換算


def test_partial_cop_higher_only_conditionally(results):
    lines = I.cop_boundary_lines(_cop(results["C05"]["C05-WQ"], "系統"))
    text = " ".join(lines)
    assert "在分子與運轉條件相同、且未計入的功率為正值時" in text
    assert "一定較高" not in text


def test_dual_cop_not_applicable_for_air_cooled(results):
    dual = _cop(results["C05"]["C05-AQ"], "雙效")
    assert dual["status"] == "undefined" and dual["value"] is None
    assert any("雙效 COP 無法定義" in x for x in I.cop_boundary_lines(dual))


def test_dry_coil_proxy_numerator_gives_no_bias_direction(results):
    for v in ("C05-WQ", "C05-WS"):
        item = results["C05"][v]
        if item["result"].get("applicability") != "outside":
            continue
        for b in ("系統", "雙效"):
            c = _cop(item, b)
            if c["status"] == "undefined":
                continue
            assert c["proxy_numerator"] is True
            text = " ".join(I.cop_boundary_lines(c))
            assert "無法推斷" in text and "偏高或偏低" in text


@pytest.mark.parametrize("run_state", ["not_run", "running", "cancelled", "failed", "done"])
def test_model_status_run_states(run_state):
    rows = dict(I.model_status({"C01": {"validity": "not_run"}, "C02": {"validity": "valid", "status": "success"}}, 0,
                               run_state=run_state, progress_case="C02"))
    assert set(rows) >= {"計算狀態", "結果有效性", "數值求解", "工程適用性", "資料完整性", "人工驗證", "實機驗證"}
    assert "有效結果 1/2" in rows["結果有效性"] and "C01" in rows["結果有效性"]  # 未執行不算成功
    assert I.RUN_STATE_LABELS[run_state].split("：")[0] in rows["計算狀態"] or run_state == "done"


def test_model_status_separates_stale_failed_outside_partial():
    rows = dict(I.model_status({
        "C01": {"validity": "stale", "status": "success"},
        "C04": {"validity": "valid", "status": "partial"},
        "C05": {"validity": "valid", "status": "partial", "applicability_outside": True, "solver_failed": False},
        "C06": {"validity": "valid", "status": "failed", "solver_failed": True},
    }, 0, run_state="done"))
    assert "C01" in rows["結果有效性"] and "需重新計算" in rows["結果有效性"]
    assert "C06" in rows["數值求解"]
    assert "C05" in rows["工程適用性"]
    assert "C04" in rows["資料完整性"]
    assert "尚待人工核對" in rows["人工驗證"] and "尚待實機驗證" in rows["實機驗證"]


def test_all_valid_does_not_claim_physical_validation():
    rows = dict(I.model_status({f"C0{i}": {"validity": "valid", "status": "success"} for i in range(1, 9)}, 0, run_state="done"))
    assert "有效結果 8/8" in rows["結果有效性"] and "不代表已通過完整工程物理驗收" in rows["結果有效性"]


# ------------------------------------------------------------------ §7.2 比較核心
def test_delta_rules():
    assert CMP.delta(0.0, 5.0) == (5.0, None, "基準值為 0，相對變化不適用")
    d, rel, note = CMP.delta(300.0, 302.0, temperature=True)
    assert d == pytest.approx(2.0) and rel is None and "溫差" in note
    assert CMP.delta(None, 1.0)[0] is None and CMP.delta(float("nan"), 1.0)[1] is None
    d, rel, _ = CMP.delta(2.0, 2.5)
    assert rel == pytest.approx(25.0)


def _baseline(results, registry_params, **kw):
    args = dict(case_key="k", workspace_id="w", model_version="m/1", input_fingerprint="f", case_fingerprints={},
                case_status={}, parameters=registry_params, results=results)
    args.update(kw)
    return CMP.make_baseline("manual", **args)


def _params(session):
    return session.all_parameters()


def test_baseline_is_immutable_snapshot(make_session, results):
    s = make_session()
    base = _baseline(results, _params(s))
    before = copy.deepcopy(base.metrics)
    results_copy = copy.deepcopy(results)
    results_copy["C05"]["C05-WQ"]["result"]["values"]["Q_e_cycle_w"] = 1.0
    assert base.metrics == before
    assert CMP.Baseline.from_dict(base.to_dict(), "w").metrics == base.metrics


def _compare(base, results, params, **kw):
    validity = {c: "valid" for c in results}
    args = dict(current_params={p["parameter_id"]: p for p in params}, current_metrics=CMP.extract_metrics(results),
                validity=validity, model_version="m/1", case_key="k")
    args.update(kw)
    return CMP.compare(base, **args)


def test_compare_blocks_other_case_and_model_version(make_session, results):
    s = make_session()
    base = _baseline(results, _params(s))
    assert _compare(base, results, _params(s), case_key="other").status == "blocked"
    assert _compare(base, results, _params(s), model_version="m/2").status == "blocked"
    assert CMP.compare(None, current_params={}, current_metrics={}, validity={}, model_version="m", case_key="k").status == "no_baseline"


def test_compare_identical_is_ready_without_changes(make_session, results):
    s = make_session()
    cmp = _compare(_baseline(results, _params(s)), results, _params(s))
    assert cmp.status == "ready" and cmp.parameters == []
    assert all(r["abs"] in (None, 0.0) for r in cmp.results)


def _mutated(results, fn):
    r = copy.deepcopy(results)
    fn(r)
    return r


def test_cop_boundary_change_blocks_cop_comparison(make_session, results):
    s = make_session()
    base = _baseline(results, _params(s))

    def change(r):
        c = _cop(r["C05"]["C05-AQ"], "主機")
        c["status"], c["missing"] = "complete", []
    cmp = _compare(base, _mutated(results, change), _params(s))
    row = next(x for x in cmp.results if x["key"] == "C05-AQ:cop:主機")
    assert row["level"] == "blocked" and "部分與完整" in row["reason"]


def test_solver_failure_blocks_comparison(make_session, results):
    s = make_session()
    base = _baseline(results, _params(s))
    cmp = _compare(base, _mutated(results, lambda r: r["C05"]["C05-WQ"]["result"].__setitem__("success", False)), _params(s))
    rows = [x for x in cmp.results if x["key"].startswith("C05-WQ:")]
    assert rows and all(x["level"] in ("blocked", "missing") for x in rows)


def test_applicability_flip_limits_comparison(make_session, results):
    s = make_session()
    base = _baseline(results, _params(s))
    cmp = _compare(base, _mutated(results, lambda r: r["C05"]["C05-WQ"]["result"].__setitem__("applicability", "valid")), _params(s))
    row = next(x for x in cmp.results if x["key"] == "C05-WQ:Q_e_cycle_w")
    assert row["level"] == "limited"


def test_both_exploratory_is_conditional_and_increase_not_called_improvement(make_session, results):
    s = make_session()
    base = _baseline(results, _params(s))

    def bump(r):
        r["C05"]["C05-WQ"]["result"]["values"]["Q_e_cycle_w"] *= 1.05
    cmp = _compare(base, _mutated(results, bump), _params(s))
    row = next(x for x in cmp.results if x["key"] == "C05-WQ:Q_e_cycle_w")
    assert row["level"] == "conditional" and row["rel_pct"] == pytest.approx(5.0)
    text = " ".join(" ".join([i.summary, *i.meaning]) for i in cmp.interpretations)
    assert "改善" not in text.replace("不代表改善", "").replace("不等於改善", "").replace("不能稱為改善", "")


def test_partial_charge_scope_change_is_limited(make_session, results):
    s = make_session()
    base = _baseline(results, _params(s))

    def scope(r):
        r["C04"]["system_inventory"]["uncounted"] = r["C04"]["system_inventory"]["uncounted"][:-1]
    cmp = _compare(base, _mutated(results, scope), _params(s))
    rows = [x for x in cmp.results if x["case"] == "C04" and x["level"] not in ("missing",)]
    assert rows and any(x["level"] == "limited" for x in rows)


def test_pipe_change_never_attributed_to_cop(make_session, results):
    s = make_session()
    params = _params(s)
    base = _baseline(results, params)
    pid = next(p["parameter_id"] for p in params if p["parameter_id"].startswith("C03.") and p["parameter_id"].endswith(".D"))
    cur = [dict(p, si_value=(p["si_value"] * 1.2 if p["parameter_id"] == pid else p["si_value"])) for p in params]
    cmp = _compare(base, results, cur)
    assert [p["parameter_id"] for p in cmp.parameters] == [pid]
    text = " ".join(" ".join([i.summary, *i.meaning, *i.issues, *i.unconfirmed]) for i in cmp.interpretations)
    assert "COP 不會因此改變" in text


def test_multiple_parameter_change_has_no_single_attribution(make_session, results):
    s = make_session()
    params = _params(s)
    base = _baseline(results, params)
    ids = {"P.EVAP.UA", "P.COND.UA"}
    cur = [dict(p, si_value=p["si_value"] * 1.1) if p["parameter_id"] in ids else p for p in params]
    cmp = _compare(base, results, cur)
    assert {p["parameter_id"] for p in cmp.parameters} == ids
    text = " ".join(" ".join([i.summary, *i.meaning, *i.unconfirmed, *i.next_steps]) for i in cmp.interpretations)
    assert "單參數" in text


# ------------------------------------------------------------------ §7.2 工作階段：自動／手動基準、存讀檔、切換案例
def test_auto_baseline_kept_across_consecutive_edits(make_session):
    s = make_session()
    s.run()
    s.set_parameter("P.EVAP.UA", 1700.0, "第一次")
    first = s.baseline_auto
    assert first is not None
    s.set_parameter("P.EVAP.UA", 1750.0, "第二次")
    assert s.baseline_auto is first  # 尚未重算：沿用同一基準
    cmp = s.comparison()
    assert cmp.status == "pending" and [p["parameter_id"] for p in cmp.parameters] == ["P.EVAP.UA"]
    assert cmp.parameters[0]["after"] == pytest.approx(1750.0)


def test_auto_baseline_not_created_without_valid_results(make_session):
    s = make_session()
    s.set_parameter("P.EVAP.UA", 1700.0, "尚未計算")
    assert s.baseline_auto is None and s.comparison().status == "no_baseline"
    with pytest.raises(ValueError):
        s.set_manual_baseline()


def test_manual_baseline_set_reset_clear(make_session):
    s = make_session()
    s.run()
    b1 = s.set_manual_baseline()
    assert s.active_baseline is b1 and b1.kind == "manual"
    b2 = s.set_manual_baseline()
    assert s.active_baseline is b2 and b2.baseline_id != b1.baseline_id
    s.set_parameter("P.EVAP.UA", 1700.0, "研究")
    assert s.active_baseline is b2  # 手動基準優先
    s.clear_baseline("manual")
    assert s.active_baseline is s.baseline_auto
    s.clear_baseline("all")
    assert s.active_baseline is None


def test_comparison_does_not_recompute_and_is_memoised(make_session):
    s = make_session()
    s.run()
    s.set_manual_baseline()
    calls = len(s.run_calls)
    a = s.comparison()
    s.set_display_mode("full") if hasattr(s, "set_display_mode") else None
    b = s.comparison()
    assert len(s.run_calls) == calls and a is b


def test_baseline_survives_save_load_and_not_mixed_across_cases(make_session):
    s = make_session()
    s.run()
    base = s.set_manual_baseline()
    s.save("case_a", "案例 A")
    s.new_case("case_b", "案例 B")
    assert s.active_baseline is None  # 切換工程案例：不混用
    assert s.load("case_a")
    assert s.baseline_manual is not None and s.baseline_manual.baseline_id == base.baseline_id


def test_incompatible_saved_baseline_asks_to_recreate(make_session):
    s = make_session()
    s.run()
    s.set_manual_baseline()
    doc = s.to_document()
    doc["comparison_baselines"]["manual"]["schema_version"] = "old"
    s._restore_baselines(doc["comparison_baselines"])
    assert s.baseline_manual is None and "重新建立" in s.baseline_notice


def test_real_eta_is_change_compares_after_incremental_run(make_session):
    s = make_session(real=True)
    s.run(case_ids=["C05"])
    s.set_parameter("P.CMP.ETA_IS_DEMO", 0.78, "η_is 研究")
    assert s.comparison().status == "pending"
    s.run(case_ids=["C05"])
    cmp = s.comparison()
    assert cmp.status == "ready"
    row = next(r for r in cmp.results if r["key"] == "C05-WQ:P_comp_el_w")
    assert row["rel_pct"] < 0  # η_is 上升 → 電功率下降（同一模型條件）
    cop = next(r for r in cmp.results if r["key"] == "C05-WQ:cop:主機")
    assert cop["rel_pct"] > 0 and cop["level"] in ("direct", "conditional")


# ------------------------------------------------------------------ §7.3 術語完整性
def test_core_terms_have_all_sixteen_fields_or_reasoned_not_applicable():
    rep = G.completeness_report()
    assert rep["missing_core_terms"] == [] and rep["core"] == {}
    for tid in G.CORE_TERM_IDS:
        e = G.TERMS[tid]
        for name, _label in G.CORE_FIELDS:
            state, value = G.field_status(e, name)
            assert state in ("filled", "not_applicable"), (tid, name)
            if state == "not_applicable":
                assert len(value) >= 6  # 不適用必附理由


def test_no_unconditional_better_wording():
    assert G.completeness_report()["forbidden"] == []
    for tid in G.CORE_TERM_IDS:
        e = G.TERMS[tid]
        for text in (e.increase, e.decrease):
            assert "越大越好" not in text and "越高越好" not in text


def test_core_verification_advice_is_specific():
    for tid in ("ETA_IS", "UA", "KNOWN_SUB", "MDOT_R", "DP_TOTAL"):
        v = G.TERMS[tid].verification
        assert "1." in v and "2." in v, tid  # 具體步驟


def test_every_visible_result_field_is_mapped(results):
    keys = G.result_field_keys(results.values())
    rep = G.completeness_report(keys)
    assert rep["visible_fields"] == len(keys) > 100
    assert rep["unmapped_fields"] == [] and rep["mapped_fields"] == rep["visible_fields"]


def test_completeness_report_is_derived_from_data():
    rep = G.completeness_report(["Te_k", "no_such_key"])
    assert rep["visible_fields"] == 2 and rep["unmapped_fields"] == ["no_such_key"]
    lines = G.completeness_markdown(rep)
    assert any("no_such_key" in x for x in lines)


def test_ui_and_report_share_the_same_registry():
    import inspect

    from Flet_ui.ui.views.engineering import explain
    from infrastructure.engineering_reports import markdown

    assert "completeness_markdown" in inspect.getsource(explain)
    assert "completeness_markdown" in inspect.getsource(markdown) and "CORE_TERM_IDS" in inspect.getsource(markdown)
    assert G.check_registry() == []


# ------------------------------------------------------------------ §7.4 核心人工驗算指南
def test_guide_has_twelve_topics_mapped_to_cases_and_rows(full_run):
    from application.engineering.manual_guide import TOPICS, build_topic

    assert [t.topic_id for t in TOPICS] == [f"G{i:02d}" for i in range(1, 13)]
    valid = {c: True for c in full_run["outcomes"]}
    for t in TOPICS:
        g = build_topic(t, full_run["outcomes"], full_run["rows"], valid)
        assert g.available, (t.topic_id, g.reason)
        assert len(g.rows) == len(t.rows), t.topic_id  # 每個指定的驗證列都對應到本次實際結果
        assert all(c in full_run["outcomes"] for c in t.cases)
        assert t.purpose and t.target and t.conditions and t.steps and t.manual and t.meaning and t.terms
        assert all(tid in G.TERMS for tid in t.terms)
        assert all(fid in G.FORMULAS for fid in t.formula_ids)


def test_guide_values_come_from_actual_results_not_hardcoded(full_run):
    from application.engineering.manual_guide import TOPIC_BY_ID, build_topic

    g = build_topic(TOPIC_BY_ID["G03"], full_run["outcomes"], full_run["rows"], {c: True for c in full_run["outcomes"]})
    v04 = next(r for r in full_run["rows"] if r.verification_id == "V04")
    assert g.rows == [v04]
    assert any(f"{v04.expected:.6g}" in line for line in g.step_lines())
    assert {k["name"] for k in g.knowns} == set(v04.known_inputs)


def test_guide_never_autofills_manual_values(make_session):
    s = make_session()
    s.run()
    topics = s.manual_guide()
    assert all(c["manual"] is None and c["manual_status"] == "未核對" for t in topics for c in t.comparisons)
    assert all(t.progress == "unchecked" for t in topics)


def test_guide_manual_entry_shared_with_matrix_and_flags_stale(make_session):
    s = make_session(real=True)
    s.run(case_ids=["C02"])
    topic = next(t for t in s.manual_guide() if t.topic.topic_id == "G03")
    c = topic.comparisons[0]
    with pytest.raises(ValueError):
        s.set_manual_check(c["row"], "已核對無誤", "", "2026-12-06", "計算機", "一致")  # 已核對需填核對者
    with pytest.raises(ValueError):
        s.set_manual_check(c["row"], "已核對無誤", "甲", "2026-12-06", "計算機", "一致", manual_result=float("nan"))
    s.set_manual_check(c["row"], "已核對無誤", "甲", "2026-12-06", "計算機", "一致", manual_result=c["model"] * 1.001,
                       unit="kg/s", data_source="R410A 物性表", notes="四捨五入")
    rec = s.manual.records[next(iter(s.manual.records))]
    assert rec.manual_result == pytest.approx(c["model"] * 1.001) and rec.error_rel == pytest.approx(0.001, rel=1e-6)
    assert rec.model_version == s.model_version and rec.case_id == "C02" and rec.formula_version
    again = next(t for t in s.manual_guide() if t.topic.topic_id == "G03")
    assert again.comparisons[0]["manual_status"] == "已核對無誤" and again.progress == "checked"
    assert s.manual_status(c["row"])["status"] == "已核對無誤"  # 與驗證矩陣共用
    s.set_parameter("P.CMP.VD", 50.0e-6, "改排氣容積")
    s.run(case_ids=["C02"])
    after = next(t for t in s.manual_guide() if t.topic.topic_id == "G03")
    assert after.comparisons[0]["stale"] and after.comparisons[0]["manual"] is None  # 舊紀錄保留但標示過期
    assert len(s.manual.records) == 1


def test_guide_reports_stale_topics(make_session):
    s = make_session()
    s.run()
    s.set_parameter("P.EVAP.UA", 1700.0, "研究")
    topics = s.manual_guide()
    assert any(not t.available for t in topics)
    for t in topics:
        ok = all(s.case_validity(c) == "valid" for c in t.topic.cases)
        assert t.available == ok, t.topic.topic_id  # 失效主題標示需重新計算，不受影響的主題仍可閱讀
        if not ok:
            assert "重新計算" in t.reason


def test_old_manual_records_load_backward_compatible():
    from application.engineering.verification import ManualCheckBook

    book = ManualCheckBook.from_dict({"schema_version": "engineering-manual-check/1.0", "records": [
        {"verification_key": "V04|C02|x", "input_fingerprint": "f", "status": "已核對無誤", "reviewer": "甲", "date": "d",
         "method": "m", "comment": "c"}]})
    rec = book.records["V04|C02|x"]
    assert rec.manual_result is None and rec.notes == ""
    assert ManualCheckBook.from_dict(book.to_dict()).records["V04|C02|x"].reviewer == "甲"


def test_guide_markdown_and_report_03_integration(full_run):
    from application.engineering.manual_guide import TOPICS, build_topic, comparison_rows, guide_markdown

    topics = []
    for t in TOPICS:
        g = build_topic(t, full_run["outcomes"], full_run["rows"], {c: True for c in full_run["outcomes"]})
        g.comparisons = comparison_rows(g.rows, lambda _r: {"status": "未核對"})
        topics.append(g)
    md = "\n".join(guide_markdown(topics))
    for t in TOPICS:
        assert f"{t.topic_id} {t.title}" in md
    for sec in ("A. 目的", "B. 已知量", "C. 求解目標", "D. 公式與條件", "E. 計算步驟", "F. 人工步驟", "G. 模型", "H. 結果代表什麼", "I. 延伸閱讀"):
        assert md.count(sec) == 12, sec
    assert "尚未填寫" in md and "系統不代填" in md
    import inspect

    from infrastructure.engineering_reports import markdown

    assert "manual_guide_section(ctx" in inspect.getsource(markdown.verification_report)


def test_guide_ui_is_first_section_and_basic_mode(make_session):
    from tests.engineering.test_glossary_interpretation import _texts, _view

    s = make_session()
    s.run()
    view = _view(s)
    view.select("verification")
    tab = view.tabs["verification"]
    assert tab.section == "guide"
    txt = _texts(tab.root)
    assert "核心人工驗算指南" in txt and "未核對" in txt
    tab.guide.open_topic("G03")  # 步驟式工作區：步驟 1 已知條件
    txt = _texts(tab.root)
    for sec in ("A. 目的", "B. 已知量", "C. 求解目標"):
        assert sec in txt
    tab.guide.goto_step(2)
    assert "E. 計算步驟" in _texts(tab.root) and "F. 人工步驟" in _texts(tab.root)
    tab.guide.goto_step(4)
    txt = _texts(tab.root)
    assert "尚未選擇驗證列" in txt and "I. 延伸閱讀" in txt  # 步驟 4 需先選驗證列
    c = next(t for t in s.manual_guide() if t.topic.topic_id == "G03").comparisons[0]
    tab.guide.select_row(f"{c['verification_id']}|{c['case_id']}|{c['item']}")
    tab.guide.goto_step(4)
    txt = _texts(tab.root)
    assert "尚未填寫" in txt and "獨立驗算模式" in txt  # 預設隱藏模型值與參考值


# ------------------------------------------------------------------ 審查修正的回歸測試
def test_failed_or_cancelled_run_without_results_is_not_called_not_run():
    rows = dict(I.model_status({"C01": {"validity": "not_run"}}, 0, run_state="failed"))
    assert "失敗" in rows["計算狀態"]
    rows = dict(I.model_status({"C01": {"validity": "not_run"}}, 0, run_state="cancelled"))
    assert "取消" in rows["計算狀態"]


def test_missing_cop_result_is_undetermined_not_failed():
    it = I.interpret_cop("C05-WQ", {})
    assert it.status == "undetermined" and it.summary == I.INSUFFICIENT


def test_auto_baseline_not_replaced_by_subset_run(make_session):
    s = make_session(real=True)
    s.run(case_ids=["C01", "C02", "C03"])
    s.set_parameter("P.CYC.SH_DEMO", 6.0, "第一次")  # 影響 C01 等多個案例
    first = s.baseline_auto
    s.run(case_ids=["C03"])  # 只重算部分案例
    s.set_parameter("P.EVAP.UA", 1700.0, "第二次")
    assert s.baseline_auto is first or set(first.case_fingerprints) <= set(s.baseline_auto.case_fingerprints)


def test_manual_recheck_updates_without_record_count_change(make_session):
    s = make_session(real=True)
    s.run(case_ids=["C02"])
    row = next(r for r in s.verification if r.verification_id == "V04")
    s.set_manual_check(row, "已核對無誤", "甲", "2026-12-06", "m", "c")
    s.set_manual_baseline()
    a = s.comparison()
    s.set_manual_check(row, "有疑義", "甲", "2026-12-06", "m", "c")
    assert s.comparison() is not a  # 同一筆紀錄被改寫，快取需失效


def test_manual_result_unit_must_match_row(make_session):
    s = make_session(real=True)
    s.run(case_ids=["C02"])
    row = next(r for r in s.verification if r.verification_id == "V05" and r.unit == "W")
    with pytest.raises(ValueError):
        s.set_manual_check(row, "已核對無誤", "甲", "d", "m", "c", manual_result=5.0, unit="kW")


def test_load_with_bad_manual_records_does_not_half_switch(make_session):
    s = make_session()
    s.run()
    s.save("good", "好")
    doc = s.to_document()
    doc["manual_checks"] = {"schema_version": "engineering-manual-check/1.1", "records": [{"status": "已核對無誤"}]}
    s.store.write(s.store_name("bad"), doc)
    ws = s.workspace_id
    with pytest.raises(ValueError):
        s.load("bad")
    assert s.workspace_id == ws and s.case_key == "good"


def test_matrix_status_update_keeps_guide_manual_value(make_session):
    s = make_session(real=True)
    s.run(case_ids=["C02"])
    row = next(r for r in s.verification if r.verification_id == "V04")
    s.set_manual_check(row, "已核對無誤", "甲", "d", "m", "c", manual_result=0.09, data_source="表")
    s.set_manual_check(row, "有疑義", "甲", "d", "m", "再看")  # 驗證矩陣頁不帶手算值
    st = s.manual_status(row)
    assert st["manual_result"] == pytest.approx(0.09) and st["data_source"] == "表" and st["status"] == "有疑義"
    s.set_manual_check(row, "有疑義", "甲", "d", "m", "清除", manual_result=None)
    assert s.manual_status(row)["manual_result"] is None


def test_field_terms_match_quantity_kind():
    assert G.FIELDS["T_evap_water_in_k"][1] == "T_SEC" and G.FIELDS["T_cold_k"][1] == "T_TANK"
    assert G.FIELDS["air_cp_j_kgk"][1] == "MDOT_AIR" and G.FIELDS["P"][1] == "AIR_STATE"
    assert G.FIELDS["heat_rejection_j_kg"][1] == "QC_SPEC" and "value" not in G.FIELDS
