"""台灣一對一機型的配管限制與原廠追加冷媒規則。

一筆一個室外機型號（或說明書列為同一列的機種），數值逐頁核對自台灣原廠文件；沒有寫的欄位是 None，
畫面顯示「待核對」，不以其他品牌或海外版補值。追加量是原廠對整套系統的充填要求，不是該段管子裝的冷媒。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

RULES_VERSION = "oem-tw/2026-12-26"
CUSTOM_BRAND = "自行輸入"
LENGTH_TOLERANCE_M = 1e-9
"""長度比較的浮點容差，避免剛好等於上限時被判超限。"""


@dataclass(frozen=True)
class OemRule:
    """單一室外機的配管與追加規則；長度與高差單位 m，管徑為管規 ID。"""

    brand: str
    model: str
    refrigerant: str | None
    """文件只寫「依銘牌」或同時列兩種冷媒時為 None。"""
    liquid_size_id: str | None
    gas_size_id: str | None
    max_length_m: float | None
    max_height_m: float | None
    chargeless_m: float | None
    extra_g_per_m: float | None
    min_length_m: float | None = None
    max_height_outdoor_above_m: float | None = None
    """室外機較高時另有較嚴的高差上限；None 表示兩個方向相同。"""
    trap_every_m: float | None = None
    """室內機較低且高差達此值時，原廠要求每隔這麼高做一個存油彎。"""
    source: str = ""
    page: str = ""
    url: str = ""

    @property
    def key(self) -> str:
        """選單與存檔用的識別字。"""
        return f"{self.brand}|{self.model}"


@dataclass(frozen=True)
class OemAssessment:
    """某套配管對某型號規則的核對結果。"""

    violations: tuple[str, ...]
    """超出原廠限制的項目；有任何一項就不提供追加量。"""
    pending: tuple[str, ...]
    """文件沒有寫、無法核對的項目。"""
    notes: tuple[str, ...]
    excess_length_m: float | None
    extra_charge_g: float | None
    """追加量；超限或缺資料時為 None，不是 0。"""


SIZES = {"2": "acr_1_4", "3": "acr_3_8", "4": "acr_1_2", "5": "acr_5_8"}
_PANASONIC = "變頻分離式冷(暖)氣機 安裝‧使用說明書"
_PMST = "https://pmst.panasonic.com.tw/PSMIOUT/DL/DLFiles/"
_HOTAI = "https://www.hotaidev.com.tw/catalog/"


def _group(brand: str, template: str, sizes: Iterable[tuple[str, str]], refrigerant: str | None, max_length: float,
           max_height: float, free: float | None, rate: float | None, **extra) -> list[OemRule]:
    """同一列限制的多個級數；``sizes`` 為 (級數, 細粗管分數)。"""
    return [OemRule(brand, template.format(grade), refrigerant, SIZES[pipes[0]], SIZES[pipes[1]], max_length, max_height,
                    free, rate, **extra) for grade, pipes in sizes]


def _panasonic(series: str, page: str, url: str, small, large) -> list[OemRule]:
    common = {"min_length_m": 2.0, "trap_every_m": 10.0, "source": f"{_PANASONIC} {series}", "page": page, "url": _PMST + url}
    rules = _group("Panasonic", f"CU-{series}{{}} 機種", small, None, 20, 15, 8, 12, **common)
    for sizes, rate in large:
        rules += _group("Panasonic", f"CU-{series}{{}} 機種", sizes, None, 30, 20, 10, rate, **common)
    return rules


_SMALL = (("22", "23"), ("28", "23"), ("36", "23"), ("40", "24"), ("50", "24"))
_FUJITSU = {"source": "空調機 室外機組 安裝說明書 9377863607-02", "page": "PDF 2、5–6",
            "url": "https://www.fujitsu-general.com/shared/tw/pdf-fctw-support-inst-aocg022-028-036-040-050-063-071cmtc-01.pdf"}
_SAMPO = {"source": "聲寶變頻分離式冷暖氣機 使用說明書", "page": "PDF 20（印刷 19）",
          "url": "https://www.sampo.com.tw/upload/manual/47_635427696217428750.pdf"}


def _daikin(document: str, page: str) -> dict[str, str]:
    return {"source": f"產品型錄 {document}", "page": page, "url": f"{_HOTAI}{document}.pdf"}


OEM_RULES: tuple[OemRule, ...] = (
    *_group("大金", "RXM{}ZVLT", (("22", "23"), ("28", "23"), ("36", "23")), "R32", 20, 15, None, None,
            **_daikin("PCRTW2411A", "PDF 22（印刷 21）")),
    *_group("大金", "RXM{}ZVLT", (("41", "24"), ("50", "24")), "R32", 30, 20, None, None,
            **_daikin("PCRTW2411A", "PDF 22（印刷 21）")),
    *_group("大金", "RXM{}ZVLT", (("60", "24"), ("71", "24"), ("80", "25"), ("90", "25")), "R32", 30, 20, None, None,
            **_daikin("PCRTW2411A", "PDF 23（印刷 22）")),
    *_group("大金", "RXV{}ZVLT", (("22", "23"), ("28", "23")), "R32", 15, 12, None, None,
            **_daikin("PCRTW2414A", "PDF 22（印刷 21）")),
    *_group("大金", "RXV{}ZVLT", (("36", "23"),), "R32", 20, 15, None, None, **_daikin("PCRTW2414A", "PDF 22（印刷 21）")),
    *_group("大金", "RXV{}ZVLT", (("41", "24"), ("50", "24"), ("60", "24"), ("71", "25")), "R32", 30, 20, None, None,
            **_daikin("PCRTW2414A", "PDF 23（印刷 22）")),
    *_panasonic("LJ", "PDF 33、36", "2381/2381_H_25891.pdf", _SMALL, (((("63", "24"), ("71", "25")), 12),)),
    *_panasonic("LX", "PDF 38、41", "2382/2382_H_25890.pdf", _SMALL, (((("63", "24"), ("71", "25")), 12),)),
    *_panasonic("PX", "PDF 42、45", "2386/0_H_25901.pdf", _SMALL,
                (((("63", "24"), ("71", "25")), 12), ((("80", "25"), ("90", "25")), 20), ((("110", "35"),), 25))),
    *_group("富士通", "AOCG{}CMTC", (("022", "23"), ("028", "23"), ("036", "23"), ("040", "23"), ("050", "24"), ("063", "24")),
            "R32", 20, 15, 15, 20, **_FUJITSU),
    *_group("富士通", "AOCG{}CMTC", (("071", "24"),), "R32", 30, 25, 15, 20, **_FUJITSU),
    *_group("聲寶", "AU-T{}D", (("20", "23"), ("25", "23"), ("32", "23"), ("36", "24"), ("45", "24"), ("56", "25"),
                                ("63", "25"), ("71", "35")), "R410A", 15, 5, 10, 15, **_SAMPO),
)


def rule_by_key(key: str) -> OemRule | None:
    """以識別字取得內建規則。"""
    return next((rule for rule in OEM_RULES if rule.key == key), None)


def assess(rule: OemRule, *, length_m: float, net_height_m: float, fluid: str, liquid_size_id: str,
           gas_size_id: str) -> OemAssessment:
    """核對配管並計算原廠追加量；先檢查全部限制，超限或缺資料就不給數值。

參數：
    rule: 型號規則。
    length_m: 單程實際管長（不含彎頭等效長度）。
    net_height_m: 室內機高出室外機的高差（較低為負）。
    fluid: 目前研究的冷媒。
    liquid_size_id: 目前細管。
    gas_size_id: 目前粗管。

回傳：
    OemAssessment。

引發：
    ValueError：長度或規則數值不合理時。"""
    limits = (rule.max_length_m, rule.max_height_m, rule.chargeless_m, rule.extra_g_per_m, rule.min_length_m,
              rule.max_height_outdoor_above_m)
    if not length_m > 0 or any(value is not None and not value >= 0 for value in limits):
        raise ValueError("管長必須大於 0，規則數值不可為負。")
    height = abs(net_height_m)
    height_limit = rule.max_height_m
    if net_height_m < 0 and rule.max_height_outdoor_above_m is not None:
        height_limit = rule.max_height_outdoor_above_m
    violations, pending, notes = [], [], []

    def over(name: str, value: float, limit: float | None) -> None:
        if limit is None:
            pending.append(f"{name}上限")
        elif value > limit + LENGTH_TOLERANCE_M:
            violations.append(f"{name} {value:.4g} m 超過原廠上限 {limit:.4g} m")

    over("管長", length_m, rule.max_length_m)
    over("高差", height, height_limit)
    if rule.min_length_m is not None and length_m < rule.min_length_m - LENGTH_TOLERANCE_M:
        violations.append(f"管長 {length_m:.4g} m 短於原廠最短 {rule.min_length_m:.4g} m")
    for name, expected, actual in (("細管", rule.liquid_size_id, liquid_size_id), ("粗管", rule.gas_size_id, gas_size_id)):
        if expected is None:
            pending.append(f"{name}管徑")
        elif expected != actual:
            violations.append(f"{name}管徑與原廠指定不同")
    if rule.refrigerant is None:
        pending.append("冷媒種類（依銘牌）")
    elif rule.refrigerant.upper() != fluid.strip().upper():
        violations.append(f"原廠冷媒為 {rule.refrigerant}，目前為 {fluid}")
    if rule.trap_every_m is not None and net_height_m <= -rule.trap_every_m:
        notes.append(f"室內機較低且高差達 {rule.trap_every_m:.4g} m：原廠要求每 {rule.trap_every_m:.4g} m 做一個 S 形存油彎")
    excess = None if rule.chargeless_m is None else max(0.0, length_m - rule.chargeless_m)
    if rule.chargeless_m is None:
        pending.append("免追加長度")
    if rule.extra_g_per_m is None:
        pending.append("每公尺追加量")
    known = excess is not None and rule.extra_g_per_m is not None
    charge = excess * rule.extra_g_per_m if known and not violations else None
    return OemAssessment(tuple(violations), tuple(pending), tuple(notes), excess, charge)
