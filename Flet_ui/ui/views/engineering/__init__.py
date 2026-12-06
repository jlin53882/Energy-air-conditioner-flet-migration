"""工程建模與驗證（第一階段）頁面套件：主 View（框架與分頁切換）＋八個分頁元件＋共用元件。

檔案配置：
- ``workspace_view.py``：主 View（頁面框架、分頁切換、背景計算協調）。
- ``context.py``：分頁共用環境與分頁基底（按需建立、狀態未變不重建）。
- ``tab_*.py``：八個分頁（01 系統總覽 … 08 研究分析）。
- ``widgets.py``、``parameter_editor.py``、``trace_viewer.py``：共用元件（分頁表格、失效提示、圖表槽、參數表單、Trace 檢視）。
- ``presentation.py``：純顯示格式（不含工程公式）。
"""

from .workspace_view import TAB_CLASSES, TAB_KEYS, EngineeringWorkspaceView

__all__ = ["TAB_CLASSES", "TAB_KEYS", "EngineeringWorkspaceView"]
