"""結果動畫：重用 PR17 的示意圖元件，逐時間點重播 DYN2.QS 已算完的結果。

這是「重播」不是「模擬中的暫停」：模擬在背景一次跑完，這裡只是把已有的時間序列一格一格畫出來。
離開頁面或切換任務區時自動停止，不在背景空轉。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import flet as ft

from application.engineering.dynamic import animation, display

from ...components.heat_pump_schematic import HeatPumpSchematic
from ...theme import TOKENS
from ..engineering.widgets import button, caption, safe_update, text

TICK_S = 0.25
PHASE_STEP = 9.0


class ResultPlayer(ft.Column):
    """示意圖＋時間軸。"""

    def __init__(self, run: Any, start_loop: Callable[[Any], None] | None, active: Callable[[], bool] = lambda: True) -> None:
        """
參數：
    run: 執行結果。
    start_loop: 啟動協程的函式；None 時不能播放。
    active: 這個畫面目前是否顯示中（切到別的頁面或任務區時回傳 False，動畫隨即停止）。"""
        super().__init__(spacing=TOKENS.spacing_xs)
        self.run, self.start_loop, self.active = run, start_loop, active
        self.frames = animation.frame_count(run)
        self.index, self.playing, self._phase, self._loop_active = 0, False, 0.0, False
        self.schematic = HeatPumpSchematic()
        self.clock = text("", weight=ft.FontWeight.W_600)
        self.slider = ft.Slider(min=0, max=max(self.frames - 1, 1), value=0, divisions=max(self.frames - 1, 1), on_change=self._on_slide)
        self.play_button = button("播放結果動畫", self._toggle, icon=ft.Icons.PLAY_ARROW, disabled=start_loop is None or self.frames < 2)
        self.controls = [
            ft.Row([self.play_button, self.clock, caption("重播已算完的結果；顏色與流動點只表示方向與冷熱，不代表實際流速。")], wrap=True,
                   spacing=TOKENS.spacing_sm, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            self.slider, self.schematic]
        self.show(0, update=False)

    def show(self, index: int, *, update: bool = True) -> None:
        """顯示第 ``index`` 個時間點。"""
        self.index = min(max(int(index), 0), self.frames - 1)
        record = animation.record_at(self.run, self.index)
        self.schematic.render(record, self._phase, self._phase, self._phase * 4.0, self.run.scenario.outdoor_k.at(record.time_s))
        self.clock.value = f"模擬時間 {display.clock(record.time_s)}（第 {self.index + 1}/{self.frames} 點）"
        self.slider.value = self.index
        if update:
            safe_update(self)

    def _on_slide(self, e: Any) -> None:
        self.show(int(float(e.control.value)))

    def _toggle(self, _e: Any = None) -> None:
        self.playing = not self.playing
        self.play_button.content = "停止動畫" if self.playing else "播放結果動畫"
        self.play_button.icon = ft.Icons.STOP if self.playing else ft.Icons.PLAY_ARROW
        if self.playing and not self._loop_active and self.start_loop is not None:
            if self.index >= self.frames - 1:
                self.index = 0
            self._loop_active = True
            self.start_loop(self._loop)
        safe_update(self)

    def stop(self) -> None:
        """停止動畫（切換任務區、重建畫面或離開頁面時呼叫）。"""
        self.playing = False

    def tick(self) -> bool:
        """前進一格；回傳是否繼續。"""
        if not self.playing or self.page is None or not self.active():
            self.playing = False
            return False
        self._phase += PHASE_STEP
        if self.index >= self.frames - 1:
            self.playing = False
            self.play_button.content, self.play_button.icon = "播放結果動畫", ft.Icons.PLAY_ARROW
            safe_update(self)
            return False
        self.show(self.index + 1)
        return True

    async def _loop(self) -> None:
        try:
            while self.playing:
                await asyncio.sleep(TICK_S)
                if not self.tick():
                    break
        finally:
            self._loop_active = False
            self.playing = False

    def will_unmount(self) -> None:
        """離開畫面時停止。"""
        self.playing = False
