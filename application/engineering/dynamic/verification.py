"""第二階段驗證矩陣 DV01–DV18。

做法與第一階段相同：
- :func:`collect` 實際執行一組小情境，取出模型輸出的數值（「模型值」）。
- :func:`build_rows` 只用 ``math`` 的直接四則運算由這些數值算出期望值，**不**匯入或呼叫 ``domain.engineering``
  的公式、設備或積分模組（由測試以 AST 強制）。
- 期望值是 AI 撰寫的獨立參考驗算（待人工核對），不是使用者親自完成的手算；人工核對欄位只由使用者填寫。
- 同一個核心的兩條路徑互相比對（DV01、DV02、DV10 的零壓降）只能稱「一致性檢查」，不是獨立驗證。
- 條件式檢查（事件順序、上下限、是否標示）以 1＝成立、0＝不成立表示，容許值 0。

容許值（事前定義）：
- 浮點：同一輸入的四則運算，相對 1e-9。
- 共用核心一致性：相對 1e-9（求解器起點不同造成的收斂路徑差）。
- 積分截斷：Heun 對解析解，絕對 1e-6 K（Δt = 600 s、時間常數約 200 小時的水桶）；步長減半的差距比 ≤ 0.5。
- 物理殘差：換熱器能量殘差沿用第一階段 max(1 W, 1e-3·Q)。
- 量測不確定度：本階段沒有實機量測，不適用。
"""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping
from typing import Any

from application.engineering.verification import AI_REFERENCE, CONSISTENCY, PENDING, VerificationRow

from .cases import CaseDef, find_variant
from .service import DynamicService, compare
from .session import DynamicSession
from .study import D01_KEYS, D01_RELATIVE_TOLERANCE

ITEMS = {
    "DV01": "相同工況共用穩態核心一致性", "DV02": "快速／完整 trace 數值一致", "DV03": "冰水桶單步能量平衡與解析例",
    "DV04": "熱水桶單步與蓄熱", "DV05": "房間顯熱與熱容量", "DV06": "房間含濕量與水蒸氣守恆",
    "DV07": "FCU 乾／濕盤管顯熱、潛熱及水側能量", "DV08": "壓縮機變工況、頻率限制及耗電", "DV09": "換熱器、泵與流量模型",
    "DV10": "管路零壓降極限及耦合守恆", "DV11": "冷媒存量完整性／質量守恆", "DV12": "時間步長收斂與長期能量平衡",
    "DV13": "定頻遲滯與最短停機時間", "DV14": "變頻限幅、anti-windup、事件及模式切換", "DV15": "累積電能、有效冷熱及整段 COP",
    "DV16": "失敗、取消、未知功率及部分結果", "DV17": "情境比較邊界、初末儲能及服務公平性",
    "DV18": "存檔、重現、來源、快照及人工驗證版本",
}
FLOAT = "同一輸入的浮點運算（相對十億分之一）"
CONDITION = "條件式檢查：1＝成立（容許值 0）"
CASE = "DV"
# 與濕空氣式相同的常數（獨立寫出，不匯入模型模組）
CP_DRY_AIR, CP_VAPOR, H_FG_0C, G = 1006.0, 1860.0, 2_501_000.0, 9.80665
STEP_INDEX = 4  # 代表時間步（t = 120 s）


def _base(**changes: Any) -> dict[str, Any]:
    doc = {"schema_version": "dynamic-scenario/1.0", "scenario_id": "DV", "duration_s": 600, "dt_s": 30, "fcu_model": "wet",
           "room": True, "internal_sensible_w": 2000, "moisture_gain_kg_s": 2.4e-4, "control": {"room_thermostat": True}}
    for key, value in changes.items():
        doc[key] = {**doc["control"], **value} if key == "control" else value
    return doc


def _stage(ev: Any) -> dict[str, Any]:
    return {"values": dict(ev.values), "rates": dict(ev.rates)}


def collect(service: DynamicService, cases: list[CaseDef], phase1: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """實際執行驗證用的小情境，回傳模型輸出（純數值）。

參數：
    service: 動態研究服務。
    cases: 案例定義（取 D01 的情境文件）。
    phase1: 第一階段參考運轉點（變體 ID → 數值）；None 時 DV01 標為待驗證。

回傳：
    供 :func:`build_rows` 使用的資料。"""
    data: dict[str, Any] = {"phase1": {k: dict(v) for k, v in (phase1 or {}).items()}}
    # --- DV01、DV10：D01 兩個變體與管路壓降
    d01 = {vid: service.run(find_variant(cases, vid)) for vid in ("D01-WQ", "D01-AQ")}
    data["d01"] = {vid: {k: run.result.columns[k][0] for k, *_ in D01_KEYS} for vid, run in d01.items()}
    wq = find_variant(cases, "D01-WQ")
    pipe = {}
    for tag, (ds, dd) in {"zero": (0.0, 0.0), "dp1": (1.0, 1.0)}.items():
        c = service.run({**copy.deepcopy(wq), "suction_penalty_k": ds, "discharge_penalty_k": dd}).result.columns
        pipe[tag] = {k: c[k][0] for k in ("Te_k", "Tc_k", "Q_e_cycle_w", "Q_c_cycle_w", "W_r_w", "P_comp_el_w", "m_r_kg_s", "R_evap_w",
                                          "R_cond_w", "applicability")}
    data["pipe"] = pipe
    # --- 代表情境：10 分鐘冷房（濕盤管＋房間）
    run = service.run(_base())
    cols = run.result.columns
    trace, replay = service.replay(run, STEP_INDEX)
    plant = run.scenario.plant
    room = plant.room
    reg = run.registry
    b0, b1 = run.scenario.boundary(cols["time_s"][STEP_INDEX]), run.scenario.boundary(cols["time_s"][STEP_INDEX + 1])
    data["step"] = {
        "index": STEP_INDEX, "dt": run.result.dt_s, "fingerprint": run.fingerprint,
        "row": {k: v[STEP_INDEX] for k, v in cols.items()}, "next": {k: v[STEP_INDEX + 1] for k, v in cols.items()},
        "stage1": _stage(replay["stage1"]), "stage2": _stage(replay["stage2"]),
        "replay_next": {"cold_tank_k": replay["next_state"].cold_tank_k, "hot_tank_k": replay["next_state"].hot_tank_k,
                        "room_k": replay["next_state"].room_k, "room_w": replay["next_state"].room_w},
        "trace_steps": len(trace.steps), "trace_failed_checks": sum(1 for s in trace.steps if s.data.get("passed") is False),
        "boundary": {"outdoor_k": b0.outdoor_k, "outdoor_w": b0.outdoor_w, "ambient_k": b0.ambient_k, "outdoor_w_next": b1.outdoor_w,
                     "internal_w": b0.internal_sensible_w, "moisture_kg_s": b0.moisture_gain_kg_s},
        "params": {"tank_volume": reg.value("P.TANK.VOLUME"), "rho": reg.value("P.W.RHO"), "cp_w": reg.value("P.W.CP"),
                   "tank_ua": reg.value("P.TANK.UA"), "room_c": room.heat_capacity_j_k, "room_ua": room.envelope_ua_w_k,
                   "room_oa": room.outdoor_air_kg_s, "room_mda": room.air_volume_m3 * room.air_density_kg_m3 * room.moisture_buffer_factor,
                   "eta_em": reg.value("P.CMP.ETA_EM_DEMO"), "evap_ua": reg.value("P.EVAP.UA"), "cond_ua": reg.value("P.COND.UA"),
                   "out_ua": reg.value("P.OUT.UA"), "out_flow": reg.value("P.OUT.AIR_FLOW"), "cp_air": reg.value("P.AIR.CP"),
                   "pump_s60": reg.value("P.PUMP.S60"), "pump_pf": reg.value("P.PUMP.PF_SCENARIO"), "head": reg.value("P.PUMP.HEAD_RATED"),
                   "flow60": reg.value("P.CW.FLOW_60HZ"), "flow50": reg.value("P.CW.FLOW_50HZ"),
                   "air_flow_b": reg.value("P2.FCU.B.AIR_FLOW"), "a_to_b": reg.value("P2.FCU.A_TO_B")},
    }
    m = run.metrics
    data["period"] = {"energies": dict(m.energies_j), "storage": dict(m.storage_change_j), "residual": dict(m.balance_residual_j),
                      "cops": {c.boundary: {"value": c.value, "status": c.status, "missing": list(c.missing)} for c in m.cops},
                      "unknown": dict(m.unknown_power_s), "coverage": m.coverage}
    # --- 解析例：只有環境熱交換的水桶
    tank = service.run({"schema_version": "dynamic-scenario/1.0", "scenario_id": "DV-TANK", "duration_s": 36000, "dt_s": 600,
                        "fcu_model": "dry", "room": False, "initial": {"cold_tank_k": 278.15, "hot_tank_k": 333.15},
                        "manual": {"compressor_on": False, "fcu_on": False, "cold_pump_hz": 0, "hot_pump_hz": 0}})
    tc = tank.result.columns
    data["tank"] = {"cold_end": tc["cold_tank_k"][-1], "hot_end": tc["hot_tank_k"][-1], "ambient": tank.scenario.ambient_k.at(0.0),
                    "duration": 36000.0, "E_loss": tank.result.energies_j["Q_hot_tank_loss_w"], "C_hot": tc["C_hot_j_k"][0]}
    # --- 乾盤管工況（濕盤管模型在乾燥進風下）與 50 Hz、冰水泵 50 Hz
    dry_air = service.run(_base(duration_s=30, room=False, air_in_k=300.15, air_in_rh=0.2, initial={"cold_tank_k": 289.15, "hot_tank_k": 303.15},
                                control={"room_thermostat": False})).result.columns
    data["dry_air"] = {k: dry_air[k][0] for k in ("Q_fcu_total_w", "Q_fcu_sensible_w", "Q_fcu_latent_w", "condensate_kg_s", "fcu_wet_fraction")}
    f50 = service.run(_base(duration_s=30, manual={"mode": "cool_air", "frequency_hz": 50})).result.columns
    f30 = service.run(_base(duration_s=30, manual={"mode": "cool_air", "frequency_hz": 30})).result
    f60 = service.run(_base(duration_s=30, manual={"mode": "cool_air", "frequency_hz": 60})).result.columns
    data["frequency"] = {"f50": {k: f50[k][0] for k in ("m_r_kg_s", "P_comp_el_w", "W_r_w")},
                         "f60": {k: f60[k][0] for k in ("m_r_kg_s", "P_comp_el_w", "W_r_w")},
                         "f30_flagged": any("不在已確認範圍" in n for n in f30.notes), "f30_termination": f30.termination}
    p50 = service.run(_base(duration_s=30, control={"cold_pump_hz": 50.0})).result.columns
    p45 = service.run(_base(duration_s=30, control={"cold_pump_hz": 45.0})).result.columns
    data["pump"] = {"flow50": p50["m_cw_kg_s"][0], "flow45": p45["m_cw_kg_s"][0], "P60": cols["P_cold_pump_w"][0],
                    "heat60": cols["Q_cold_pump_heat_w"][0]}
    # --- 時間步長收斂（連續運轉 10 分鐘）
    conv = {}
    for dt in (60, 30, 15):
        r = service.run(_base(dt_s=dt, manual={"mode": "dual", "frequency_hz": 60}))
        conv[dt] = {"cold_end": r.result.columns["cold_tank_k"][-1], "E_comp": r.result.energies_j["P_comp_el_w"]}
    data["convergence"] = conv
    # --- 控制：1.5 小時定頻、變頻、雙效
    fixed = service.run(_base(duration_s=5400))
    data["fixed"] = _control_data(fixed)
    vfd = service.run(_base(duration_s=5400, control={"strategy": "vfd"}))
    data["vfd"] = _control_data(vfd)
    dual = service.run(_base(duration_s=3600, hot_load_on=1, control={"service": "dual"}))
    data["dual"] = {**_control_data(dual), "simultaneous_s": dual.metrics.simultaneous_s,
                    "energies": dict(dual.metrics.energies_j), "cop_dual": dual.metrics.cop["雙效"].value}
    data["long"] = {"residual": dict(fixed.metrics.balance_residual_j), "storage": dict(fixed.metrics.storage_change_j),
                    "energies": dict(fixed.metrics.energies_j), "cop_cycle": fixed.metrics.cop["循環"].value,
                    "cop_system": fixed.metrics.cop["系統冷房"].value, "starts": fixed.metrics.starts}
    # --- 失敗、取消、未知功率
    # 第一個時間點就失敗：關閉模型限制、室外 76.85 °C、冰水桶已經偏冷，冷媒側無解
    failed = service.run(_base(room=False, outdoor_k=350.0, limits=False, initial={"cold_tank_k": 278.15, "hot_tank_k": 303.15},
                               manual={"mode": "cool_air", "frequency_hz": 60}))
    # 中途失敗：關閉模型限制、室外 76.85 °C，冰水桶降溫幾步後冷媒側無解（第 3 個時間點）
    midway = service.run(_base(room=False, duration_s=600, outdoor_k=350.0, limits=False,
                               initial={"cold_tank_k": 280.2, "hot_tank_k": 303.15},
                               control={"room_thermostat": False, "heat_recovery": False}))
    mcols = midway.result.columns
    calls = {"n": 0}

    def cancelled() -> bool:
        calls["n"] += 1
        return calls["n"] > 5

    cancel = service.run(_base(), cancelled=cancelled)
    unknown = service.run(_base(duration_s=60, pump_pf="measured"))
    data["partial"] = {
        "failed": {"termination": failed.result.termination, "valid": failed.result.valid_duration_s, "rows": failed.result.steps,
                   "cop": failed.metrics.cop["系統冷房"].value},
        "midway": {"termination": midway.result.termination, "valid": midway.result.valid_duration_s,
                   "last_time": mcols["time_s"][-1] if mcols["time_s"] else None, "rows": len(mcols["time_s"]),
                   "energy_gap": max((abs(v - mcols["E_" + k[:-2] + "_j"][-1]) for k, v in midway.result.energies_j.items()
                                      if v is not None and mcols["time_s"]), default=None),
                   "residual": max((abs(v) for v in midway.metrics.balance_residual_j.values()), default=None)},
        "cancel": {"termination": cancel.result.termination, "valid": cancel.result.valid_duration_s, "coverage": cancel.metrics.coverage,
                   "E_end": cancel.result.energies_j["P_comp_el_w"], "E_col": cancel.result.columns["E_P_comp_el_j"][-1]},
        "unknown": {"E_pump": unknown.metrics.energies_j["P_cold_pump_w"], "status": unknown.metrics.cop["系統冷房"].status,
                    "missing": list(unknown.metrics.cop["系統冷房"].missing), "included": list(unknown.metrics.cop["系統冷房"].included),
                    "column_none": all(v is None for v in unknown.result.columns["P_cold_pump_w"]),
                    "E_column": list(unknown.result.columns["E_P_cold_pump_j"])},
    }
    # --- 比較公平性
    def cmp(doc: dict[str, Any]) -> dict[str, Any]:
        result = compare(run, service.run(doc))
        return {"comparable": result.comparable, "reasons": list(result.reasons), "disclosures": list(result.disclosures)}

    data["fairness"] = {"same": cmp(_base()), "load": cmp(_base(internal_sensible_w=4000)), "duration": cmp(_base(duration_s=300)),
                        "proxy": cmp(_base(fcu_model="dry")), "storage": cmp(_base(control={"cold_on_k": 293.0, "cold_off_k": 291.0})),
                        "partial": {"comparable": compare(run, cancel).comparable, "reasons": list(compare(run, cancel).reasons)}}
    # --- 存檔與重現
    class _Memory:
        def __init__(self) -> None:
            self.docs: dict[str, Any] = {}

        def read(self, name: str) -> Any:
            return copy.deepcopy(self.docs.get(name))

        def write(self, name: str, document: Mapping[str, Any]) -> None:
            self.docs[name] = copy.deepcopy(dict(document))

    store = _Memory()
    session = DynamicSession(service, cases, store)
    session.draft = _base(duration_s=300)
    first = session.run_draft()
    snap = session.save_as("驗證快照")
    session.set_baseline("驗證快照")
    reopened = DynamicSession(service, cases, store)
    again = reopened.run_saved("驗證快照")
    probe = VerificationRow("DV18", CASE, ITEMS["DV18"], "人工核對紀錄綁定指紋", "", {}, "", "", 1.0, 1.0, "1", 0.0, None, CONDITION, "流程",
                            CONSISTENCY)
    reopened.record_manual(probe, again.fingerprint, status="已核對無誤", reviewer="（驗證流程用的示範紀錄，不是真人核對）")
    data["persistence"] = {
        "saved_fp": snap.fingerprint, "rerun_fp": again.fingerprint, "same_columns": first.result.columns["cold_tank_k"] == again.result.columns["cold_tank_k"],
        "baseline_restored": reopened.baseline_name == "驗證快照", "stale_now": reopened.is_stale("驗證快照"),
        "manual_current": reopened.manual.status_for(probe, again.fingerprint)["stale"],
        "manual_after_change": reopened.manual.status_for(probe, "0" * 64)["stale"],
        "draft_unchanged_by_run": session.saved["驗證快照"].doc["duration_s"] == 300 and "驗證快照" in reopened.saved,
        "sources": sorted({p["source_type"] for p in first.summary()["parameters"]}),
        "model_version": first.model_version, "slot_free": session.busy is None and reopened.busy is None,
    }
    return data


def _control_data(run: Any) -> dict[str, Any]:
    n = run.result.steps  # 整段檢查不含最後一列的期末取樣（終點的控制決定，事件另列於 end_events）
    c = {key: run.result.columns[key][:n] for key in ("compressor_on", "frequency_hz", "cold_tank_k", "mode")}
    cfg = run.scenario.control
    return {"events": [(e.time_s, e.code) for e in run.result.events], "dt": run.result.dt_s, "starts": run.result.starts,
            "on": list(c["compressor_on"]), "frequency": list(c["frequency_hz"]), "cold": list(c["cold_tank_k"]), "mode": list(c["mode"]),
            "min_off": cfg.min_off_s, "cold_on": cfg.cold_on_k, "cold_off": cfg.cold_off_k, "vfd_min": cfg.vfd_min_hz, "vfd_max": cfg.vfd_max_hz,
            "rate": cfg.vfd_rate_hz_per_s, "target": cfg.vfd_target_k, "deadband": cfg.vfd_deadband_k,
            "kp": cfg.vfd_kp_hz_per_k, "ti": cfg.vfd_ti_s, "sample_s": cfg.sample_s, "service": cfg.service}


def _replay_pi(vf: Mapping[str, Any], begin: int, end: int) -> dict[str, float] | None:
    """由同一次啟動重放到飽和段結束（索引 end：第一個離開上限的取樣）。

兩個控制器吃同一段紀錄的冰水桶溫度：模型的 PI（飽和時停止積分）與對照（飽和時照樣積分）。啟動那個取樣由最低頻率
起步、積分項為 0（與控制器相同）。找不到這段運轉的啟動點時回傳 None。

這是**開迴路**對照：兩個控制器吃的是同一段紀錄的水溫，而那段水溫是模型的 PI 造成的。對照控制器的輸出一旦和
紀錄不同（earlier_divergence_hz > 0），真實的閉迴路水溫就會不同，所以它只能說明「給定這段水溫，持續積分的
控制器會卡在上限」，不能說明閉迴路下一定如此。"""
    on, cold, freq = vf["on"], vf["cold"], vf["frequency"]
    start = begin
    while start > 0 and on[start - 1]:
        start -= 1
    if not on[start] or freq[start] != vf["vfd_min"]:
        return None
    lo, hi, kp, ti, dt = vf["vfd_min"], vf["vfd_max"], vf["kp"], vf["ti"], vf["dt"]
    out = {}
    mismatch = earlier = 0.0  # earlier：對照控制器在這個飽和段開始之前，輸出與紀錄的最大差
    for anti_windup in (True, False):
        f, integral = lo, 0.0
        for k in range(start + 1, end + 1):
            error = cold[k] - vf["target"]
            if abs(error) < vf["deadband"]:
                error = 0.0
            raw = lo + kp * error + integral
            saturated = (raw >= hi and error > 0) or (raw <= lo and error < 0)
            if ti > 0 and not (anti_windup and saturated):
                integral += kp * error * dt / ti
                raw = lo + kp * error + integral
            step = vf["rate"] * dt
            f = min(f + step, max(f - step, min(hi, max(lo, raw))))
            if anti_windup:
                mismatch = max(mismatch, abs(f - freq[k]))
            elif k < begin:
                earlier = max(earlier, abs(f - freq[k]))
        out[anti_windup] = (f, integral)
    return {"mismatch": mismatch, "exit_error": cold[end] - vf["target"], "windup_hz": out[False][0], "windup_integral": out[False][1],
            "earlier_divergence_hz": earlier}


def _row(vid: str, check: str, *, expected: float | None, model: float | None, unit: str, formula: str, inputs: Mapping[str, Any],
         method: str, assumptions: str = "", tol_abs: float | None = None, tol_rel: float | None = 1e-9, tol_basis: str = FLOAT,
         vtype: str = "數學", independence: str = AI_REFERENCE, reason: str = "") -> VerificationRow:
    return VerificationRow(vid, CASE, ITEMS[vid], check, formula, dict(inputs), assumptions, method, expected, model, unit, tol_abs,
                           tol_rel, tol_basis, vtype, independence, reason=reason).evaluate()


def _cond(vid: str, check: str, ok: bool, *, formula: str, inputs: Mapping[str, Any], method: str, vtype: str = "流程",
          independence: str = AI_REFERENCE, assumptions: str = "") -> VerificationRow:
    return _row(vid, check, expected=1.0, model=1.0 if ok else 0.0, unit="1", formula=formula, inputs=inputs, method=method,
                assumptions=assumptions, tol_abs=0.0, tol_rel=None, tol_basis=CONDITION, vtype=vtype, independence=independence)


def build_rows(d: Mapping[str, Any]) -> list[VerificationRow]:
    """由 :func:`collect` 的資料產生驗證列（只用 math）。"""
    rows: list[VerificationRow] = []
    add = rows.append
    # ---------------- DV01
    for vid, ref_id in (("D01-WQ", "C05-WQ"), ("D01-AQ", "C05-AQ")):
        ref = d["phase1"].get(ref_id)
        for key, ref_key, label, unit in D01_KEYS:
            add(_row("DV01", f"{vid} 對 {ref_id}：{label}", expected=None if ref is None else ref.get(ref_key), model=d["d01"][vid][key],
                     unit=unit, formula="同一邊界下第一階段 solve_operating_point 的輸出", inputs={"第一階段變體": ref_id},
                     method="兩個模型各自求解後比對（共用同一個冷媒側函式）", tol_rel=D01_RELATIVE_TOLERANCE,
                     tol_basis="共用核心一致性（相對十億分之一）", vtype="一致性",
                     independence=CONSISTENCY if ref is not None else PENDING, reason="" if ref is not None else "未提供第一階段參考運轉點"))
    # ---------------- DV02
    s = d["step"]
    row, nxt, s1, s2, p, dt = s["row"], s["next"], s["stage1"], s["stage2"], s["params"], s["dt"]
    for key in ("Te_k", "Tc_k", "Q_e_cycle_w", "P_comp_el_w", "Q_fcu_total_w", "Q_fcu_latent_w", "cold_tank_net_w", "room_net_w"):
        add(_row("DV02", f"時間步 {s['index']}：{key}", expected=s1["values"][key], model=row[key], unit="", tol_abs=0.0, tol_rel=None,
                 tol_basis="同一數值路徑：必須逐位元相同", formula="完整演算重算的輸出", inputs={"時間步": s["index"]},
                 method="以同一狀態快照、控制輸出與求解初值用完整演算模式重算", vtype="一致性", independence=CONSISTENCY))
    for key in ("cold_tank_k", "hot_tank_k", "room_k", "room_w"):
        add(_row("DV02", f"時間步 {s['index']} 的下一狀態：{key}", expected=s["replay_next"][key], model=nxt[key], unit="", tol_abs=0.0,
                 tol_rel=None, tol_basis="同一數值路徑：必須逐位元相同", formula="完整演算重算的輸出", inputs={},
                 method="同上", vtype="一致性", independence=CONSISTENCY))
    add(_cond("DV02", "完整演算有逐步紀錄且沒有未通過的檢查", s["trace_steps"] > 50 and s["trace_failed_checks"] == 0,
              formula="trace 步驟數 > 50 且未通過檢查數 = 0", inputs={"步驟數": s["trace_steps"], "未通過": s["trace_failed_checks"]},
              method="計數", independence=CONSISTENCY))
    # ---------------- DV03 冰水桶
    c_tank = p["tank_volume"] * p["rho"] * p["cp_w"]

    def cold_net(v: Mapping[str, Any], t_tank: float) -> float:
        return v["Q_fcu_total_w"] + v["Q_cold_pump_heat_w"] + p["tank_ua"] * (s["boundary"]["ambient_k"] - t_tank) - v["Q_e_water_w"]

    t0 = row["cold_tank_k"]
    r1 = cold_net(s1["values"], t0) / c_tank
    t_pred = t0 + dt * r1
    r2 = cold_net(s2["values"], t_pred) / c_tank
    add(_row("DV03", "冰水桶熱容量 C = V·ρ·cp", expected=c_tank, model=row["C_cold_j_k"], unit="J/K", formula="C = V·ρ·cp",
             inputs={"V": p["tank_volume"], "ρ": p["rho"], "cp": p["cp_w"]}, method="直接計算"))
    add(_row("DV03", "冰水桶淨熱流（步初）", expected=cold_net(s1["values"], t0), model=row["cold_tank_net_w"], unit="W",
             formula="Q_net = Q_FCU + Q_泵 + UA·(T_amb − T) − Q_e,水", inputs={"Q_FCU": s1["values"]["Q_fcu_total_w"],
             "Q_泵": s1["values"]["Q_cold_pump_heat_w"], "UA": p["tank_ua"], "T_amb": s["boundary"]["ambient_k"], "T": t0,
             "Q_e,水": s1["values"]["Q_e_water_w"]}, method="以各熱流輸出手算能量平衡"))
    add(_row("DV03", "冰水桶一步後溫度（Heun）", expected=t0 + dt * (r1 + r2) / 2, model=nxt["cold_tank_k"], unit="K",
             formula="T_{n+1} = T_n + Δt·(Ṫ_1 + Ṫ_2)/2，Ṫ = Q_net/C", inputs={"T_n": t0, "Δt": dt, "Ṫ_1": r1, "Ṫ_2": r2},
             method="兩段變化率由各段熱流輸出手算", tol_rel=1e-12, tol_basis="同一輸入的浮點運算（相對兆分之一，溫度為絕對量）"))
    tk = d["tank"]
    tau = c_tank / p["tank_ua"]
    add(_row("DV03", "解析例：冰水桶只有環境得熱，10 小時後溫度", expected=tk["ambient"] + (278.15 - tk["ambient"]) * math.exp(-tk["duration"] / tau),
             model=tk["cold_end"], unit="K", formula="T(t) = T_amb + (T_0 − T_amb)·exp(−UA·t/C)", inputs={"T_0": 278.15, "T_amb": tk["ambient"],
             "UA": p["tank_ua"], "C": c_tank, "t": tk["duration"]}, method="一階線性常微分方程的解析解", tol_abs=1e-6, tol_rel=None,
             tol_basis="Heun 截斷誤差（Δt = 600 s，絕對 0.000001 K）", vtype="數值"))
    # ---------------- DV04 熱水桶
    def hot_net(v: Mapping[str, Any], t_tank: float) -> float:
        return v["Q_c_water_w"] + v["Q_hot_pump_heat_w"] - v["Q_hot_load_w"] - p["tank_ua"] * (t_tank - s["boundary"]["ambient_k"])

    h0 = row["hot_tank_k"]
    hr1 = hot_net(s1["values"], h0) / c_tank
    hr2 = hot_net(s2["values"], h0 + dt * hr1) / c_tank
    add(_row("DV04", "熱水桶一步後溫度（Heun）", expected=h0 + dt * (hr1 + hr2) / 2, model=nxt["hot_tank_k"], unit="K",
             formula="Q_net = Q_c,水 + Q_泵 − Q_負載 − UA·(T − T_amb)；T_{n+1} = T_n + Δt·(Ṫ_1 + Ṫ_2)/2",
             inputs={"T_n": h0, "Δt": dt, "Ṫ_1": hr1, "Ṫ_2": hr2}, method="兩段變化率由各段熱流輸出手算", tol_rel=1e-12,
             tol_basis="同一輸入的浮點運算（相對兆分之一）"))
    add(_row("DV04", "解析例：熱水桶散熱 10 小時後溫度", expected=tk["ambient"] + (333.15 - tk["ambient"]) * math.exp(-tk["duration"] / tau),
             model=tk["hot_end"], unit="K", formula="T(t) = T_amb + (T_0 − T_amb)·exp(−UA·t/C)", inputs={"T_0": 333.15}, method="解析解",
             tol_abs=1e-6, tol_rel=None, tol_basis="Heun 截斷誤差（絕對 0.000001 K）", vtype="數值"))
    add(_row("DV04", "蓄熱：熱水桶儲能減少量 = 散熱量積分", expected=tk["C_hot"] * (333.15 - tk["hot_end"]), model=tk["E_loss"], unit="J",
             formula="C·(T_0 − T_end) = ∫Q_loss dt", inputs={"C": tk["C_hot"], "T_end": tk["hot_end"]}, method="儲能變化對熱流積分",
             tol_rel=1e-9))
    pe = d["period"]
    add(_row("DV04", "10 分鐘冷房：熱水桶儲能變化 = 淨熱流積分", expected=pe["energies"]["hot_tank_net_w"], model=pe["storage"]["hot_tank"],
             unit="J", formula="ΔE = ∫(Q_c,水 + Q_泵 − Q_負載 − Q_散熱) dt", inputs={}, method="累積能量對儲能變化", tol_rel=1e-9))
    # ---------------- DV05 房間顯熱
    bd = s["boundary"]

    def room_net(v: Mapping[str, Any], t_room: float, w_room: float) -> float:
        cp = CP_DRY_AIR + w_room * CP_VAPOR
        return (p["room_ua"] * (bd["outdoor_k"] - t_room) + p["room_oa"] * cp * (bd["outdoor_k"] - t_room) + bd["internal_w"]
                - v["Q_fcu_sensible_w"])

    tr, wr = row["room_k"], row["room_w"]
    add(_row("DV05", "房間淨顯熱（步初）", expected=room_net(s1["values"], tr, wr), model=row["room_net_w"], unit="W",
             formula="Q_net = UA·(T_out − T) + ṁ_oa·cp·(T_out − T) + Q_內部 − Q_FCU,顯熱（風機功率未知，未計入）",
             inputs={"UA": p["room_ua"], "ṁ_oa": p["room_oa"], "T_out": bd["outdoor_k"], "T": tr, "W": wr, "Q_內部": bd["internal_w"],
                     "Q_FCU,顯熱": s1["values"]["Q_fcu_sensible_w"]}, method="以輸出手算能量平衡", assumptions="cp = 1006 + 1860·W"))
    rr1 = room_net(s1["values"], tr, wr) / p["room_c"]
    add(_row("DV05", "室溫變化率（步初）", expected=rr1, model=s1["rates"]["room_k"], unit="K/s", formula="Ṫ = Q_net / C_room",
             inputs={"C_room": p["room_c"]}, method="直接計算"))
    add(_row("DV05", "室溫一步後（Heun）", expected=tr + dt * (rr1 + s2["rates"]["room_k"]) / 2, model=nxt["room_k"], unit="K",
             formula="T_{n+1} = T_n + Δt·(Ṫ_1 + Ṫ_2)/2", inputs={"Ṫ_2（模型輸出）": s2["rates"]["room_k"]}, method="步初變化率手算、預測點取模型輸出",
             tol_rel=1e-12, tol_basis="同一輸入的浮點運算（相對兆分之一）"))
    add(_row("DV05", "10 分鐘冷房：房間儲能變化 = 淨顯熱積分", expected=pe["energies"]["room_net_w"], model=pe["storage"]["room"], unit="J",
             formula="C_room·ΔT = ∫Q_net dt", inputs={}, method="累積能量對儲能變化", tol_rel=1e-9))
    # ---------------- DV06 含濕量
    mw = p["room_oa"] * (bd["outdoor_w"] - wr) + bd["moisture_kg_s"] - s1["values"]["condensate_kg_s"]
    add(_row("DV06", "室內水蒸氣淨流率（步初）", expected=mw, model=row["m_w_room_net_kg_s"], unit="kg/s",
             formula="ṁ_w = ṁ_oa·(W_out − W) + ṁ_產濕 − ṁ_凝結", inputs={"ṁ_oa": p["room_oa"], "W_out": bd["outdoor_w"], "W": wr,
             "ṁ_產濕": bd["moisture_kg_s"], "ṁ_凝結": s1["values"]["condensate_kg_s"]}, method="水蒸氣質量守恆"))
    add(_row("DV06", "含濕量變化率（步初）", expected=mw / p["room_mda"], model=s1["rates"]["room_w"], unit="1/s", formula="Ẇ = ṁ_w / M_da",
             inputs={"M_da": p["room_mda"]}, method="直接計算"))
    add(_row("DV06", "含濕量一步後（Heun）", expected=wr + dt * (mw / p["room_mda"] + s2["rates"]["room_w"]) / 2, model=nxt["room_w"], unit="kg/kg",
             formula="W_{n+1} = W_n + Δt·(Ẇ_1 + Ẇ_2)/2", inputs={}, method="步初變化率手算、預測點取模型輸出"))
    add(_cond("DV06", "相對濕度由狀態推得且在 0–1 之間", 0.0 < row["room_rh"] < 1.0, formula="0 < RH < 1", inputs={"RH": row["room_rh"]},
              method="範圍檢查", vtype="物理"))
    # ---------------- DV07 FCU
    v1 = s1["values"]
    m_da = p["air_flow_b"] * (1.0 + p["a_to_b"])
    add(_row("DV07", "FCU 全熱 = 顯熱 + 潛熱", expected=v1["Q_fcu_sensible_w"] + v1["Q_fcu_latent_w"], model=v1["Q_fcu_total_w"], unit="W",
             formula="Q_total = Q_s + Q_l", inputs={}, method="輸出欄位加總（模型的顯熱就是全熱減潛熱，這一列只檢查輸出欄位一致）",
             vtype="一致性", independence=CONSISTENCY))
    add(_row("DV07", "水側能量：全熱 = ṁ_w·cp·(T_out − T_in)", expected=v1["m_cw_kg_s"] * 4186.0 * (v1["T_fcu_water_out_k"] - v1["T_cw_after_pump_k"]),
             model=v1["Q_fcu_total_w"], unit="W", formula="Q = ṁ_w·cp_w·ΔT_w", inputs={"ṁ_w": v1["m_cw_kg_s"], "cp_w（盤管模型）": 4186.0},
             method="以進出水溫還原（模型的出水溫由全熱算出，這一列只檢查出水溫欄位與全熱一致）", tol_rel=1e-9,
             assumptions="盤管模型與參數表的水比熱同為 4186 J/(kg·K)", vtype="一致性", independence=CONSISTENCY))
    add(_row("DV07", "凝結水量 = 乾空氣流率 × 含濕量降", expected=m_da * (v1["W_air_in"] - v1["W_supply_air"]), model=v1["condensate_kg_s"],
             unit="kg/s", formula="ṁ_cond = ṁ_da·(W_in − W_out)", inputs={"ṁ_da（A＋B）": m_da}, method="水蒸氣質量守恆", tol_rel=1e-9))
    add(_row("DV07", "潛熱 = 凝結水量 × 汽化潛熱（0 °C 基準）", expected=v1["condensate_kg_s"] * H_FG_0C, model=v1["Q_fcu_latent_w"], unit="W",
             formula="Q_l = ṁ_cond·h_fg", inputs={"h_fg": H_FG_0C}, method="直接計算", assumptions="凝結水帶走的顯焓未另計（焓基準 0 °C）"))
    h_in = CP_DRY_AIR * (v1["T_air_in_k"] - 273.15) + v1["W_air_in"] * (H_FG_0C + CP_VAPOR * (v1["T_air_in_k"] - 273.15))
    h_out = CP_DRY_AIR * (v1["T_supply_air_k"] - 273.15) + v1["W_supply_air"] * (H_FG_0C + CP_VAPOR * (v1["T_supply_air_k"] - 273.15))
    add(_row("DV07", "空氣側能量：全熱 = 乾空氣流率 × 焓降", expected=m_da * (h_in - h_out), model=v1["Q_fcu_total_w"], unit="W",
             formula="Q_total = ṁ_da·(h_in − h_out)，h = 1006·t + W·(2 501 000 + 1860·t)", inputs={"h_in": h_in, "h_out": h_out},
             method="以進出風溫濕度手算焓", tol_rel=1e-6, tol_basis="兩台盤管出風混合後再算焓（焓對 W 線性，混合誤差 < 0.000001）"))
    da = d["dry_air"]
    add(_cond("DV07", "乾燥進風時濕盤管模型回到乾盤管（潛熱、凝結水、濕區比例皆為 0）",
              da["Q_fcu_latent_w"] == 0.0 and da["condensate_kg_s"] == 0.0 and da["fcu_wet_fraction"] == 0.0 and da["Q_fcu_sensible_w"] == da["Q_fcu_total_w"] > 0,
              formula="RH 20 %、進水 16 °C：表面溫度高於露點", inputs=da, method="極限工況", vtype="物理"))
    # ---------------- DV08 壓縮機
    add(_row("DV08", "壓縮機電功率 = 冷媒側壓縮功 ÷ 機電效率", expected=v1["W_r_w"] / p["eta_em"], model=v1["P_comp_el_w"], unit="W",
             formula="P_el = W_r / η_em", inputs={"W_r": v1["W_r_w"], "η_em": p["eta_em"]}, method="直接計算"))
    add(_row("DV08", "冷媒側能量：Q_c = Q_e + W_r", expected=v1["Q_e_cycle_w"] + v1["W_r_w"], model=v1["Q_c_cycle_w"], unit="W",
             formula="Q_c,cycle = Q_e,cycle + W_r", inputs={}, method="第一定律"))
    fr = d["frequency"]
    add(_cond("DV08", "頻率降低（60 → 50 Hz）時冷媒流率與電功率都下降", fr["f50"]["m_r_kg_s"] < fr["f60"]["m_r_kg_s"] and fr["f50"]["P_comp_el_w"] < fr["f60"]["P_comp_el_w"],
              formula="ṁ_r ∝ N·ρ_s·η_v（運轉點隨之移動）", inputs=fr, method="趨勢檢查", vtype="物理"))
    add(_cond("DV08", "30 Hz 低於已確認範圍：仍可計算但標示為探索情境", fr["f30_flagged"] and fr["f30_termination"] == "completed",
              formula="適用性說明含「不在已確認範圍」", inputs={"標示": fr["f30_flagged"]}, method="標示檢查"))
    # ---------------- DV09 換熱器、泵
    c_w = v1["m_cw_kg_s"] * p["cp_w"]
    eps = 1.0 - math.exp(-p["evap_ua"] / c_w)
    add(_row("DV09", "板式蒸發器 ε-NTU 熱量", expected=eps * c_w * (v1["T_evap_water_in_k"] - v1["Te_k"]), model=v1["Q_e_water_w"], unit="W",
             formula="Q = ε·ṁ·cp·(T_w,in − T_e)，ε = 1 − exp(−UA/(ṁ·cp))", inputs={"UA": p["evap_ua"], "ṁ·cp": c_w, "ε": eps},
             method="以求得的 Te 與進水溫手算", tol_rel=1e-9))
    mode = row["mode"]
    c_c = (p["out_flow"] * p["cp_air"]) if mode == "cool_air" else (v1["m_hw_kg_s"] * p["cp_w"])
    ua_c = p["out_ua"] if mode == "cool_air" else p["cond_ua"]
    t_in = bd["outdoor_k"] if mode == "cool_air" else v1["T_cond_water_in_k"]
    q_c = v1["Q_outdoor_reject_w"] if mode == "cool_air" else v1["Q_c_water_w"]
    add(_row("DV09", f"冷凝側 ε-NTU 熱量（{mode}）", expected=(1.0 - math.exp(-ua_c / c_c)) * c_c * (v1["Tc_k"] - t_in), model=q_c, unit="W",
             formula="Q = ε·C·(T_c − T_in)", inputs={"UA": ua_c, "C": c_c, "T_in": t_in}, method="以求得的 Tc 手算", tol_rel=1e-9))
    for name, value in (("蒸發器", row["R_evap_w"]), ("冷凝器", row["R_cond_w"])):
        add(_row("DV09", f"{name}能量殘差", expected=0.0, model=value, unit="W", formula="R = 冷媒側熱量 − 二次側換熱量", inputs={},
                 method="殘差對驗收標準", tol_abs=max(1.0, 1e-3 * abs(v1["Q_e_cycle_w"])), tol_rel=None,
                 tol_basis="物理殘差：max(1 W, 0.001·Q)（與第一階段相同）", vtype="數值"))
    pm = d["pump"]
    add(_row("DV09", "冰水泵流量：45 Hz 在 40、50 Hz 實測點之間線性內插", expected=(0.43 + p["flow50"]) / 2, model=pm["flow45"], unit="kg/s",
             formula="ṁ(45) = (ṁ(40) + ṁ(50))/2", inputs={"ṁ(40)": 0.43, "ṁ(50)": p["flow50"]}, method="線性內插", tol_rel=1e-12))
    add(_row("DV09", "冰水泵實功率 = 視在功率 × 功率因數（情境值）", expected=p["pump_s60"] * p["pump_pf"], model=pm["P60"], unit="W",
             formula="P = S·PF", inputs={"S": p["pump_s60"], "PF（情境）": p["pump_pf"]}, method="直接計算", assumptions="PF 為情境值，不是量測"))
    add(_row("DV09", "泵熱 = 水力功率 g·ṁ·H", expected=G * p["flow60"] * p["head"], model=pm["heat60"], unit="W", formula="Q = g·ṁ·H",
             inputs={"ṁ": p["flow60"], "H": p["head"]}, method="直接計算"))
    # ---------------- DV10 管路
    z, base = d["pipe"]["zero"], d["d01"]["D01-WQ"]
    for key in ("Te_k", "Tc_k", "Q_e_cycle_w", "P_comp_el_w"):
        add(_row("DV10", f"零壓降回到基準：{key}", expected=base[key], model=z[key], unit="", tol_abs=0.0, tol_rel=None,
                 tol_basis="零壓降時必須逐位元相同", formula="Δ = 0 時與未耦合模型相同", inputs={}, method="兩次執行比對", vtype="一致性",
                 independence=CONSISTENCY))
    dp = d["pipe"]["dp1"]
    add(_row("DV10", "有壓降時循環能量守恆：Q_c − Q_e − W_r", expected=0.0, model=dp["Q_c_cycle_w"] - dp["Q_e_cycle_w"] - dp["W_r_w"], unit="W",
             formula="Q_c,cycle = Q_e,cycle + W_r", inputs={"吸氣、排氣等效壓降": "各 1 K"}, method="第一定律", tol_abs=1e-6, tol_rel=None,
             tol_basis="浮點運算（絕對 0.000001 W）"))
    add(_cond("DV10", "有壓降時循環 COP 下降、冷媒流率下降，並標示為條件式研究",
              dp["Q_e_cycle_w"] / dp["W_r_w"] < z["Q_e_cycle_w"] / z["W_r_w"] and dp["m_r_kg_s"] < z["m_r_kg_s"] and "條件式研究" in dp["applicability"],
              formula="吸氣密度下降、壓比上升", inputs={"COP（零壓降）": z["Q_e_cycle_w"] / z["W_r_w"], "COP（各 1 K）": dp["Q_e_cycle_w"] / dp["W_r_w"]},
              method="趨勢與標示檢查", vtype="物理"))
    # ---------------- DV11 存量
    add(_row("DV11", "冷媒存量與運轉點耦合的質量守恆", expected=None, model=None, unit="kg", formula="Σ(ρ·V) = 充填量", inputs={},
             method="未實作", independence=PENDING, vtype="物理",
             reason="未耦合：實機內容積、儲液器、閥件與油中冷媒量未知，模型以指定過熱度／過冷度封閉，沒有可由存量決定的自由度。"
                    "第一階段 C04 的存量估算仍是獨立估算。"))
    # ---------------- DV12 收斂與長期能量平衡
    cv = d["convergence"]
    ratio = abs(cv[30]["cold_end"] - cv[15]["cold_end"]) / abs(cv[60]["cold_end"] - cv[30]["cold_end"])
    add(_row("DV12", "步長減半的差距比（60/30 s 對 30/15 s；二階法理論值 0.25）", expected=0.25, model=ratio, unit="1",
             formula="|T_30 − T_15| / |T_60 − T_30|", inputs={"T_60": cv[60]["cold_end"], "T_30": cv[30]["cold_end"], "T_15": cv[15]["cold_end"]},
             method="三種步長各跑 10 分鐘連續運轉", tol_abs=0.25, tol_rel=None, tol_basis="積分截斷：差距比 ≤ 0.5 即視為收斂", vtype="數值"))
    add(_row("DV12", "30 s 與 15 s 的壓縮機電能相對差", expected=cv[15]["E_comp"], model=cv[30]["E_comp"], unit="J", formula="E = ∫P dt",
             inputs={}, method="兩種步長比對", tol_rel=1e-4, tol_basis="積分截斷（相對 0.0001）", vtype="數值"))
    lg = d["long"]
    for key, label in (("cold_tank", "冰水桶"), ("hot_tank", "熱水桶"), ("room", "房間")):
        add(_row("DV12", f"1.5 小時（含啟停）{label}能量平衡殘差", expected=0.0, model=lg["residual"][key], unit="J",
                 formula="殘差 = 儲能變化 − 淨熱流積分", inputs={"儲能變化": lg["storage"][key]}, method="整段積分",
                 tol_abs=1e-9 * max(abs(lg["storage"][key]), 1.0), tol_rel=None, tol_basis="浮點累加（儲能變化的十億分之一）", vtype="數值"))
    # ---------------- DV13 定頻
    fx = d["fixed"]
    stops = [t for t, code in fx["events"] if code in ("stop", "limit_stop", "no_valid_mode")]
    starts = [t for t, code in fx["events"] if code == "start"]
    gaps = [min(s2_ - st for s2_ in starts if s2_ > st) for st in stops if any(s2_ > st for s2_ in starts)]
    add(_cond("DV13", "每次停機到下一次啟動至少間隔最短停機時間", bool(gaps) and min(gaps) >= fx["min_off"],
              formula="min(t_start − t_stop) ≥ t_min,off", inputs={"最短間隔": min(gaps) if gaps else None, "t_min,off": fx["min_off"]},
              method="由事件紀錄計算"))
    on, cold, dtc = fx["on"], fx["cold"], fx["dt"]
    start_ok = all(cold[int(t / dtc)] >= fx["cold_on"] for t in starts)
    stop_ok = all(cold[int(t / dtc)] <= fx["cold_off"] for t, code in fx["events"] if code == "stop")
    add(_cond("DV13", "啟動時冰水桶 ≥ 啟動溫度、一般停機時 ≤ 停機溫度", start_ok and stop_ok,
              formula="T_cold(t_start) ≥ T_on；T_cold(t_stop) ≤ T_off", inputs={"T_on": fx["cold_on"], "T_off": fx["cold_off"]},
              method="事件時間對時間序列"))
    edges = sum(1 for a, b in zip([False, *on], on) if b and not a)  # on 已不含最後一列的期末取樣
    add(_row("DV13", "啟動次數 = 時間序列的上升緣數 = 啟動事件數", expected=float(edges), model=float(fx["starts"]), unit="次",
             formula="計數", inputs={"啟動事件數": len(starts)}, method="三種計數互相比對", tol_abs=0.0, tol_rel=None,
             tol_basis="整數計數"))
    add(_cond("DV13", "事件時間都落在時間步上（控制器每步取樣一次）", all(t % dtc == 0 for t, _ in fx["events"]) and len(starts) == fx["starts"],
              formula="t_event mod Δt = 0", inputs={"Δt": dtc}, method="事件紀錄檢查"))
    # ---------------- DV14 變頻
    vf = d["vfd"]
    freq, von = vf["frequency"], vf["on"]
    running = [f for f, o in zip(freq, von) if o]
    add(_cond("DV14", "運轉中的頻率都在上下限內", bool(running) and all(vf["vfd_min"] - 1e-9 <= f <= vf["vfd_max"] + 1e-9 for f in running),
              formula="f_min ≤ f ≤ f_max", inputs={"f_min": vf["vfd_min"], "f_max": vf["vfd_max"], "實際範圍": [min(running), max(running)] if running else None},
              method="時間序列檢查"))
    steps = [abs(b - a) for a, b, oa, ob in zip(freq, freq[1:], von, von[1:]) if oa and ob]
    add(_cond("DV14", "連續運轉時每步頻率變化不超過變化率限制", bool(steps) and max(steps) <= vf["rate"] * vf["dt"] + 1e-9,
              formula="|Δf| ≤ (df/dt)_max·Δt", inputs={"最大變化": max(steps) if steps else None, "限制": vf["rate"] * vf["dt"]}, method="時間序列檢查"))
    first = [freq[int(t / vf["dt"])] for t, code in vf["events"] if code == "start"]
    add(_cond("DV14", "每次啟動都由最低頻率起步（無突跳）", bool(first) and all(f == vf["vfd_min"] for f in first),
              formula="f(t_start) = f_min", inputs={"啟動頻率": first}, method="事件時間對時間序列"))
    # 抗飽和：只看「飽和後有離開上限」分辨不出有沒有抗飽和（增益小、積分時間長時，沒有抗飽和也會離開）。
    # 所以用同一段紀錄的冰水桶溫度重放兩個控制器：(a) 模型的 PI（飽和時停止積分）、(b) 對照（飽和時照樣積分）。
    # 通過要同時成立：重放 (a) 與紀錄的頻率逐點相同、紀錄在誤差還沒反號時離開上限、對照 (b) 這時還卡在上限。
    # (b) 也離開了上限表示這個情境分辨不出來，列為待驗證，不算通過。
    check = "抗飽和（開迴路對照）：飽和在上限後及時離開，而且不做抗飽和的對照控制器吃同一段水溫時還卡在上限"
    formula = "重放 PI（條件積分）= 紀錄；離開上限時 T_cold − T_target > −死區；對照（持續積分）仍 = f_max"
    stops = {t for t, code in vf["events"] if code in ("limit_stop", "sensor_invalid")}
    spans, begin = [], None
    for i, (f, o) in enumerate(zip(freq, von)):
        if o and f == vf["vfd_max"]:
            begin = i if begin is None else begin
        elif begin is not None:
            if i - begin >= 2 and i * vf["dt"] not in stops:  # 至少連續兩個取樣才算飽和；被限制或感測失效打斷的不算
                spans.append((begin, i))
            begin = None
    replays = [_replay_pi(vf, a, b) for a, b in spans if von[b]]
    replays = [r for r in replays if r is not None]
    if vf["sample_s"] > vf["dt"] or vf["service"] == "heating":
        replays = []  # 重放只支援每步取樣、以冰水桶溫度為被控量的設定
    if replays:
        inputs = {"飽和段數": len(replays), "重放與紀錄的最大頻率差 Hz": max(r["mismatch"] for r in replays),
                  "離開上限時的誤差 K": [r["exit_error"] for r in replays], "離開上限時對照控制器的頻率 Hz": [r["windup_hz"] for r in replays],
                  "對照控制器的積分項 Hz": [r["windup_integral"] for r in replays], "上限 Hz": vf["vfd_max"],
                  "對照在該段之前與紀錄的最大差 Hz": [r["earlier_divergence_hz"] for r in replays]}
        faithful = all(r["mismatch"] <= 1e-9 for r in replays)
        left_in_time = all(r["exit_error"] > -vf["deadband"] for r in replays)
        discriminating = all(r["windup_hz"] == vf["vfd_max"] for r in replays)
        if faithful and left_in_time and not discriminating:
            add(_row("DV14", check, expected=None, model=None, unit="1", formula=formula, inputs=inputs, method="以紀錄的水溫重放兩個控制器",
                     independence=PENDING, reason="不做抗飽和的對照控制器在這個情境也離開了上限：這個情境分辨不出抗飽和有沒有作用"))
        else:
            add(_cond("DV14", check, faithful and left_in_time and discriminating, formula=formula, inputs=inputs,
                      method="以紀錄的水溫重放兩個控制器",
                      assumptions="開迴路對照：兩個控制器吃同一段紀錄的水溫；對照在該段之前若已與紀錄不同，閉迴路下的水溫會不一樣"))
    else:
        add(_row("DV14", check, expected=None, model=None, unit="1", formula=formula, inputs={}, method="以紀錄的水溫重放兩個控制器",
                 independence=PENDING, reason="這個情境沒有可重放的飽和段（沒有連續飽和在上限後仍運轉的時段，或取樣設定不支援重放）；由單元測試覆蓋"))
    du = d["dual"]
    modes = [(t, code) for t, code in du["events"] if code == "mode"]
    changes = sum(1 for a, b, oa, ob in zip(du["mode"], du["mode"][1:], du["on"], du["on"][1:]) if a != b and oa and ob)
    add(_row("DV14", "流路切換事件數 = 運轉中流路改變的次數", expected=float(changes), model=float(len(modes)), unit="次", formula="計數",
             inputs={}, method="事件紀錄對時間序列", tol_abs=0.0, tol_rel=None, tol_basis="整數計數"))
    # ---------------- DV15 能源與 COP
    v2 = s2["values"]
    for key, label in (("P_comp_el_w", "壓縮機電能"), ("Q_cool_useful_w", "有效冷量"), ("Q_e_cycle_w", "冷媒側冷量")):
        col = "E_" + key[:-2] + "_j"
        add(_row("DV15", f"一步累積：{label}", expected=row[col] + dt * (v1[key] + v2[key]) / 2, model=nxt[col], unit="J",
                 formula="E_{n+1} = E_n + Δt·(P_1 + P_2)/2", inputs={"E_n": row[col], "P_1": v1[key], "P_2": v2[key], "Δt": dt},
                 method="兩段功率手算", tol_rel=1e-12, tol_basis="同一輸入的浮點運算（相對兆分之一）"))
    e = lg["energies"]
    add(_row("DV15", "循環整段 COP = 冷媒側冷量 ÷ 冷媒側壓縮功", expected=e["Q_e_cycle_w"] / e["W_r_w"], model=lg["cop_cycle"], unit="1",
             formula="COP = E_e,cycle / W_r（能量比，不是瞬時 COP 的平均）", inputs={"E_e": e["Q_e_cycle_w"], "W_r": e["W_r_w"]},
             method="以模型的累積能量相除：檢查 COP 是能量比的定義；分子分母的邊界選取另由 DV16、DV17 與單元測試檢查",
             vtype="定義", independence=CONSISTENCY))
    known = sum(e[k] for k in ("P_comp_el_w", "P_cold_pump_w", "P_hot_pump_w", "P_fcu_fan_w", "P_outdoor_fan_w", "P_other_w") if e[k] is not None)
    add(_row("DV15", "系統冷房整段 COP = 有效冷量 ÷ 已知電能（部分邊界）", expected=e["Q_cool_useful_w"] / known, model=lg["cop_system"], unit="1",
             formula="COP = E_cool / ΣE_el,已知", inputs={"E_cool": e["Q_cool_useful_w"], "ΣE_el": known},
             method="以模型的累積能量相除（定義檢查）", assumptions="FCU 風機、室外風機與其他用電的功率未知，未含在分母",
             vtype="定義", independence=CONSISTENCY))
    de = du["energies"]
    dknown = sum(de[k] for k in ("P_comp_el_w", "P_cold_pump_w", "P_hot_pump_w", "P_fcu_fan_w", "P_outdoor_fan_w", "P_other_w") if de[k] is not None)
    add(_row("DV15", "雙效整段 COP = (有效冷量 + 有效熱量) ÷ 已知電能", expected=(de["Q_cool_useful_w"] + de["Q_heat_useful_w"]) / dknown,
             model=du["cop_dual"], unit="1", formula="COP_dual = (E_cool + E_heat) / ΣE_el", inputs={"E_heat（負載取熱）": de["Q_heat_useful_w"],
             "同時使用時間 s": du["simultaneous_s"]}, method="以模型的累積能量相除（定義檢查）",
             assumptions="排到室外的熱與熱水桶儲能變化不算有效熱", vtype="定義", independence=CONSISTENCY))
    add(_row("DV15", "冷凝熱去向不重複：Q_c = 進熱水 + 排室外", expected=e["Q_c_water_w"] + e["Q_outdoor_reject_w"], model=e["Q_c_cycle_w"], unit="J",
             formula="E_c,cycle = E_c,水 + E_室外", inputs={}, method="能量帳加總"))
    # ---------------- DV16 部分結果
    pt = d["partial"]
    add(_cond("DV16", "求解失敗：終止原因為 solver_failed、有效時間 0、沒有補值的時間點、COP 未定義",
              pt["failed"]["termination"] == "solver_failed" and pt["failed"]["valid"] == 0.0 and pt["failed"]["rows"] == 0 and pt["failed"]["cop"] is None,
              formula="第一個時間點就無法計算時沒有任何資料列", inputs=pt["failed"], method="關閉模型限制、室外溫度設為 76.85 °C、冰水桶 5 °C，冷媒側在第一個時間點無解（泵頻率沒有資料的情境已在建立時拒絕）"))
    mw = pt["midway"]
    add(_cond("DV16", "中途求解失敗：有效時間 = 最後一列的時間、累積能量停在最後一列、水桶能量平衡殘差 ≤ 0.000001 J",
              mw["termination"] == "solver_failed" and mw["rows"] >= 2 and mw["valid"] == mw["last_time"] and mw["energy_gap"] == 0.0
              and mw["residual"] is not None and mw["residual"] <= 1e-6,
              formula="失敗時間步不以上一步填補；能量與有效時間同一範圍", inputs=mw,
              method="關閉模型限制並把室外溫度設為 76.85 °C，冷媒側在第 3 個時間點無解"))
    add(_cond("DV16", "取消：終止原因為 cancelled、覆蓋率 = 有效時間 ÷ 要求時間、能量只累積到有效時間",
              pt["cancel"]["termination"] == "cancelled" and abs(pt["cancel"]["coverage"] - pt["cancel"]["valid"] / 600.0) < 1e-12
              and pt["cancel"]["E_end"] == pt["cancel"]["E_col"], formula="覆蓋率 = t_valid / t_requested", inputs=pt["cancel"],
              method="第 6 個時間步要求取消"))
    add(_cond("DV16", "功率因數未知：泵電能與時間序列的累計欄為未知（不是 0；起點的累計 0 是已知）、系統 COP 標為部分邊界並列出缺項",
              pt["unknown"]["E_pump"] is None and pt["unknown"]["column_none"] and pt["unknown"]["E_column"] == [0.0, None, None] and pt["unknown"]["status"] == "partial"
              and "冰水泵" in pt["unknown"]["missing"] and "冰水泵" not in pt["unknown"]["included"],
              formula="未知 ≠ 0", inputs={k: v for k, v in pt["unknown"].items() if k != "E_pump"}, method="改用未提供功率因數的參數"))
    # ---------------- DV17 公平性
    fa = d["fairness"]
    add(_cond("DV17", "輸入完全相同的兩次執行可直接比較", fa["same"]["comparable"] and not fa["same"]["reasons"], formula="無差異原因",
              inputs={}, method="同一情境跑兩次"))
    for key, label, text in (("load", "室內負載不同", "室內顯熱負載不同"), ("duration", "模擬時間不同", "模擬時間不同"),
                             ("proxy", "一方為乾盤管顯熱代理值", "代理"), ("storage", "期末冰水桶儲能差超過門檻", "儲能差超過"),
                             ("partial", "一方未跑完", "未跑完")):
        add(_cond("DV17", f"{label}時不可直接比較並說明原因", (not fa[key]["comparable"]) and any(text in r for r in fa[key]["reasons"]),
                  formula="comparable = False 且原因含關鍵說明", inputs={"原因": fa[key]["reasons"]}, method="刻意製造不公平條件"))
    add(_cond("DV17", "期末儲能不同時一律揭露", any("期末儲能不同" in x for x in fa["storage"]["disclosures"]), formula="揭露文字存在",
              inputs={"揭露": fa["storage"]["disclosures"]}, method="比較結果檢查"))
    # ---------------- DV18 存檔與重現
    ps = d["persistence"]
    add(_cond("DV18", "存檔後重新開啟並重跑：輸入指紋相同、時間序列逐位元相同", ps["saved_fp"] == ps["rerun_fp"] and ps["same_columns"],
              formula="指紋與數值相同", inputs={"指紋": ps["saved_fp"][:16] + "…"}, method="存檔 → 新工作區讀檔 → 重跑", independence=CONSISTENCY))
    add(_cond("DV18", "比較基準隨存檔還原，目前模型下的快照不標為舊快照", ps["baseline_restored"] and not ps["stale_now"],
              formula="baseline 還原、stale = False", inputs={}, method="讀檔檢查", independence=CONSISTENCY))
    add(_cond("DV18", "人工核對紀錄綁定輸入指紋：指紋改變即標為過期", (not ps["manual_current"]) and ps["manual_after_change"],
              formula="stale(同指紋) = False；stale(不同指紋) = True", inputs={}, method="以不同指紋查詢同一筆紀錄", independence=CONSISTENCY))
    add(_cond("DV18", "執行摘要帶模型版本與每個參數的來源等級；計算槽在完成後釋放",
              ps["model_version"].startswith("DYN2.QS/") and {"D", "E"} <= set(ps["sources"]) and ps["slot_free"] and ps["draft_unchanged_by_run"],
              formula="模型版本、來源等級、槽狀態", inputs={"來源等級": ps["sources"], "模型版本": ps["model_version"]}, method="摘要檢查",
              independence=CONSISTENCY))
    return rows


def build_dynamic_verification(service: DynamicService, cases: list[CaseDef],
                               phase1: Mapping[str, Mapping[str, Any]] | None = None) -> tuple[list[VerificationRow], dict[str, Any]]:
    """執行並產生驗證矩陣。

回傳：
    (驗證列, collect 的原始資料)。"""
    data = collect(service, cases, phase1)
    return build_rows(data), data
