# 工程工具箱

## 從哪裡開始

使用 Python 3.12 和專案的 uv.lock。舊的單項分析、冷媒管路設計和工程建模與驗證仍有各自的入口。新工具箱設在側欄的「工具」，首頁也能搜尋名稱、方法或工具鍵，例如「矩形 選徑」、「R744」或「NTU」。

```bash
uv sync --locked --python 3.12
uv run --locked python run.py
```

| 系統 | 工具數 | 常用操作 |
|---|---:|---|
| 空調與負荷 | 7 | 坪數、氣象、逐室、濕空氣、冷量量測、全熱交換、保溫 |
| 冷庫 | 2 | 貨物與包材、圍護與每日淨得熱 |
| 通風與風管 | 10 | 換氣、風口、圓矩形管、支路平衡、工作點、耗電、濾網、鈑材、房間風量 |
| 水系統 | 7 | 熱量換流量、水管、泵浦、NPSH、膨脹桶、Kv、冷卻塔 |
| 冷媒管路 | 3 | 一對多、元件存量與追加、兩相摩擦 |
| 設備與循環 | 7 | 性能表、交點、逆流熱交換器、閥件、多蒸發器、雙段 R32、跨臨界 CO₂ |
| 能源與報價 | 10 | 機房效率、增量電費、部分負載、時間電價、回收期、碳排、量測、熱回收、室溫、材料 |

[67 項需求的實作對照、缺口和參考來源](engineering-toolbox-coverage.md)按原評估順序排列。

### 工作流程

1. 點選工具後先核對欄位單位、工況及說明。預填資料只用於演示。右上角 SI 與 Imperial 僅切換輸出。結果、明細、比較、掃描與 CSV 由同一份原始結果換算，保留欄位、掃描軸、案例與跨頁傳值的原單位。用電量仍為 kWh、電功率為 kW、費用為元。
2. 數據表可由試算表貼入，或選擇 UTF-8 的 CSV／TSV，欄位順序同表單，**不含標題**。每個值都是數字，不使用千分位。氣象頁也能讀取單一逐時 EPW 年，氣象站、時區及海拔顯示於載入提示。只保存轉換後的序號、乾球及相對濕度。保留原檔以便追查。
3. 點「計算」或 Ctrl+Enter。修改欄位或切換工具會清除當前結果。背景晚回來的舊結果會被忽略。
4. 結果下方的按鈕列出帶入哪些欄位。只有按下按鈕才複製列出的值，目標的其他輸入仍保留。核對後重新計算。來源之後再修改，不會自動回寫已複製的案例。
5. 每工具有 A、B 兩個儲存位置。Ctrl+S 或「儲存」會覆寫選中位置的輸入，儲存只驗證基本型別、欄位限制、表格欄數及有限數值，實際計算另驗證工程條件。「比較 A、B」重新計算已儲存的兩案，比較同名同單位的數值，並列文字判定，明細依列序對齊，須先核對兩案列序。工具草稿在切頁時保留，關閉程式前請明確儲存。
6. 「單一參數敏感度分析」支援最多 25 個值，僅提供具數字欄位的工具。每點從原表單出發，失敗點保留原因。結果或掃描可複製、匯出 UTF-8 BOM CSV。長表輸入逐列編號。掃描先列全部工況摘要，再列各工況明細。

### 可重現的驗收案例

- 在逐室負荷把數值表改為 `0,0,0,4,0`，每人 75 W 顯熱及 55 W 潛熱，全熱應為 0.52 kW。帶到送風時只使用 0.30 kW 的正顯熱。從送風結果可傳給矩形風管，之後再傳給風機。送入的是此段壓降，仍需自行加上其他段、末端、濾網及設備阻力。
- 矩形風管設定 1500 CFM、高 12 in，使用預設空氣性質。寬度掃描填入 16、18、20，各佔一行。摩擦梯度約為 0.1276、0.0967、0.0757 inWG/100 ft。以 0.1 上限、1500 FPM 上限及寬高比 4 篩選，最小偶數寬為 18 in。計算採實際截面和水力直徑，等摩擦圓徑只顯示供核對。
- 現場冷量以入口 35 °C／60%、出口 26 °C／50%、大氣壓 101325 Pa、入口風量 300 m³/h 試算。全熱約 3.444 kW，析水約 3.64 kg/h。排水量不含管坡、存水彎或提升泵校核。
- 冷庫貨物 1000 kg 由 20 °C 降至 5 °C，比熱 3.8 kJ/(kg·K)，凍結前顯熱為 15.833 kWh。貨物總量另含包材與呼吸熱。可帶入冷庫日負荷，按有效時數轉成選機需求。
- 冰水 100 kW、溫差 5 K、密度 1000 kg/m³、比熱 4.186 kJ/(kg·K)，約 17.20 m³/h。將體積流量傳給水管後仍須核對密度及黏度。閉式循環的淨靜揚程填 0。
- 住宅夏月每月 320 度再用 40 度，依指定版次跨級增加 10 × 2.55 + 30 × 3.80 = 139.50 元。計算流動電費差，不含稅、最低費、折扣、契約、特殊補助等結算項目。輸入需符合完整抄表週期，夏月天數由使用者提供。

## 四層維護原則

這是邏輯相依上限，沒有要求每一個功能都建四個目錄。新增功能先選既有計算檔，再於同檔新增工具規格和算例，只有存在不同互動需求才新增畫面。

| 層次 | 負責範圍 | 修改後至少檢查 |
|---|---|---|
| 1 UI | `Flet_ui/ui/views/engineering_tools.py`、首頁、導覽。輸入、顯示、檔案選取及過期結果保護 | 直達搜尋、換頁保留、快捷鍵、背景回報 |
| 2 模組類別 | `application/engineering/tools.py` 的 ToolSuite 與 Result。分組、欄位對接、存讀、掃描及輸出 | 所有工具鍵、A/B 與欄位單位、舊檔版本 |
| 3 工程子模組 | `domain/engineering/` 下的 building_loads、distribution、refrigeration_tools、energy。每個領域聚合一組方法及規格 | 數值、邊界、負載方向與質能守恆 |
| 4 共用底層 | domain/units/toolbox.py、toolkit、既有管規和摩擦計算、參考狀態管理、`infrastructure/hvac_engines.py` 及文件儲存 | 三組完整 CI、套件版本、案例重現性與跨頁結果 |

`Flet_ui/flet_app.py` 是組裝入口，將計算引擎與文件儲存注入 ToolSuite，第三層不匯入 Flet 或基礎設施。十個只指定標題與服務的畫面已集中建立，保留每個畫面自己的實例。舊濕空氣 ASHF 計算移至 infrastructure/psychrometrics，原模組保留相容匯入。其他舊頁、Telegram 與圖表沿用現有契約。外部腳本若直接匯入被移除的 UI 子類別，需改用 DedicatedAnalysisView。

### 套件及維護

- [python-hvac](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) 直接由 uv 依固定原始碼版本安裝，Python 匯入名稱是 hvac。上游支援 Python 3.11 到 3.12，與本專案交集是 3.12。在 3.13 以上，逐室負荷、矩形風管和工作點會提示改用 3.12。禁止改裝同名的其他套件。Pint 0.24.4 避開上游單位字串相容性問題，pytz 由本專案補齊。更新請先跑整合測試。
- [PsychroLib](https://github.com/psychrometrics/psychrolib) 使用 SI。新工具與舊 ASHF 算法有不同近似，不應把兩者視為完全相同。不可在同一程序自行切到 IP 制。
- [fluids](https://fluids.readthedocs.io/) 用於水管與兩相摩擦，[ht](https://ht.readthedocs.io/) 用於逆流 ε-NTU。[CoolProp](https://coolprop.org/) 沿用專案鎖定版和共用鎖。新循環使用 DEF，避免其他頁修改焓基準時交錯。
- [台電簡要電價表](https://www.taipower.com.tw/media/dhuhrppu/%E7%B0%A1%E8%A6%81%E9%9B%BB%E5%83%B9%E8%A1%A8.pdf?mediaDL=true#page=3) 採 114 年 10 月 1 日實施版。變更費率須新增明確版本、轉換舊案例並測試各級距，不能僅替換數字。
- [EPW 格式](https://energyplus.net/assets/nrel_custom/pdfs/pdfs_v24.2.0/AuxiliaryPrograms.pdf#page=64) 使用 8 行標題，接續 8760 或 8784 列。序列按月、日、1–24 時核對，典型氣象年容許各月份來自不同年份。缺測或超出支援範圍時停止並提示列號。
- 範例的設備數據、冷媒追加規則、排碳係數、成本與時間電價沒有代表特定機型或年度。選型與施工前需另核原廠文件及現場條件。商用軟體的型錄、程式及表格均未隨專案分發。

### 開發檢查

```bash
uv lock --check
uv pip check
uv run ruff check application chart domain infrastructure run.py
uv run pytest -q tests/engineering/test_tool_suite.py
uv run pytest -q tests --ignore=tests/engineering
uv run pytest -q tests/engineering --ignore=tests/engineering/piping_design
uv run pytest -q tests/engineering/piping_design
```

Linux 產生中文 PDF 需要 ReportLab 可讀的 TrueType 字型，CI 使用 fonts-wqy-zenhei。也可使用個人字型路徑 `~/.local/share/fonts/wqy-zenhei.ttc`。只支援 PostScript 輪廓的 TTC 會略過。
