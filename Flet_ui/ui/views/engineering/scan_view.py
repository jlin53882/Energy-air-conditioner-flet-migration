"""單參數掃描：設定起點、終點與點數，背景逐點獨立計算；可取消、保留局部結果、匯出探索資料。

拖動滑桿只改輸入欄，按「執行掃描」才計算。失敗或未知的點在圖上留缺口，不插值。
"""

from __future__ import annotations

import asyncio
from typing import Any

import flet as ft

from application.engineering import exploration
from application.engineering.param_tools import limits

from ...theme import TOKENS, style_dropdown, style_text_field
from .presentation import fmt, to_display, to_display_value, to_si
from .whatif_rows import parse_number
from .widgets import PagedTable, button, caption, card, safe_update, text

APPLICABILITY = {"within": "適用範圍內", "outside": "超出適用範圍", "": "—"}


class ScanPanel:
    """掃描面板狀態（屬於試算分頁；切換案例時隨分頁重建）。"""

    def __init__(self, tab: Any) -> None:
        """建立。

參數：
            tab: ``WhatIfTab``。

回傳：
            無。"""
        self.tab = tab
        self.pid = ""
        self.start = self.stop = ""
        self.points = "7"
        self.metric = "cop:主機"
        self.result: dict[str, Any] | None = None
        self.progress = (0, 0)
        self.message = ""
        self.images: dict[tuple[str, str], bytes | None] = {}
        self.drawing: set[tuple[str, str]] = set()
        self.image_errors: dict[tuple[str, str], str] = {}
        self.progress_text = caption("")

    def _range(self, p: dict[str, Any]) -> tuple[float, float] | None:
        """可用的兩端範圍（顯示單位）；沒有完整上下限時 None。"""
        hard, research = limits(self.tab.session, str(p["parameter_id"]))
        for r in (*research, *([hard] if hard is not None else [])):
            low, high = to_display_value(p, r.low), to_display_value(p, r.high)
            if low is not None and high is not None and low < high:
                return low, high
        return None

    def _sync(self, p: dict[str, Any]) -> None:
        if self.pid == p["parameter_id"]:
            return
        self.pid = str(p["parameter_id"])
        span = self._range(p)
        self.start, self.stop = (fmt(span[0]), fmt(span[1])) if span else ("", "")
        self.message = ""

    # ------------------------------------------------------------ 畫面
    def render(self) -> list[ft.Control]:
        """面板內容。

回傳：
            控制項清單。"""
        tab = self.tab
        p = tab._find(tab.selected) if tab.selected else None
        if p is None:
            return [card("單參數掃描", caption("請先選一個參數。"))]
        if p.get("si_value") is None:
            return [card("單參數掃描", caption("此參數目前是未知值，沒有掃描基準；請先填入有依據的數值。"))]
        self._sync(p)
        disp, unit = to_display(p)
        start = style_text_field(ft.TextField(label=f"起點（{unit or '無因次'}）", value=self.start, width=150, dense=True,
                                              on_change=lambda e: setattr(self, "start", e.control.value)), dense=True)
        stop = style_text_field(ft.TextField(label=f"終點（{unit or '無因次'}）", value=self.stop, width=150, dense=True,
                                             on_change=lambda e: setattr(self, "stop", e.control.value)), dense=True)
        points = style_text_field(ft.TextField(label=f"點數（2–{exploration.MAX_SCAN_POINTS}）", value=self.points, width=130,
                                               dense=True, on_change=lambda e: setattr(self, "points", e.control.value)), dense=True)
        body: list[ft.Control] = [text(f"{p.get('name') or self.pid}（目前 {fmt(disp)}{' ' + unit if unit else ''}）",
                                       weight=ft.FontWeight.W_600), ft.Row([start, stop, points], wrap=True)]
        span = self._range(p)
        if span:
            body += [self._slider(span, start, stop), caption("滑桿只填起訖值，不會觸發計算。範圍為登錄的建議區間，不是安全界線。")]
        else:
            body.append(caption("此參數沒有完整的登錄範圍，請自行輸入合理的起訖值。"))
        busy = tab.session.busy_kind
        run = ft.Row([button("執行掃描", self.run, icon=ft.Icons.STACKED_LINE_CHART, primary=True, disabled=bool(busy))], wrap=True)
        if busy == "scan":
            done, total = self.progress
            self.progress_text = caption(f"掃描中 {done}／{total} 點（可按頁首「取消」，保留已完成的點）")
            run.controls += [ft.ProgressRing(width=16, height=16, stroke_width=2), self.progress_text]
        body.append(run)
        if self.message:
            body.append(caption(self.message, color=TOKENS.error))
        body.append(caption("每一點都以目前正式輸入獨立計算，只改這個參數；不寫入案例、人工紀錄或正式報告。"))
        out: list[ft.Control] = [card("單參數掃描（探索）", *body, icon=ft.Icons.STACKED_LINE_CHART)]
        if self.result is not None and self.result["parameter_id"] == self.pid:
            out.append(self._result_card(p))
        return out

    def _slider(self, span: tuple[float, float], start: ft.TextField, stop: ft.TextField) -> ft.Control:
        low, high = span

        def clamp(raw: str, default: float) -> float:
            try:
                return min(max(parse_number(raw.strip()), low), high)
            except ValueError:
                return default

        first, last = clamp(self.start, low), clamp(self.stop, high)

        def moved(e: Any) -> None:
            self.start, self.stop = fmt(e.control.start_value, 4), fmt(e.control.end_value, 4)
            start.value, stop.value = self.start, self.stop
            safe_update(start)
            safe_update(stop)

        return ft.RangeSlider(min=low, max=high, start_value=min(first, last), end_value=max(first, last), divisions=50, on_change=moved)

    # ------------------------------------------------------------ 執行
    def run(self, _e: Any = None) -> None:
        """送出掃描。

參數：
            _e: 事件（未使用）。

回傳：
            無。"""
        tab = self.tab
        s = tab.session
        p = tab._find(self.pid)
        try:
            if p is None:
                raise ValueError("請先選一個參數")
            low = to_si(p, parse_number(self.start.strip()))
            high = to_si(p, parse_number(self.stop.strip()))
            count = parse_number(self.points.strip())
            if count != int(count):
                raise ValueError("點數必須是整數")
            plan = exploration.prepare(s, self.pid, exploration.scan_values(low, high, int(count)), "scan")
        except (ValueError, RuntimeError) as exc:
            self.message = f"無法掃描：{exc}"
            tab.touch()
            return
        self.message, self.progress = "", (0, len(plan.values))

        def work() -> dict[str, Any]:
            return exploration.execute_scan(s, plan, lambda done, total: setattr(self, "progress", (done, total)))

        def done(outcome: Any) -> None:
            s.release_aux(plan.job)
            if plan.job.workspace_id != s.workspace_id:
                return  # 案例已切換：結果丟棄
            if outcome.error is not None:
                tab.ctx.alert(f"掃描失敗：{type(outcome.error).__name__}: {outcome.error}。正式案例沒有改變。")
            else:
                self.result, self.images = outcome.value, {}
                self.drawing, self.image_errors = set(), {}
                tab.ctx.notify(f"掃描完成 {outcome.value['completed_points']}／{outcome.value['requested_points']} 點（探索資料）。")
            tab.touch()

        tab.touch()
        self._poll()
        try:
            tab.ctx.runner.submit(work, done)
        except Exception as exc:  # noqa: BLE001 - 無法送出時要釋放計算槽
            s.release_aux(plan.job)
            self.message = f"無法送出掃描：{exc}"
            tab.touch()

    def _poll(self) -> None:
        """掃描期間更新進度文字（只在已掛載時）。"""
        try:
            page = self.tab.root.page if self.tab.root is not None else None
        except RuntimeError:
            page = None
        if page is None or not hasattr(page, "run_task"):
            return

        async def loop() -> None:
            while self.tab.session.busy_kind == "scan":
                done, total = self.progress
                self.progress_text.value = f"掃描中 {done}／{total} 點（可按頁首「取消」，保留已完成的點）"
                safe_update(self.progress_text)
                await asyncio.sleep(0.5)

        page.run_task(loop)

    # ------------------------------------------------------------ 結果
    def _result_card(self, p: dict[str, Any]) -> ft.Control:
        scan, tab = self.result, self.tab
        assert scan is not None
        label, unit = next((lab, u) for key, lab, u in exploration.SCAN_METRICS if key == self.metric)
        xs, ys, outside = exploration.scan_series(scan, tab.variant, self.metric)
        shown = [to_display_value(p, x) for x in xs]
        scopes = exploration.scan_scopes(scan, tab.variant, self.metric)
        partial = [s is not None and s[0] != "complete" for s in scopes]
        mixed = len({s for s in scopes if s is not None}) > 1
        _disp, x_unit = to_display(p)
        picker = style_dropdown(ft.Dropdown(label="Y 軸", value=self.metric, width=220,
                                            options=[ft.dropdown.Option(k, lab) for k, lab, _u in exploration.SCAN_METRICS],
                                            on_select=lambda e: self._set_metric(e.control.value)))
        body: list[ft.Control] = [picker]
        if scan["input_fingerprint"] != tab.session.fingerprint:
            body.append(caption("掃描之後正式輸入已改變：這是舊輸入下的探索資料。", color=TOKENS.warning))
        if scan["cancelled"]:
            body.append(caption(f"已取消：只完成 {scan['completed_points']}／{scan['requested_points']} 點。", color=TOKENS.warning))
        if any(partial):
            missing = sorted({name for s in scopes if s is not None for name in s[2]})
            body.append(caption(f"部分邊界 COP：分母未含 {'、'.join(missing) or '部分項目'}，不是完整 COP。", color=TOKENS.warning))
        if mixed:
            body.append(caption("各掃描點的分母範圍不同：圖上在此斷線，兩側數值不能直接比較。", color=TOKENS.warning))
        key = (tab.variant, self.metric)
        if key not in self.images and tab.session.scan_figure_fn is not None:
            if key not in self.drawing:
                extra = {"partial": partial, "scopes": scopes} if any(partial) or mixed else {}
                self._draw(key, (shown, ys, outside, f"{tab.variant} {label}（{'部分邊界，' if any(partial) else ''}探索掃描）",
                                 f"{scan['name']}（{x_unit or '無因次'}）", f"{label}（{unit}）"), extra)
        if key in self.image_errors:
            body.append(caption(f"圖表產生失敗：{self.image_errors[key]}", color=TOKENS.error))
        if self.images.get(key):
            body.append(ft.Image(src=self.images[key]))
        elif key in self.drawing:
            body.append(ft.Row([ft.ProgressRing(width=16, height=16, stroke_width=2), caption("產生掃描圖…")]))
        else:
            body.append(caption("沒有可畫的點（未計算此指標或全部失敗）；請看下方表格。"))
        rows = []
        is_cop = self.metric.startswith("cop:")
        for point, x, y, out, scope in zip(scan["points"], shown, ys, outside, scopes):
            entry = point["variants"].get(tab.variant) or {}
            note = point["error"] or ("" if y is not None else "缺值（無法定義、未知或求解失敗）")
            rows.append([fmt(x, 5), "—" if y is None else fmt(y, 5),
                         APPLICABILITY["outside"] if out else APPLICABILITY.get(entry.get("applicability", ""), "—"),
                         *([exploration.scope_label(scope) or "—"] if is_cop else []), note])
        body.append(PagedTable([f"參數值（{x_unit or '無因次'}）", f"{label}（{unit}）", "適用性", *(["COP 邊界"] if is_cop else []), "說明"],
                               rows, [80, 90, 80, 130, 100] if is_cop else [90, 110, 90, 220], page_size=exploration.MAX_SCAN_POINTS))
        if scan["skipped_cases"]:
            body.append(caption(f"此參數也影響 {'、'.join(scan['skipped_cases'])}，掃描未重算這些案例。"))
        body += [caption(line) for line in scan["limits"]]
        body.append(ft.Row([button("匯出探索資料（CSV）", self.export, icon=ft.Icons.FILE_DOWNLOAD_OUTLINED)]))
        return card("掃描結果", *body)

    def _draw(self, key: tuple[str, str], args: tuple[Any, ...], extra: dict[str, Any]) -> None:
        """背景繪圖（Matplotlib 有全域鎖，不可在 UI 執行緒等待）；掃描結果換掉後舊圖丟棄。"""
        scan, tab, draw = self.result, self.tab, self.tab.session.scan_figure_fn
        self.drawing.add(key)
        submitting = [True]

        def done(outcome: Any) -> None:
            if self.result is not scan or scan["workspace_id"] != tab.session.workspace_id:
                return
            self.drawing.discard(key)
            self.images[key] = None if outcome.error is not None else outcome.value
            if outcome.error is not None:
                self.image_errors[key] = str(outcome.error)
            if not submitting[0]:  # 同步執行器在本次重繪內就完成，不需再重建
                tab.touch()

        try:
            tab.ctx.runner.submit(lambda: draw(*args, **extra), done)
        except Exception as exc:  # noqa: BLE001 - 無法送出時復位，表格與原因仍可看
            self.drawing.discard(key)
            self.images[key], self.image_errors[key] = None, str(exc)
        submitting[0] = False

    def _set_metric(self, value: str) -> None:
        self.metric = value
        self.tab.touch()

    def export(self, _e: Any = None) -> None:
        """匯出目前掃描的 CSV。

參數：
            _e: 事件（未使用）。

回傳：
            無。"""
        session = self.tab.session
        if self.result is None or session.scan_export_fn is None:
            self.tab.ctx.alert("匯出失敗：沒有掃描資料或未設定匯出位置。")
            return
        try:
            out = session.scan_export_fn(self.result)
        except OSError as exc:
            self.tab.ctx.alert(f"匯出探索資料失敗：{exc}。請確認輸出資料夾可寫入後再試。")
            return
        self.tab.ctx.notify(f"探索資料已匯出：{'；'.join(out.values())}")
