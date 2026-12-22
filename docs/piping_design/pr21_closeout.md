# 管路選型與圖表回歸規則

[使用說明](user_guide.md) · [設計依據](references/README.md) · [PR #21](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/pull/21)

## 自動檢查

專案 CI 在以 master 為目標的 PR 與推送至 master 時執行 pytest。下表列出維護入口。新增測試或工況後，pytest 會自動收集。

| 規則 | 維護位置 |
|---|---|
| R32 10 kW 預設其他條件應選液管 2 分、吸氣管 5 分。手動更改後重算須恢復選型。家用容量對照表固定 R410A 5 kW 選 2／4 分，7.1、8 kW 選 2／5 分。檢查吸氣管 1.5 K 上限、液管 1 K 只提醒、SC 嚴格大於 0.5 K、低於 2 K 只提醒、高差與無解處理 | [選型測試](../../tests/engineering/piping_design/test_auto_liquid.py) |
| 飽和兩支在臨界點相接，溫度遞增且取樣間距受限。全圖包含臨界點、完整循環和基準線。放大圖保留兩端點，限制圖框外路徑。縱軸刻度不可重複 | [圖表測試](../../tests/engineering/piping_design/test_chart_scene.py) |
| 壓差合計對齊欄位，收斂圖能呈現極小正值與零值 | 同上 |
| 冷媒輸入、重算、掃描與匯出流程 | [UI 元件測試](../../tests/engineering/piping_design/test_ui.py) |

[圖表工況表](../../tests/engineering/piping_design/chart_cases.json) 每筆共用一次求解，預設 20 段。每個工況跑一次飽和曲線檢查，加上 2 種圖 × 3 種視圖 × 3 種寬度 × 3 組壓力換算，共 54 組繪圖檢查。起始 11 種冷媒共 594 組。R123、R245fa 預設會閃蒸，改用 2 kW、SC₄ 10 K、零高差。這些檢查處理繪圖資料，文字重疊、字型和實際畫面仍需截圖確認。

## 選型透明度與匯出回歸

[診斷與匯出測試](../../tests/engineering/piping_design/test_sizing_diagnostics.py) 固定下列檢查。執行 `python -m pytest -q tests/engineering/piping_design/test_sizing_diagnostics.py`。

- R32、16 kW、單程 15 m、室內機在上 5 m，其他採預設輸入。自動選 3／6 分，液管摩擦等效約 0.553 K。吸氣管 4、5、6 分約為 7.172、1.918、0.697 K。禁止直接按門檻壓差比例線性換算。
- 固定 3／5 分掃描 10、13、16 kW，應分別符合、符合但提醒超過參考值、吸氣管壓降超限。SI 與 IP 切換要同步換算輸入草稿與圖軸。
- 確認累計壓差帶號、過冷度雙參考線及溫度雙曲線。檢查矩陣 CSV 欄數、JSON 與沿程 CSV 溫差一致，以及原六檔與另存 22 張圖。
- 人工複查網頁與 PNG 時注意小數刻度、缺值、終點標籤及無上升段時的回油說明。不得用空白圖、零值或自動換管掩蓋無效工況。

## 重跑與失敗紀錄

在專案根目錄執行。第二行只重跑上次失敗項目，沒有失敗時不跑。

```powershell
python -m pytest -q tests/engineering/piping_design
python -m pytest -q tests/engineering/piping_design --lf --lfnf=none
python -m pytest -q tests/engineering/piping_design/test_chart_scene.py -k R717
python -m pytest --cache-show=piping_design/failures
```

[失敗記錄程式](../../tests/engineering/piping_design/conftest.py) 依 pytest 測試 ID 自動累計同一案例失敗的執行次數，涵蓋準備、執行和清理階段。測試通過後，pytest 會從待重跑清單移除該項，歷史次數仍保留。收集錯誤或程序中斷請查 pytest 日誌。

本機紀錄存於 .pytest_cache，清快取會移除，不進版控。GitHub Actions 在該次工作摘要顯示失敗總數及前 20 個 ID，完整結果查測試日誌。CI 不跨執行累計，也不修改程式或預期值。

## 新問題如何加入長期檢查

1. 找出最小重現條件。若現有圖表規則適用，在工況表使用唯一名稱加一筆，例如 `"R32-10kW": {"fluid": "R32", "capacity_w": 10000}`。同一冷媒可有多組工況，欄位沿用 StudyConditions。
2. 若現有規則無法判斷，新增具體斷言或獨立 pytest 測試。無有效循環的案例應檢查失敗原因，勿放入有效圖表工況表。
3. 在修正前確認測試能重現問題，修正後重跑並提交測試。保留案例和修正原因，不要將失敗輸出直接設為預期值。

## UI 驗證順序

先跑 Python 檢查，再用 Flet Web 與 Playwright 切換冷媒、重算並確認結果列。擷取兩種全圖、局部放大與受影響頁面，記錄版本、工況、視窗尺寸。先看合併對照圖，再放大異常區域。這是驗證流程，CI 目前未自動擷取網頁截圖。

同一問題完成一次修正與重測算一輪。超過三輪仍未解決，才考慮 Computer Use。記錄使用原因，區分網頁版、桌面版與匯出 PNG 的驗證結果。
