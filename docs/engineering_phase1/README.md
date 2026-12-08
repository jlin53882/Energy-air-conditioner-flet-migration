# 雙效熱泵第一階段：工程建模與驗證

> 本階段為理論工程建模與計算驗證，非實機性能認證；資料不足部分採明示情境或保留未知，實機驗證將於後續進行。

## 安裝與執行

```bash
uv sync --locked                                   # 依 uv.lock 安裝（新增 numpy、scipy、sympy、reportlab<5）
uv run python scripts/run_engineering_phase1.py    # C01–C08、驗證矩陣、圖表、四份報告（約 1 分鐘）
uv run python scripts/run_engineering_phase1.py --run-id my_run --no-pdf   # 只產 Markdown
uv run python scripts/run_engineering_phase1.py --skip-uncertainty     # 略過不確定參數敏感度（約 30 秒）
uv run pytest -q tests/engineering                 # 工程模型測試（約 1 分鐘，含一次完整執行）
uv run python run.py                               # Flet 介面 →「工程模型 → 工程建模與驗證」
uv run python scripts/measure_engineering_ui.py    # 工程頁無頭效能量測（約 2 分鐘）
```

PDF 需要系統已安裝的 CJK 字型（依序尋找 WenQuanYi Zen Hei、Noto Sans CJK、Windows 微軟正黑體、macOS 蘋方），
缺字（例如 − U+2212）改用系統 DejaVu Sans；專案不打包、不下載任何字型。找不到 CJK 字型時 PDF 產生會明確失敗。

## 輸出

`outputs/engineering_phase1/<run_id>/`（不入版控）：

| 檔案 | 內容 |
|---|---|
| `input_snapshot.json` | 全域參數＋八個案例文件＋執行中繼資料（commit、Python 與依賴版本、輸入指紋、命令） |
| `results.json` | 各案例結果摘要（SI） |
| `calculation_trace.json` | 完整 Calculation Trace（含求解器每次函數評估紀錄） |
| `verification_results.json` | V01–V22 驗證列與人工核對狀態（預設「未核對」） |
| `sensitivity.csv`、`tank_response.csv` | 敏感度點、水桶時間序列 |
| `figures/` | P-h、T-s、管路掃描、存量分布、COP 邊界、水桶、敏感度 |
| `uncertainty_study.json`、`literature_assumptions.json` | 不確定參數敏感度結果、執行時使用的工程假設與文獻 |
| `reports/` | 五份老師文件（Markdown + PDF） |

參考執行**不入版控**：以
`uv run python scripts/run_engineering_phase1.py --run-id reference_phase1 --reference-copy docs/engineering_phase1/reference_run`
產生到 `docs/engineering_phase1/reference_run/`（已列入 `.gitignore`）。交付時另以壓縮檔提供（含報告 PDF、圖表與 UI 截圖）。
`run_summary.json` 內的絕對路徑是產生時的 `outputs/` 位置，與複製後的位置不同。

## 老師交付文件（執行後產生於 `reference_run/reports/`）

1. `01_工程模型說明書`（.md／.pdf）
2. `02_完整工程演算書`
3. `03_模型驗證報告`
4. `04_模型結果與初步改善分析`
5. `05_文獻依據與工程假設`：參考文獻、參數來源、假設清單、文獻比較、適用限制、不確定參數敏感度、實驗優先順序

## 開發文件索引

| 文件 | 內容 |
|---|---|
| [audit_and_reuse.md](audit_and_reuse.md) | 主專案與 PR #17 盤點、重用矩陣、缺口 |
| [model_specification.md](model_specification.md) | 程式架構、模型 A／B、介面、資料契約 |
| [parameter_sources.md](parameter_sources.md) | 參數來源分類、未知參數、待核對資料 |
| [literature_review.md](literature_review.md) | 權威文獻查證、類比推估反算、無法取得的來源、參數變更與結果差異 |
| [verification_matrix.md](verification_matrix.md) | V01–V22 摘要與獨立性說明 |
| [model_limitations.md](model_limitations.md) | 物理、資料與數值限制 |
| [implementation_review.md](implementation_review.md) | 三輪審查（自審清單）、問題與修復 |
| [delivery.md](delivery.md) | 完成度、命令與結果、後續資料需求 |
| [ui_architecture.md](ui_architecture.md) | 工程頁 UI 架構、共用狀態、重用、效能、限制 |

## Flet 工程頁「工程建模與驗證」

左側導覽只有一個入口：「工程模型 → 工程建模與驗證」。頁內以五個任務區分組：總覽（系統總覽）、參數試算（參數試算、參數）、
系統細節（設備模型、管路設計、冷媒存量、穩態求解）、驗證（計算驗證）、研究與報告（研究分析）；共九個分頁，共用同一個工程案例。
參數數值的主要修改入口是「參數試算」；「參數」分頁的參數表為唯讀，其工程假設卡片可儲存查證紀錄，或把參數恢復為假設值。

- 頁首固定顯示案例、是否已寫入檔案、顯示模式、計算狀態、主要計算按鈕、「存檔」與更多選單（新建、載入、另存、撤銷、強制重算）。
  快捷鍵：Ctrl+Enter 計算、Ctrl+S 存檔。
- 分頁、表格、trace、圖表都按需建立，並依結果指紋快取；基礎／完整模式切換不重新計算。主要數值旁的「?」可開啟術語說明。

### 操作手冊

1. **計算**：按頁首「計算待更新案例」。只算失效或未算的案例；舊案例或舊執行的結果不會覆寫目前案例。
2. **看結果**：總覽依序為運轉情境、模型適用性與資料完整性、核心 KPI（各 COP 邊界分開）、流程示意、下一步。
   「部分邊界」「超出適用範圍」「未知」是結果的一部分，不能忽略；失效結果不顯示舊值。
3. **找參數**：「參數試算 → 試算」以名稱、英文、符號或 ID 搜尋；「設備參數」分頁點一列只顯示詳情，按「編輯／試算」才跳到試算，並可返回。
4. **暫時試算**：填新值後按「暫時試算（不改案例）」。不需理由，不寫入案例、基準、人工紀錄或報告。
5. **單參數掃描**：右側切到「單參數掃描」，設定起點、終點、點數（最多 25）後執行；可取消並保留已完成的點，失敗點留缺口，
   可匯出探索資料 CSV。
   系統 COP 等部分邊界的值會在圖、表與 CSV 標示未含項目；各點分母範圍不同時圖上斷線，不能直接比較。
6. **正式套用**：填「修改理由」後按「套用並重算」或「套用修改」，確認對話框列出會失效的案例。來源改為「研究假設」並保留原值；
   可「撤銷最近的正式修改」。
7. **人工驗算**：「驗證 → 核心人工驗算指南」選主題，依四步驟填寫；參考答案預設隱藏。只有按「記錄」才寫入人工核對；
   輸入中的內容是草稿，隨案例存檔保存。
8. **存檔與切換案例**：有未寫入的變更或試算草稿時，新建、載入、關閉桌面視窗前會詢問。覆寫本次沒開過的存檔需確認。
   網頁模式無法攔截關閉分頁。試算草稿不寫入案例檔。
9. **匯出**：「研究與報告 → 報告匯出」，全部案例有效時輸出五份報告（MD＋PDF）。
   匯出的是按下按鈕當下的快照；之後輸入、結果或人工紀錄改變時，畫面把舊路徑標成舊快照。
10. **研究（類比擬合與 UA）**：「研究與報告 → 假設／文獻」按「計算研究」才計算，計算期間不能同時執行其他模型計算。

架構、共用狀態、重用清單、效能與限制見 [ui_architecture.md](ui_architecture.md)；截圖不入版控，另以壓縮檔交付（`ui_screenshots/`）。
