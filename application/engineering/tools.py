"""工具目錄、跨頁傳值、案例及匯出。以鍵和單位雙重比對，禁止依欄位位置傳值。"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from io import StringIO

from domain.engineering.energy import ENERGY
from domain.engineering.fluid_properties import (
    PROFILES,
    REFRIGERANTS,
    automatic,
    resolve,
)
from domain.engineering.refrigeration_tools import PIPES, EQUIPMENT
from domain.engineering.building_loads import BUILDING, COLD
from domain.engineering.distribution import AIR, WATER_TOOLS
from domain.engineering.toolkit import Metric, Tool, series
from domain.units.toolbox import display
from domain.number_format import display_number as display_number, display_scientific as display_scientific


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
# 每張表以原欄位單位與順序保存。相同單位的各欄仍須能獨立辨認。
# 名稱、最大列數、欄名。上限與各計算模型的 series 契約相同。
_COMPRESSOR = ("工況", 2000, ("蒸發溫度", "冷凝溫度", "冷量", "輸入功率"))
TABLES = {
    "weather": ("小時", 10000, ("小時序號", "乾球溫度", "相對濕度")),
    "rooms": ("房間", 200, ("UA", "日射得熱", "照明與設備", "人數", "外氣量")),
    "cold": ("圍護面", 200, ("面積", "U 值", "鄰側溫度")),
    "branches": ("支路", 200, ("流量", "支路損失", "末端損失")),
    "pipe": ("管徑", 200, ("候選內徑",)),
    "split": ("支路", 100, ("冷量", "單位製冷量", "管徑", "長度", "淨高差")),
    "charge": ("元件", 300, ("容積", "氣相體積率", "液相密度", "氣相密度")),
    "map": _COMPRESSOR,
    "joint": _COMPRESSOR,
    "expansion": ("候選閥", 300, ("壓差下限", "壓差上限", "保證能力")),
    "rack": ("蒸發器", 100, ("冷量", "入口焓", "出口焓")),
    "bins": ("負載區間", 10000, ("需求冷量", "可用能力", "實際 COP", "時數")),
    "demand": ("時段", 100000, ("功率", "時段單價")),
    "mv": ("期間", 10000, ("基準度日", "基準耗電", "報告度日", "報告耗電")),
    "dynamic": ("小時", 8784, ("室外溫度", "顯熱得熱（含日射）")),
    "bom": ("材料", 500, ("數量", "單價", "耗損率")),
}


AUTO_TOOLS = {k: automatic(TOOLS[k]) for k in PROFILES}


def input_tool(key, raw):
    if key not in TOOLS:
        raise ValueError("查無此工具。")
    if key in AUTO_TOOLS and isinstance(raw, dict) and any(str(k).startswith("prop_") for k in raw):
        return AUTO_TOOLS[key]
    return TOOLS[key]


def table_fields(key, auto=False):
    name, limit, labels = TABLES[key]
    tool = AUTO_TOOLS[key] if auto else TOOLS[key]
    if key == "charge" and auto:
        labels = ("容積", "氣相體積率", "飽和絕壓")
    units = next(f.unit for f in tool.fields if f.key == "rows").split(",")
    return (
        name,
        limit,
        tuple((label, unit.strip()) for label, unit in zip(labels, units, strict=True)),
    )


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

    def present(self, system="SI"):
        """對原始結果作唯讀投影，換算前保留明細的完整精度。"""
        key = self.tool.key
        kind = {
            "duct": "air",
            "round": "air",
            "water": "water",
            "pipe": "water",
            "tower": "water",
            "split": "gas",
            "valve": "kv",
            "product": "heat",
        }.get(key, "")
        result = []
        for m in self.metrics:
            # 輸出同一物理量一次。跨工具傳遞仍使用完整原始值。
            if (key, m.unit) in {
                ("supply", "CFM"),
                ("duct", "Pa/m"),
                ("quick", "BTU/h"),
            } or (key == "water" and m.unit == "L/min" and system == "Imperial"):
                continue
            role = m.kind or ("electric" if m.key == "power" else kind)
            if m.columns:
                columns = [(name, display(0, u, system, role)[1]) for name, u in m.columns]
                rows = [
                    [display(x, u, system, role)[0] for x, (_, u) in zip(row, m.columns, strict=True)]
                    for row in m.rows
                ]
                result.append(Metric.table(m.label, columns, rows, m.value))
            else:
                v, u = display(m.value, m.unit, system, role)
                label = "需求 Cv" if role == "kv" and u == "Cv" else m.label
                result.append(Metric(label, v, u, m.key))
        return tuple(result)

    def csv(self, system="SI"):
        rows = [["工具", "類型", "名稱", "數值", "單位"]]
        for label, value in [
            ("計算條件", self.tool.basis),
            ("依據", self.tool.source),
            ("輸出單位", system),
        ]:
            rows.append([self.tool.title, "說明", label, value, ""])
        for f, v in zip(self.tool.fields, self.inputs, strict=True):
            if f.key == "rows":
                # 原始輸入表格依列輸出，單一儲存格不持有全年資料。
                for i, record in enumerate(series(v, len(f.unit.split(",")), 100000), 1):
                    rows.append(
                        [
                            self.tool.title,
                            "輸入",
                            f"{f.label} [{i}]",
                            ", ".join(map(str, record)),
                            f.unit,
                        ]
                    )
            else:
                rows.append([self.tool.title, "輸入", f.label, v, f.unit])
        for (name, unit), value in _cells(self.present(system)).items():
            rows.append([self.tool.title, "輸出", name, value, unit])
        return _csv(rows)


def _csv(rows):
    out = StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue()


def _cells(metrics):
    values = {}
    for m in metrics:
        if not m.rows:
            values[m.label, m.unit] = m.value
        for index, row in enumerate(m.rows, 1):
            for (col, unit), value in zip(m.columns, row, strict=True):
                values[f"{m.label} [{index}] {col}", unit] = value
    return values


@dataclass(frozen=True)
class Comparison:
    a: Result
    b: Result

    def rows(self, system):
        left, right = (_cells(r.present(system)) for r in (self.a, self.b))
        for name, unit in dict.fromkeys((*left, *right)):
            a, b = left.get((name, unit), "—"), right.get((name, unit), "—")
            delta = "—" if isinstance(a, str) or isinstance(b, str) else b - a
            yield (name, unit, a, b, delta)

    def csv(self, system="SI"):
        return _csv([("項目", "單位", "案例 A", "案例 B", "B − A"), *self.rows(system)])


@dataclass(frozen=True)
class Sweep:
    axis: str
    points: tuple[tuple[float, Result | None, str], ...]

    def grid(self, system, *, details=False):
        """先列出每個工況，完整匯出再附帶有工況及列號的明細。"""
        columns = {}
        rows = []
        extra = []
        for point, (x, result, error) in enumerate(self.points, 1):
            metrics = result.present(system) if result else ()
            summary = _cells(m for m in metrics if not m.rows)
            columns.update(dict.fromkeys(summary))
            rows.append((x, summary, error, f"工況 {point}"))
            if details:
                for metric in metrics:
                    headers = [(metric.label + " · " + n, u) for n, u in metric.columns]
                    columns.update(dict.fromkeys(headers))
                    for i, cells in enumerate(metric.rows, 1):
                        extra.append(
                            (
                                x,
                                dict(zip(headers, cells, strict=True)),
                                "",
                                f"工況 {point} · {metric.label} [{i}]",
                            )
                        )
        labels = [f"{n} ({u})" if u else n for n, u in columns]
        header = [self.axis, *labels, *(["資料列"] if extra else []), "錯誤"]
        data = [
            [
                x,
                *(values.get(c, "") for c in columns),
                *([label] if extra else []),
                error,
            ]
            for x, values, error, label in rows + extra
        ]
        if not details and any(row[-1] for row in data):
            header.insert(1, header.pop())
            for row in data:
                row.insert(1, row.pop())
        return header, data

    def csv(self, system="SI"):
        header, rows = self.grid(system, details=True)
        return _csv([header, *rows])


class ToolSuite:
    def __init__(self, engines, store):
        self.engines = engines
        self.store = store

    @staticmethod
    def parse(key, raw):
        fields = input_tool(key, raw).fields
        if not isinstance(raw, dict) or set(raw) != {f.key for f in fields}:
            raise ValueError("案例欄位或版本不符，請確認檔案。")
        if "prop_fluid" in raw and raw["prop_fluid"] not in REFRIGERANTS:
            raise ValueError("請從支援的冷媒清單選取。")
        return {f.key: f.value(raw[f.key]) for f in fields}

    def calculate(self, key, raw):
        parsed = self.parse(key, raw)
        tool = input_tool(key, parsed)
        args, details = parsed, []
        try:
            if tool is not TOOLS[key]:
                args, details = resolve(self.engines, TOOLS[key], parsed)
            metrics = tuple(tool.compute(self.engines, **args)) + tuple(details)
        except ArithmeticError as exc:
            raise ValueError("數值超出可計算範圍，請檢查輸入與單位。") from exc
        return Result(tool, tuple(parsed.values()), metrics)

    def save(self, key, raw, slot):
        values = self.parse(key, raw)
        for field in input_tool(key, values).fields:
            if field.key == "rows":
                series(values[field.key], len(field.unit.split(",")), TABLES[key][1])
        self.store.write(
            self._name(key, slot),
            {
                "schema": 1 if input_tool(key, values) is TOOLS[key] else 2,
                "tool": key,
                "inputs": values,
            },
        )

    def restore(self, key, slot):
        data = self.store.read(self._name(key, slot))
        if data is None:
            raise ValueError("此欄位尚未儲存案例。")
        schema = 1 if input_tool(key, data.get("inputs")) is TOOLS[key] else 2
        if data.get("schema") != schema or data.get("tool") != key:
            raise ValueError("案例版本或工具不符。")
        return self.parse(key, data.get("inputs"))

    @staticmethod
    def _name(key, slot):
        if key not in TOOLS or slot not in ("a", "b"):
            raise ValueError("請選擇有效的工具與案例。")
        return f"tool_{key}_{slot}"

    def comparison(self, key):
        return Comparison(*(self.calculate(key, self.restore(key, slot)) for slot in ("a", "b")))

    def compare(self, key, system="SI"):
        return self.comparison(key).csv(system)

    def scan(self, key, raw, axis, points):
        field = next(
            (f for f in input_tool(key, raw).fields if f.key == axis and not isinstance(f.default, str)),
            None,
        )
        if field is None:
            raise ValueError("須選擇數值欄位。")
        rows = []
        for (v,) in series(points, 1, 25):
            try:
                rows.append((v, self.calculate(key, {**raw, axis: v}), ""))
            except ValueError as exc:
                rows.append((v, None, str(exc)))
        return Sweep(f"輸入 · {field.label} ({field.unit})", tuple(rows))

    def sweep(self, key, raw, axis, points, system="SI"):
        return self.scan(key, raw, axis, points).csv(system)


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
        return text.strip("\r\n"), "已載入表格，請確認欄位順序及單位。"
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
    return (
        "\n".join(out),
        f"{location[1]} · UTC {location[8]} · 海拔 {location[9]} m · {len(rows)} 筆，僅轉入乾球與相對濕度。",
    )
