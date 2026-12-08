"""工程建模與驗證（第一階段）頁面套件：主 View（框架與任務區導覽）＋九個分頁元件＋共用元件。

檔案配置：
- ``workspace_view.py``：主 View（頁面框架、分頁切換、背景計算協調）。
- ``area_nav.py``：五個任務區（AREAS）、導覽列與子分頁列的控制項，以及狀態列／導覽列排版。
- ``context.py``：分頁共用環境與分頁基底（按需建立、狀態未變不重建）。
- ``tab_*.py``：九個分頁（系統總覽、試算、設備參數、設備模型、管路設計、冷媒存量、穩態求解、計算驗證、研究分析）。
- ``tab_whatif.py``：參數試算（唯一的修改入口）；``parameter_table.py``：唯讀參數表（點選一列到試算）。
- ``widgets.py``、``collapsible.py``、``trace_viewer.py``：共用元件（分頁表格、失效提示、圖表槽、收合區塊、Trace 檢視）。
- ``presentation.py``：純顯示格式與溫度顯示換算（不含工程公式）。
"""

from .workspace_view import AREAS, TAB_CLASSES, TAB_KEYS, EngineeringWorkspaceView

__all__ = ["AREAS", "TAB_CLASSES", "TAB_KEYS", "EngineeringWorkspaceView"]
