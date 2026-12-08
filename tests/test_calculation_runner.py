"""背景計算執行器：頁面斷線或已銷毀時，完成回呼仍要送達（否則計算槽永遠不釋放）。

使用真實的 Flet ``Session``／``Page``，只替換傳輸層。
"""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from flet.messaging.connection import Connection
from flet.messaging.session import Session
from flet.pubsub.pubsub_hub import PubSubHub

from Flet_ui.ui.calculation_runner import FletCalculationRunner


class _Transport(Connection):
    def __init__(self, loop, executor):
        super().__init__()
        self.loop, self.executor = loop, executor
        self.pubsubhub = PubSubHub(loop=loop, executor=executor)

    def send_message(self, message):
        pass


def _run(interrupt):
    """送出一個被擋住的計算，中斷頁面後放行；回傳 (完成回呼收到的值, 回呼是否在事件迴圈上)。"""

    async def scenario():
        loop = asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=1) as executor:
            session = Session(_Transport(loop, executor))
            runner = FletCalculationRunner(session.page)
            release, done = threading.Event(), asyncio.Event()
            received: list[tuple[object, bool]] = []

            def work():
                assert release.wait(timeout=10)
                return 42

            def on_done(outcome):
                try:
                    on_loop = asyncio.get_running_loop() is loop
                except RuntimeError:
                    on_loop = False
                received.append((outcome.value, on_loop))
                loop.call_soon_threadsafe(done.set)

            runner.submit(work, on_done)
            session = await interrupt(session)
            release.set()
            await asyncio.wait_for(done.wait(), timeout=5)
            return received

    return asyncio.run(scenario())


async def _connected(session):
    return session


async def _disconnected(session):
    await session.disconnect(60)
    return session


async def _destroyed(_session):
    return None  # 放掉唯一的強參考：page.session 之後引發 RuntimeError


@pytest.mark.parametrize("interrupt", [_connected, _disconnected, _destroyed])
def test_done_callback_arrives_on_the_event_loop(interrupt):
    assert _run(interrupt) == [(42, True)]


def test_done_callback_still_runs_when_the_event_loop_is_closed():
    """事件迴圈已關閉（程式收尾）時直接呼叫完成回呼，讓資源仍能釋放。"""
    loop = asyncio.new_event_loop()
    jobs: list = []
    received: list = []

    class Page:
        session = type("S", (), {"connection": type("C", (), {"loop": loop})()})()

        def run_thread(self, handler):
            jobs.append(handler)

        def run_task(self, _handler):
            raise RuntimeError("Event loop is closed")

    FletCalculationRunner(Page()).submit(lambda: 7, lambda outcome: received.append(outcome.value))
    loop.close()
    jobs[0]()
    assert received == [7]
