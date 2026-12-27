"""工程工具箱共用畫面。欄位與選單依目錄建構，表單狀態留在各工作階段。"""

from __future__ import annotations

import logging
import flet as ft

from application.engineering.tools import GROUPS, TOOLS, ToolSuite, read_table
from ..components.engineering_card import EngineeringCard
from ..theme import TOKENS, style_dropdown, style_text_field

LOG = logging.getLogger(__name__)


class EngineeringToolsView(ft.Column):
    def __init__(self, suite: ToolSuite, runner):
        super().__init__(expand=True, scroll=ft.ScrollMode.AUTO, spacing=14)
        self.suite = suite
        self.runner = runner
        self.drafts = {}
        self.fields = {}
        self.generation = 0
        self.tool_key = None

    def activate_route(self, route_key):
        if self.tool_key is not None:
            return
        self.category = style_dropdown(
            ft.Dropdown(
                label="系統",
                options=[ft.dropdown.Option(g) for g in GROUPS],
                on_select=lambda e: self.select(GROUPS[e.control.value][0].key),
                col={"xs": 12, "sm": 5},
            )
        )
        self.selector = style_dropdown(
            ft.Dropdown(
                label="工程工具", on_select=lambda e: self.select(e.control.value), col={"xs": 12, "sm": 7}
            )
        )
        self.slot = style_dropdown(
            ft.Dropdown(
                value="a", options=[ft.dropdown.Option(x, "案例 " + x.upper()) for x in ("a", "b")], width=120
            )
        )
        self.form = ft.ResponsiveRow(spacing=12, run_spacing=14)
        self.status = ft.Text(selectable=True)
        self.output = ft.Column(spacing=10)
        self.submit = ft.FilledButton("計算", icon=ft.Icons.CALCULATE_OUTLINED, on_click=self.perform_calculation)
        self.select(next(iter(TOOLS)))

    def values(self):
        return {k: f.value for k, f in self.fields.items()}

    def select(self, key, changes=None, reset=False):
        if self.tool_key is not None:
            self.drafts[self.tool_key] = self.values()
        self.tool_key = key
        tool = TOOLS[key]
        group = next(g for g, items in GROUPS.items() if tool in items)
        self.category.value = group
        self.selector.options = [ft.dropdown.Option(t.key, t.title) for t in GROUPS[group]]
        self.selector.value = key
        raw = {} if reset else self.drafts.get(key, {}).copy()
        raw.update(changes or {})
        self.fields = {}
        for field in tool.fields:
            table = isinstance(field.default, str)
            self.fields[field.key] = style_text_field(
                ft.TextField(
                    label=f"{field.label} ({field.unit})" if field.unit else field.label,
                    value=str(raw.get(field.key, field.default)),
                    multiline=table,
                    min_lines=3 if table else 1,
                    max_lines=7 if table else 1,
                    col=12 if table else {"xs": 12, "sm": 6, "lg": 4},
                    on_change=self.invalidate,
                )
            )
        self.form.controls = list(self.fields.values())
        numeric = [f for f in tool.fields if not isinstance(f.default, str)]
        self.axis = style_dropdown(
            ft.Dropdown(
                label="變動參數",
                options=[ft.dropdown.Option(f.key, f.label) for f in numeric],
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
        upload = ft.TextButton(
            "匯入 CSV、TSV 或 EPW" if key == "weather" else "匯入 CSV 或 TSV",
            on_click=self.import_table,
            visible="rows" in self.fields,
        )
        self.invalidate()
        if changes:
            self.status.value = (
                "已帶入 "
                + "、".join(f.label for f in tool.fields if f.key in changes)
                + "。請核對其餘參數再計算。"
            )
        self.controls = [
            EngineeringCard(
                "工程工具箱",
                ft.ResponsiveRow([self.category, self.selector]),
                "範例值可修改。多列數據可從試算表貼入，以逗號或 Tab 分隔，不含標題。",
            ),
            EngineeringCard(
                tool.title,
                ft.Column(
                    [
                        self.form,
                        upload,
                        scan,
                        ft.Text(tool.source, size=12, color=TOKENS.text_muted, selectable=True),
                        ft.Row(
                            [
                                self.submit,
                                ft.OutlinedButton(
                                    "還原範例", on_click=lambda e: self.select(self.tool_key, reset=True)
                                ),
                                self.slot,
                                ft.TextButton("儲存輸入", on_click=self.perform_save),
                                ft.TextButton("讀取", on_click=self.restore),
                                ft.TextButton("比較 A、B", on_click=lambda e: self.run(True)),
                            ],
                            wrap=True,
                        ),
                        self.status,
                    ],
                    spacing=14,
                ),
                tool.basis,
            ),
            self.output,
        ]

    def invalidate(self, event=None):
        self.generation += 1
        self.output.controls = []
        self.submit.disabled = False
        self.status.color = TOKENS.text_muted
        self.status.value = "輸入已變更，請重新計算。" if event else ""

    def perform_save(self, event=None):
        self.activate_route(None)
        try:
            self.suite.save(self.tool_key, self.values(), self.slot.value)
            self.status.color = TOKENS.primary
            self.status.value = f"已儲存本工具案例 {self.slot.value.upper()} 的輸入。"
        except (ValueError, OSError) as exc:
            self.failure(exc)

    def restore(self, event=None):
        try:
            self.select(self.tool_key, self.suite.restore(self.tool_key, self.slot.value))
        except (ValueError, OSError) as exc:
            self.failure(exc)

    def perform_calculation(self, event=None):
        self.activate_route(None)
        self.run(False)

    def run(self, compare, scan=False):
        if self.submit.disabled:
            return
        self.invalidate()
        generation, key, raw = self.generation, self.tool_key, self.values()
        axis, points = self.axis.value, self.points.value
        self.status.value = "正在比較已儲存案例…" if compare else "計算中…"
        self.submit.disabled = True

        def done(outcome):
            if generation != self.generation:
                return
            self.submit.disabled = False
            if outcome.error:
                self.failure(outcome.error)
            else:
                self.status.value = ""
                if scan:
                    self.output.controls = [EngineeringCard("掃描結果", self.report(outcome.value))]
                elif compare:
                    self.output.controls = [
                        EngineeringCard("已存案例 A → B 與差額", ft.Text(outcome.value, selectable=True))
                    ]
                else:
                    self.render_result(outcome.value)
            try:
                self.update()
            except RuntimeError:
                pass  # 頁面已經卸載

        try:

            def work():
                if scan:
                    return self.suite.sweep(key, raw, axis, points or "")
                return self.suite.compare(key) if compare else self.suite.calculate(key, raw)

            self.runner.submit(work, done)
        except Exception as exc:
            self.submit.disabled = False
            self.failure(exc)

    def failure(self, exc):
        self.status.color = TOKENS.error
        if isinstance(exc, (ValueError, OSError)):
            self.status.value = str(exc)
        else:
            LOG.error("工具計算失敗 %s", self.tool_key, exc_info=exc)
            self.status.value = "計算失敗，請確認相依套件與執行紀錄。"

    def render_result(self, result):
        cards = []
        for m in result.metrics:
            value = m.value if isinstance(m.value, str) else f"{m.value:.7g}"
            cards.append(
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Text(m.label, size=13, color=TOKENS.text_muted),
                            ft.Text(
                                f"{value} {m.unit}".strip(), size=16, selectable=True, weight=ft.FontWeight.W_500
                            ),
                        ],
                        spacing=4,
                    ),
                    col=12 if "\n" in value or len(value) > 20 else {"xs": 12, "sm": 6, "lg": 4},
                    padding=10,
                    bgcolor=TOKENS.surface,
                    border_radius=8,
                )
            )

        def go(target, changes):
            return lambda e: self.select(target.key, changes)

        links = [
            ft.OutlinedButton(
                "帶入" + t.title + "（" + "、".join(f.label for f in t.fields if f.key in changes) + "）",
                on_click=go(t, changes),
            )
            for t, changes in result.transfers()
        ]
        self.output.controls = [
            EngineeringCard(
                "計算結果",
                ft.Column(
                    [
                        ft.ResponsiveRow(cards),
                        ft.Row(links, wrap=True, visible=bool(links)),
                        self.report(result.csv()),
                    ]
                ),
            )
        ]

    def report(self, content):
        key = self.tool_key

        async def download(event):
            try:
                await ft.FilePicker().save_file(file_name=f"hvac_{key}.csv", src_bytes=content.encode("utf-8-sig"))
            except Exception as exc:
                self.failure(exc)

        return ft.Column(
            [
                ft.OutlinedButton("匯出 CSV", on_click=download),
                ft.ExpansionTile(
                    title=ft.Text("預覽與複製 CSV"),
                    controls=[ft.TextField(read_only=True, multiline=True, max_lines=10, value=content)],
                ),
            ]
        )

    async def import_table(self, event):
        import asyncio

        generation, key = self.generation, self.tool_key
        try:
            extensions = ["csv", "tsv"] + (["epw"] if key == "weather" else [])
            files = await ft.FilePicker().pick_files(
                file_type=ft.FilePickerFileType.CUSTOM, allowed_extensions=extensions, with_data=True
            )
            if not files or generation != self.generation:
                return
            rows, msg = await asyncio.to_thread(read_table, key, files[0].name, files[0].bytes)
            if generation == self.generation:
                self.invalidate()
                self.fields["rows"].value = rows
                self.status.value = msg
        except Exception as exc:
            if generation == self.generation:
                self.failure(exc)
