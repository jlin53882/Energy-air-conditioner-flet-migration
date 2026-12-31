# flet_app_re.py (主程式 - 負責依賴注入)
#
# PR #4（Analysis Workspace Migration）之後，此檔案不再依賴共用的
# ``AnalysisTab.set_category(...)`` 做 route switching，也不知道
# ``ph_chart`` / ``ts_chart`` 與 ``P-h`` / ``T-s`` 的對應關係 —— 每個
# route 直接映射到各自的 dedicated view；圖表 route 的啟用邏輯由
# ``ThermoDiagramView.activate_route()``（AppShell 的 generic route
# activation 協定）自行處理。

import logging
import os

import flet as ft

from .ui.app_shell import AppShell
from .ui.calculation_runner import FletCalculationRunner
from .ui.theme import MONO_FONT_URL, TOKENS, workspace_theme
from .ui.state import WorkspaceState
from .ui.views.home_view import HomeView
from .ui.views.dedicated_analysis_view import DedicatedAnalysisView
from .ui.views.state_library_view import StateLibraryView
from .ui.views.psychrometrics_view import PsychrometricsView
from .ui.views.thermo_diagram_view import ThermoDiagramView
from .ui.views.engineering_tools import EngineeringToolsView
from application.engineering.tools import ToolSuite
from infrastructure.hvac_engines import HvacEngines
from .ui.views.unit_converter_view import UnitConverterView
from .ui.views.engineering import EngineeringWorkspaceView
from .engineering.composition import build_session
from .engineering.piping_design_composition import build_piping_design
from .ui.views.piping_design import PipingDesignView
from .ui_components.analysis_modules.air_load_module import AirLoadModule
from .ui_components.analysis_modules.batch_module import BatchModule
from .ui_components.analysis_modules.hvac_compressor_module import CompressorModule
from .ui_components.analysis_modules.hvac_condenser_module import CondenserModule
from .ui_components.analysis_modules.hvac_evaporator_module import EvaporatorModule
from .ui_components.analysis_modules.psy_module import PsyModule
from .ui_components.analysis_modules.psy_process_module import PsyProcessModule
from .ui_components.analysis_modules.psychrometric_chart_module import PsychrometricChartModule
from .ui_components.analysis_modules.refrigeration_cycle_module import RefrigerationCycleModule
from .ui_components.analysis_modules.saturation_module import SaturationModule
from .ui_components.analysis_modules.superheat_subcooling_module import SuperheatSubcoolingModule
from .ui_components.analysis_modules.thermo_diagram_module import ThermoDiagramModule
from .ui_components.property_tab import PropertyTab
from .ui_components.unit.HVACAnalyzer import HVACAnalyzer
from .ui_components.unit.PropertyFormatter import PropertyFormatter
from .ui_components.unit.PsychrometricCalculator import PsychrometricCalculator
from .ui_components.unit.ThermoStateCalculator import ThermoStateCalculator
from .ui_components.unit.UnitConverter import UnitConverter
from application.air_loads import AirLoadService
from application.batch import BatchService
from application.air_processes import AirProcessService
from application.property_queries import PropertyQueryService
from application.refrigeration import RefrigerationService
from application.settings import AUTO_REFERENCE_STATE, SettingsService
from application.state_library import StateLibraryService
from infrastructure.storage import JsonDocumentStore, workspace_directory


def _load_default_reference_state(service: SettingsService) -> str:
    """讀取工作區設定中的預設 Reference State；設定檔無效或無法讀取時改用 ``Auto``。

參數：
    service: 工作區設定服務。

回傳：
    ``Auto`` 或 policy code。"""
    try:
        return service.load().default_reference_state
    except (OSError, ValueError):
        logging.getLogger(__name__).warning("工作區設定無法讀取，預設 Reference State 改用 Auto。", exc_info=True)
        return AUTO_REFERENCE_STATE


def main(page: ft.Page) -> None:
    """組合 HVAC 工作區畫面並掛載導覽外殼，不改動既有計算邏輯。

參數：
    page: Flet 提供的應用程式頁面。

回傳：
    無。"""
    page.title = "HVAC & Thermodynamics Engineering Workspace"
    page.window_width = 1440
    page.window_height = 960
    page.theme_mode = ft.ThemeMode.LIGHT
    page.theme = workspace_theme()
    page.bgcolor = TOKENS.background
    from Flet_ui.ui.views.piping_design.spec import NOTO_SANS_TC_URL, SANS

    page.fonts = {TOKENS.mono_font: MONO_FONT_URL, SANS: NOTO_SANS_TC_URL}

    unit_converter = UnitConverter()
    workspace_state = WorkspaceState()
    state_calculator = ThermoStateCalculator(unit_converter)
    formatter = PropertyFormatter(unit_converter)
    hvac_analyzer = HVACAnalyzer()
    psy_calculator = PsychrometricCalculator()
    property_query_service = PropertyQueryService(
        state_calculator.state_service, psychrometric_service=psy_calculator.service
    )
    # 錶壓換算的「海拔 → 大氣壓力」全系統共用濕空氣服務的同一個公式。
    pressure_from_altitude = psy_calculator.service.calculate_pressure_from_altitude

    property_view = PropertyTab(
        unit_converter=unit_converter,
        formatter=formatter,
        page=page,
        query_service=property_query_service,
        workspace_state=workspace_state,
        pressure_from_altitude=pressure_from_altitude,
    )

    # --- 每個分析分類擁有自己的既有模組實例，不再共用單一 AnalysisTab。 ---
    compressor_module = CompressorModule(
        unit_converter=unit_converter,
        page=page,
        analyzer=hvac_analyzer,
        state_calculator=state_calculator,
        pressure_from_altitude=pressure_from_altitude,
    )
    evaporator_module = EvaporatorModule(unit_converter=unit_converter, page=page, analyzer=hvac_analyzer)
    # 冷凝器㶲分析與冷凍循環共用同一個 application service。
    refrigeration_service = RefrigerationService(state_calculator.state_service)
    condenser_module = CondenserModule(
        unit_converter=unit_converter,
        page=page,
        analyzer=hvac_analyzer,
        state_calculator=state_calculator,
        refrigeration_service=refrigeration_service,
        pressure_from_altitude=pressure_from_altitude,
    )
    cycle_module = RefrigerationCycleModule(
        unit_converter=unit_converter,
        page=page,
        refrigeration_service=refrigeration_service,
    )
    saturation_module = SaturationModule(
        unit_converter=unit_converter,
        page=page,
        refrigeration_service=refrigeration_service,
        pressure_from_altitude=pressure_from_altitude,
    )
    superheat_module = SuperheatSubcoolingModule(
        unit_converter=unit_converter,
        page=page,
        refrigeration_service=refrigeration_service,
        pressure_from_altitude=pressure_from_altitude,
    )
    batch_module = BatchModule(
        unit_converter=unit_converter, page=page, batch_service=BatchService(refrigeration_service)
    )
    psy_module = PsyModule(unit_converter=unit_converter, page=page, psy_calculator=psy_calculator)
    # 空氣處理與濕空氣線圖共用同一個 application service。
    air_process_service = AirProcessService(psy_calculator.service)
    air_process_module = PsyProcessModule(
        unit_converter=unit_converter, page=page, air_process_service=air_process_service
    )
    air_load_module = AirLoadModule(
        unit_converter=unit_converter, page=page,
        air_load_service=AirLoadService(air_process_service, state_calculator.state_service),
    )
    psychrometric_chart_module = PsychrometricChartModule(
        unit_converter=unit_converter, page=page, air_process_service=air_process_service
    )
    diagram_module = ThermoDiagramModule(unit_converter, page, hvac_analyzer, state_calculator)

    def analysis(module: object, title: str, subtitle: str, *, background: bool = False) -> DedicatedAnalysisView:
        """只差標題與服務的頁面共用建構方式，每次仍建立獨立控制項。"""
        return DedicatedAnalysisView(
            title=title, subtitle=subtitle, modules=[module], workspace_state=workspace_state,
            runner=FletCalculationRunner(page) if background else None,
        )

    compressor_view = analysis(compressor_module, "壓縮機分析", "分析壓縮機壓力、功率與效率相關計算")
    evaporator_view = analysis(evaporator_module, "蒸發器分析", "分析蒸發器熱交換相關計算")
    condenser_view = analysis(condenser_module, "冷凝器分析", "分析冷凝器熱交換相關計算")
    cycle_view = analysis(cycle_module, "冷凍循環", "蒸氣壓縮循環 COP、流量與 P-h 圖")
    saturation_view = analysis(saturation_module, "飽和性質", "已知壓力或溫度，查詢冷媒泡點、露點與溫度滑移；已知壓力時另提供蒸發潛熱")
    superheat_view = analysis(superheat_module, "過熱／過冷", "以現場量測壓力（錶壓或絕對）與管溫判讀過熱度或過冷度")
    # 批次計算最多 400 點，在背景執行緒計算，避免阻塞 UI 事件迴圈。
    batch_view = analysis(batch_module, "批次與比較", "冷凍循環與冷凝器 Exergy 的參數掃描、冷媒比較與敏感度分析", background=True)
    psychrometrics_view = PsychrometricsView(psy_module, workspace_state=workspace_state)
    air_process_view = analysis(air_process_module, "空氣處理程序", "氣流混合、顯熱加熱／冷卻、冷卻除濕與送風量估算")
    air_load_view = analysis(air_load_module, "空調負荷", "新風負荷、加濕負荷，以及風量與冷量換算")
    psychrometric_chart_view = analysis(psychrometric_chart_module, "濕空氣線圖", "依海拔繪製濕空氣線圖並標示多個狀態點")
    diagram_view = ThermoDiagramView(diagram_module)

    # 使用者保存的狀態點與工作區設定（家目錄下的工作區資料夾）；可保存狀態點的畫面共用同一個服務。
    workspace_store = JsonDocumentStore(workspace_directory())
    state_library = StateLibraryService(workspace_store)
    for view in (property_view, condenser_view, cycle_view, saturation_view, superheat_view,
                 psychrometrics_view, air_load_view):
        view.attach_state_library(state_library)
    state_library_view = StateLibraryView(state_library, unit_converter)

    # 設定的預設 Reference State 只作為各頁選單的初始值；各頁仍各自調整，不設定 process-global 基準。
    default_reference_state = _load_default_reference_state(SettingsService(workspace_store))
    for target in (property_view, condenser_module, cycle_module, saturation_module, superheat_module,
                   diagram_module):
        target.apply_default_reference_state(default_reference_state)

    analysis_views = {
        "compressor": compressor_view,
        "evaporator": evaporator_view,
        "condenser": condenser_view,
        "refrigeration_cycle": cycle_view,
        "saturation": saturation_view,
        "superheat_subcooling": superheat_view,
        "batch": batch_view,
        "psychrometrics": psychrometrics_view,
        "air_processes": air_process_view,
        "air_loads": air_load_view,
        "psychrometric_chart": psychrometric_chart_view,
    }
    # 首頁統計只使用各 dedicated view 實際註冊的分析定義數量。
    analysis_counts = {key: len(view.adapter.definitions) for key, view in analysis_views.items()}
    shell_ref: dict[str, AppShell] = {}

    def choose_fluid(fluid: str) -> None:
        """將常用冷媒捷徑套用至熱力性質工作區。

參數：
    fluid: 要選取的流體名稱。

回傳：
    無。"""
        shell_ref["shell"].navigate("thermo_properties")
        property_view.fluid_tf.value = fluid
        property_view.on_fluid_change(None)

    toolbox = EngineeringToolsView(ToolSuite(HvacEngines(), workspace_store), FletCalculationRunner(page))

    def open_tool(key: str) -> None:
        shell_ref["shell"].navigate("engineering_tools")
        toolbox.select(key)

    home_view = HomeView(
        lambda route_key: shell_ref["shell"].navigate(route_key),
        analysis_counts=analysis_counts,
        total_analyses=sum(analysis_counts.values()),
        on_fluid=choose_fluid,
        on_tool=open_tool,
    )
    engineering_view = EngineeringWorkspaceView(build_session(workspace_store), runner=FletCalculationRunner(page))
    piping_session, piping_services = build_piping_design(workspace_store)
    piping_view = PipingDesignView(piping_session, runner=FletCalculationRunner(page), services=piping_services)
    views = {
        "home": home_view,
        "state_library": state_library_view,
        "thermo_properties": property_view,
        "compressor": compressor_view,
        "evaporator": evaporator_view,
        "condenser": condenser_view,
        "refrigeration_cycle": cycle_view,
        "saturation": saturation_view,
        "superheat_subcooling": superheat_view,
        "batch": batch_view,
        "psychrometrics": psychrometrics_view,
        "air_processes": air_process_view,
        "air_loads": air_load_view,
        "ph_chart": diagram_view,
        "ts_chart": diagram_view,
        "psychrometric_chart": psychrometric_chart_view,
        "engineering_tools": toolbox,
        "unit_converter": UnitConverterView(unit_converter),
        # 第一階段「工程建模與驗證」：單一側欄入口，內含八個按需建立的分頁；與命令列入口共用同一組合根，
        # 計算在背景執行緒進行。第二階段「動態模擬與性能改善」將是另一個主頁面，共用同一組服務。
        "engineering_phase1": engineering_view,
        # 冷凍循環與冷媒管路設計：獨立路由與獨立研究工作階段，不共用 EngineeringSession。
        "piping_design": piping_view,
    }

    def on_unit_system_change(unit_system: str) -> None:
        """更新全域輸出偏好並重新呈現各 dedicated view，不改寫輸入欄位單位。

參數：
    unit_system: 要套用的輸出單位系統。

回傳：
    無。"""
        property_view.set_output_unit_system(unit_system)
        state_library_view.set_output_unit_system(unit_system)
        piping_view.set_output_unit_system(unit_system)
        toolbox.set_output_unit_system(unit_system)
        for view in analysis_views.values():
            view.set_output_unit_system(unit_system)

    shell = AppShell(
        page,
        views,
        on_unit_system_change=on_unit_system_change,
        state=workspace_state,
    )
    shell_ref["shell"] = shell
    page.add(shell)
    page.update()
    # 桌面模式：關閉視窗前保護工程頁未儲存的內容（網頁模式的分頁關閉無法攔截）。
    engineering_view.guard_window_close(page, lambda: shell.navigate("engineering_phase1"))


def prefer_canvaskit() -> None:
    """網頁模式固定使用 CanvasKit 渲染器（桌面視窗不受影響）。

Flet 的 ``AUTO`` 在 Chromium 上會選 skwasm；走查時曾遇到分頁崩潰與 WebAssembly ``unreachable``。CanvasKit 是 Flet 網頁版的
預設渲染器。環境變數 ``FLET_WEB_RENDERER`` 已設定時以它為準。

回傳：
    無。"""
    os.environ.setdefault("FLET_WEB_RENDERER", ft.WebRenderer.CANVAS_KIT.value)


if __name__ == "__main__":
    prefer_canvaskit()
    ft.run(main)
