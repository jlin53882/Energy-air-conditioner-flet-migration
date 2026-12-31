# 自動檢查規則

[維護盤點](維護盤點.md) · [67 項需求對照](../engineering-toolbox-coverage.md) · [操作與四層架構](../engineering-toolbox.md)

每次確認問題，先保留最小重現案例，再把修正、回歸測試與本表放在同一個 PR。相同根因補案例，新根因依序追加編號。搬移測試時同步更新路徑。若只能人工驗證，先在下方寫明操作、預期結果和限制，不標記為已自動防護。PR 說明記錄驗收版本、各輪結果與未解事項。

## 可執行的檢查

PR #27 第一輪發現 HVAC-001 至 009 所涵蓋的六類問題。010 至 013 來自邊界與操作檢查。014 至 017 是跨模組保護。018 和 019 來自第二輪複查。使用 Python 3.12，執行 `uv run pytest -q tests/test_maintenance_rules.py tests/engineering/test_tool_units.py tests/engineering/test_tool_suite.py tests/test_flet_compatibility.py tests/characterization/test_pr1_review_finding_closure.py`。

| 編號 | 問題或觸發情境 | 驗收條件 | pytest 位置 |
|---|---|---|---|
| HVAC-001 | 主機 EER 誤放大千倍 | 35.16852842 kW 冷量、10 kW 輸入，兩種顯示均為 12 BTU/Wh | `tests/engineering/test_tool_units.py::test_plant_eer` |
| HVAC-002 | 右上角切換漏掉工程工具箱 | 從 AppShell 切至 Imperial，同步更新工具箱及原分析頁 | `tests/test_flet_compatibility.py::test_global_unit_toggle_propagates_to_dedicated_analysis_views` |
| HVAC-003 | 切換單位導致明細與案例不一致 | 走訪所有登錄工具，SI → Imperial → SI 保留輸入與傳值。1500 CFM、18×12 in 得 1000 FPM | `tests/engineering/test_tool_units.py::test_output_roundtrip` |
| HVAC-004 | 閥係數當流量換算，或溫差套用絕對溫標 | Cv 約為 1.1561 Kv。26 °C 對應 78.8 °F，升高 1 °C 的差額為 1.8 °F | `tests/engineering/test_tool_units.py::test_unit_roles` |
| HVAC-005 | 背景計算期間切換單位 | 完成時採目前輸出偏好，掃描與一般結果保留原始快照 | `tests/engineering/test_tool_units.py::test_global_units_during_work` |
| HVAC-006 | 比較與掃描捨棄文字判定 | 水管流速上限 0.001 m/s、膨脹閥 500 kW 保留無解或無符合資料，文字不相減 | `tests/engineering/test_tool_units.py::test_decisions` |
| HVAC-007 | 全年表格匯出成單一長欄 | 8760 筆資料可由標準 CSV 讀回，保留首尾順序與欄位單位 | `tests/engineering/test_tool_units.py::test_hourly_csv` |
| HVAC-008 | 計費月數與天數矛盾 | 完整一個月 28–31 日，兩個月 59–62 日。一個月填 62 日須拒絕 | `tests/engineering/test_tool_units.py::test_bill_cycle` |
| HVAC-009 | 儲存後仍顯示舊 A/B | 已顯示及尚未回傳的比較都應失效 | `tests/engineering/test_tool_units.py::test_replacing_comparison` |
| HVAC-010 | 錯誤表格覆蓋有效案例 | 以文字當氣象數值儲存失敗，原案例仍可讀回 | `tests/engineering/test_tool_units.py::test_protect_table` |
| HVAC-011 | 科學記號指數被截斷 | 風管運動黏度預設值占完整欄寬，保留 1/66400 精度 | `tests/engineering/test_tool_units.py::test_long_input` |
| HVAC-012 | 窄螢幕頁名與英制切換重疊 | 360、410、1440 px 檢查標題、圖示及單位按鈕可見性 | `tests/test_flet_compatibility.py::test_unit_toggle_narrow_screen` |
| HVAC-013 | 第一工況的明細擠掉其他掃描結果 | 先列全部工況摘要與錯誤，再列帶編號的明細 | `tests/engineering/test_tool_units.py::test_sweep_summary_before_details` |
| HVAC-014 | 跨頁或輸入變更時舊計算回傳 | 舊結果不得更新新頁面或重新啟用忙碌按鈕 | `tests/engineering/test_tool_suite.py::test_stale_output` |
| HVAC-015 | 不同服務同時修改冷媒參考狀態 | 服務實例共用同一把程序鎖 | `tests/characterization/test_pr1_review_finding_closure.py::test_reference_state_services_share_process_lock` |
| HVAC-016 | 下層反向依賴介面 | domain 不匯入 application，兩層皆不直接匯入顯示或基礎設施 | `tests/test_maintenance_rules.py::test_domain_dependencies` |
| HVAC-017 | 需求對照表遺失或重複 | 01 至 67 各一列，入口、範圍與來源欄非空 | `tests/test_maintenance_rules.py::test_coverage_inventory` |
| HVAC-018 | 掃描低載流率時摘要無法看出回油風險差異 | 預設支路低載比例 0.01 與 1，低於自訂門檻分別為 1 與 0 支，水平或下降段不列入分母 | `tests/engineering/test_tool_units.py::test_split_sweep_counts` |
| HVAC-019 | 工具箱子模組間相對匯入可能繞過分層檢查 | 解析具名與相對匯入，四個計算模組不可相互依賴，共用底層不可反向引用上層 | `tests/test_maintenance_rules.py::test_toolbox_module_direction` |
| HVAC-020 | 手打分隔符使參數移位或草稿遺失 | 十六張表全部逐格輸入，複製、刪除與切頁保留原欄位，錯格顯示提示 | `tests/engineering/test_tool_inputs.py::test_record_tables` |
| HVAC-021 | 大量匯入覆寫編輯或錯誤藏在別頁 | 預覽後須確認，失效的預覽不能覆寫新值，錯誤指向原列與欄名 | `tests/engineering/test_tool_inputs.py::test_stage_then_confirm` |
| HVAC-022 | 濕空氣側欄標籤重疊、換算漏掉空格及動態輸入留下過期結果 | 窄欄縱排，逐筆換算保留空格、配對和失效通知 | `tests/test_feature_extension_ui.py::test_point_rows_keep_partial_units_and_invalidate` |
| HVAC-023 | 熱力圖切換輸入組合沿用錯誤狀態點 | 模式獨立，壓縮機固定吸排兩點，變更後不再顯示舊圖 | `tests/test_flet_compatibility.py::test_thermo_points_stay_in_their_own_mode` |
| HVAC-024 | 空氣密度、黏度或 Re 與工況不符 | 濕空氣質量基準一致，驗證 Re、掃描重算及英制換算 | `tests/engineering/test_tool_inputs.py::test_air_properties_and_re` |
| HVAC-025 | 將水蒸氣當作液態水計算或黏度單位錯用 | 壓力低於飽和壓力時停止，核對候選管徑 Re 及冷熱順序 | `tests/engineering/test_tool_inputs.py::test_water_limits_and_viscosity` |
| HVAC-026 | 舊案例手動值被工況覆寫 | 版本與欄位相符才還原，A/B 可比較兩種模式，元件表分開保留 | `tests/engineering/test_tool_inputs.py::test_restore_does_not_reinterpret_manual_properties` |
| HVAC-027 | 冷媒狀態不可用時代入範例物性 | 用四種冷媒逐工具計算，拒絕不支援的流體、過高飽和壓與無效元件列 | `tests/engineering/test_tool_inputs.py::test_refrigerant_properties` |
| HVAC-028 | CoolProp 在超出冷媒模型範圍時仍回傳有限外插值 | 四種工具依流體三相點和臨界壓力檢查飽和輸入，過冷及過熱後再查溫度上下限。元件指出列號，掃描保留其他有效工況 | `tests/engineering/test_tool_inputs.py::test_reject_refrigerant_extrapolation` |
| HVAC-029 | 計算、比較、演算紀錄與報告出現 e 記號 | 顯示統一為 a × 10ⁿ，保留精度、正負號、單位及原始數值 | `tests/test_scientific_notation.py::test_scientific_number_presentation` |
| HVAC-030 | 圖表座標軸或 PDF 顯示 e 記號或指數缺字 | Matplotlib 科學記號使用數學上標、PDF 指數完整顯示 | `tests/test_scientific_notation.py::test_scientific_chart_and_pdf` |
| HVAC-031 | 新增顯示格式化時再次使用 Python e/g 格式 | 全專案檢查直接 e/g 格式，既有可編輯輸入、內部鍵與十進位展開除外 | `tests/test_scientific_notation.py::test_no_raw_scientific_output_formatters` |
| HVAC-032 | 風管物性小數的顯示與匯出數值不一致 | 公英制結果卡顯示上標科學記號，CSV 可解析回原始數值 | `tests/test_scientific_notation.py::test_duct_scientific_display_and_csv` |

CI 透過現有 pytest 分組執行測試。`test_rule_index` 檢查編號連續、路徑、函式存在、直接跳過標記與斷言。測試內容是否充分仍需審查，工具無法自行辨認尚未登錄的問題。

## 畫面複查

1. 在 1440 × 960、410 × 890 切換公英制，檢查頂列不重疊、指數完整、鍵盤焦點與觸控捲動。窄版表格可橫向捲動至最後一欄。
2. 比較 A/B 或掃描後切換單位，核對表頭、差額、下載的 CSV 與原始輸入。掃描中包含一筆無效值，其他工況仍須可用。
3. 檢查小於 10⁻⁴ 或大於 10⁶ 的數值、負值、零、極小殘差與不同單位，確認結果卡片、表格、A/B、掃描、圖表及 PDF 的指數完整。CSV／JSON 數值及可編輯欄位須可直接解析及回讀。
4. 紀錄執行環境和實際截圖。Flet 控制項測試無法判斷字型裁切或原生檔案選擇器行為。
