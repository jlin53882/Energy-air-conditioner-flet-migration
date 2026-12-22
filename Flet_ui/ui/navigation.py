"""定義目前已實作工作區畫面的穩定路由。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class WorkspaceRoute:
    """描述一個可到達的工作區畫面及其穩定內部路由鍵。

    PR #4（Analysis Workspace Migration）之後，route 直接映射至各自的
    dedicated view，不再需要 ``analysis_category`` 這個中介欄位轉交給共用
    的 ``AnalysisTab.set_category``；因此不保留該欄位。
    """

    key: str
    label: str
    section: str
    icon: str
    description: str = ""


ROUTES = (
    WorkspaceRoute(
        "home", "首頁", "工作區", "SPACE_DASHBOARD_OUTLINED",
        description="總覽所有已實作的熱力學與冷凍空調工具。",
    ),
    WorkspaceRoute(
        "state_library", "狀態庫", "工作區", "BOOKMARKS_OUTLINED",
        description="管理已保存的冷媒與濕空氣狀態點，並比較兩個狀態（B − A）。",
    ),
    WorkspaceRoute(
        "thermo_properties", "狀態查詢", "熱力學", "SCIENCE_OUTLINED",
        description="以兩個獨立性質查詢冷媒或水的熱力狀態，並可計算廣延性質。",
    ),
    WorkspaceRoute(
        "compressor", "壓縮機", "冷凍系統", "COMPRESS_OUTLINED",
        description="壓縮比、壓縮功、等熵／容積效率、可逆功與 Exergy 分析。",
    ),
    WorkspaceRoute(
        "evaporator", "蒸發器", "冷凍系統", "AC_UNIT",
        description="以進出口焓值與質量流率計算蒸發器熱交換率。",
    ),
    WorkspaceRoute(
        "condenser", "冷凝器", "冷凍系統", "DEVICE_THERMOSTAT_OUTLINED",
        description="冷凝器放熱率，以及能量、熵與 Exergy 平衡分析。",
    ),
    WorkspaceRoute(
        "refrigeration_cycle", "冷凍循環", "冷凍系統", "LOOP",
        description="蒸氣壓縮循環 COP、流量與 P-h 圖。",
    ),
    WorkspaceRoute(
        "saturation", "飽和性質", "冷凍系統", "WATER_DROP_OUTLINED",
        description="已知壓力或溫度查詢冷媒泡點、露點與溫度滑移；已知壓力時另提供蒸發潛熱。",
    ),
    WorkspaceRoute(
        "superheat_subcooling", "過熱／過冷", "冷凍系統", "THERMOSTAT_OUTLINED",
        description="以現場量測壓力（錶壓或絕對）與管溫判讀過熱度或過冷度。",
    ),
    WorkspaceRoute(
        "batch", "批次與比較", "冷凍系統", "QUERY_STATS",
        description="冷凍循環與冷凝器 Exergy 的參數掃描、冷媒比較與敏感度分析（龍捲風圖）。",
    ),
    WorkspaceRoute(
        "heat_pump_simulation", "熱泵即時動畫示範", "冷凍系統", "ANIMATION",
        description="多元取熱雙效熱泵的即時動畫示範（PR17 的獨立示範模型，供操作與歷史比對）：電磁閥流路、變頻控制、水溫趨勢與 P-h 圖。"
                    "正式的情境研究請用「工程模型 → 動態模擬與性能改善」。",
    ),
    WorkspaceRoute(
        "psychrometrics", "濕空氣性質", "空氣處理", "AIR_OUTLINED",
        description="依海拔與乾濕球溫度或相對濕度計算濕空氣完整性質。",
    ),
    WorkspaceRoute(
        "air_loads", "空調負荷", "空氣處理", "WIND_POWER",
        description="新風負荷（焓差法，顯熱／潛熱）、加濕水量與蒸汽熱量，以及風量與冷量換算。",
    ),
    WorkspaceRoute(
        "air_processes", "空氣處理程序", "空氣處理", "HVAC_OUTLINED",
        description="氣流混合、顯熱加熱／冷卻、冷卻除濕與送風量，並標示在濕空氣線圖上。",
    ),
    WorkspaceRoute(
        "ph_chart", "P-h 圖", "圖表", "SHOW_CHART_OUTLINED",
        description="繪製壓力－焓圖並標示狀態點或壓縮過程。",
    ),
    WorkspaceRoute(
        "ts_chart", "T-s 圖", "圖表", "STACKED_LINE_CHART",
        description="繪製溫度－熵圖並標示狀態點或壓縮過程。",
    ),
    WorkspaceRoute(
        "psychrometric_chart", "濕空氣線圖", "圖表", "BUBBLE_CHART_OUTLINED",
        description="依海拔繪製濕空氣線圖，標示多個狀態點並列出完整性質。",
    ),
    WorkspaceRoute(
        "engineering_phase1", "工程建模與驗證", "工程模型", "ENGINEERING_OUTLINED",
        description="雙效熱泵第一階段：依總覽、參數試算、系統細節、驗證、研究與報告五個任務區組織（理論模型，非實機認證）。",
    ),
    WorkspaceRoute(
        "engineering_phase2", "動態模擬與性能改善", "工程模型", "TIMELINE",
        description="雙效熱泵第二階段：系統配置、動態模擬、控制策略、性能改善、驗證與報告五個任務區（理論與情境研究，不是性能認證）。",
    ),
    WorkspaceRoute(
        "piping_design", "冷凍循環與冷媒管路設計", "工程模型", "ACCOUNT_TREE_OUTLINED",
        description="單級蒸氣壓縮循環與液管、吸氣管的效能分析與管徑選型：25 組管徑比較、沿程壓降、閃蒸與回油檢查（理論模型，非實機認證）。",
    ),
    WorkspaceRoute(
        "unit_converter", "單位換算", "工具", "SWAP_HORIZ",
        description="壓力、溫度、溫差、冷凍能力（RT、kcal/h）、風量等常用單位即時換算。",
    ),
)

ROUTE_BY_KEY = {route.key: route for route in ROUTES}
DEFAULT_ROUTE = "thermo_properties"
