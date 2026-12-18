"""工程驗證：獨立驗算、分段收斂與歷史證據（教材印刷、自行推算、本工具模型、混搭分開標示）。

驗算與收斂都由使用者明確啟動、在背景執行；提交時凍結請求（工況、管徑、指紋），完成後結果保留請求身分，
即使之後目前選擇或輸入改變，也只標示為「對應的舊組合」，不會被誤當成目前結論。
兩者共用 CoolProp 物性，屬計算一致性驗證，不是實機驗證。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import flet as ft

from application.engineering.piping_design.presentation import sci, size_label
from application.engineering.piping_design.services import ConvergenceRow, VerificationRequest, convergence_verdict
from application.engineering.piping_design.verification import CATEGORY_LABELS, HISTORICAL
from application.engineering.piping_design.verify_view import (
    CATEGORY_ORDER, check_group, check_summary, check_values, history_matrix, log_marker,
)
from domain.engineering.piping_design.common import StudyCancelled

from ...theme import TOKENS
from ..engineering.collapsible import collapsible_card
from ..engineering.widgets import PagedTable, button, caption, chips, panel, text
from .context import PipingTab


LOG_W = 170


def _log_bar(error: float, tolerance: float) -> ft.Control:
    """誤差對容許值的對數尺（10⁻¹⁶～1）：綠底＝容許範圍、刻度＝容許值、圓點＝誤差（超出時為紅）。"""
    tol_at, err_at, ok = log_marker(error, tolerance)
    return ft.Stack([
        ft.Container(left=0, top=4, height=8, width=round(tol_at * LOG_W), bgcolor=TOKENS.success_soft,
                     border_radius=ft.BorderRadius.all(4)),
        ft.Container(left=0, top=7, height=2, width=LOG_W, bgcolor=TOKENS.border),
        ft.Container(left=round(tol_at * LOG_W) - 1, top=0, height=16, width=2, bgcolor=TOKENS.text_secondary),
        ft.Container(left=round(err_at * LOG_W) - 5, top=3, height=10, width=10, border_radius=ft.BorderRadius.all(5),
                     bgcolor=TOKENS.success if ok else TOKENS.error, tooltip=f"誤差 {sci(error, 2)}，容許 {sci(tolerance, 1)}")],
        width=LOG_W, height=16)


def _result_tag(ok: bool) -> ft.Control:
    color = TOKENS.success if ok else TOKENS.error
    return ft.Container(text("✓ 通過" if ok else "× 未通過", size=TOKENS.caption, color=color, weight=ft.FontWeight.W_600,
                             selectable=False), padding=ft.Padding.symmetric(horizontal=6, vertical=1),
                        border=ft.Border.all(1, color), border_radius=ft.BorderRadius.all(8))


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
                and (request.liquid_id, request.suction_id) == (session.selection.liquid_size_id,
                                                                session.selection.suction_size_id))
        label = f"液管 {size_label(request.liquid_id)}／吸氣管 {size_label(request.suction_id)}（指紋 {request.fingerprint[:8]}）"
        if same:
            return caption(f"對應：{label}（與目前相同）")
        return text(f"對應：{label} — 與目前選擇或輸入不同，僅為歷史結果，不能當作目前結論。", size=TOKENS.caption,
                    color=TOKENS.warning)

    def _controls(self, kind: str, title: str) -> list[ft.Control]:
        job = self.jobs[kind]
        running = job is not None and job.running
        done = job is not None and not running and job.payload
        parts: list[ft.Control] = [ft.Row([
            button(("重新" + title.removeprefix("執行").removeprefix("計算")) if done else title, lambda _e: self._start(kind),
                   icon=ft.Icons.PLAY_ARROW_ROUNDED, primary=not done, disabled=running),
            button("取消", lambda _e: self._cancel(kind), icon=ft.Icons.STOP_CIRCLE_OUTLINED, disabled=not running)],
            spacing=TOKENS.spacing_sm)]
        if running:
            parts.append(ft.Row([ft.ProgressRing(width=16, height=16, stroke_width=2), caption("計算中（背景）…")]))
        if job is not None:
            parts.append(self._identity(job))
            if job.cancelled:
                parts.append(caption("已取消；沒有採用任何部分結果。"))
            if job.error:
                parts.append(text(f"失敗：{job.error}", color=TOKENS.error))
        return parts

    # ----- 區塊 -----
    def _summary_cards(self) -> ft.Control:
        checks, conv = self.jobs["checks"], self.jobs["convergence"]

        def card(title: str, status: str, color: str, sub: str) -> ft.Control:
            return ft.Container(ft.Column([caption(title), text(status, size=TOKENS.body, color=color, weight=ft.FontWeight.W_700),
                                           caption(sub)], spacing=2), expand=1, padding=TOKENS.spacing_sm, bgcolor=TOKENS.surface,
                                border=ft.Border.all(1, TOKENS.border), border_radius=ft.BorderRadius.all(TOKENS.radius_sm))

        def status(job, tally) -> tuple[str, str]:
            if job is None:
                return "未執行", TOKENS.text_muted
            if job.running:
                return "計算中", TOKENS.primary
            if job.error or job.cancelled or not job.payload:
                return "無法判定", TOKENS.error
            passed, total = tally(job.payload)
            return f"{passed}／{total} 通過", TOKENS.success if passed == total else TOKENS.error

        def conv_tally(rows):
            verdict = convergence_verdict(rows)
            return sum(1 for v in verdict if v[3]), len(verdict)

        a = status(checks, lambda c: (sum(1 for x in c if x.passed), len(c)))
        b = status(conv, conv_tally)
        return ft.Column([ft.Row([
            card("獨立驗算", a[0], a[1], "和研究模型逐項比對"), card("分段收斂", b[0], b[1], "N = 200 對 N = 400"),
            card("歷史驗證證據", f"{len(HISTORICAL)} 筆・頁碼待核對", TOKENS.warning, "Ex 19-2、Ex 19-4")], spacing=TOKENS.spacing_sm),
            caption("三項都只驗「計算一致性」與「和教材對得上」；理論模型，不是實機驗證。")], spacing=TOKENS.spacing_xs)

    def _independent(self) -> ft.Control:
        parts = self._controls("checks", "執行獨立驗算")
        job = self.jobs["checks"]
        checks = job.payload if job is not None and job.payload else []
        if job is None:
            parts.append(caption("用 CoolProp 直接重算狀態點，管路用 Heun 預測校正法逐段積分，再和研究模型（中點 RK2）逐項比對。"))
        if job is not None and not job.running and not job.error and not job.cancelled and not checks:
            parts.append(caption("該管徑組合沒有有效循環，無法驗算。"))
        if checks:
            passed, total, worst, orders = check_summary(checks)
            parts.append(ft.Row([text(f"{passed}／{total} 項通過", weight=ft.FontWeight.W_700,
                                      color=TOKENS.success if passed == total else TOKENS.error),
                                 caption(f"最大相對誤差 {sci(worst, 2)}，距離容許值至少差 {orders} 個數量級")], spacing=TOKENS.spacing_md))
            fmt = self.ctx.fmt
            rows: list[list] = []
            for group in ("循環", "管路"):
                rows.append([text(group, weight=ft.FontWeight.W_700), "", "", "", "", "", ""])
                for c in (x for x in checks if check_group(x) == group):
                    actual, expected = check_values(c, fmt)
                    name = ft.Column([text(c.name, size=TOKENS.caption), *([caption(c.note)] if c.note else [])], spacing=0)
                    rows.append([name, actual, expected, sci(c.error, 2), sci(c.tolerance, 1), _log_bar(c.error, c.tolerance),
                                 _result_tag(c.passed)])
            parts.append(PagedTable(["項目", "研究值", "獨立值", "相對誤差", "容許", "誤差 vs 容許（對數，10⁻¹⁶～1）", "結果"], rows,
                                    [200, 130, 130, 90, 70, 190, 90], page_size=30))
        return panel("獨立驗算", *parts, note="CoolProp 直接計算＋Heun 預測校正；與主模型共用 CoolProp 物性：驗證計算一致性，不是實機驗證")

    def _row_cells(self, row: ConvergenceRow, ref: ConvergenceRow | None) -> list[str]:
        fmt = self.ctx.fmt
        if row.cop is None:
            return [str(row.n), row.status, row.message, "", "", "", "", ""]
        err = "基準" if ref is row else ("" if ref is None or ref.cop is None else sci(abs(row.cop - ref.cop) / ref.cop, 2))
        return [str(row.n), "可計算", f"{row.cop:.8f}", err, fmt.pressure_difference(row.dp_liquid_pa, 3),
                fmt.pressure_difference(row.dp_suction_pa, 3),
                f"{fmt.delta_t(row.min_sc_k)} @ {fmt.length(row.min_sc_position_m)}",
                fmt.velocity(row.max_velocity_m_s) + ("" if row.oil_ratio is None else f"；回油比例 {row.oil_ratio:.4f}")]

    def _cop_error_bars(self, rows: list[ConvergenceRow], ref: ConvergenceRow) -> ft.Control:
        """COP 對 N = 400 的相對誤差隨分段數下降（對數尺；刻度為 COP 收斂門檻 10⁻⁴）。"""
        lines = []
        for r in rows:
            if r.cop is None or r is ref:
                continue
            err = abs(r.cop - ref.cop) / ref.cop
            lines.append(ft.Row([ft.Container(text(f"N = {r.n}", size=TOKENS.caption), width=60), _log_bar(err, 1e-4),
                                 text(sci(err, 2), size=TOKENS.caption)], spacing=TOKENS.spacing_sm))
        return ft.Column([text("COP 對 N = 400 的相對誤差（對數尺）", weight=ft.FontWeight.W_600), *lines,
                          caption("刻度＝COP 收斂門檻 10⁻⁴；圓點越靠左誤差越小")], spacing=TOKENS.spacing_xs)

    def _convergence(self) -> ft.Control:
        parts = self._controls("convergence", "計算分段收斂（N = 50／100／200／400）")
        job = self.jobs["convergence"]
        rows = job.payload if job is not None and job.payload else []
        if job is None:
            parts.append(caption("把液管、吸氣管各切成 50／100／200／400 段重算，看結果是否已不隨分段數改變。"))
        if rows:
            ref = next((r for r in rows if r.n == 400), None)
            verdict = convergence_verdict(rows)
            if verdict:
                passed = sum(1 for v in verdict if v[3])
                table = PagedTable(["項目", "差值", "容許", "差值 vs 容許（對數）", "結果"], [
                    [label, sci(diff, 3), sci(tol, 3) if tol < 1 else f"{tol:.3g}", _log_bar(diff, tol), _result_tag(ok)]
                    for label, diff, tol, ok in verdict], [190, 90, 80, 170, 90], page_size=20)
                parts.append(ft.Row([text(f"N = 200 對 N = 400：{passed}／{len(verdict)} 項通過", weight=ft.FontWeight.W_700,
                                          color=TOKENS.success if passed == len(verdict) else TOKENS.error),
                                     caption("門檻為共識提案，待確認")], spacing=TOKENS.spacing_md))
                parts.append(ft.Row([ft.Container(self._cop_error_bars(rows, ref), width=330), ft.Container(table, expand=True)],
                                    vertical_alignment=ft.CrossAxisAlignment.START, spacing=TOKENS.spacing_md))
                parts.append(caption("壓降容許 = max(1 Pa, 0.05%)；最低過冷度 0.005 K；COP 相對 10⁻⁴；最大流速相對 5 × 10⁻⁴。"))
            else:
                parts.append(caption("N = 200 或 400 無效，無法判定收斂（各 N 的狀態如下）。"))
            parts.append(collapsible_card(
                f"各 N 的結果（{len(rows)} 列）", PagedTable(
                    ["N", "狀態", "COP／原因", "COP 對 N=400 相對誤差", "液管總壓降", "吸氣管總壓降", "最低 SC @ 位置", "最大流速"],
                    [self._row_cells(r, ref) for r in rows], [50, 80, 200, 150, 110, 110, 200, 260]),
                section_key="verify-conv-rows", open_sections=self.ctx.open_sections))
        return panel("分段收斂", *parts, note="只針對凍結的這一組管徑；不涵蓋其他幾何與工況")

    def _history(self) -> ft.Control:
        def pick(value: str) -> None:
            self.hist_view = value
            self.ctx.refresh()

        toggle = chips((("matrix", "對照表"), ("list", "原始清單")), self.hist_view, pick)
        if self.hist_view == "matrix":
            names = [CATEGORY_LABELS[c] for c in CATEGORY_ORDER]
            rows = []
            previous = ""
            for r in history_matrix():
                case = "" if r.case == previous else ("Ex 19-2　R134a 吸氣管" if r.case == "ex19-2" else "Ex 19-4　R12 液管")
                previous = r.case
                cells = [ft.Container(text(c, size=TOKENS.caption, weight=ft.FontWeight.W_700), tooltip=r.sources[i] or None)
                         if c is not None else caption("—") for i, c in enumerate(r.cells)]
                if r.extras:
                    cells[2] = ft.Column([cells[2], *[caption(x) for x in r.extras]], spacing=0)
                rows.append([text(case, size=TOKENS.caption, weight=ft.FontWeight.W_600),
                             ft.Column([text(r.item, size=TOKENS.caption), caption(r.unit)], spacing=0), *cells])
            body = PagedTable(["範例", "項目", *names], rows, [170, 190, 110, 110, 130, 110], page_size=20)
            note = ("滑過數值可看來源檔案。本工具模型與混搭的來源是 r32-calc/validation.csv（CoolProp 8.1.0）；"
                    "混搭＝教材摩擦表值＋CoolProp 靜壓。")
        else:
            rows = [[e.case, e.item, f"{e.value:g} {e.unit}", CATEGORY_LABELS[e.category], e.source, e.page_status] for e in HISTORICAL]
            colors = [TOKENS.text_primary if e.category == "textbook" else TOKENS.text_secondary for e in HISTORICAL]
            body = PagedTable(["範例", "項目", "數值", "類別", "來源", "頁碼"], rows, [70, 220, 130, 100, 330, 70],
                              row_colors=colors, page_size=24)
            note = "教材印刷值、自行推算、本工具模型與混搭分開標示。"
        return panel("歷史驗證證據", ft.Row([toggle, caption(f"{len(HISTORICAL)} 筆頁碼待核對")], wrap=True), body,
                     caption(note + "歷史資料不隨目前輸入改變；逐題比對與手算核對在「手算與查表」分頁。"))

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        banner = self.stale_banner()
        return ft.Column([*([banner] if banner else []), self._summary_cards(), self._independent(), self._convergence(),
                          self._history()], spacing=TOKENS.spacing_md, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
