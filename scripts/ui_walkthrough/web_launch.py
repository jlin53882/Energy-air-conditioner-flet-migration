"""以網頁模式啟動 Flet 介面供瀏覽器走查（記錄工程頁分頁切換與計算的伺服器端耗時）。

用法：
    UI_TIMING_LOG=/tmp/ui_timing.log HVAC_WORKSPACE_DIR=/tmp/ws uv run python scripts/ui_walkthrough/web_launch.py
（埠 8551；走查腳本見 walkthrough.js）
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import flet as ft  # noqa: E402

from Flet_ui.flet_app import main, prefer_canvaskit  # noqa: E402

HANDLER = logging.FileHandler(os.environ.get("UI_TIMING_LOG", "ui_timing.log"), mode="a", encoding="utf-8")
HANDLER.setFormatter(logging.Formatter("%(created).3f %(message)s"))


def wrapped(page: ft.Page) -> None:
    """每個頁面連線：開啟工程頁計時紀錄（Flet 網頁伺服器啟動時會停用既有 logger，需在此重新啟用）。"""
    logger = logging.getLogger("Flet_ui.ui.views.engineering.workspace_view")
    logger.disabled = False
    logger.setLevel(logging.DEBUG)
    if HANDLER not in logger.handlers:
        logger.addHandler(HANDLER)
    main(page)


if __name__ == "__main__":
    prefer_canvaskit()
    ft.run(wrapped, view=ft.AppView.WEB_BROWSER, port=int(os.environ.get("UI_PORT", "8551")), host="127.0.0.1")
