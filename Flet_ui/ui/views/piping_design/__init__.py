"""冷凍循環與冷媒管路設計頁面套件：主 View（框架、狀態列、六個任務區）＋各任務區元件。

檔案配置：
- ``view.py``：主 View（狀態列、任務區切換、背景計算與取消、單位切換）。
- ``context.py``：各任務區共用的環境與基底類別。
- ``tab_cycle.py``：冷凍循環模型（輸入、八狀態點、性能）。
- ``tab_pipe.py``：管路配置與選型（管徑選擇、25 組矩陣、吸氣管並列比較）。
- ``tab_analysis.py``：性能與沿程分析（壓降分解、回油、沿程圖）。
- ``tab_manual.py``：手算與查表。
- ``tab_verify.py``：工程驗證（獨立驗算、歷史證據）。
- ``tab_case.py``：案例與報告（儲存、載入、比較、匯出）。

UI 不含物理常數與公式：所有數值字串來自 application 層的 ``presentation``。
"""

from .view import PipingDesignView

__all__ = ["PipingDesignView"]
