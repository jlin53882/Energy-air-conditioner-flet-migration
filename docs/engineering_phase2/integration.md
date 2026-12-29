# 整合架構

## 分層

```
domain/engineering/dynamic/          純物理與控制規則（不匯入 Flet、不寫檔）
  formulas.py   動態公式目錄（DF.*）
  plant.py      設備規格、狀態、單一時間點評估 evaluate()
  control.py    監督控制器 Supervisor
  simulate.py   情境、積分、單步重算 replay_step
  energy.py     整段指標與 COP 邊界
  wet_coil.py、psychrometrics.py   濕盤管與濕空氣（兩個階段共用）

application/engineering/dynamic/     情境、協調、比較、解讀、快照
  build.py      參數合併、情境建立與檢查、輸入指紋
  service.py    DynamicService：run／replay／metrics_trace／sweep；compare()
  cases.py、study.py   D01–D12 案例展開與執行、敏感度排序
  verification.py      驗證矩陣 DV01–DV18（預期值獨立重算）
  session.py    DynamicSession：草稿、不可變快照、比較基準、人工核對、單一計算槽
  display.py    顯示整理：單位換算、缺值語意、狀態標籤、圖表序列
  animation.py  時間序列 → PR17 示意圖記錄（只做欄位對應）
  catalog.py    研究定位、元件清冊、限制、量測需求等文字資料

infrastructure/engineering_reports/  圖表與報告
  dynamic_figures.py、dynamic_reports.py、dynamic_writer.py

Flet_ui/engineering/dynamic_composition.py   組合根（命令列與頁面共用）
Flet_ui/ui/views/engineering_dynamic/        頁面（只排版）
scripts/run_engineering_phase2.py            命令列入口
```

## 與第一階段的關係

- **共用**：物性服務、`Formula`／`CalculationTrace`、`refrigerant_side`、參數登錄與來源分級、驗證列與人工核對紀錄的資料結構、報告與 PDF 工具、純控制項（卡片、表格、收合區塊）。
- **各自獨立**：案例、草稿、存檔、比較基準、人工核對紀錄、報告。第二階段只「讀取」第一階段的參數快照。
- 第一階段的程式只改了四處（見 [formula_and_parameter_diff.md](formula_and_parameter_diff.md) 第 1 節），每一處都是獨立 commit 並有回歸證據。

## 與 PR17 的關係

- `domain/heat_pump/` 與「熱泵即時動畫示範」頁原樣保留。
- 第二階段從 PR17 **移植**了濕盤管與濕空氣演算法（成為共用實作），**重用**了示意圖元件 `HeatPumpSchematic`。
- `animation.py` 把 DYN2.QS 的時間序列轉成示意圖看得懂的記錄。PR17 的引擎不參與第二階段的任何計算。

## 架構規則（有測試）

- `domain/engineering/dynamic/`、`application/engineering/dynamic/` 不匯入 Flet。
- `Flet_ui/ui/views/engineering_dynamic/` 不匯入 domain、infrastructure、數值或繪圖套件；不含物理常數與單位換算；單檔不超過 400 行。
- `verification.py` 的 `build_rows` 只用基本算術重算預期值，不呼叫模型的公式或設備模組。

## 背景工作與取消

- 計算槽只有一個，由 `DynamicSession.begin`／`end` 管理，`end` 一律在 finally。
- 頁面在事件迴圈就先佔用計算槽，再把工作送到背景執行緒：剛按執行就按取消也有效，也不會同時排進兩件工作。
- 取消是合作式的：模擬在每個時間步之間檢查，案例研究在情境之間檢查。驗證矩陣、單步演算與匯出不能中途取消，這些工作進行時不顯示取消鈕。
- 被取消的案例研究會標示「已取消」，而且不覆蓋先前完整的研究結果。
- 任務區畫不出來時只顯示錯誤訊息，不會讓整頁或計算槽卡住；工作沒送出去就會把計算槽還回去。

## 新增一個情境或參數

1. 參數：加到 `examples/engineering_phase2/parameters.json`，填來源等級與出處；ID 不可與第一階段重複。
2. 情境：加到 `scenarios.json` 的某個案例的 `variants`；只寫與預設不同的欄位。
3. 要進驗證矩陣：在 `verification.py` 的 `collect` 收集模型輸出，在 `build_rows` 用獨立算式寫預期值。
