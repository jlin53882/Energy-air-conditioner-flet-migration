# WP0 盤點：主專案、PR #17 與歷史資料

盤點時間：2026-12；主專案基準 `master` @ `7ee1b10`；PR #17 `claude/ui-animation-model-discussion-1vpub0` @ `39bbdb7`
（open、未合併、29 檔、+13285 行）。PR #17 只做唯讀閱讀（本地 ref `pr17`），本工作未修改、合併或關閉它。

## 1. 主專案既有能力與重用

| 既有元件 | 位置 | 第一階段用途 | 方式 |
|---|---|---|---|
| ThermodynamicStateService（CoolProp、canonical SI） | `domain/thermodynamics/state_service.py` | 所有冷媒／水物性 | 直接重用；新增 `transport_properties_si`（黏度、熱傳導率、cp） |
| ThermodynamicStateProvider、`query_state` 錯誤契約 | `domain/refrigeration/states.py` | 物性查詢失敗分類 | 經 `TracedPropertyProvider` 包裝並寫入 Trace |
| 參考基準政策（ASHRAE／IIR／NBP／DEF） | `domain/thermodynamics/reference_state.py` | 案例必須明確指定基準 | 重用；V01 檢查基準定義 |
| 蒸氣壓縮循環求解 | `domain/refrigeration/vapor_compression.py` | 模型 A 設計點、模型 B 循環 | 重用；新增可選 `mass_flow_kg_s` 與 `CycleRecorder`（數值不變，既有測試全過） |
| PsychrometricService（ASHRAE 濕空氣） | `domain/psychrometrics`、`infrastructure/psychrometrics` | FCU 狀態、露點 | 直接重用 |
| P-h／T-s 繪圖 `generate_thermo_diagram` | `Flet_ui/ui_components/unit/thermo_draw/coolprop_utils.py` | 報告 P-h、T-s 圖 | 由組合根注入（infrastructure 不匯入 Flet_ui） |
| FletCalculationRunner | `Flet_ui/ui/calculation_runner.py` | 背景執行與匯出 | 直接重用 |
| JsonDocumentStore、工作區資料夾 | `infrastructure/storage` | 工作階段存檔 | 直接重用 |
| 導覽、AppShell、主題元件 | `Flet_ui/ui` | 工程頁 | 新增路由與 view |

未發現既有的報告／PDF、參數來源 registry、計算紀錄或系統耦合求解元件 → 新建（見 model_specification.md）。

## 2. PR #17 內容與處理

| PR #17 內容 | 評估 | 第一階段處理 |
|---|---|---|
| `docs/simulation-model.md` §1.1–1.12：歷史報告摘要（Te 5／Tc 60 °C、ṁ 0.072 kg/s、COP 4.15、表 8.1.1 等） | 唯一可取得的歷史數值來源，但是二手轉錄，原始頁碼未核對 | 所有值登錄為來源 C（歷史設計）、狀態「二手摘要，待核對」 |
| 壓縮機余隙容積模型（C = 0.1498、η = 0.5683，以假設額定工況校正） | 額定工況（7.2／54.4 °C、SH 11.1、SC 8.3、60 Hz）是假設；單點校正不能分離效率 | 不沿用模型；C08 以三效率模型重做「條件式校正」並明示非驗證 |
| 板式換熱器 UA 水側關聯式、蒸發器 UA 估算 | 幾何估算，PR 內已註明可能低估約 1.5 倍 | UA 作為示範參數並在 C07 掃描 ×0.63–×1.5 |
| 室外換熱器有效熱導 0.677 kW/K | 依賴進風 35 °C 假設 | C08 重算並揭露依賴 |
| 泵 √3VI、PF = 1 假設 | √3VI 為視在功率；PF 未量測 | 本階段不採 PF = 1；實功率保留未知，系統 COP 用明示 PF 情境並列敏感度 |
| FCU 水側／空氣側熱量比 1.1–2.4 | 資料不一致 | C08 原樣比較（模型重算 2.11），不調參數求吻合 |
| UI 動畫與互動 | 與第一階段工程核心無關 | 不重用 |

## 3. 歷史資料盤點

| 資料 | 狀態 |
|---|---|
| 原始畢業報告／研究報告 PDF | 未取得（使用者選擇先不上傳） |
| 壓縮機型錄、性能曲線 | 未取得 |
| 換熱器、FCU 型錄 | 未取得 |
| 實際配管尺寸、長度、高差 | 未取得 → 管路使用示範值 |
| 設備內容積（壓縮機殼體、儲液器） | 未取得 → 未知參數 |
| 泵／風機實功率、PF | 未取得 → 未知 |
| 長期運轉、啟停、控制紀錄 | 未取得 |

## 4. 缺口清單（影響可信度的順序）

1. 壓縮機性能曲線（多工況冷量與電力）。
2. 換熱器冷媒側與水側同時量測（反推 UA 與流量關係）。
3. FCU 空氣側／水側同時量測（解決熱量比不一致）。
4. 泵與風機實功率。
5. 配管與設備內容積（冷媒存量）。
6. 原始報告頁碼核對（所有「二手摘要」參數）。
