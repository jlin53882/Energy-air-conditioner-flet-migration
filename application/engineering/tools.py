"""工具目錄、跨頁傳值、案例及匯出。以鍵和單位雙重比對，禁止依欄位位置傳值。"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from io import StringIO

from domain.engineering.energy import ENERGY
from domain.engineering.refrigeration_tools import PIPES, EQUIPMENT
from domain.engineering.building_loads import BUILDING, COLD
from domain.engineering.distribution import AIR, WATER_TOOLS
from domain.engineering.toolkit import Metric, Tool


GROUPS = {
    "空調與負荷": BUILDING,
    "冷庫": COLD,
    "通風與風管": AIR,
    "水系統": WATER_TOOLS,
    "冷媒管路": PIPES,
    "設備與循環": EQUIPMENT,
    "能源與報價": ENERGY,
}
TOOLS = {t.key: t for group in GROUPS.values() for t in group}
# 僅列出工程意義可對應的方向。傳遞前讓使用者看到將套用的欄位。
NEXT = {
    "map": ("plant", "hotwater"),
    "joint": ("plant", "hotwater"),
    "plant": ("bill", "tower"),
    "hotwater": ("water",),
    "split": ("expansion",),
    "rack": ("expansion",),
    "co2": ("water",),
    "hx": ("water",),
    "dynamic": ("bill", "carbon"),
    "bins": ("carbon",),
    "fan": ("carbon",),
    "filter": ("carbon",),
    "demand": ("carbon",),
    "quick": ("vent", "water"),
    "rooms": ("water", "supply"),
    "weather": ("rooms", "recovery", "insulate"),
    "coil": ("water",),
    "product": ("cold",),
    "cold": ("water", "expansion"),
    "vent": ("round", "filter"),
    "supply": ("duct", "round", "filter"),
    "duct": ("fan",),
    "round": ("fan",),
    "branches": ("fan", "pump"),
    "curve": ("fan",),
    "water": ("pipe", "pump", "valve", "tower"),
    "pipe": ("pump",),
}


@dataclass(frozen=True)
class Result:
    tool: Tool
    inputs: tuple
    metrics: tuple[Metric, ...]

    def transfers(self):
        values = {m.key: m for m in self.metrics if m.key}
        for key in NEXT.get(self.tool.key, ()):
            target = TOOLS[key]
            changes = {}
            for f in target.fields:
                m = values.get("flow" if "flow" in values and f.key in ("air", "water") else f.key)
                if key == "supply" and f.key == "kw":
                    m = values.get("sensible")
                if m and m.unit == f.unit:
                    try:
                        changes[f.key] = str(f.value(m.value))
                    except ValueError:
                        break
            else:
                if changes:
                    yield target, changes

    def csv(self):
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(["工具", "類型", "名稱", "數值", "單位"])
        for label, value in [("計算條件", self.tool.basis), ("依據", self.tool.source)]:
            writer.writerow([self.tool.title, "說明", label, value, ""])
        for f, v in zip(self.tool.fields, self.inputs, strict=True):
            writer.writerow([self.tool.title, "輸入", f.label, v, f.unit])
        for m in self.metrics:
            writer.writerow([self.tool.title, "輸出", m.label, m.value, m.unit])
        return output.getvalue()


class ToolSuite:
    def __init__(self, engines, store):
        self.engines = engines
        self.store = store

    @staticmethod
    def parse(key, raw):
        if key not in TOOLS:
            raise ValueError("查無此工具。")
        fields = TOOLS[key].fields
        if not isinstance(raw, dict) or set(raw) != {f.key for f in fields}:
            raise ValueError("案例欄位或版本不符，請確認檔案。")
        return {f.key: f.value(raw[f.key]) for f in fields}

    def calculate(self, key, raw):
        parsed = self.parse(key, raw)
        tool = TOOLS[key]
        try:
            metrics = tuple(tool.compute(self.engines, **parsed))
        except ArithmeticError as exc:
            raise ValueError("數值超出可計算範圍，請檢查輸入與單位。") from exc
        return Result(tool, tuple(parsed.values()), metrics)

    def save(self, key, raw, slot):
        values = self.parse(key, raw)
        self.store.write(self._name(key, slot), {"schema": 1, "tool": key, "inputs": values})

    def restore(self, key, slot):
        data = self.store.read(self._name(key, slot))
        if data is None:
            raise ValueError("此欄位尚未儲存案例。")
        if data.get("schema") != 1 or data.get("tool") != key:
            raise ValueError("案例版本或工具不符。")
        return self.parse(key, data.get("inputs"))

    @staticmethod
    def _name(key, slot):
        if key not in TOOLS or slot not in ("a", "b"):
            raise ValueError("請選擇有效的工具與案例。")
        return f"tool_{key}_{slot}"

    def compare(self, key):
        a, b = (self.calculate(key, self.restore(key, slot)) for slot in ("a", "b"))
        right = {(m.label, m.unit): m.value for m in b.metrics}
        lines = []
        for m in a.metrics:
            other = right.get((m.label, m.unit))
            if isinstance(m.value, str) or other is None or isinstance(other, str):
                continue
            lines.append(f"{m.label} ({m.unit})　{m.value:.6g} → {other:.6g}　{other - m.value:+.6g}")
        return "\n".join(lines) or "兩案沒有相同名稱及單位的數值。"

    def sweep(self, key, raw, axis, points):
        from domain.engineering.toolkit import series

        field = next((f for f in TOOLS[key].fields if f.key == axis and not isinstance(f.default, str)), None)
        if field is None:
            raise ValueError("須選擇數值欄位。")
        rows = []
        columns = {}
        for (v,) in series(points, 1, 25):
            try:
                result = self.calculate(key, {**raw, axis: v})
                row = {(m.label, m.unit): m.value for m in result.metrics if not isinstance(m.value, str)}
                columns.update(dict.fromkeys(row))
                rows.append((v, row, ""))
            except ValueError as exc:
                rows.append((v, {}, str(exc)))
        out = StringIO()
        writer = csv.writer(out)
        writer.writerow([f"{field.label} ({field.unit})", *(f"{name} ({unit})" for name, unit in columns), "錯誤"])
        for v, row, error in rows:
            writer.writerow([v, *(row.get(col, "") for col in columns), error])
        return out.getvalue()


def read_table(key, name, data):
    """解析使用者選取的表格。EPW 只接受單一、完整、逐時的氣象年。"""
    if not isinstance(data, bytes) or not 0 < len(data) <= 10_000_000:
        raise ValueError("請選擇 10 MB 以內的非空白檔案。")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("請先將檔案轉成 UTF-8。") from None
    if not name.lower().endswith(".epw"):
        if len(text) > 1_500_000:
            raise ValueError("輸入表格最多 150 萬字。")
        return text.strip(), "已載入表格，請確認欄位順序及單位。"
    if key != "weather":
        raise ValueError("EPW 請在逐時氣象工具載入。")
    from datetime import datetime, timedelta

    reader = csv.reader(StringIO(text))
    headers = [next(reader, []) for _ in range(8)]
    location = headers[0]
    if (
        len(location) < 10
        or location[0].strip().upper() != "LOCATION"
        or headers[7][:3] != ["DATA PERIODS", "1", "1"]
    ):
        raise ValueError("請提供單一時段、每小時一筆的標準 EPW 檔案。")
    rows = list(reader)
    if len(rows) not in (8760, 8784):
        raise ValueError(f"全年應有 8760 或 8784 小時，目前為 {len(rows)}。")
    start = datetime(2000 if len(rows) == 8784 else 2001, 1, 1)
    out = []
    for i, row in enumerate(rows):
        ref = start + timedelta(hours=i)
        try:
            # 典型氣象年可能由不同年份組成，依月、日與小時檢查時間連續性。
            if tuple(map(int, row[1:4])) != (ref.month, ref.day, ref.hour + 1):
                raise ValueError
            t, rh = float(row[6]), float(row[8])
            if not -90 <= t <= 65 or not 0 < rh <= 100:
                raise ValueError
        except (IndexError, ValueError):
            raise ValueError(f"EPW 第 {i + 9} 列時間不連續、缺測或超出範圍。") from None
        out.append(f"{i + 1},{t},{rh}")
    return "\n".join(
        out
    ), f"{location[1]} · UTC {location[8]} · 海拔 {location[9]} m · {len(rows)} 筆，僅轉入乾球與相對濕度。"
