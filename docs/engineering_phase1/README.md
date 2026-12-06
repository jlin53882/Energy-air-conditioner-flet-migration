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

參考執行（已入庫）：[`reference_run/`](reference_run/)，由 commit `fa4b5a6` 以
`uv run python scripts/run_engineering_phase1.py --run-id reference_phase1 --reference-copy docs/engineering_phase1/reference_run` 產生。
`run_summary.json` 內的絕對路徑是產生時的 `outputs/` 位置，與複製後的位置不同。

## 老師交付文件（參考執行）

1. [工程模型說明書](reference_run/reports/01_工程模型說明書.pdf)（[MD](reference_run/reports/01_工程模型說明書.md)）
2. [完整工程演算書](reference_run/reports/02_完整工程演算書.pdf)（[MD](reference_run/reports/02_完整工程演算書.md)）
3. [模型驗證報告](reference_run/reports/03_模型驗證報告.pdf)（[MD](reference_run/reports/03_模型驗證報告.md)）
4. [模型結果與初步改善分析](reference_run/reports/04_模型結果與初步改善分析.pdf)（[MD](reference_run/reports/04_模型結果與初步改善分析.md)）
5. [文獻依據與工程假設](reference_run/reports/05_文獻依據與工程假設.pdf)（[MD](reference_run/reports/05_文獻依據與工程假設.md)）：參考文獻、參數來源、假設清單、文獻比較、適用限制、不確定參數敏感度、實驗優先順序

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

左側導覽只有一個入口：「工程模型 → 工程建模與驗證」。頁內有八個分頁：01 系統總覽、02 設備參數、03 設備模型、04 管路設計、
05 冷媒存量、06 穩態求解、07 計算驗證、08 研究分析。八個分頁共用同一個工程案例。

- 修改參數時理由必填，來源自動改為「研究假設」並保留原值；只有讀到該參數的案例（及其下游）標為「參數已變更，需重新計算」，
  失效的結果不再顯示。
- 計算在背景執行，只算失效或未算的案例；舊案例或舊執行的結果不會覆寫目前案例。
- 分頁、表格、trace、圖表都按需建立，並依結果指紋快取。
- 工程案例可新建、存檔、另存代號、載入，並可做重現比對（使用者工作區 `engcase_<代號>`）。
- 報告匯出與命令列入口使用同一份輸出。

架構、共用狀態、重用清單、效能與限制見 [ui_architecture.md](ui_architecture.md)，截圖見 [ui_screenshots/](ui_screenshots/)。
