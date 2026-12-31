"""工程工具箱共用畫面。欄位與選單依目錄建構，表單狀態留在各工作階段。"""

from __future__ import annotations

import logging
import flet as ft

from application.engineering.tools import (
    GROUPS,
    display_number,
    display_scientific,
    TOOLS,
    ToolSuite,
    read_table,
    Comparison,
    Sweep,
    table_fields,
    AUTO_TOOLS,
    REFRIGERANTS,
    input_tool,
)
from ..components.record_editor import RecordEditor
from ..components.engineering_card import EngineeringCard
from ..theme import TOKENS, style_dropdown, style_text_field

LOG = logging.getLogger(__name__)


class EngineeringToolsView(ft.Column):
    def __init__(self, suite: ToolSuite, runner):
        super().__init__(expand=True, scroll=ft.ScrollMode.AUTO, spacing=14)
        self.suite = suite
        self.runner = runner
        self.drafts = {}
        self.modes = {}
        self.auto = False
        self.fields = {}
        self.generation = 0
        self.tool_key = None
        self.system = "SI"
        self.snapshot = None
        self.comparing = False
        self.unit_label = ft.Text("輸出  ·  SI", color=TOKENS.primary, weight=ft.FontWeight.W_600)
        self.idle = ft.Column()

    def activate_route(self, route_key):
        if self.tool_key is not None:
            return
        self.category = style_dropdown(
            ft.Dropdown(
                label="系統",
                width=230,
                expanded_insets=ft.Padding.all(0),
                options=[ft.dropdown.Option(g) for g in GROUPS],
                on_select=lambda e: self.select(GROUPS[e.control.value][0].key),
                col={"xs": 12, "sm": 4},
            )
        )
        self.selector = style_dropdown(
            ft.Dropdown(
                label="工程工具",
                width=320,
                expanded_insets=ft.Padding.all(0),
                on_select=lambda e: self.select(e.control.value),
                col={"xs": 12, "sm": 6},
            )
        )
        self.slot = style_dropdown(
            ft.Dropdown(
                value="a",
                options=[ft.dropdown.Option(x, "案例 " + x.upper()) for x in ("a", "b")],
                width=120,
            )
        )
        self.form = ft.ResponsiveRow(spacing=12, run_spacing=14, breakpoints={"xs": 0, "sm": 390, "lg": 760})
        self.status = ft.Text(selectable=True)
        self.output = ft.Column(spacing=10)
        self.submit = ft.FilledButton(
            "計算", icon=ft.Icons.CALCULATE_OUTLINED, on_click=self.perform_calculation
        )
        self.select(next(iter(TOOLS)))

    def values(self):
        return {k: f.value for k, f in self.fields.items()}

    def toggle_properties(self, event):
        key = self.tool_key
        auto = bool(event.control.value)
        # 保留兩種模式各自的物性與不同格式的元件表，只同步共通工況。
        common = {f.key for f in AUTO_TOOLS[key].fields} & {f.key for f in TOOLS[key].fields}
        if key == "charge":
            common.discard("rows")
        self.select(key, {k: v for k, v in self.draft().items() if k in common}, auto=auto)
        self.status.value = "物性模式已切換，請核對條件再計算。"

    def draft(self):
        return {k: v.rows if isinstance(v, RecordEditor) else v.value for k, v in self.fields.items()}

    def select(self, key, changes=None, reset=False, auto=None):
        if self.tool_key is not None:
            self.drafts[self.tool_key, self.auto] = self.draft()
        if auto is None:
            auto = key in AUTO_TOOLS and (reset or self.modes.get(key, True))
        tool = AUTO_TOOLS[key] if auto else TOOLS[key]
        raw = {} if reset else self.drafts.get((key, auto), {}).copy()
        raw.update(changes or {})
        if "rows" in raw and isinstance(raw["rows"], str):
            # 壞掉的舊檔不可清掉目前表單。
            name, limit, columns = table_fields(key, auto)
            raw["rows"] = RecordEditor.parse(raw["rows"], columns, limit)
        self.auto = self.modes[key] = auto
        self.tool_key = key
        group = next(g for g, items in GROUPS.items() if TOOLS[key] in items)
        self.category.value = group
        self.selector.options = [ft.dropdown.Option(t.key, t.title) for t in GROUPS[group]]
        self.selector.value = key
        self.fields = {}
        for field in tool.fields:
            if field.key == "prop_fluid":
                self.fields[field.key] = style_dropdown(
                    ft.Dropdown(
                        label=field.label,
                        options=[ft.dropdown.Option(name) for name in REFRIGERANTS],
                        value=raw.get(field.key, field.default),
                        on_select=self.invalidate,
                        col=12,
                    )
                )
                continue
            if field.key == "rows":
                name, limit, columns = table_fields(key, auto)
                self.fields[field.key] = RecordEditor(
                    name,
                    columns,
                    raw.get(field.key, field.default),
                    limit=limit,
                    on_edit=self.invalidate,
                    on_import=self.import_table,
                    epw=key == "weather",
                )
                continue
            self.fields[field.key] = style_text_field(
                ft.TextField(
                    label=f"{field.label} ({field.unit})" if field.unit else field.label,
                    value=str(raw.get(field.key, field.default)),
                    col=12
                    if len(str(raw.get(field.key, field.default))) > 12 or len(field.unit) > 10
                    else {"xs": 12, "sm": 6},
                    on_change=self.invalidate,
                )
            )
        self.form.controls = list(self.fields.values())
        if key in AUTO_TOOLS:
            self.auto_switch = ft.Switch(
                label="依工況自動查物性", value=auto, on_change=self.toggle_properties
            )
            note = (
                "計算時由 CoolProp 取得物性，採用值列在結果中。"
                if auto
                else "目前使用手動物性，請核對數值與單位。"
            )
            if key == "charge":
                note += " 自動與手動的元件表分開保留。"
            self.form.controls.insert(
                0,
                ft.Column(
                    [
                        self.auto_switch,
                        ft.Text(note, size=12, color=TOKENS.text_secondary),
                    ],
                    col=12,
                    spacing=0,
                ),
            )
        numeric = [f for f in tool.fields if not isinstance(f.default, str)]
        self.axis = style_dropdown(
            ft.Dropdown(
                label="變動參數（沿用輸入單位）",
                width=300,
                expanded_insets=ft.Padding.all(0),
                options=[
                    ft.dropdown.Option(f.key, f"{f.label} ({f.unit})" if f.unit else f.label) for f in numeric
                ],
                value=numeric[0].key if numeric else None,
                on_select=self.invalidate,
            )
        )
        self.points = style_text_field(
            ft.TextField(
                label="每行一個試算值，最多 25 筆",
                multiline=True,
                min_lines=2,
                max_lines=5,
                on_change=self.invalidate,
            )
        )
        scan = ft.ExpansionTile(
            title=ft.Text("單一參數敏感度分析"),
            visible=bool(numeric),
            controls=[
                self.axis,
                self.points,
                ft.OutlinedButton("執行掃描", on_click=lambda e: self.run(False, scan=True)),
            ],
        )
        self.invalidate()
        if changes and not any(isinstance(v, list) for v in changes.values()):
            self.status.value = (
                "已帶入 "
                + "、".join(f.label for f in tool.fields if f.key in changes)
                + "。請核對其餘參數再計算。"
            )
        picker = ft.Container(
            content=ft.ResponsiveRow(
                [
                    self.category,
                    self.selector,
                    ft.Container(
                        self.unit_label,
                        col={"xs": 12, "sm": 2},
                        alignment=ft.Alignment.CENTER_LEFT,
                    ),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                run_spacing=10,
            ),
            padding=16,
            bgcolor=TOKENS.surface,
            border_radius=12,
            border=ft.Border.all(1, TOKENS.border),
        )
        form = EngineeringCard(
            tool.title,
            ft.Column(
                [
                    self.form,
                    ft.Row(
                        [
                            self.submit,
                            ft.TextButton(
                                "還原範例",
                                on_click=lambda e: self.select(self.tool_key, reset=True),
                            ),
                        ],
                        wrap=True,
                    ),
                    self.status,
                    ft.Divider(height=1, color=TOKENS.border),
                    ft.Row(
                        [
                            self.slot,
                            ft.TextButton("儲存", on_click=self.perform_save),
                            ft.TextButton("讀取", on_click=self.restore),
                            ft.TextButton("比較 A、B", on_click=lambda e: self.run(True)),
                        ],
                        wrap=True,
                        spacing=4,
                    ),
                    scan,
                ],
                spacing=10,
            ),
            tool.basis,
        )
        form.col = {"xs": 12, "lg": 6}
        self.idle.controls = [
            EngineeringCard(
                "計算前確認",
                ft.Column(
                    [
                        ft.Text(
                            "輸入依欄位標示。右上角切換 SI 或 Imperial 時，原始輸入、已存案例和計算工況均維持不變。",
                            color=TOKENS.text_secondary,
                        ),
                        ft.Text(
                            "每格輸入一個數值。大量資料可貼上 Excel 儲存格或匯入檔案。",
                            visible="rows" in self.fields,
                        ),
                        ft.Text(tool.source, size=13, selectable=True, color=TOKENS.primary),
                    ]
                ),
                icon=ft.Icons.INFO_OUTLINE,
            )
        ]
        self.controls = [
            picker,
            ft.ResponsiveRow(
                [
                    form,
                    ft.Column([self.idle, self.output], spacing=0, col={"xs": 12, "lg": 6}),
                ],
                spacing=16,
                run_spacing=16,
                breakpoints={"xs": 0, "lg": 920},
                vertical_alignment=ft.CrossAxisAlignment.START,
            ),
        ]

    def set_output_unit_system(self, system):
        if system not in ("SI", "Imperial"):
            raise ValueError("不支援的輸出單位。")
        self.system = system
        self.unit_label.value = f"輸出  ·  {system}"
        if self.snapshot is not None:
            self.render_result(self.snapshot)

    def invalidate(self, event=None):
        self.generation += 1
        self.comparing = False
        self.snapshot = None
        self.idle.visible = True
        self.output.controls = []
        self.submit.disabled = False
        self.status.color = TOKENS.text_muted
        self.status.value = "輸入已變更，請重新計算。" if event else ""

    def perform_save(self, event=None):
        self.activate_route(None)
        try:
            self.suite.save(self.tool_key, self.values(), self.slot.value)
            if self.comparing or isinstance(self.snapshot, Comparison):
                self.invalidate()
            self.status.color = TOKENS.primary
            self.status.value = f"已儲存本工具案例 {self.slot.value.upper()} 的輸入。"
        except (ValueError, OSError) as exc:
            self.failure(exc)

    def restore(self, event=None):
        try:
            raw = self.suite.restore(self.tool_key, self.slot.value)
            self.select(
                self.tool_key,
                raw,
                auto=input_tool(self.tool_key, raw) is not TOOLS[self.tool_key],
            )
        except (ValueError, OSError) as exc:
            self.failure(exc)

    def perform_calculation(self, event=None):
        self.activate_route(None)
        self.run(False)

    def run(self, compare, scan=False):
        if self.submit.disabled:
            return
        self.invalidate()
        self.comparing = compare
        try:
            raw = {} if compare else self.values()
        except ValueError as exc:
            self.comparing = False
            self.failure(exc)
            return
        generation, key = self.generation, self.tool_key
        axis, points = self.axis.value, self.points.value
        self.status.value = "正在比較已儲存案例…" if compare else "計算中…"
        self.submit.disabled = True

        def done(outcome):
            if generation != self.generation:
                return
            self.comparing = False
            self.submit.disabled = False
            if outcome.error:
                self.failure(outcome.error)
            else:
                self.status.value = ""
                self.render_result(outcome.value)
            try:
                self.update()
            except RuntimeError:
                pass  # 頁面已經卸載

        try:

            def work():
                if scan:
                    return self.suite.scan(key, raw, axis, points or "")
                return self.suite.comparison(key) if compare else self.suite.calculate(key, raw)

            self.runner.submit(work, done)
        except Exception as exc:
            self.submit.disabled = False
            self.failure(exc)

    def failure(self, exc):
        self.status.color = TOKENS.error
        if isinstance(exc, (ValueError, OSError)):
            self.status.value = display_scientific(str(exc))
        else:
            LOG.error("工具計算失敗 %s", self.tool_key, exc_info=exc)
            self.status.value = "計算失敗，請確認相依套件與執行紀錄。"

    def render_result(self, result):
        self.snapshot = result
        self.idle.visible = False
        try:
            if isinstance(result, Comparison):
                title = "已存案例 A → B"
                rows = list(result.rows(self.system))
                body = [_table(("項目", "單位", "A", "B", "差額"), rows)]
            elif isinstance(result, Sweep):
                title = "敏感度分析"
                body = [
                    _table(*result.grid(self.system), limit=25),
                    ft.Text(
                        "各工況摘要可橫向捲動，逐列明細收錄於 CSV。",
                        size=12,
                        color=TOKENS.text_secondary,
                    ),
                ]
            else:
                title = "計算結果"
                body = self.result_controls(result)
            body.append(self.report(result))
            self.output.controls = [
                EngineeringCard(
                    f"{title}  ·  {self.system}",
                    ft.Column(body, spacing=12),
                    icon=ft.Icons.INSIGHTS,
                )
            ]
        except (ValueError, ArithmeticError) as exc:
            self.output.controls = []
            self.failure(exc)

    def result_controls(self, result):
        items = []
        grids = []
        for m in result.present(self.system):
            if m.rows:
                headers = [f"{name} ({u})" if u else name for name, u in m.columns]
                grids.extend(
                    [
                        ft.Text(m.label, weight=ft.FontWeight.W_600),
                        _table(headers, m.rows),
                    ]
                )
            else:
                items.append(m)
        first, *others = items
        label = ft.Text(first.label, color=TOKENS.primary, size=13)
        value = ft.Text(
            f"{_format(first.value)} {first.unit}".strip(),
            size=23,
            weight=ft.FontWeight.W_600,
            selectable=True,
            color=TOKENS.primary,
        )
        summary = ft.Container(
            ft.Column([label, value], spacing=2),
            padding=14,
            bgcolor=TOKENS.primary_soft,
            border_radius=10,
        )
        details = [
            ft.Container(
                ft.Row(
                    [
                        ft.Text(m.label, expand=5, color=TOKENS.text_secondary, size=13),
                        ft.Text(
                            f"{_format(m.value)} {m.unit}".strip(),
                            expand=6,
                            text_align=ft.TextAlign.RIGHT,
                            weight=ft.FontWeight.W_500,
                            selectable=True,
                        ),
                    ]
                ),
                padding=ft.Padding.symmetric(horizontal=10, vertical=7),
                bgcolor=TOKENS.surface_variant if i % 2 else TOKENS.surface,
                border_radius=5,
            )
            for i, m in enumerate(others)
        ]

        def go(target, changes):
            return lambda e: self.select(target.key, changes)

        links = [
            ft.OutlinedButton(
                "帶入" + t.title,
                tooltip="、".join(f.label for f in t.fields if f.key in changes),
                on_click=go(t, changes),
            )
            for t, changes in result.transfers()
        ]
        return [
            summary,
            ft.Column(details, spacing=0),
            *grids,
            ft.Row(links, wrap=True, visible=bool(links)),
            ft.Text(
                result.tool.source,
                size=12,
                color=TOKENS.text_secondary,
                selectable=True,
            ),
        ]

    def report(self, result):
        key = self.tool_key
        system = self.system
        content = result.csv(system)

        async def download(event):
            try:
                await ft.FilePicker().save_file(
                    file_name=f"hvac_{key}_{system}.csv",
                    src_bytes=content.encode("utf-8-sig"),
                )
            except Exception as exc:
                self.failure(exc)

        return ft.Column(
            [
                ft.OutlinedButton("匯出 CSV", on_click=download),
                ft.ExpansionTile(
                    title=ft.Text(
                        "預覽與複製 CSV" if len(content) <= 32000 else "預覽前 32,000 字，匯出保留完整內容"
                    ),
                    controls=[
                        ft.TextField(
                            read_only=True,
                            multiline=True,
                            max_lines=10,
                            value=content[:32000],
                        )
                    ],
                ),
            ]
        )

    async def import_table(self, event):
        import asyncio

        generation, key = self.generation, self.tool_key
        try:
            extensions = ["csv", "tsv"] + (["epw"] if key == "weather" else [])
            files = await ft.FilePicker().pick_files(
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=extensions,
                with_data=True,
            )
            if not files or generation != self.generation:
                return
            rows, msg = await asyncio.to_thread(read_table, key, files[0].name, files[0].bytes)
            if generation == self.generation:
                self.fields["rows"].stage(rows, msg)
        except Exception as exc:
            if generation == self.generation:
                self.failure(exc)


def _format(value):
    if isinstance(value, str):
        return display_scientific(value)
    return display_number(value, '.7g')


def _table(headers, rows, limit=20):
    # 預覽限制只作用於控制項數量，保留完整 CSV。
    def line(cells, heading=False):
        return ft.Row(
            [
                ft.Text(
                    _format(v),
                    width=145 if i == 0 else 112,
                    weight=ft.FontWeight.W_600 if heading else None,
                    color=TOKENS.primary if heading else TOKENS.text_primary,
                    size=13,
                    selectable=True,
                )
                for i, v in enumerate(cells)
            ],
            spacing=10,
        )

    lines = [line(headers, True), ft.Divider(height=1, color=TOKENS.border)]
    lines.extend(line(row) for row in rows[:limit])
    return ft.Column(
        [
            ft.Row([ft.Column(lines, spacing=8)], scroll=ft.ScrollMode.AUTO),
            ft.Text(
                f"共 {len(rows)} 列，預覽前 {limit} 列。完整資料請匯出 CSV。",
                visible=len(rows) > limit,
                size=12,
                color=TOKENS.text_secondary,
            ),
        ]
    )
