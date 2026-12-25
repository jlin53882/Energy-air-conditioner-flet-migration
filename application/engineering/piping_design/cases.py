"""案例快照（``piping-design-case/2.0``）：保存輸入、管徑與當時結果摘要，供載入、比較與匯出。

快照只存「輸入＋摘要」，不存沿程剖面；載入後以輸入重新計算，因此不會把過期物理結果當成最新。
1.0 版案例沒有膨脹閥位置，載入時一律視為室內機膨脹（當時唯一的算法），結果與原本相同。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol

from domain.engineering.piping_design import MODEL_VERSION
from domain.engineering.piping_design.catalog import CATALOG_VERSION, SIZE_IDS
from domain.engineering.piping_design.common import Metering
from domain.engineering.piping_design.heating import HeatingCombination
from domain.engineering.piping_design.inputs import PipeSelection, StudyConditions
from .inventory_view import ChargeInputs
from .session import PipingDesignSession, fingerprint

SCHEMA = "piping-design-case/2.0"
LEGACY_SCHEMA = "piping-design-case/1.0"
PREFIX = "pipedesign_"
MAX_NAME = 40


class CaseExistsError(ValueError):
    """同名（正規化後）案例已存在。"""

    def __init__(self, name: str) -> None:
        super().__init__(f"已有同名案例 {name}")
        self.name = name


class DocumentStore(Protocol):
    """案例文件儲存的最小介面（由組合根注入 ``JsonDocumentStore``）。"""

    def read(self, name: str) -> dict[str, Any] | None: ...

    def write(self, name: str, document: Any) -> None: ...

    def names(self, prefix: str = "") -> list[str]: ...


class CaseFormatError(ValueError):
    """案例文件格式不符。"""


def document_name(name: str) -> str:
    """把使用者案例名稱轉成合法文件名稱（小寫英數、底線、連字號）。

參數：
    name: 使用者輸入的名稱。

回傳：
    文件名稱（含前綴）。

引發：
    CaseFormatError：名稱為空時。"""
    cleaned = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "_" for ch in name.strip().lower())
    cleaned = cleaned.strip("_")[:MAX_NAME]
    if not cleaned:
        raise CaseFormatError("案例名稱只能使用英數、底線與連字號（請至少輸入一個英文字母或數字）")
    return PREFIX + cleaned


EXPORT_FILES = (("矩陣 CSV", "25 組管徑"), ("細管沿程 CSV", ""), ("吸氣管沿程 CSV", ""), ("結果 JSON", "輸入、管徑、摘要"),
                ("細管沿程圖 PNG", ""), ("吸氣管沿程圖 PNG", ""))
"""匯出會產生的檔案（名稱、說明），與 ``PipingServices.export`` 的輸出一致。"""
HEATING_EXPORT_FILES = (("暖房細管沿程 CSV", ""), ("暖房熱氣管沿程 CSV", ""))


def export_files(session: PipingDesignSession) -> tuple[tuple[str, str], ...]:
    """目前結果會匯出的檔案；有有效的暖房結果時多兩份沿程資料。"""
    return (*EXPORT_FILES, *(HEATING_EXPORT_FILES if isinstance(session.current_heating(), HeatingCombination) else ()))


def name_problem(name: str) -> str:
    """案例名稱的即時檢查（供輸入欄顯示錯誤）；空字串表示可用。

參數：
    name: 使用者輸入。

回傳：
    錯誤說明或空字串。"""
    text = name.strip()
    if not text:
        return "請輸入案例名稱"
    if any(not (ch.isascii() and (ch.isalnum() or ch in "-_")) for ch in text):
        return "案例名稱只能使用英數、底線與連字號"
    if not any(ch.isalnum() for ch in text):
        return "請至少輸入一個英文字母或數字"
    if len(text) > MAX_NAME:
        return f"案例名稱最多 {MAX_NAME} 個字元"
    return ""


def snapshot(session: PipingDesignSession, title: str) -> dict[str, Any]:
    """建立案例文件。

參數：
    session: 目前研究。
    title: 顯示名稱（可含中文）。

回傳：
    可序列化文件。"""
    summary = session.summary()
    return {
        "schema": SCHEMA,
        "title": title,
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_version": MODEL_VERSION,
        "catalog_version": CATALOG_VERSION,
        "fingerprint": session.current_fingerprint,
        "conditions": session.conditions.to_dict(),
        "selection": {"liquid": session.selection.liquid_size_id, "suction": session.selection.suction_size_id},
        **({"charge": session.charge.to_dict()} if session.charge.to_dict() else {}),
        "summary": None if summary is None or not session.can_export else {
            "valid": summary.valid, "cop": summary.cop, "delta_cop_percent": summary.delta_cop_percent,
            "liquid_dp_pa": summary.liquid_dp_pa, "suction_dp_pa": summary.suction_dp_pa,
            "liquid_min_subcooling_k": summary.liquid_min_subcooling_k,
            "thin_dp_share": summary.thin_dp_share, "reason": summary.reason,
            **({} if session.conditions.heating is None else {"heating_cop": summary.heating_cop}),
        },
    }


def parse(document: dict[str, Any]) -> tuple[StudyConditions, PipeSelection, str, dict[str, Any] | None]:
    """解析案例文件並驗證。

參數：
    document: 文件。

回傳：
    (條件, 管徑, 標題, 摘要)。

引發：
    CaseFormatError：schema 不符或欄位無效時。"""
    schema = document.get("schema")
    if schema not in (SCHEMA, LEGACY_SCHEMA):
        raise CaseFormatError(f"不是管路設計案例（schema = {document.get('schema')!r}）")
    try:
        conditions = StudyConditions.from_dict(document["conditions"] if schema == SCHEMA else
                                               {**document["conditions"], "metering": Metering.INDOOR.value})
        selection = PipeSelection(document["selection"]["liquid"], document["selection"]["suction"])
        conditions.validate()
    except (KeyError, TypeError, ValueError) as error:
        raise CaseFormatError(f"案例內容無效：{error}") from error
    if selection.liquid_size_id not in SIZE_IDS or selection.suction_size_id not in SIZE_IDS:
        raise CaseFormatError("案例的管徑不在管規表中")
    return conditions, selection, str(document.get("title", "")), _summary(document.get("summary"))


def _summary(raw: Any) -> dict[str, Any] | None:
    """舊摘要只供比較：不是有限數值的欄位視為缺值，不影響載入。"""
    if not isinstance(raw, dict):
        return None
    return {key: value if key in ("valid", "reason") or
            (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)) else None
            for key, value in raw.items()}


class CaseStore:
    """案例儲存（前綴 ``pipedesign_`` 的 JSON 文件）。"""

    def __init__(self, store: DocumentStore) -> None:
        """建立。

參數：
    store: 文件儲存。

回傳：
    無。"""
        self.store = store

    def save(self, session: PipingDesignSession, title: str, *, overwrite: bool = False) -> str:
        """儲存目前案例並記錄已儲存狀態。

參數：
    session: 目前研究。
    title: 顯示名稱。
    overwrite: 同名案例已存在時是否覆蓋。

回傳：
    文件名稱。

引發：
    CaseExistsError：同名案例已存在且未允許覆蓋時。
    CaseFormatError：草稿未提交或名稱不合法時。"""
        if session.draft_dirty:
            raise CaseFormatError("表單有尚未提交的輸入變更：請先按「計算」提交，或放棄修改後再儲存")
        if session.charge.errors():
            raise CaseFormatError("「冷媒存量」分頁有無效的輸入：請先更正，再儲存")
        name = document_name(title)
        if not overwrite and self.store.read(name) is not None:
            raise CaseExistsError(name)
        self.store.write(name, snapshot(session, title))
        session.saved_snapshot = fingerprint_of_inputs(session)
        return name

    def load(self, name: str, session: PipingDesignSession) -> dict[str, Any] | None:
        """載入案例：只還原輸入與管徑，結果須重新計算。

參數：
    name: 文件名稱。
    session: 要載入的研究。

回傳：
    先前保存的摘要（供與新結果比較）；沒有時為 None。

引發：
    CaseFormatError：文件不存在或格式不符。"""
        document = self.store.read(name)
        if document is None:
            raise CaseFormatError(f"找不到案例 {name}")
        conditions, selection, _title, summary = parse(document)
        try:
            charge = ChargeInputs.from_dict(document.get("charge", {}))
        except ValueError as error:
            raise CaseFormatError(f"案例內容無效：{error}") from error
        session.invalidate_work()
        session.set_conditions(conditions)
        session.set_selection(selection)
        session.charge = charge
        session.result = None
        session.auto_sizing = None
        session.result_fingerprint = None
        session.draft_dirty = False
        session.saved_snapshot = fingerprint_of_inputs(session)
        return summary

    def names(self) -> list[str]:
        """已儲存的案例名稱。

回傳：
    排序後的文件名稱。"""
        return self.store.names(PREFIX)


def fingerprint_of_inputs(session: PipingDesignSession) -> str:
    """輸入（物理條件＋管徑）的指紋，用於判斷未儲存的變更。

參數：
    session: 研究。

回傳：
    字串。"""
    charge = session.charge.to_dict()
    return "|".join((fingerprint(session.conditions), session.selection.liquid_size_id, session.selection.suction_size_id,
                     *((json.dumps(charge, sort_keys=True, ensure_ascii=False),) if charge else ())))


def has_unsaved_changes(session: PipingDesignSession) -> bool:
    """目前輸入是否與最後儲存或載入的不同。

參數：
    session: 研究。

回傳：
    布林。"""
    return session.saved_snapshot is not None and session.saved_snapshot != fingerprint_of_inputs(session) or (
        session.saved_snapshot is None and session.result is not None)


@dataclass(frozen=True)
class MetricDelta:
    """新舊摘要的一項差異。"""

    label: str
    old: float | None
    new: float | None

    @property
    def delta(self) -> float | None:
        """新減舊。

回傳：
    差值；任一側缺值時為 None。"""
        return None if self.old is None or self.new is None else self.new - self.old


def compare_summaries(old: dict[str, Any] | None, new: dict[str, Any] | None) -> list[MetricDelta]:
    """比較兩份摘要。

參數：
    old: 舊摘要。
    new: 新摘要。

回傳：
    差異列。"""
    labels = (("cop", "COP"), ("delta_cop_percent", "ΔCOP（%）"), ("liquid_dp_pa", "液管／細管總壓降（Pa）"),
              ("suction_dp_pa", "吸氣管總壓降（Pa）"), ("liquid_min_subcooling_k", "液管最低過冷度（K）"),
              ("thin_dp_share", "細管占可用壓差（比例）"), ("heating_cop", "暖房 COP"))
    rows = [MetricDelta(label, (old or {}).get(key), (new or {}).get(key)) for key, label in labels]
    # 過冷度與細管占比依膨脹閥位置擇一適用，暖房只有冷暖機才有；兩案都沒有的那項不列。
    return [row for row in rows if row.old is not None or row.new is not None or not row.label.startswith(("液管最低", "細管占", "暖房"))]
