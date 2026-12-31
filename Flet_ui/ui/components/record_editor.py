"""逐筆資料編輯器。頁面只建立可見列，欄位次序及換算由呼叫端提供。"""

import csv
from math import isfinite

from domain.number_format import display_scientific

import flet as ft

from ..theme import TOKENS, style_text_field


def _error(text, numeric=True):
    if not text.strip():
        return "請填寫"
    if any(c in text for c in ",，\t\r\n"):
        return "每格只填一個值"
    if numeric:
        try:
            if not isfinite(float(text)):
                return "須為有限數值"
        except ValueError:
            return "請輸入數字"
    return None


class RecordEditor(ft.Column):
    """有欄名的多列表單。變動通知綁在編輯器上，翻頁後的新欄位仍有效。"""

    page_size = 5

    def __init__(
        self,
        name,
        columns,
        data,
        *,
        limit=None,
        on_edit=None,
        on_import=None,
        epw=False,
        fixed=(),
        numeric=True,
        stacked=False,
    ):
        super().__init__(spacing=9, col=12)
        self.item_name = name
        self.columns = columns
        self.limit = limit
        self.fixed = fixed
        self.numeric = numeric
        self.stacked = stacked
        self.on_edit = on_edit
        self.on_import = on_import
        self.epw = epw
        self.start_index = 0
        self.rows = self.parse(data, columns, limit) if isinstance(data, str) else [list(row) for row in data]
        self.pending = None
        self.notice = ft.Text(size=12, color=TOKENS.error, visible=False)
        self.staged = ft.Column(visible=False)
        self.paste = style_text_field(
            ft.TextField(
                label="貼上 Excel 資料（不含標題）",
                multiline=True,
                min_lines=2,
                max_lines=4,
            )
        )
        self.paste_area = ft.Column(
            [
                ft.Text(
                    "欄位順序：" + "、".join(n for n, _ in columns),
                    size=12,
                    color=TOKENS.text_secondary,
                ),
                self.paste,
                ft.Row(
                    [
                        ft.OutlinedButton("預覽資料", on_click=self.preview_paste),
                        ft.TextButton("取消", on_click=self.cancel),
                    ],
                    wrap=True,
                ),
            ],
            visible=False,
        )
        self.render()

    @staticmethod
    def parse(text, columns, limit):
        """只在貼上、匯入與讀取舊案例時解析表格，驗證整份資料後才可套用。"""
        if len(text) > 1_500_000:
            raise ValueError("輸入表格最多 150 萬字。")
        data = []
        for line, source in enumerate(text.splitlines(), 1):
            if not source.strip() and "\t" not in source:
                continue
            try:
                row = next(csv.reader([source], delimiter="\t" if "\t" in source else ",", strict=True))
            except csv.Error:
                raise ValueError(f"第 {line} 列格式不正確。") from None
            if len(row) != len(columns):
                raise ValueError(f"第 {line} 列需要 {len(columns)} 欄，收到 {len(row)} 欄。")
            for val, (name, _) in zip(row, columns, strict=True):
                problem = _error(val)
                if problem:
                    raise ValueError(f"第 {line} 列「{name}」{problem}。")
            data.append([v.strip() for v in row])
            if limit and len(data) > limit:
                raise ValueError(f"最多 {limit:,} 筆資料。")
        if not data:
            raise ValueError("請至少輸入一筆資料。")
        return data

    @property
    def value(self):
        self.validate()
        return "\n".join(",".join(v.strip() for v in row) for row in self.rows)

    def validate(self):
        if self.pending is not None or self.paste_area.visible:
            raise ValueError("請先套用或取消待匯入的資料。")
        for i, row in enumerate(self.rows):
            for j, val in enumerate(row):
                problem = _error(val, self.numeric)
                if problem:
                    self.show(i)
                    self.cells[i, j].error = problem
                    raise ValueError(f"{self.item_name} {i + 1}「{self.columns[j][0]}」{problem}。")

    def changed(self):
        self.cancel()
        if self.on_edit:
            self.on_edit(self)

    def _edit(self, i, j, event):
        if self.cells.get((i, j)) is not event.control:
            return
        text = event.control.value or ""
        self.rows[i][j] = text
        event.control.error = _error(text, self.numeric)
        self.changed()

    def show(self, index):
        self.start_index = max(0, min(index, len(self.rows) - 1)) // self.page_size * self.page_size
        self.render()

    def jump(self, event):
        try:
            index = int(self.jump_field.value or "") - 1
            if 0 <= index < len(self.rows):
                self.show(index)
                return
        except ValueError:
            pass
        self.jump_field.error = f"1–{len(self.rows)}"

    def insert(self, index=None):
        if self.fixed or (self.limit and len(self.rows) >= self.limit):
            return
        if index is not None and not 0 <= index < len(self.rows):
            return
        if index is None:
            self.rows.append([""] * len(self.columns))
            index = len(self.rows) - 1
        else:
            self.rows.insert(index + 1, self.rows[index].copy())
            index += 1
        self.changed()
        self.show(index)

    def remove(self, index):
        if self.fixed or len(self.rows) == 1:
            return
        if not 0 <= index < len(self.rows):
            return
        self.rows.pop(index)
        self.changed()
        self.show(min(self.start_index, len(self.rows) - 1))

    def cancel(self, event=None):
        self.pending = None
        self.paste_area.visible = self.staged.visible = self.notice.visible = False
        self.paste.value = ""

    def begin_paste(self, event):
        self.changed()
        self.paste_area.visible = True

    def preview_paste(self, event):
        try:
            self.stage(self.paste.value or "")
        except ValueError as exc:
            self.notice.value = str(exc)
            self.notice.visible = True

    def stage(self, text, source=""):
        proposed = self.parse(text, self.columns, self.limit)
        preview = "  ·  ".join(f"{n} {v} {u}" for (n, u), v in zip(self.columns, proposed[0], strict=True))
        self.changed()
        self.pending = proposed
        self.notice.visible = self.paste_area.visible = False
        self.staged.controls = [
            ft.Text(
                f"即將取代目前 {len(self.rows):,} 筆，共匯入 {len(proposed):,} 筆",
                weight=ft.FontWeight.W_600,
            ),
            ft.Text(source, visible=bool(source), size=12),
            ft.Text(display_scientific(f"第一筆　{preview}"), size=13, selectable=True),
            ft.Row(
                [
                    ft.FilledButton("確認取代", on_click=self.apply_pending),
                    ft.TextButton("取消", on_click=self.cancel),
                ],
                wrap=True,
            ),
        ]
        self.staged.visible = True

    def apply_pending(self, event=None):
        if self.pending is not None:
            self.rows = self.pending
            self.cancel()
            self.changed()
            self.show(0)

    def render(self):
        self.cells = {}
        count = len(self.rows)
        full = bool(self.limit and count >= self.limit)
        end = min(count, self.start_index + self.page_size)
        controls = [
            ft.Row(
                [
                    ft.Text(
                        f"{self.item_name}資料",
                        expand=True,
                        weight=ft.FontWeight.W_600,
                        color=TOKENS.primary,
                    ),
                    ft.Text(f"共 {count:,} 筆", size=12, color=TOKENS.text_secondary),
                ]
            )
        ]
        if self.on_import:
            controls.extend(
                [
                    ft.Row(
                        [
                            ft.TextButton(
                                "貼上 Excel",
                                icon=ft.Icons.CONTENT_PASTE,
                                on_click=self.begin_paste,
                            ),
                            ft.TextButton(
                                "匯入 CSV / TSV" + (" / EPW" if self.epw else ""),
                                icon=ft.Icons.UPLOAD_FILE,
                                on_click=self.on_import,
                            ),
                        ],
                        wrap=True,
                        spacing=4,
                    ),
                    self.paste_area,
                    self.staged,
                ]
            )
        controls.append(self.notice)
        for i in range(self.start_index, end):
            fields = []
            for j, (name, unit) in enumerate(self.columns):
                cell = style_text_field(
                    ft.TextField(
                        label=f"{name} ({unit})" if unit and unit != name else name,
                        value=self.rows[i][j],
                        col={"xs": 12, "sm": 6, "lg": 4 if len(self.columns) > 2 else 6}
                        if len(self.columns) > 1 and not self.stacked
                        else 12,
                        keyboard_type=ft.KeyboardType.TEXT,
                        on_change=lambda e, i=i, j=j: self._edit(i, j, e),
                    )
                )
                self.cells[i, j] = cell
                fields.append(cell)
            row_name = self.fixed[i] if self.fixed else f"{self.item_name} {i + 1}"
            actions = [ft.Text(row_name, expand=True, weight=ft.FontWeight.W_600, size=13)]
            if not self.fixed:
                actions += [
                    ft.IconButton(
                        ft.Icons.CONTENT_COPY,
                        tooltip=f"複製{row_name}",
                        disabled=full,
                        on_click=lambda e, i=i: self.insert(i),
                        icon_size=16,
                        width=34,
                        height=34,
                    ),
                    ft.IconButton(
                        ft.Icons.DELETE_OUTLINE,
                        tooltip=f"刪除{row_name}",
                        disabled=count == 1,
                        on_click=lambda e, i=i: self.remove(i),
                        icon_size=18,
                        width=34,
                        height=34,
                    ),
                ]
            grid = ft.ResponsiveRow(
                fields,
                spacing=10,
                run_spacing=14,
                breakpoints={"xs": 0, "sm": 310, "lg": 475},
            )
            controls.append(
                ft.Container(
                    ft.Column([ft.Row(actions, spacing=0), grid], spacing=8),
                    padding=12,
                    border_radius=10,
                    bgcolor=TOKENS.surface_variant,
                )
            )
        if count > self.page_size:
            self.jump_field = style_text_field(
                ft.TextField(label="跳至第幾筆", width=120, on_submit=self.jump)
            )
            controls.append(
                ft.Row(
                    [
                        ft.IconButton(
                            ft.Icons.CHEVRON_LEFT,
                            tooltip="上一頁",
                            disabled=self.start_index == 0,
                            on_click=lambda e: self.show(self.start_index - 1),
                        ),
                        ft.Text(f"{self.start_index + 1}–{end} / {count:,}"),
                        ft.IconButton(
                            ft.Icons.CHEVRON_RIGHT,
                            tooltip="下一頁",
                            disabled=end == count,
                            on_click=lambda e: self.show(end),
                        ),
                        self.jump_field,
                        ft.TextButton("前往", on_click=self.jump),
                    ],
                    wrap=True,
                    spacing=2,
                )
            )
        if not self.fixed:
            controls.append(
                ft.OutlinedButton(
                    f"新增{self.item_name}",
                    icon=ft.Icons.ADD,
                    disabled=full,
                    on_click=lambda e: self.insert(),
                )
            )
        self.controls = controls


class LinkedRecords(RecordEditor):
    """將舊分析模組的各欄資料與逐列輸入對應，只有舊解析器使用序列字串。"""

    def __init__(self, name, entries, converter=None, **kwargs):
        from itertools import zip_longest

        self.entries = entries
        self.converter = converter
        columns = []
        selectors = []
        data = []
        for j, entry in enumerate(entries):
            label = entry["label_control"].value.split(" (")[0]
            unit = entry.get("unit")
            columns.append((label, unit.value if unit else ""))
            if unit and not unit.disabled:
                unit.on_select = lambda e, j=j: self.convert(j)
                unit.width = 132
                unit.border = ft.InputBorder.OUTLINE
                unit.label = label
                selectors.append(unit)
            data.append([v.strip() for v in entry["val"].value.split(",")])
        self.selectors = ft.Row(selectors, wrap=True, visible=bool(selectors))
        super().__init__(
            name,
            columns,
            zip_longest(*data, fillvalue=""),
            numeric=converter is not None,
            **kwargs,
        )

    def render(self):
        super().render()
        self.controls.insert(1, self.selectors)

    def changed(self):
        for j, entry in enumerate(self.entries):
            entry["val"].value = ", ".join(row[j].strip() for row in self.rows)
        super().changed()

    def convert(self, j):
        entry = self.entries[j]
        label, old = self.columns[j]
        unit = entry["unit"]
        new = unit.value
        if old == new:
            return
        converted = []
        code = entry["prop_code"]
        for i, row in enumerate(self.rows):
            try:
                if not row[j].strip():
                    converted.append("")
                    continue
                if _error(row[j]):
                    raise ValueError
                value = self.converter.convert_to_si(code, float(row[j]), old)
                target = self.converter.convert_from_si(code, value, new)
                if not isfinite(target):
                    raise ValueError
                converted.append(f"{target:.14g}")
            except (ValueError, ArithmeticError):
                unit.value = old
                self.show(i)
                self.notice.value = f"請先修正第 {i + 1} 筆的{label}再換算。"
                self.notice.visible = True
                return
        # 舊程式也可能直接設定內部欄位；換算時同步該次設定。
        raw = [v.strip() for v in entry["val"].value.split(",")]
        if raw != [row[j].strip() for row in self.rows]:
            try:
                raw = [
                    f"{self.converter.convert_from_si(code, self.converter.convert_to_si(code, float(v), old), new):.14g}"
                    if v
                    else ""
                    for v in raw
                ]
            except (ValueError, ArithmeticError):
                unit.value = old
                return
        else:
            raw = converted
        for row, value in zip(self.rows, converted, strict=True):
            row[j] = value
        entry["val"].value = ", ".join(raw)
        entry["label_control"].value = f"{label} ({new})"
        self.columns[j] = (label, new)
        self.notice.visible = False
        self.render()
