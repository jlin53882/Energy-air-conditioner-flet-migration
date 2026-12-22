"""冷凍循環與冷媒管路設計頁的設計代號：逐項取自樣稿 ``style.css``（亮色），數值不取整、不改值。

字型：中文 Noto Sans TC、數字 IBM Plex Mono（皆由 ``flet_app`` 以 ``page.fonts`` 註冊；載入失敗時由系統字型替代）。
Flet 沒有 CSS 的 ``line-height`` 小數與字距控制，行高以 ``height`` 倍數近似（樣稿 body 為 1.5）。
"""

from __future__ import annotations

from dataclasses import dataclass

SANS = "Noto Sans TC"
MONO = "IBM Plex Mono"
NOTO_SANS_TC_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/notosanstc/NotoSansTC%5Bwght%5D.ttf"


@dataclass(frozen=True)
class Color:
    """樣稿 ``:root`` 的亮色值（``light-dark()`` 的第一個值）。"""

    bg: str = "#EFEFEA"
    sf: str = "#FFFFFF"
    sf2: str = "#F4F4F0"
    sf3: str = "#ECECE6"
    bd: str = "#E2E2DB"
    bd2: str = "#CDCDC4"
    ink: str = "#1E2421"
    ink2: str = "#4D5550"
    mu: str = "#6B726D"
    pr: str = "#115E63"
    prs: str = "#E1EEEC"
    on: str = "#FFFFFF"
    hi: str = "#C2410C"
    his: str = "#FBEFE8"
    lo: str = "#2B5F8E"
    los: str = "#E4ECF4"
    wa: str = "#8F5206"
    was: str = "#FBF1E1"
    ok: str = "#2E7D4F"
    oks: str = "#E5F2EA"
    er: str = "#B42318"
    ers: str = "#FCEBE9"


C = Color()

# 版面（樣稿 main／.view／.card／.grid2）
MAIN_MAX_WIDTH = 1360
MAIN_PAD_X = 18
VIEW_GAP = 14
CARD_PAD_Y, CARD_PAD_X = 14, 16
CARD_RADIUS = 8
GRID_GAP = 14
KPI_GAP = 10
KPI_PAD_Y, KPI_PAD_X = 10, 14

# 字級（px）：樣稿 body 14px／1.5
BODY = 14
H1 = 20
H2 = 15
HINT = 12
SUB = 12
KPI_VALUE = 22
TABLE = 13
TABLE_HEAD = 12
TAG = 11
CHIP = 12
SEG = 13
SEG_SM = 12
BTN = 14
UNIT_SCALE = 0.82
KV = 13
DER_VALUE = 16
CELL_VALUE = 14
LINE = 1.5
