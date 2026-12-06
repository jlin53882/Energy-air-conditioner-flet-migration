"""壓縮機類比效率擬合研究（選擇性；不取代第一階段固定效率基準模型）。

資料：ORNL／AHRI AREP #11 附錄 A 表 A1（Copeland ZP21K5E-PFV，R-410A，SH 20 °F、SC 15 °F，66 工況）作為擬合資料；
同型號壓縮機的 ORNL/TM-2013/414 重測表 A1 作為外部比對。兩份皆為 60 Hz 定速渦卷壓縮機的量熱計試驗，
不是本機 Hitachi E505DH-49A2W 的資料；擬合結果只能作為「類比推估」的效率趨勢，不得標為本機性能曲線，
也不能推導變頻特性。

流程：
1. 由轉錄表以物性服務反算各點 η_is = (h2s − h1)/(h2 − h1)、η_v = ṁ/(ρ_suc·V_d·n)、η_em = ṁ(h2 − h1)/P_el；
2. 先檢查資料分布與相關性（壓縮比、Te、Tc 彼此相關，不預設只用壓縮比）；
3. 以 SciPy 最小平方擬合數個候選式，計算擬合誤差、留一（LOO）與「整組蒸發溫度留出」（LOGO）交叉驗證；
4. 依 LOGO 誤差選式（相同時取參數較少者），檢查殘差、係數標準誤與設計矩陣條件數；
5. 以重測表做外部比對（RMSE、平均偏差、扣除平均偏差後的 RMSE）；
6. 在資料凸包內評估物理範圍（0 < η ≤ 1），凸包外一律標為外推。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
from scipy import linalg
from scipy.spatial import Delaunay

FLUID = "R410A"
F_TO_K = lambda t: (t - 32.0) * 5.0 / 9.0 + 273.15  # noqa: E731
TARGETS = (("eta_is", "等熵效率 η_is"), ("eta_v", "容積效率 η_v"), ("eta_em", "機電總效率 η_em"))
# 候選式：名稱 → (說明, 特徵函式)。x1 = Te/10、x2 = (Tc − 40)/10（°C），使係數量級相近、設計矩陣條件數較小。
CANDIDATES: dict[str, tuple[str, Callable[[Mapping[str, float]], list[float]]]] = {
    "const": ("η = c0（固定效率）", lambda r: [1.0]),
    "pr1": ("η = c0 + c1·PR", lambda r: [1.0, r["pr"]]),
    "pr2": ("η = c0 + c1·PR + c2·PR²", lambda r: [1.0, r["pr"], r["pr"] ** 2]),
    "tetc1": ("η = c0 + c1·x1 + c2·x2", lambda r: [1.0, r["x1"], r["x2"]]),
    "tetc2": ("η = c0 + c1·x1 + c2·x2 + c3·x1² + c4·x2² + c5·x1·x2", lambda r: [1.0, r["x1"], r["x2"], r["x1"] ** 2, r["x2"] ** 2, r["x1"] * r["x2"]]),
}
FEATURE_NOTE = "x1 = Te/10、x2 = (Tc − 40)/10（Te、Tc 為吸氣與排氣露點飽和溫度，°C）；PR = Pc/Pe（露點壓力比）"
StateFn = Callable[[str, Sequence[tuple[str, float]]], Mapping[str, Any]]


def derive_points(dataset: Mapping[str, Any], state: StateFn) -> list[dict[str, float]]:
    """由轉錄的量熱計表反算各工況的效率與狀態。

參數：
    dataset: ``literature-dataset/1.0`` 文件（rows、conditions）。
    state: 物性查詢（流體, 兩組已知 SI 性質）→ 狀態 dict。

回傳：
    各點 dict（te_c、tc_c、pr、eta_is、eta_v、eta_em、w_ref_w、p_el_w、eta_is_reported）。"""
    cond = dataset["conditions"]
    vd = cond["displacement_in3_rev"] * 0.0254 ** 3
    n = cond["displacement_ft3_h"] * 0.3048 ** 3 / 3600.0 / vd
    sh = cond["superheat_F"] / 1.8
    out = []
    for row in dataset["rows"]:
        te, tc = F_TO_K(row["suction_dew_F"]), F_TO_K(row["discharge_dew_F"])
        pe = float(state(FLUID, (("T", te), ("Q", 1.0)))["P"])
        pc = float(state(FLUID, (("T", tc), ("Q", 1.0)))["P"])
        s1 = state(FLUID, (("T", te + sh), ("P", pe)))
        h1, ent1, d1 = float(s1["H"]), float(s1["S"]), float(s1["D"])
        h2s = float(state(FLUID, (("P", pc), ("S", ent1)))["H"])
        h2 = float(state(FLUID, (("P", pc), ("T", F_TO_K(row["discharge_T_F"]))))["H"])
        m = row["mass_flow_lb_h"] * 0.45359237 / 3600.0
        te_c, tc_c = te - 273.15, tc - 273.15
        out.append({"te_c": te_c, "tc_c": tc_c, "pr": pc / pe, "x1": te_c / 10.0, "x2": (tc_c - 40.0) / 10.0,
                    "eta_is": (h2s - h1) / (h2 - h1), "eta_v": m / (d1 * vd * n), "eta_em": m * (h2 - h1) / row["power_w"],
                    "w_ref_w": m * (h2 - h1), "p_el_w": float(row["power_w"]), "eta_is_reported": row["isentropic_eff_pct"] / 100.0})
    return out


def _design(points: Sequence[Mapping[str, float]], name: str) -> np.ndarray:
    return np.array([CANDIDATES[name][1](p) for p in points], dtype=float)


def _fit(points: Sequence[Mapping[str, float]], key: str, name: str) -> np.ndarray:
    coef, *_ = linalg.lstsq(_design(points, name), np.array([p[key] for p in points]))
    return coef


def _rmse(values: Sequence[float]) -> float:
    return float(math.sqrt(sum(v * v for v in values) / len(values))) if values else float("nan")


def _cross_validation(points: Sequence[Mapping[str, float]], key: str, name: str) -> tuple[float, float]:
    """回傳（LOO RMSE, 整組 Te 留出 RMSE）。"""
    loo = []
    for i in range(len(points)):
        train = [p for j, p in enumerate(points) if j != i]
        loo.append(points[i][key] - float((_design([points[i]], name) @ _fit(train, key, name))[0]))
    logo = []
    for group in sorted({round(p["te_c"], 2) for p in points}):
        train = [p for p in points if round(p["te_c"], 2) != group]
        test = [p for p in points if round(p["te_c"], 2) == group]
        coef = _fit(train, key, name)
        logo += [p[key] - float((_design([p], name) @ coef)[0]) for p in test]
    return _rmse(loo), _rmse(logo)


def _correlations(points: Sequence[Mapping[str, float]]) -> dict[str, dict[str, float]]:
    cols = ("pr", "te_c", "tc_c", "eta_is", "eta_v", "eta_em")
    arr = {c: np.array([p[c] for p in points]) for c in cols}
    return {a: {b: round(float(np.corrcoef(arr[a], arr[b])[0, 1]), 3) for b in cols} for a in cols}


def _distribution(points: Sequence[Mapping[str, float]]) -> dict[str, Any]:
    def rng(key: str) -> list[float]:
        vals = [p[key] for p in points]
        return [min(vals), max(vals)]
    return {"count": len(points), "te_c": rng("te_c"), "tc_c": rng("tc_c"), "pr": rng("pr"),
            "te_levels": sorted({round(p["te_c"], 2) for p in points}), "tc_levels": sorted({round(p["tc_c"], 2) for p in points}),
            **{k: rng(k) for k, _ in TARGETS}}


def _standard_errors(points: Sequence[Mapping[str, float]], key: str, name: str, coef: np.ndarray) -> tuple[list[float], float]:
    x = _design(points, name)
    y = np.array([p[key] for p in points])
    dof = max(len(points) - len(coef), 1)
    sigma2 = float(((y - x @ coef) ** 2).sum()) / dof
    cov = sigma2 * linalg.pinv(x.T @ x)
    return [float(math.sqrt(max(v, 0.0))) for v in np.diag(cov)], float(np.linalg.cond(x))


def _hull(points: Sequence[Mapping[str, float]]) -> Delaunay:
    return Delaunay(np.array([[p["te_c"], p["tc_c"]] for p in points]))


def _inside(hull: Delaunay, te_c: float, tc_c: float) -> bool:
    return bool(hull.find_simplex(np.array([[te_c, tc_c]]))[0] >= 0)


def predict(model: Mapping[str, Any], te_c: float, tc_c: float, pr: float) -> float:
    """以擬合式預測效率。

參數：
    model: ``fit_target`` 回傳的 selected 模型（含 name、coefficients）。
    te_c: 蒸發露點溫度 °C。
    tc_c: 冷凝露點溫度 °C。
    pr: 壓縮比。

回傳：
    效率。"""
    row = {"te_c": te_c, "tc_c": tc_c, "pr": pr, "x1": te_c / 10.0, "x2": (tc_c - 40.0) / 10.0}
    return float(np.array(CANDIDATES[model["name"]][1](row)) @ np.array(model["coefficients"]))


def fit_target(points: Sequence[Mapping[str, float]], external: Sequence[Mapping[str, float]], key: str) -> dict[str, Any]:
    """單一效率的候選式比較與選式。

參數：
    points: 擬合資料點。
    external: 外部比對資料點。
    key: 效率鍵。

回傳：
    dict（candidates、selected、physical_check）。"""
    rows = []
    for name, (formula, _fn) in CANDIDATES.items():
        coef = _fit(points, key, name)
        resid = [p[key] - float((_design([p], name) @ coef)[0]) for p in points]
        loo, logo = _cross_validation(points, key, name)
        ext = [p[key] - float((_design([p], name) @ coef)[0]) for p in external]
        bias = sum(ext) / len(ext) if ext else float("nan")
        se, cond = _standard_errors(points, key, name, coef)
        rows.append({"name": name, "formula": formula, "n_params": len(coef), "coefficients": [float(c) for c in coef],
                     "std_errors": se, "condition_number": cond, "rmse": _rmse(resid), "max_abs_residual": max(abs(r) for r in resid),
                     "loo_rmse": loo, "logo_rmse": logo, "external_rmse": _rmse(ext), "external_bias": bias,
                     "external_rmse_bias_removed": _rmse([e - bias for e in ext]),
                     "residual_by_te": {f"{g:.2f}": round(sum(r for r, p in zip(resid, points) if round(p["te_c"], 2) == g)
                                                         / sum(1 for p in points if round(p["te_c"], 2) == g), 5)
                                        for g in sorted({round(p["te_c"], 2) for p in points})}})
    best = min(rows, key=lambda r: (round(r["logo_rmse"], 4), r["n_params"]))
    # 物理範圍：在資料凸包內的格點上檢查 0 < η ≤ 1；凸包外不檢查（外推本身即不採用）
    hull = _hull(points)
    lo_te, hi_te = min(p["te_c"] for p in points), max(p["te_c"] for p in points)
    lo_tc, hi_tc = min(p["tc_c"] for p in points), max(p["tc_c"] for p in points)
    pr_lookup = {(round(p["te_c"], 2), round(p["tc_c"], 2)): p["pr"] for p in points}
    grid = []
    for te in np.linspace(lo_te, hi_te, 21):
        for tc in np.linspace(lo_tc, hi_tc, 21):
            if _inside(hull, float(te), float(tc)):
                pr = pr_lookup.get((round(float(te), 2), round(float(tc), 2)))
                if pr is None and best["name"].startswith("pr"):
                    continue  # 壓縮比式只在資料點上檢查（格點的 PR 需另查物性）
                grid.append(predict(best, float(te), float(tc), pr if pr is not None else 0.0))
    physical = {"grid_points": len(grid), "min": min(grid) if grid else None, "max": max(grid) if grid else None,
                "within_0_1": bool(grid) and all(0.0 < g <= 1.0 for g in grid)}
    return {"candidates": rows, "selected": best, "physical_check": physical}


def power_relation(points: Sequence[Mapping[str, float]]) -> dict[str, Any]:
    """冷媒側壓縮功率 W_ref 與輸入電功率 P_el 的線性關係 P_el = a + b·W_ref（含留一交叉驗證）。

參數：
    points: 資料點。

回傳：
    dict。"""
    x = np.array([[1.0, p["w_ref_w"]] for p in points])
    y = np.array([p["p_el_w"] for p in points])
    coef, *_ = linalg.lstsq(x, y)
    resid = y - x @ coef
    loo = []
    for i in range(len(points)):
        mask = np.arange(len(points)) != i
        c, *_ = linalg.lstsq(x[mask], y[mask])
        loo.append(float(y[i] - x[i] @ c))
    ss_tot = float(((y - y.mean()) ** 2).sum())
    return {"formula": "P_el = a + b·W_ref", "a_w": float(coef[0]), "b": float(coef[1]), "r2": 1.0 - float((resid ** 2).sum()) / ss_tot,
            "rmse_w": _rmse(list(resid)), "loo_rmse_w": _rmse(loo),
            "note": ("截距 a 為負值，只是窄範圍線性擬合的數學結果，不能解讀為固定損失；斜率 b 表示冷媒側功率每增加 1 W 電功率增加約 b W""（增量機電效率約 1/b）。僅為此類比壓縮機的試驗關係，不可外推到資料範圍外。")}


def _with_predictions(point: Mapping[str, float], targets: Mapping[str, Any]) -> dict[str, float]:
    row = {k: round(v, 6) for k, v in point.items()}
    for key, t in targets.items():
        row[f"pred_{key}"] = round(predict(t["selected"], point["te_c"], point["tc_c"], point["pr"]), 6)
    return row


def run_compressor_fit_study(datasets: Mapping[str, Mapping[str, Any]], state: StateFn,
                             operating_points: Sequence[Mapping[str, Any]] = (), fixed: Mapping[str, float] | None = None) -> dict[str, Any]:
    """執行壓縮機類比效率擬合研究。

參數：
    datasets: {"fit": AREP #11 表, "external": TM-2013-414 表}。
    state: 物性查詢。
    operating_points: 欲評估的運轉點（label、te_c、tc_c、pr）；例如 C05 各變體。
    fixed: 第一階段固定效率（eta_is、eta_v、eta_em），供比較。

回傳：
    研究結果 dict（可序列化）。"""
    fit_ds, ext_ds = datasets["fit"], datasets["external"]
    points = derive_points(fit_ds, state)
    external = derive_points(ext_ds, state)
    hull = _hull(points)
    targets = {key: {"label": label, **fit_target(points, external, key)} for key, label in TARGETS}
    evaluated = []
    for op in operating_points:
        te_c, tc_c, pr = float(op["te_c"]), float(op["tc_c"]), float(op["pr"])
        inside = _inside(hull, te_c, tc_c)
        preds = {key: predict(t["selected"], te_c, tc_c, pr) for key, t in targets.items()}
        evaluated.append({"label": op["label"], "te_c": te_c, "tc_c": tc_c, "pr": pr, "inside_envelope": inside,
                          "predicted": preds, "fixed": dict(fixed or {}),
                          "warning": "" if inside else "外推：運轉點在類比資料的 Te–Tc 範圍（凸包）之外，擬合值不可採用。"})
    reproduce = max(abs(p["eta_is"] - p["eta_is_reported"]) for p in points)
    return {
        "schema_version": "compressor-fit-study/1.0",
        "status": "analog_only",
        "status_label": "類比推估（非本機性能曲線）",
        "datasets": {"fit": {"dataset_id": fit_ds.get("dataset_id"), "reference_id": fit_ds.get("reference_id"), "locator": fit_ds.get("locator")},
                     "external": {"dataset_id": ext_ds.get("dataset_id"), "reference_id": ext_ds.get("reference_id"), "locator": ext_ds.get("locator")}},
        "conditions": dict(fit_ds.get("conditions", {})),
        "feature_note": FEATURE_NOTE,
        "distribution": _distribution(points),
        "external_distribution": _distribution(external),
        "correlations": _correlations(points),
        "reproduction_max_diff_eta_is": reproduce,
        "targets": targets,
        "power_relation": power_relation(points),
        "operating_points": evaluated,
        "points": [_with_predictions(p, targets) for p in points],
        "external_points": [_with_predictions(p, targets) for p in external],
        "selection_rule": "依整組蒸發溫度留出（LOGO）交叉驗證 RMSE 選式；相同時取參數較少者。",
        "limitations": [
            "類比壓縮機為 Copeland ZP21K5E-PFV（60 Hz 定速、名目約 6.2 kW），本機為 Hitachi E505DH-49A2W（變頻、額定 12.9 kW），型號、尺寸、馬達與試驗條件皆不同。",
            "試驗條件固定 SH 20 °F（11.1 K）、SC 15 °F（8.3 K）、壓縮機室 95 °F；本模型的過熱度、過冷度與殼體散熱條件不同。",
            "資料只有單一轉速，不能推導頻率或轉速對效率的影響；頻率修正不在此擬合範圍。",
            "外部比對為同型號在不同量測配置下的重測，可檢查擬合的形狀，不代表其他壓縮機或本機的誤差。",
            "擬合式只在資料凸包（Te −12.2～12.8 °C、Tc 21.1～60.0 °C 的已測組合）內使用；凸包外為外推，不採用。",
            "溫度定義：資料表 Te、Tc 皆為露點飽和溫度；本模型 Te 為露點、Tc 為泡點（R410A 溫度滑移約 0.1 K），評估運轉點時直接代入，差異遠小於擬合誤差但仍屬近似。",
            "第一階段共同運轉點仍使用固定效率基準模型；本研究不改變任何案例結果。",
        ],
    }


def operating_points_from_c05(results: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """由 C05 結果取出各變體的 Te、Tc、壓縮比（未收斂的變體略過並不評估）。

參數：
    results: C05 ``CaseOutcome.results``（SystemResult 物件或已序列化 dict）。

回傳：
    運轉點清單。"""
    points = []
    for vid, item in (results or {}).items():
        if not (isinstance(item, Mapping) and "result" in item):
            continue
        res = item["result"]
        values = getattr(res, "values", None)
        if values is None and isinstance(res, Mapping):
            values = res.get("values")
        success = getattr(res, "success", None) if not isinstance(res, Mapping) else res.get("success")
        if not values or not success:
            continue
        points.append({"label": vid, "te_c": float(values["Te_k"]) - 273.15, "tc_c": float(values["Tc_k"]) - 273.15,
                       "pr": float(values["pressure_ratio"])})
    return points
