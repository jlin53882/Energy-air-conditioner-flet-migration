"""共用公式顯示：取得公式圖，失敗時退回純文字（所有工程 UI 共用；公式本身由 application 提供）。"""

from __future__ import annotations

import base64
import struct

import flet as ft

from application.engineering.formula_image import UI_STYLE, FormulaImageService, FormulaItem, FormulaStyle

from .widgets import caption

CSS_DPI = 96


def png_size(data: bytes) -> tuple[int, int]:
    """讀 PNG 標頭取得像素寬高。

參數：
    data: PNG bytes。

回傳：
    (寬, 高)。"""
    return struct.unpack(">II", data[16:24])


def formula_view(item: FormulaItem, service: FormulaImageService, *, color: str | None = None,
                 style: FormulaStyle = UI_STYLE) -> ft.Control:
    """顯示一條公式。

圖片以固定換算（96 / dpi）顯示成原尺寸，不依容器寬度縮放，所以同字級的公式在各列大小一致。

參數：
    item: 公式條目。
    service: 公式圖服務。
    color: 字色（透明背景圖用 ``Image.color`` 著色；None 時保持圖上的黑字）。
    style: 樣式（預設透明背景）。

回傳：
    圖片控制項，或畫不出來時的文字控制項。"""
    data = service.item_image(item, style)
    if data is None:
        return caption(item.text_fallback)
    width, height = png_size(data)
    scale = CSS_DPI / style.dpi
    extra = {"color": color, "color_blend_mode": ft.BlendMode.SRC_IN} if color else {}
    image = ft.Image(src=base64.b64encode(data).decode("ascii"), width=round(width * scale), height=round(height * scale),
                    fit=ft.BoxFit.CONTAIN, tooltip=item.text_fallback, **extra)
    return ft.Row([image], alignment=ft.MainAxisAlignment.START, tight=True)


__all__ = ["formula_view", "png_size"]
