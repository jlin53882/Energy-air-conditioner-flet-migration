"""「動態模擬與性能改善」頁（第二階段）：單一側欄入口，內含五個任務區。

與第一階段「工程建模與驗證」頁各自獨立（不共用案例、草稿、人工紀錄、比較基準或報告），只重用純控制項
（卡片、表格、收合區塊、按鈕）與 PR17 的動畫示意圖元件。頁面只排版：數值、單位換算與缺值語意來自
:mod:`application.engineering.dynamic.display`，計算一律在背景執行緒。
"""

from .view import AREAS, DynamicWorkspaceView

__all__ = ["AREAS", "DynamicWorkspaceView"]
