"""工程驗證（版面照樣稿 t5.js）：獨立驗算、分段收斂與歷史證據（教材印刷、自行推算、本工具模型、混搭分開標示）。

驗算與收斂都由使用者明確啟動、在背景執行；提交時凍結請求（工況、管徑、指紋），完成後結果保留請求身分，
即使之後目前選擇或輸入改變，也只標示為「對應的舊組合」，不會被誤當成目前結論。
兩者共用 CoolProp 物性，屬計算一致性驗證，不是實機驗證。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import flet as ft

from application.engineering.piping_design.chart_scene import convergence_scene
from application.engineering.piping_design.presentation import relative_error, sci, size_label, thin_name
from application.engineering.piping_design.services import ConvergenceRow, VerificationRequest, convergence_verdict
from application.engineering.piping_design.verification import CATEGORY_LABELS, HISTORICAL
from application.engineering.piping_design.verify_view import (
    CATEGORY_ORDER, check_group, check_summary, check_values, history_matrix, log_marker,
)
from domain.engineering.piping_design.common import StudyCancelled

from application.engineering.piping_design.plain import plain_number
from . import spec as ds
from .context import PipingTab
from .kit import W5, box, button, callout, card, hint, rich, seg, tag, txt
from .kit_table import Col, table
from .scene_view import render_scene
from .spec import C
from .units import compact_size

LOG_W = 170
KIND = {"textbook": "", "self_derived": "lo", "model": "pr", "mixed": "w"}


def _log_bar(error: float, tolerance: float) -> ft.Control:
    """誤差對容許值的對數尺（10⁻¹⁶～1）：綠底＝容許範圍、刻度＝容許值、圓點＝誤差（超出時為紅）。"""
    tol_at, err_at, ok = log_marker(error, tolerance)
    return ft.Stack([
        ft.Container(left=0, top=7, height=2, width=LOG_W, bgcolor=C.bd),
        ft.Container(left=0, top=4, height=8, width=tol_at * LOG_W, bgcolor=C.oks, border_radius=ft.BorderRadius.all(4)),
        ft.Container(left=tol_at * LOG_W - 1, top=0, height=16, width=2, bgcolor=C.ink2),
        ft.Container(left=err_at * LOG_W - 5, top=3, height=10, width=10, border_radius=ft.BorderRadius.all(5),
                     bgcolor=C.ok if ok else C.er, tooltip=f"誤差 {sci(error, 2)}，容許 {sci(tolerance, 1)}")], width=LOG_W, height=16)


def _axis() -> ft.Control:
    return ft.Row([txt("10⁻¹⁶", 10, C.mu), ft.Container(expand=True), txt("10⁻⁸", 10, C.mu), ft.Container(expand=True),
                   txt("1", 10, C.mu)], width=LOG_W, spacing=0)


def _result_tag(ok: bool) -> ft.Control:
    return tag("通過" if ok else "未通過", "ok" if ok else "er")


@dataclass
class _Job:
    """一次背景驗證工作的狀態。"""

    request: VerificationRequest
    running: bool = True
    cancel: threading.Event | None = None
    error: str | None = None
    payload: object = None
    cancelled: bool = False


class VerifyTab(PipingTab):
    """工程驗證任務區。"""

    key = "verify"
    label = "工程驗證"

    def __init__(self, ctx) -> None:
        """建立。

參數：
    ctx: 共用環境。

回傳：
    無。"""
        super().__init__(ctx)
        self.jobs: dict[str, _Job | None] = {"checks": None, "convergence": None}
        self.tokens = {"checks": 0, "convergence": 0}
        self.hist_view = "matrix"
        self.rows_open = False

    # ----- 背景工作 -----
    def _start(self, kind: str) -> None:
        current = self.jobs[kind]
        if current is not None and current.running:
            return
        request = self.ctx.services.make_request(self.ctx.session)
        if request is None:
            self.ctx.notify("需要最新且已提交的結果才能驗算：請先按「計算」。")
            self.ctx.refresh()
            return
        self.tokens[kind] += 1
        token = self.tokens[kind]
        cancel = threading.Event()
        job = _Job(request, cancel=cancel)
        self.jobs[kind] = job

        def check_cancel() -> None:
            if cancel.is_set():
                raise StudyCancelled

        services = self.ctx.services
        work = ((lambda: services.verification_checks(request)) if kind == "checks"
                else (lambda: services.convergence(request, check_cancel)))

        def done(outcome) -> None:
            if self.tokens[kind] != token:
                return  # 已被新的工作取代
            job.running = False
            if isinstance(outcome.error, StudyCancelled) or cancel.is_set():
                job.cancelled = True
            elif outcome.error is not None:
                job.error = f"{type(outcome.error).__name__}: {outcome.error}"
            else:
                job.payload = outcome.value
            self.ctx.refresh()

        try:
            self.ctx.runner.submit(work, done)
        except Exception as error:  # noqa: BLE001 — 提交失敗要結束「執行中」
            job.running = False
            job.error = str(error)
        self.ctx.refresh()

    def _cancel(self, kind: str) -> None:
        job = self.jobs[kind]
        if job is not None and job.running and job.cancel is not None:
            job.cancel.set()
            self.ctx.notify("取消中：目前這一步完成後停止，既有結果保留。")

    def _identity(self, job: _Job) -> ft.Control:
        request = job.request
        session = self.ctx.session
        same = (request.fingerprint == (session.result_fingerprint or "") and not session.draft_dirty
                and (request.liquid_id, request.suction_id) == (session.selection.liquid_size_id, session.selection.suction_size_id))
        label = (f"{thin_name(request.result.conditions)} {compact_size(size_label(request.liquid_id))}／吸氣管 {compact_size(size_label(request.suction_id))}")
        if same:
            return ft.Row([tag("與目前相同", "ok"), txt(f"驗算對象：{label}", ds.TABLE, C.ink),
                           txt(f"指紋 {request.fingerprint[:8]}", ds.TABLE, C.mu, mono=True)], spacing=8, wrap=True)
        return callout("w", "!", rich(f"對應：{label}（指紋 {request.fingerprint[:8]}）— <b>與目前輸入不同，僅為歷史結果，不能當作目前結論。</b>"
                                      "請重新計算後再驗算。".replace("<b>", "").replace("</b>", ""), 13, C.wa))

    def _controls(self, kind: str, title: str) -> list[ft.Control]:
        job = self.jobs[kind]
        running = job is not None and job.running
        done = job is not None and not running and job.payload
        label = ("重新" + title.removeprefix("執行").removeprefix("計算")) if done else title
        buttons: list[ft.Control] = [button("▶ " + label, lambda _e: self._start(kind), "" if done else "pri", disabled=running)]
        if running:
            buttons += [button("取消", lambda _e: self._cancel(kind)), ft.ProgressRing(width=16, height=16, stroke_width=2, color=C.pr),
                        hint("計算中（背景）…")]
        parts: list[ft.Control] = [ft.Container(ft.Row(buttons, spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                                                margin=ft.Margin.only(bottom=10))]
        if job is not None:
            if job.cancelled:
                parts.append(hint("已取消；沒有採用任何部分結果。"))
            if job.error:
                parts.append(txt(f"失敗：{job.error}", ds.TABLE, C.er))
            parts.append(ft.Container(self._identity(job), margin=ft.Margin.only(bottom=10)))
        return parts

    # ----- 區塊 -----
    def _summary_cards(self) -> ft.Control:
        checks, conv = self.jobs["checks"], self.jobs["convergence"]

        def status(job, tally) -> tuple[str, str]:
            if job is None:
                return "", "未執行"
            if job.running:
                return "pr", "計算中"
            if job.error or job.cancelled or not job.payload:
                return "er", "無法判定"
            passed, total = tally(job.payload)
            return ("ok" if passed == total else "er"), f"{passed}／{total} 通過"

        def conv_tally(rows):
            verdict = convergence_verdict(rows)
            return sum(1 for v in verdict if v[3]), len(verdict)

        def tile(title: str, state: tuple[str, str], sub: str) -> ft.Control:
            return box(ft.Column([hint(title), tag(*reversed(state)), txt(sub, 11, C.mu)], spacing=4, tight=True), C.sf, C.bd, radius=8,
                       pad=(10, 14), expand=1)

        a = status(checks, lambda c: (sum(1 for x in c if x.passed), len(c)))
        b = status(conv, conv_tally)
        tiles = ft.Row([tile("獨立驗算", a, "和研究模型逐項比對"), tile("分段收斂", b, "N = 200 對 N = 400"),
                        tile("歷史驗證證據", ("w", f"{len(HISTORICAL)} 筆・頁碼待核對"), "Ex 19-2、Ex 19-4")], spacing=10,
                       vertical_alignment=ft.CrossAxisAlignment.START)
        return ft.Column([tiles, ft.Container(hint("三項都只驗「計算一致性」與「和教材對得上」；理論模型，不是實機驗證。"),
                                              margin=ft.Margin.only(top=6))], spacing=0)

    def _independent(self) -> ft.Control:
        parts = self._controls("checks", "執行獨立驗算")
        job = self.jobs["checks"]
        checks = job.payload if job is not None and job.payload else []
        if job is None:
            parts.append(hint("用 CoolProp 直接重算狀態點，管路用 Heun 預測校正法逐段積分，再和研究模型（中點 RK2）逐項比對。"))
        if job is not None and not job.running and not job.error and not job.cancelled and not checks:
            parts.append(callout("er", "×", txt("該管徑組合沒有有效循環，無法驗算。請先在「管路配置與選型」換成有效組合。", 13, C.er)))
        if checks:
            passed, total, worst, orders = check_summary(checks)
            parts.append(ft.Container(ft.Row([txt(f"{passed}／{total} 項通過", ds.BODY, C.ok if passed == total else C.er, W5),
                                              hint(f"最大相對誤差 {sci(worst, 2)}，距離容許值至少差 {orders} 個數量級")], spacing=12, wrap=True),
                                      margin=ft.Margin.only(bottom=8)))
            fmt = self.ctx.fmt
            rows: list[list] = []
            for group in ("循環", "管路"):
                rows.append([txt(group, 12, C.mu, W5), "", "", "", "", "", ""])
                for c in (x for x in checks if check_group(x) == group):
                    actual, expected = check_values(c, fmt)
                    name = ft.Column([txt(c.name, ds.TABLE, C.ink), *([txt(c.note, 11, C.mu)] if c.note else [])], spacing=0, tight=True)
                    rows.append([name, actual, expected, sci(c.error, 2), sci(c.tolerance, 1), _log_bar(c.error, c.tolerance), _result_tag(c.passed)])
            head = ft.Column([txt("誤差 vs 容許（對數）", 12, C.mu, W5), _axis()], spacing=2, tight=True)
            cols = (Col("項目", 2.2, True), Col("研究值", 1.4), Col("獨立值", 1.4), Col("相對誤差", 1), Col("容許", 0.9), Col("", 2, True), Col("結果", 1, True))
            parts.append(ft.Column([table(cols, rows), ft.Container(head, margin=ft.Margin.only(left=4, top=2))], spacing=0, tight=True))
        return card("獨立驗算", *parts, sub="CoolProp 直接計算＋Heun 預測校正；和主模型共用 CoolProp 物性，所以驗的是計算一致性，不是實機驗證")

    def _row_cells(self, row: ConvergenceRow, ref: ConvergenceRow | None) -> list:
        fmt = self.ctx.fmt
        if row.cop is None:
            return [str(row.n), tag(row.status, "er"), row.message, "", "", "", "", ""]
        err = "基準" if ref is row else ("" if ref is None or ref.cop is None else sci(relative_error(row.cop, ref.cop), 2))
        return [str(row.n), tag("可計算", "ok"), f"{row.cop:.8f}", err, fmt.pressure_difference(row.dp_liquid_pa, 3),
                fmt.pressure_difference(row.dp_suction_pa, 3), "—" if row.min_sc_k is None else f"{fmt.delta_t(row.min_sc_k)} @ {fmt.length(row.min_sc_position_m)}",
                fmt.velocity(row.max_velocity_m_s) + ("" if row.oil_ratio is None else f"；回油比例 {row.oil_ratio:.4f}")]

    def _convergence(self) -> ft.Control:
        parts = self._controls("convergence", "計算分段收斂（N = 50／100／200／400）")
        job = self.jobs["convergence"]
        rows = job.payload if job is not None and job.payload else []
        if job is None:
            parts.append(hint("把兩條管各切成 50／100／200／400 段重算，看結果是否已不隨分段數改變。"))
        if rows:
            ref = next((r for r in rows if r.n == 400), None)
            verdict = convergence_verdict(rows)
            if verdict:
                passed = sum(1 for v in verdict if v[3])
                half = (self.ctx.content_width() - ds.GRID_GAP) / 2
                points = [(r.n, relative_error(r.cop, ref.cop)) for r in rows if r.cop is not None and r is not ref and ref is not None]
                left = ft.Column([
                    ft.Row([txt(f"N = 200 對 N = 400：{passed}／{len(verdict)} 項通過", ds.BODY, C.ok if passed == len(verdict) else C.er, W5),
                            hint("門檻為共識提案，待確認")], spacing=12, wrap=True),
                    render_scene(convergence_scene(points, half, 200)),
                    hint("COP 對 N = 400 的相對誤差（對數軸）；虛線是 COP 收斂門檻 10⁻⁴。")], spacing=6, tight=True)
                data = [[label, sci(diff, 3), sci(tol, 3) if tol < 1 else plain_number(tol, 3), _log_bar(diff, tol)] for label, diff, tol, _ok in verdict]
                right = ft.Column([table((Col("項目", 2.2, True), Col("差值", 1), Col("容許", 1), Col("差值 vs 容許（對數）", 1.8, True)), data),
                                   ft.Container(_axis(), margin=ft.Margin.only(left=4)),
                                   hint("壓降容許 = max(1 Pa, 0.05%)；最低過冷度 0.005 K；COP 相對 10⁻⁴；最大流速相對 5 × 10⁻⁴。吸氣管沒有上升段，所以沒有回油比例這一項。")],
                                  spacing=6, tight=True)
                parts.append(ft.Row([ft.Container(left, expand=1), ft.Container(right, expand=1)], spacing=ds.GRID_GAP,
                                    vertical_alignment=ft.CrossAxisAlignment.START))
            else:
                parts.append(callout("er", "×", txt("N = 200 或 400 無效，無法判定收斂（各 N 的狀態如下）。", 13, C.er)))

            def toggle(_e) -> None:
                self.rows_open = not self.rows_open
                self.ctx.refresh()

            parts.append(ft.Container(ft.Row([txt("▾" if self.rows_open else "▸", 12, C.mu),
                                              txt(f"各 N 的結果（{len(rows)} 列）", ds.TABLE, C.ink2)], spacing=6),
                                      padding=ft.Padding.symmetric(vertical=8), on_click=toggle, margin=ft.Margin.only(top=6)))
            if self.rows_open:
                cols = (Col("N", 0.5), Col("狀態", 1, True), Col("COP", 1.3), Col("對 N=400 相對誤差", 1.5), Col("細管總壓降", 1.2),
                        Col("吸氣管總壓降", 1.2), Col("最低 SC @ 位置", 1.8), Col("最大流速", 1.6))
                parts.append(table(cols, [self._row_cells(r, ref) for r in rows], on={i for i, r in enumerate(rows) if r.n == 400}))
        return card("分段收斂", *parts, sub="只針對凍結的這一組管徑，不涵蓋其他幾何與工況")

    def _history(self) -> ft.Control:
        def pick(value: str) -> None:
            self.hist_view = value
            self.ctx.refresh()

        names = [CATEGORY_LABELS[c] for c in CATEGORY_ORDER]
        if self.hist_view == "matrix":
            rows, previous = [], ""
            for r in history_matrix():
                case = "" if r.case == previous else ("Ex 19-2" if r.case == "ex19-2" else "Ex 19-4")
                sub = "R134a 吸氣管" if r.case == "ex19-2" else "R12 液管"
                head = ft.Column([txt(case, ds.TABLE, C.ink), txt(sub, 11, C.mu)], spacing=0, tight=True) if case else ""
                previous = r.case
                cells = [ft.Container(txt(c, ds.TABLE, C.ink, W5, mono=True), tooltip=r.sources[i] or None) if c is not None else "—"
                         for i, c in enumerate(r.cells)]
                if r.extras:
                    cells[2] = ft.Column([cells[2], *[txt(x, 11, C.mu) for x in r.extras]], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.END)
                rows.append([head, ft.Column([txt(r.item, ds.TABLE, C.ink), txt(r.unit, 11, C.mu)], spacing=0, tight=True), *cells])
            body = table((Col("範例", 1.4, True), Col("項目", 2, True), *[Col(n, 1.2) for n in names]), rows)
            note = ("滑過數值可看來源檔案。本工具模型與混搭的來源是 r32-calc/validation.csv（CoolProp 8.1.0）；混搭＝教材摩擦表值＋CoolProp 靜壓。")
        else:
            rows = [[e.case, e.item, f"{plain_number(e.value, 6)} {e.unit}", tag(CATEGORY_LABELS[e.category], KIND[e.category]), e.source, tag("待核對", "w")]
                    for e in HISTORICAL]
            dim = {i for i, e in enumerate(HISTORICAL) if e.category != "textbook"}
            body = table((Col("範例", 0.8, True), Col("項目", 2, True), Col("數值", 1.2), Col("類別", 1.2, True), Col("來源", 3.4, True),
                          Col("頁碼", 0.8, True)), rows, dim=dim)
            note = "教材印刷值、自行推算、本工具模型與混搭分開標示。"
        right = ft.Row([tag(f"{len(HISTORICAL)} 筆頁碼待核對", "w"), seg((("matrix", "對照表"), ("list", "原始清單")), self.hist_view, pick, small=True)],
                       spacing=8)
        return card("歷史驗證證據", body, ft.Container(hint(note + "逐題比對與手算核對在「手算與查表」分頁。"), margin=ft.Margin.only(top=8)),
                    right=right, sub="教材印刷值、自行推算、本工具模型與混搭分開標示；不隨目前輸入改變")

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        banner = self.stale_banner()
        return ft.Column([*([banner] if banner else []), self._summary_cards(), self._independent(), self._convergence(), self._history()],
                         spacing=ds.VIEW_GAP, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
