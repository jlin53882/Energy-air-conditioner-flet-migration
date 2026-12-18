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
from domain.engineering.piping_design.common import StudyCancelled

from ...theme import TOKENS
from ..engineering.widgets import PagedTable, button, caption, panel, text
from .context import PipingTab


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
        parts: list[ft.Control] = [ft.Row([
            button(title, lambda _e: self._start(kind), icon=ft.Icons.PLAY_ARROW_ROUNDED, disabled=running),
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
    def _independent(self) -> ft.Control:
        parts = self._controls("checks", "執行獨立驗算")
        job = self.jobs["checks"]
        checks = job.payload if job is not None and job.payload else []
        if job is not None and not job.running and not job.error and not job.cancelled and not checks:
            parts.append(caption("該管徑組合沒有有效循環，無法驗算。"))
        if checks:
            rows = [[c.name, f"{c.expected:.8g}", f"{c.actual:.8g}", sci(c.error, 2), sci(c.tolerance, 1), c.unit,
                     "通過" if c.passed else "未通過", c.note] for c in checks]
            parts.append(PagedTable(["項目", "獨立值", "研究值", "相對誤差", "容許", "單位", "結果", "備註"], rows,
                                    [200, 120, 120, 90, 70, 60, 70, 220],
                                    row_colors=[None if c.passed else TOKENS.error for c in checks]))
        return panel("獨立驗算（CoolProp 直接計算＋Heun 預測校正）", *parts,
                     note="與主模型共用 CoolProp 物性：驗證計算一致性，不是實機驗證")

    def _row_cells(self, row: ConvergenceRow, ref: ConvergenceRow | None) -> list[str]:
        fmt = self.ctx.fmt
        if row.cop is None:
            return [str(row.n), row.status, row.message, "", "", "", "", ""]
        err = "" if ref is None or ref.cop is None or ref is row else sci(abs(row.cop - ref.cop) / ref.cop, 2)
        return [str(row.n), row.status, f"{row.cop:.8f}", err, fmt.pressure_difference(row.dp_liquid_pa, 3),
                fmt.pressure_difference(row.dp_suction_pa, 3),
                f"{fmt.delta_t(row.min_sc_k)} @ {fmt.length(row.min_sc_position_m)}",
                fmt.velocity(row.max_velocity_m_s) + ("" if row.oil_ratio is None else f"；回油比例 {row.oil_ratio:.4f}")]

    def _convergence(self) -> ft.Control:
        parts = self._controls("convergence", "計算分段收斂（N = 50／100／200／400）")
        job = self.jobs["convergence"]
        rows = job.payload if job is not None and job.payload else []
        if rows:
            ref = next((r for r in rows if r.n == 400), None)
            parts.append(PagedTable(["N", "狀態", "COP／原因", "COP 對 N=400 相對誤差", "液管總壓降", "吸氣管總壓降",
                                     "最低 SC @ 位置", "最大流速"], [self._row_cells(r, ref) for r in rows],
                                    [50, 80, 200, 150, 110, 110, 200, 260]))
            verdict = convergence_verdict(rows)
            if verdict:
                parts.append(text("N = 200 對 N = 400 的判定（門檻為共識提案，待確認）", weight=ft.FontWeight.W_600))
                parts.append(PagedTable(["項目", "差值", "容許", "結果"], [
                    [label, sci(diff, 3), sci(tol, 3), "通過" if ok else "未通過"] for label, diff, tol, ok in verdict],
                    [220, 110, 110, 80], row_colors=[None if ok else TOKENS.error for _l, _d, _t, ok in verdict]))
            else:
                parts.append(caption("N = 200 或 400 無效，無法判定收斂（各 N 的狀態如上）。"))
        return panel("分段收斂", *parts, note="只針對凍結的這一組管徑；不涵蓋其他幾何與工況")

    def _history(self) -> ft.Control:
        rows = [[e.case, e.item, f"{e.value:g} {e.unit}", CATEGORY_LABELS[e.category], e.source, e.page_status]
                for e in HISTORICAL]
        colors = [TOKENS.text_primary if e.category == "textbook" else TOKENS.text_secondary for e in HISTORICAL]
        return panel("歷史驗證證據", PagedTable(["範例", "項目", "數值", "類別", "來源", "頁碼"], rows,
                                               [70, 220, 130, 100, 330, 70], row_colors=colors, page_size=24),
                     note="教材印刷值、自行推算、本工具模型與混搭分開標示；歷史資料不隨目前輸入改變")

    def render(self) -> ft.Control:
        """建立內容。

回傳：
    控制項。"""
        banner = self.stale_banner()
        return ft.Column([*([banner] if banner else []), self._independent(), self._convergence(), self._history()],
                         spacing=TOKENS.spacing_md, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
