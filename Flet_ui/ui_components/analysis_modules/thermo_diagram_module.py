import flet as ft
from Flet_ui.ui.components.record_editor import LinkedRecords
import flet_charts as fch
import matplotlib.pyplot as plt
from .base_analysis_module import REFERENCE_STATE_OPTIONS, BaseAnalysisModule
from ...ui.theme import (
    TOKENS,
    card_shadow,
    primary_button_style,
    style_dropdown,
    style_text_field,
)
from ..unit.thermo_draw.coolprop_utils import generate_thermo_diagram, safe_props, check_coolprop_fluid 
from chart.state_point_parser import StatePointParser
from domain.thermodynamics.thermo_policy import AUTO, Workflow, resolve_thermo_policy
import traceback # 用於印出詳細錯誤

class ThermoDiagramModule(BaseAnalysisModule):
    """
    熱力圖繪製模組
    """

    def __init__(self, unit_converter, page, analyzer, state_calculator):
        super().__init__(unit_converter, page, analyzer=analyzer, state_calculator=state_calculator)
        self.state_point_parser = StatePointParser()
        self._build_thermo_diagram_ui()


    # ======================================================
    # 模組登錄：提供 AnalysisDefinition 所需的註冊資料
    # ======================================================
    def get_analysis_definitions(self):
        """提供熱力圖分析的註冊資料與專屬結果呈現設定。

回傳：
    以分析名稱為鍵的模組註冊定義。
    """
        return {
            "熱力圖繪製": {
                "analysis_id": "thermodynamics.diagram",
                "show_execute_button": False,
                "show_result_panel": False,
                "ui": self.thermo_diagram_ui_container,
                "calc_func": self.calculate_thermo_diagram
            }
        }

    # ======================================================
    # 1️⃣ UI 建構區 (與前版相同)
    # ======================================================
    def set_diagram_type(self, diagram: str) -> None:
        """切換圖表種類並清除舊圖，避免顯示與目前路由不符的內容。

參數：
    diagram: 要顯示的圖表種類，限 P-h、T-s、P-v 或 T-v。

回傳：
    無。

引發：
    ValueError: 指定的圖表種類不在目前支援選項中。
        """
        supported_diagrams = {"P-h", "T-s", "P-v", "T-v"}
        if diagram not in supported_diagrams:
            raise ValueError(f"不支援的圖表種類：{diagram}")

        self.diagram_dd.value = diagram
        figure = self.chart.figure
        figure.clear()
        axes = figure.add_subplot(111)
        axes.text(0.5, 0.5, "尚未繪製", ha="center", va="center", color="gray")
        self.chart_container.visible = True
        self.chart.figure = figure
        self.result_text.value = "請輸入參數並點擊繪圖。"
        self.result_text.color = ft.Colors.GREY_600
        self.fluid_check_result.value = ""
        self.plot_btn.disabled = False

        try:
            chart_page = self.chart.page
        except RuntimeError:
            chart_page = None
        if chart_page:
            self.chart.send_message({"type": "refresh"})
        if self.parent:
            self.page.update()

    def _build_thermo_diagram_ui(self):
        """建立熱力圖輸入與繪圖區

回傳：
    無。"""
        #單位處理
        temp_unit = self.unit_converter.default_units["T"]
        # Heatmap defaults use MPa because the example values are 0.16 and 0.70 MPa.
        press_unit = "MPa"
        enthalpy_unit = self.unit_converter.default_units["H"]
        entropy_unit = self.unit_converter.default_units["S"]
        volume_unit = self.unit_converter.default_units["V"] 


        # --- 冷媒 TextField + 驗證按鈕 ---
        self.fluid_tf = style_text_field(ft.TextField(
            value="R134a",
            hint_text="例如 R134a, Water, Air",
            prefix_icon=ft.Icons.PROPANE_TANK_OUTLINED,
            expand=True,
            height=TOKENS.input_height,
        ))
        self.check_fluid_btn = ft.IconButton(
            icon=ft.Icons.FACT_CHECK_OUTLINED,
            on_click=self._on_check_fluid,
            tooltip="檢查冷媒名稱是否存在於 CoolProp",
            icon_color=TOKENS.primary,
            style=ft.ButtonStyle(
                bgcolor=TOKENS.primary_soft,
                shape=ft.RoundedRectangleBorder(radius=TOKENS.radius_sm),
            ),
        )
        self.fluid_check_result = ft.Text(value="", size=TOKENS.caption, color="grey")

        self.diagram_dd = style_dropdown(ft.Dropdown(
            options=[ft.dropdown.Option(x) for x in ["P-h", "T-s", "P-v", "T-v"]],
            value="P-h",
            expand=True,
            on_select=lambda event: self.set_diagram_type(event.control.value),
        ))

        # --- 參考狀態選項 ---
        self.ref_state_dd = style_dropdown(ft.Dropdown(
            options=[
                ft.dropdown.Option(code, text) for code, text in REFERENCE_STATE_OPTIONS
            ],
            value="Auto",
            expand=True,
        ))
        # 初始值採工作區預設；使用者選過後，之後套用的設定不再改動它。
        self.reference_state_default.register(self.ref_state_dd)

        # --- 壓力軸單位選項 ---
        self.pressure_unit_dd = style_dropdown(ft.Dropdown(
            options=[
                ft.dropdown.Option("MPa"),
                ft.dropdown.Option("kPa"),
            ],
            value="MPa",
            expand=True,
        ))

        # --- 輸入組合選項 ---
        self.input_pair_dd = style_dropdown(ft.Dropdown(
            options=[
                ft.dropdown.Option("Compressor", "壓縮機分析（吸氣與排氣）"),
                ft.dropdown.Option("T-P", "溫度 (T) - 壓力 (P)"),
                ft.dropdown.Option("P-h", "壓力 (P) - 焓 (h)"),
                ft.dropdown.Option("T-s", "溫度 (T) - 熵 (s)"),
                ft.dropdown.Option("P-s", "壓力 (P) - 熵 (s)"),
                ft.dropdown.Option("P-v", "壓力 (P) - 比容 (v)"),
            ],
            value="Compressor",
            expand=True,
            on_select=self._on_input_mode_change
        ))

        # --- 建立所有輸入欄 ---
        # 各輸入組合保有自己的資料與單位，不將不同模式的值重新配對。
        specs = {
            "T": ("溫度 T", "10, 50", temp_unit), "P": ("壓力 P", "0.16, 0.7", press_unit),
            "H": ("焓 H", "", enthalpy_unit), "S": ("熵 S", "", entropy_unit),
            "V": ("比容 V", "", volume_unit),
        }
        self.point_modes = {}
        for mode in ("Compressor", "T-P", "P-h", "T-s", "P-s", "P-v"):
            pair = "TP" if mode == "Compressor" else mode.replace("-", "").upper()
            entries = []
            for code in pair:
                name, default, unit = specs[code]
                entries.append(self.create_input_row("td_" + code, f"{name} ({unit})", default, code, unit))
            fixed = ("1　吸氣狀態", "2　排氣狀態") if mode == "Compressor" else ()
            editor = LinkedRecords("狀態點", entries, self.unit_converter, fixed=fixed)
            editor.on_edit = self._points_changed
            editor.visible = mode == "Compressor"
            self.point_modes[mode] = editor
        self._activate_points("Compressor")

        # --- 結果輸出與按鈕 ---
        self.result_text = ft.Text("請輸入參數並點擊繪圖。", selectable=True, size=TOKENS.caption + 1)

        # --- 初始空圖 ---
        fig, ax = plt.subplots(figsize=(8, 5.5))
        ax.text(0.5, 0.5, "尚未繪製", ha="center", va="center", color="gray")
        self.chart = fch.MatplotlibChart(figure=fig, expand=True)
        self.chart_container = ft.Container(
            content=self.chart,
            expand=True,
            height=560,
            bgcolor=ft.Colors.WHITE,
            border=ft.Border.all(1, TOKENS.border),
            border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        )

        # --- 版面配置：左側設定、右側結果圖表 ---
        self.info_text = ft.Text(
            "第一列填吸氣狀態，第二列填排氣狀態。",
            size=TOKENS.caption,
            color=TOKENS.text_secondary,
        )
        self.plot_btn = ft.Button(
            "繪製熱力圖",
            icon=ft.Icons.AUTO_GRAPH,
            on_click=self._on_plot_click,
            tooltip="依目前設定繪製熱力圖",
            style=primary_button_style(),
            expand=True,
        )
        self.connect_points_cb = ft.Checkbox(label="以線段連接狀態點", value=True,
                                             active_color=TOKENS.primary)

        def field(label: str, control: ft.Control) -> ft.Column:
            """以框外欄名包裝設定控制項，與其他工作區表單一致。

參數：
    label: 欄位名稱。
    control: 要包裝的 Flet 控制項。

回傳：
    欄名與控制項組成的直欄。"""
            return ft.Column(
                [ft.Text(label, size=TOKENS.body, weight=ft.FontWeight.W_500,
                         color=TOKENS.text_primary), control],
                spacing=6,
                expand=True,
            )

        def section(title: str, icon: ft.IconData, controls: list[ft.Control]) -> ft.Column:
            """建立設定面板中的分區標題與內容。

參數：
    title: 分區標題。
    icon: 分區圖示。
    controls: 分區內的控制項。

回傳：
    分區直欄。"""
            return ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(icon, size=16, color=TOKENS.text_muted),
                            ft.Text(title, size=TOKENS.caption, weight=ft.FontWeight.W_600,
                                    color=TOKENS.text_muted),
                        ],
                        spacing=6,
                    ),
                    *controls,
                ],
                spacing=TOKENS.spacing_sm + 2,
            )

        self.result_status_box = ft.Container(
            content=ft.Row(
                [ft.Icon(ft.Icons.INFO_OUTLINE, size=16, color=TOKENS.text_muted),
                 ft.Container(content=self.result_text, expand=True)],
                spacing=TOKENS.spacing_sm,
                vertical_alignment=ft.CrossAxisAlignment.START,
            ),
            padding=ft.Padding.symmetric(horizontal=12, vertical=10),
            bgcolor=TOKENS.surface_variant,
            border=ft.Border.all(1, TOKENS.border),
            border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
        )

        settings_card = ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Container(
                                content=ft.Icon(ft.Icons.TUNE, size=18, color=TOKENS.primary),
                                width=34, height=34, alignment=ft.Alignment.CENTER,
                                bgcolor=TOKENS.primary_soft,
                                border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
                            ),
                            ft.Text("繪圖設定", size=TOKENS.section_title, weight=ft.FontWeight.W_600,
                                    color=TOKENS.text_primary),
                        ],
                        spacing=TOKENS.spacing_sm + 4,
                    ),
                    section("工作流體", ft.Icons.PROPANE_TANK_OUTLINED, [
                        ft.Row([self.fluid_tf, self.check_fluid_btn], spacing=TOKENS.spacing_sm,
                               vertical_alignment=ft.CrossAxisAlignment.CENTER),
                        self.fluid_check_result,
                    ]),
                    ft.Divider(height=1, color=TOKENS.border),
                    section("圖表", ft.Icons.INSERT_CHART_OUTLINED, [
                        ft.Row([field("圖表類型", self.diagram_dd),
                                field("壓力軸單位", self.pressure_unit_dd)],
                               spacing=TOKENS.spacing_sm + 2),
                        field("參考狀態 (Reference State)", self.ref_state_dd),
                    ]),
                    ft.Divider(height=1, color=TOKENS.border),
                    section("狀態點", ft.Icons.SCATTER_PLOT_OUTLINED, [
                        field("輸入模式", self.input_pair_dd),
                        ft.Column(list(self.point_modes.values()), spacing=0),
                        ft.Container(
                            content=ft.Row(
                                [ft.Icon(ft.Icons.LIGHTBULB_OUTLINE, size=14, color=TOKENS.warning),
                                 ft.Container(content=self.info_text, expand=True)],
                                spacing=6,
                                vertical_alignment=ft.CrossAxisAlignment.START,
                            ),
                            padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                            bgcolor=TOKENS.warning_soft,
                            border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
                        ),
                        self.connect_points_cb,
                    ]),
                    ft.Row([self.plot_btn]),
                    self.result_status_box,
                ],
                spacing=TOKENS.spacing_md,
            ),
            padding=TOKENS.spacing_lg,
            bgcolor=TOKENS.surface,
            border=ft.Border.all(1, TOKENS.border),
            border_radius=ft.BorderRadius.all(TOKENS.radius_md),
            shadow=card_shadow(),
            col={"xs": 12, "md": 5},
        )
        chart_card = ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Container(
                                content=ft.Icon(ft.Icons.SHOW_CHART, size=18, color=TOKENS.warning),
                                width=34, height=34, alignment=ft.Alignment.CENTER,
                                bgcolor=TOKENS.warning_soft,
                                border_radius=ft.BorderRadius.all(TOKENS.radius_sm),
                            ),
                            ft.Column(
                                [
                                    ft.Text("熱力圖", size=TOKENS.section_title,
                                            weight=ft.FontWeight.W_600, color=TOKENS.text_primary),
                                    ft.Text("繪圖完成後，飽和曲線、等值線與狀態點會顯示在這裡。",
                                            size=TOKENS.caption, color=TOKENS.text_muted),
                                ],
                                spacing=2,
                                tight=True,
                                expand=True,
                            ),
                        ],
                        spacing=TOKENS.spacing_sm + 4,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    self.chart_container,
                ],
                spacing=TOKENS.spacing_md,
                expand=True,
            ),
            padding=TOKENS.spacing_lg,
            bgcolor=TOKENS.surface,
            border=ft.Border.all(1, TOKENS.border),
            border_radius=ft.BorderRadius.all(TOKENS.radius_md),
            shadow=card_shadow(),
            col={"xs": 12, "md": 7},
        )
        layout = ft.ResponsiveRow(
            controls=[settings_card, chart_card],
            spacing=TOKENS.spacing_md,
            run_spacing=TOKENS.spacing_md,
            vertical_alignment=ft.CrossAxisAlignment.START,
        )

        self.thermo_diagram_ui_container = ft.Container(layout, expand=True)

    # ======================================================
    # 1a. 冷媒驗證事件 (無變更)
    # ======================================================
    def _on_check_fluid(self, e):
        """使用者按下 [驗證] 按鈕時

參數：
    e (未指定型別): 函數輸入值。

回傳：
    無。"""
        fluid_name = self.fluid_tf.value.strip()
        if not fluid_name:
            self.fluid_check_result.value = "請輸入冷媒名稱"
            self.fluid_check_result.color = "red"
            if self.parent:
                self.page.update()
            return

        is_valid, msg = check_coolprop_fluid(fluid_name)
        
        if is_valid:
            self.fluid_check_result.value = f"'{fluid_name}' 驗證成功"
            self.fluid_check_result.color = "green"
        else:
            self.fluid_check_result.value = f"'{fluid_name}' 無效: {msg}"
            self.fluid_check_result.color = "red"
        
        if self.parent:
            self.page.update()

    # ======================================================
    # 1b. UI 模式切換 (無變更)
    # ======================================================
    def _points_changed(self, editor=None):
        self.chart_container.visible = False
        self.result_text.value = "狀態點已變更，請重新繪圖。"
        self.result_text.color = TOKENS.text_muted

    def _activate_points(self, mode):
        for key, editor in self.point_modes.items():
            editor.visible = mode == key
        for entry in self.point_modes[mode].entries:
            self.all_entries["td_" + entry["prop_code"]] = entry

    def _on_input_mode_change(self, e):
        mode = self.input_pair_dd.value
        self._activate_points(mode)
        self._points_changed()
        self.info_text.value = ("第一列填吸氣狀態，第二列填排氣狀態。" if mode == "Compressor"
                                else "每列為一個狀態點。全部留白時只畫底圖。")
        if self.parent:
            self.page.update()

    # ======================================================
    # 2️⃣ 繪圖邏輯：事件觸發
    # ======================================================
    def perform_plot(self, event=None) -> None:
        """執行完整的繪圖流程：更新狀態文字、呼叫計算、處理例外並回復按鈕狀態。

        供 UI 按鈕（``_on_plot_click``）與 dedicated view（見
        ``ThermoDiagramView.perform_calculation``，供 AppShell 的
        Ctrl+Enter 捷徑使用）共用的 *public* 執行入口，兩者最終都走這
        同一條路徑，確保 plot button 與 Ctrl+Enter 行為一致。

        參數：
            event: Flet 事件；此處不需讀取事件內容。

        回傳：
            無。
        """
        self.result_text.value = "繪製中..."
        self.result_text.color = "blue"
        self.plot_btn.disabled = True
        if self.parent:
            self.page.update()

        try:
            result_str = self.calculate_thermo_diagram(use_imperial=False)
            self.result_text.value = result_str
            self.result_text.color = "green" if "成功" in result_str else "red"

        except Exception as ex:
            print(f"Error in perform_plot: {ex}")
            traceback.print_exc()
            self.result_text.value = f"計算時發生未預期的錯誤: {ex}"
            self.result_text.color = "red"

        finally:
            self.plot_btn.disabled = False
            if self.parent:
                self.page.update()

    def _on_plot_click(self, e):
        """使用者按下 [繪圖] 按鈕時的既有事件簽章；轉交給 public perform_plot()。

參數：
    e (未指定型別): 函數輸入值。

回傳：
    無。"""
        self.perform_plot(e)

    # ======================================================
    # 3️⃣ 核心邏輯：計算並繪製圖形 (無變更)
    # ======================================================
    def calculate_thermo_diagram(self, use_imperial: bool) -> str:
        """呼叫 coolprop_utils.generate_thermo_diagram() 執行繪圖

參數：
    use_imperial (bool): 函數輸入值。

回傳：
    str：函數計算或處理後的結果。"""
        try:
            # --- 繪圖前驗證冷媒 ---
            fluid = self.fluid_tf.value.strip()
            if not fluid:
                raise ValueError("冷媒名稱不可為空")

            is_valid, msg = check_coolprop_fluid(fluid)
            if not is_valid:
                self.fluid_check_result.value = f"'{fluid}' 無效: {msg}"
                self.fluid_check_result.color = "red"
                if self.parent:
                    self.page.update()
                raise ValueError(f"冷媒 '{fluid}' 無效: {msg}")
            else:
                self.fluid_check_result.value = f"'{fluid}' 驗證成功"
                self.fluid_check_result.color = "green"
                if self.parent:
                    self.page.update()
            # --- 驗證結束 ---

            # 取得 UI 選項
            diagram = self.diagram_dd.value
            ref_state, preferred = self.reference_state_default.request_reference(self.ref_state_dd)
            if preferred is not None:
                # 工作區預設只是偏好：流體不支援時退回 Auto 規則（例如 Water 不支援 IIR）。
                ref_state = resolve_thermo_policy(
                    fluid, reference=AUTO, workflow=Workflow.CHART, preferred_reference=preferred
                ).reference_state
            pressure_unit_y_axis = self.pressure_unit_dd.value 
            input_mode = self.input_pair_dd.value 
            self._activate_points(input_mode)
            grid = self.point_modes[input_mode]
            # 保留舊版只繪製底圖的功能。只要有一格有值，就要求所有狀態點完整。
            has_data = any(value.strip() for row in grid.rows for value in row)
            if input_mode == "Compressor" or has_data:
                grid.validate()
            connect_points = self.connect_points_cb.value

            state_points_si = []

            # ==================================================
            # 壓縮機分析模式
            # ==================================================
            if input_mode == "Compressor":
                T_val_str = self.all_entries["td_T"]["val"].value
                P_val_str = self.all_entries["td_P"]["val"].value
                T_unit = self.all_entries["td_T"]["unit"].value
                P_unit = self.all_entries["td_P"]["unit"].value
                points = self.state_point_parser.parse(
                    pressures=P_val_str,
                    temperatures=T_val_str,
                    pressure_unit=P_unit,
                    temperature_unit=T_unit,
                )
                if len(points) != 2:
                    raise ValueError("壓縮機分析模式需要 T1, T2 (共 2 筆溫度) 和 P1, P2 (共 2 筆壓力)。")
                T1_K, T2_K = points[0].temperature_k, points[1].temperature_k
                P1_Pa, P2_Pa = points[0].pressure_pa, points[1].pressure_pa

                s1_J_kgK = safe_props("S", "T", T1_K, "P", P1_Pa, fluid, ref_state)
                if s1_J_kgK is None or s1_J_kgK != s1_J_kgK:
                    raise ValueError(f"無法計算 s1 (T1={T_val_str}, P1={P_val_str})")
                
                state_points_si.append({
                    "input_type": "T-P", "T_K": T1_K, "P_Pa": P1_Pa,
                    "label": "點 1 (s1)", "xytext": (5, -15) 
                })
                state_points_si.append({
                    "input_type": "P-s", "P_Pa": P2_Pa, "S_J_kgK": s1_J_kgK,
                    "label": "點 2s (s=s1)", "xytext": (-70, -5)
                })
                state_points_si.append({
                    "input_type": "T-P", "T_K": T2_K, "P_Pa": P2_Pa,
                    "label": "點 2 (s2)", "xytext": (5, 5)
                })

            # ==================================================
            # 標準輸入模式
            # ==================================================
            else:
                input_map = {
                    "T-P": {"val1_key": "td_T", "val2_key": "td_P", "type1": "T", "type2": "P", "si_key1": "T_K", "si_key2": "P_Pa"},
                    "P-h": {"val1_key": "td_P", "val2_key": "td_H", "type1": "P", "type2": "H", "si_key1": "P_Pa", "si_key2": "H_J_kg"},
                    "T-s": {"val1_key": "td_T", "val2_key": "td_S", "type1": "T", "type2": "S", "si_key1": "T_K", "si_key2": "S_J_kgK"},
                    "P-s": {"val1_key": "td_P", "val2_key": "td_S", "type1": "P", "type2": "S", "si_key1": "P_Pa", "si_key2": "S_J_kgK"},
                    "P-v": {"val1_key": "td_P", "val2_key": "td_V", "type1": "P", "type2": "V", "si_key1": "P_Pa", "si_key2": "V_m3_kg"}, 
                }
                if input_mode not in input_map:
                    raise ValueError(f"不支援的輸入組合: {input_mode}")

                config = input_map[input_mode]
                entry1 = self.all_entries[config["val1_key"]]
                entry2 = self.all_entries[config["val2_key"]]
                unit1 = entry1["unit"].value
                unit2 = entry2["unit"].value
                for v1_str, v2_str in (grid.rows if has_data else ()):
                    v1_val_si = self.unit_converter.convert_to_si(config["type1"], float(v1_str), unit1)
                    v2_val_si = self.unit_converter.convert_to_si(config["type2"], float(v2_str), unit2)
                    state_points_si.append({
                        "input_type": input_mode,
                        config["si_key1"]: v1_val_si,
                        config["si_key2"]: v2_val_si
                    })
            
            # ==================================================
            # 呼叫繪圖
            # ==================================================
            fig = generate_thermo_diagram(
                fluid=fluid,
                diagram=diagram,
                state_points_si=state_points_si, 
                connect_points=connect_points,   
                input_mode=input_mode,           
                ref_state=ref_state,             
                target_P_unit=pressure_unit_y_axis, 
                unit_converter=self.unit_converter,
                figure=self.chart.figure,
            )

            # Reuse the attached figure so Flet Charts keeps its live WebSocket manager.
            self.chart_container.visible = True
            self.chart.figure = fig
            try:
                chart_page = self.chart.page
            except RuntimeError:
                chart_page = None
            if chart_page:
                # Ask the existing Flet Charts manager to render the refreshed figure.
                self.chart.send_message({"type": "refresh"})
            point_count = len(state_points_si)
            if point_count == 0:
                 return f"成功繪製 {fluid} 的 {diagram} 圖 (無狀態點)。"
            if input_mode == "Compressor":
                return "成功繪製壓縮機分析 (3 個點)。"
            else:
                return f"成功繪製 {fluid} 的 {diagram} 圖 ({point_count} 個點)。"

        except Exception as ex:
            print(f"Error in calculate_thermo_diagram: {ex}")
            traceback.print_exc() 
            return f"熱力圖繪製失敗: {ex}"
