# 第二階段：雙效熱泵動態模擬與性能改善研究

這個階段在第一階段（PR18）的穩態模型上加入**水桶、房間與控制的時間變化**，用來比較不同設定下「同一模型、同一假設」算出來的差異。

**它是理論與情境研究，不是性能認證，也不代表實機節能量。** 實機量測與驗證屬第三階段。

## 怎麼用

### 介面

側欄「工程模型 → 動態模擬與性能改善」，內含五個任務區：

| 任務區 | 做什麼 |
|---|---|
| 01 系統配置 | 研究定位、設備與確認狀態、三種冷媒流路、第二階段新增參數、模型限制 |
| 02 動態模擬 | 選範本、改情境設定、執行／取消／重置；看關鍵數值、結果動畫、時間序列圖、適用範圍說明 |
| 03 控制策略 | 定頻啟停／變頻 PI、遲滯、最短運轉與停機時間、水泵、室溫恆溫器；看啟停次數、事件與頻率 |
| 04 性能改善 | 情境快照（另存／覆寫／載入／刪除）、比較基準、與基準比較、D01–D12 案例研究與敏感度排序 |
| 05 驗證與報告 | 驗證矩陣 DV01–DV18、人工核對紀錄、單一時間步的完整演算、報告匯出 |

幾個要知道的行為：

- **執行在背景進行**，進度顯示的是「已完成的模擬時間／總模擬時間」，不是真實時間。
- **取消**在下一個時間步生效；已算完的部分保留為「部分結果」，並標示有效時間範圍。
- **沒有暫停**：模型沒有可續跑的暫停，所以沒有暫停按鈕。「播放結果動畫」只是重播已算完的結果。
- **改了草稿，舊結果就不再顯示**，要重新執行。
- **快照不可變**：存下當時的設定、輸入指紋與模型版本；之後模型或參數改了，快照會標示為「舊快照」。
- 動畫沿用 PR17 的示意圖元件，但數值全部來自本頁的 DYN2.QS 結果。

### 命令列（完整、可重現）

```
uv run python scripts/run_engineering_phase2.py
```

預設執行 D01–D12 全部情境、D12 的單參數掃描、驗證矩陣 DV01–DV18，並重跑第一階段 C01–C08 作回歸。常用選項：

| 選項 | 作用 |
|---|---|
| `--run-id ID`、`--output-root 目錄` | 輸出到 `<目錄>/<ID>/`（預設 `outputs/engineering_phase2/<時間戳>/`，不進版控） |
| `--cases D02,D07` | 只跑這些案例 |
| `--limit-duration 秒` | 把每個情境縮短（煙霧測試用；報告會標示不是完整情境） |
| `--skip-sweeps`、`--skip-phase1`、`--no-pdf` | 略過掃描、第一階段回歸、PDF |

輸出內容：`input_snapshot.json`、`results.json`、`verification_results.json`、`step_trace.json`、`performance.json`、`timeseries/`（每個情境的完整精度 CSV＋JSON）、`figures/`、`reports/`（五份文件 MD＋PDF）、`manifest.json`（每個檔案的 SHA-256）。

退出碼 0 表示被選的案例都跑完、驗證矩陣沒有未通過、第一階段回歸沒有失敗。

## 輸入檔

- `examples/engineering_phase2/parameters.json`：第二階段新增的參數（房間、FCU 盤管、水泵流量、室外條件、控制預設值），每一項都有來源等級與出處。第一階段的參數直接沿用同一份快照，不複製。
- `examples/engineering_phase2/scenarios.json`：D01–D12 的情境與掃描定義。

## 其他文件

| 文件 | 內容 |
|---|---|
| [model_specification.md](model_specification.md) | 模型 DYN2.QS：狀態、方程、求解、積分、控制、能源帳 |
| [formula_and_parameter_diff.md](formula_and_parameter_diff.md) | 與 PR18、PR17 的公式與參數差異 |
| [integration.md](integration.md) | 程式分層、與第一階段和 PR17 的重用關係 |
| [verification_matrix.md](verification_matrix.md) | DV01–DV18 各在檢查什麼、怎麼獨立重算 |
| [limitations.md](limitations.md) | 模型限制、不能下的結論、第三階段需要的量測 |
| [delivery.md](delivery.md) | 交付內容、怎麼重現、已知問題 |
