# 交付說明

> 本階段為理論工程建模與計算驗證，非實機性能認證；資料不足部分採明示情境或保留未知，實機驗證將於後續進行。

## 完成度

| 工作包 | 內容 | 狀態 |
|---|---|---|
| WP0 | 主專案與 PR #17 盤點、重用矩陣 | 完成（[audit_and_reuse.md](audit_and_reuse.md)） |
| WP1 | Calculation Trace、SymPy 公式目錄（57 條）、參數 registry（來源 A–F） | 完成 |
| WP2 | 模型 A 指定設計點循環（C01） | 完成 |
| WP3 | 壓縮機、ε-NTU 換熱器、節流、泵、FCU（C02） | 完成 |
| WP4 | 管路（單相、兩相均相流、反向選管、最大長度）、冷媒存量（C03、C04） | 完成；存量依資料只能給部分小計或上下限 |
| WP5 | 模型 B 共同運轉點：準穩態與整體穩態；水冷與氣冷示範拓樸；COP 依邊界分列（C05） | 完成；COP 多為部分邊界 |
| WP6 | 水桶時間響應（C06）、敏感度（C07）、歷史比對（C08） | 完成；C08 只屬內部一致性／條件式校正 |
| WP7 | Flet 工程頁、執行腳本、四份老師文件（MD＋PDF） | 完成；只測網頁模式；介面已依追加規格改為八分頁（見下節） |
| WP8 | 測試、三輪審查 | 完成（初版自審；UI 追加開發另做三輪獨立審查）；見 [implementation_review.md](implementation_review.md) |

## 命令與結果

```bash
uv sync --locked
uv run python scripts/run_engineering_phase1.py --run-id reference_phase1 --reference-copy docs/engineering_phase1/reference_run
uv run pytest -q
```

| 檢查 | 結果 |
|---|---|
| 執行腳本 | C01–C03、C06–C08 success；C04 partial（簡化迴路完整，但整台系統清冊的元件存在與容積未確認）；C05 partial（數值收斂並通過能量驗收，但 FCU 進水低於露點，超出乾盤管適用範圍，保留為探索情境）；約 1 分鐘 |
| 驗證矩陣 | 104 列：通過 102、未通過 0、待驗證 2（V11 泵實功率兩列；V01 改以 Arkema 公開飽和表比較，屬同一狀態方程式的實作一致性檢查） |
| 人工核對 | 全部「未核對」 |
| 測試 | 全部通過（數量見 PR #18 本文 F 節；工程測試 `tests/engineering/` 含術語、解讀與雙模式測試；約 2 分鐘） |
| 乾淨環境重現 | 前一版與參考執行 5,386 個浮點值在 rel 1e-9 內一致（本次追加未重做乾淨環境比對） |

## UI 追加開發（工程建模與驗證：八分頁）

架構、共用狀態、重用清單與限制詳見 [ui_architecture.md](ui_architecture.md)。

| 項目 | 結果 |
|---|---|
| 側欄入口 | 只有一個「工程建模與驗證」；舊路由移除，第二階段尚未建立頁面 |
| 分頁 | 01 系統總覽、02 設備參數、03 設備模型、04 管路設計、05 冷媒存量、06 穩態求解、07 計算驗證、08 研究分析 |
| 共用案例 | 全部分頁讀同一個 `EngineeringSession`；修改參數後受影響結果標示「參數已變更，需重新計算」 |
| 增量計算 | 依實際讀取參數的依賴指紋判斷；改 C03 管徑只重算 C03＋C04 |
| 背景計算 | 執行世代 token＋工作案例 ID；舊工作完成不會覆寫新案例；前一案例未收尾時拒絕重疊計算 |
| 測試 | `tests/engineering/test_workspace_ui.py` 24 項；完整回歸見「命令與結果」表 |
| 效能（無頭） | 完整計算 43.8 s；改 C03 參數後增量 0.16 s；Trace 一頁 30 步 3.5 ms；圖表首次 0.10–0.57 s、快取 < 0.1 ms；分頁第二次切換 0.1–0.2 ms（[ui_performance_headless.json](ui_performance_headless.json)） |
| 效能（瀏覽器） | 載入 1.55 s；完整計算 41.2 s；分頁第一次切換伺服端 0.6–24 ms、第二次 ≤ 1.9 ms；顯示模式切換伺服端 83–88 ms（[ui_performance_browser.json](ui_performance_browser.json)） |
| 截圖 | 34 張（八分頁、編輯表單、過期提示、增量重算、基礎／完整模式、術語對話框、驗證閱讀順序、研究頁）；不入版控 |
| 審查 | 三輪獨立審查（子 agent）與處理結果見 [implementation_review.md](implementation_review.md) |
| 狀態 | **PARTIAL**：只測網頁模式；桌面模式未測；人工核對未進行 |

## 文獻依據與工程假設（追加開發）

詳見 [literature_review.md](literature_review.md) 與參考執行報告 05。

| 項目 | 結果 |
|---|---|
| 文獻 | 9 筆（ORNL／AHRI AREP #11、ORNL/TM-2013/414、Lemmon 2003、CoolProp 2014、IAPWS R6-95、Bentley 粗糙度表、NIST PU、Arkema R-410A 飽和表、EnergyPlus 工程參考）；無法取得者列於報告 05 與 literature_review.md |
| 工程假設 | 33 筆（依據：直接 5、類比推估 5、探索情境 16、保留未知 7），22 筆有範圍，其中 20 筆納入敏感度 |
| 類比推估 | 壓縮機 η_is 0.719、η_em 0.915、η_v 0.910、k_rev 0.972：由 AREP #11 表 A1 以 CoolProp 反算（測試重現），同型號重測交叉檢查；**不是本機性能** |
| 管理 | 「02 設備參數」分頁內的「工程假設與文獻依據」卡片（不新增側欄）；文字欄位可編、可把參數恢復為假設值 |
| 不確定參數敏感度 | 一次一個參數、上下限各重算受影響案例（約 29 s）；依未加權最大相對變化排序前五：吸氣管長 177 %、板式冷凝器冷媒側容積 81 %、吸氣管局部損失係數 48 %、η_is 37 %、壓縮機殼體容積 34 %（加權後的實驗優先順序不同，見報告 05 §7；範圍不是統計信賴區間） |
| 限制 | 公式驗證＋文獻支持 ≠ 實機性能驗證 |

## 工程補強（37fcf7e9 規格：類比擬合、UA 研究、文獻補強）

| 項目 | 結果 |
|---|---|
| 壓縮機類比擬合 | 相似型號（Copeland ZP21K5E，非本機）ORNL 66 點；以「同一 Te 為一組」留一組交叉驗證選式：η_is 選 tetc2，訓練 RMSE 0.0077、交叉驗證 0.0085；另一份 ORNL 報告外部 RMSE 0.029、偏差 +0.028（約 3 個百分點）。只作研究，不改基準模型 |
| UA 研究 | 冷凝器以選型工況反推 3790 W/K（校正，非驗證）；流量修正公式只列「若採用」，量級示意（φ 0.22、n 0.663，未核對）約 3448 W/K（−9 %），不採用 |
| 文獻 | 新增 Arkema R-410A SI 飽和表（V01）與 EnergyPlus 乾盤管說明；Hitachi 規格、Muley & Manglik 原文未取得，失敗紀錄在 literature_review.md |
| 敏感度（每個輸出前幾名） | Q_e：蒸發器 UA、η_v；P_comp：η_is、η_v、η_em；主機 COP：η_is、蒸發器 UA；吸氣管壓降：吸氣管長、局部損失；冷媒存量：板式冷凝器容積、殼體容積（UI「不確定參數」卡與報告 05） |

## 工程數據解讀與學習輔助（追加規格）

| 項目 | 內容 |
|---|---|
| 術語架構 | `application/engineering/glossary.py` 單一來源：140 個術語（10 類）、117 個欄位對應、8 個案例與 4 個變體名稱、7 個狀態、13 個按鈕名稱、8 個分頁導引、11 步操作導引、72 條參數→術語規則（125 個參數全部對到術語）；`check_registry()` 檢查公式／假設 ID 與規則 |
| 覆蓋限制 | 每個術語都有中文名、定義與用途；增減影響、常見誤解、文獻、驗證建議只有部分術語有（約 20–80 項），其餘留空而不硬寫 |
| 中文優先 | UI 標籤先查 glossary 欄位名稱；殘差 R_evap／R_cond 等以中文名稱顯示 |
| 雙模式 | 「基礎解讀」（預設）與「完整工程」；只重建目前分頁，不重算（實測 0 次重算、0 次 CoolProp、0 次新快取未命中）；偏好存在 `engineering_ui_preferences`，不隨案例存檔 |
| 說明對話框 | 每個主要數值旁「?」：定義、物理意義、為何要算、變大／變小、常見誤解、驗證方式；完整模式另含公式 ID 與文獻 |
| 結果解讀 | `interpretation.py` 依實際結果以固定規則產生（不使用 AI 服務）：COP、水桶淨熱（容差取該結果的求解驗收容差）、求解器、冷媒存量、管路、敏感度、驗證狀態；資料不足時明說無法判定；類比資料一律標「非本機實測」 |
| 分頁改進 | 每頁頂端導引卡；總覽：狀態面板、案例說明、操作導引、術語瀏覽；穩態：A 摘要（含 ṁ_r、FCU 冷量、雙效 COP）、B 能量流向、C 解讀、D 求解紀錄（完整模式）；設備：原理卡；驗證：16 面向明細、閱讀順序、CoolProp 說明；研究：類比擬合／UA 研究、敏感度導讀；參數：用途與增減影響 |
| 報告 | 報告 1 新增案例名稱與術語表；報告 3 新增閱讀順序、CoolProp 說明、各項驗證目的；報告 4 新增結果解讀 §10 |
| 測試 | `tests/engineering/test_glossary_interpretation.py`：術語完整性、按鈕名稱真的存在、模式切換不重算、偏好保存、解讀不誤稱實測、水桶容差、殘差中文名、操作導引等 |
| 未做（如實揭露） | 設備頁未拆成 9 項分節；參數表沒有「是否需重算」欄；沒有自動「修改前後比較」（導引說明以另存代號手動對照）；術語一致性只測 UI 與 glossary，未逐字比對報告 |

## 主要結果（示範參數，非實機值）

| 案例 | 結果 |
|---|---|
| C01-D | ṁ 0.072 kg/s；Qe 9.606 kW；W 4.015 kW；Qc 13.621 kW；COP 冷 2.393、熱 3.393；排氣 99.0 °C（η_is 0.719 類比推估） |
| C03 | 液管 1.66 m/s、Δp 25.8 kPa；吸氣管 9.12 m/s、Δp 9.03 kPa（ΔTsat 0.32 K）；兩相管 4.70 kPa（條件式） |
| C04 | 完整示範 1.579 kg；殼體與儲液器未知時部分小計 1.218 kg；只缺儲液器時 1.579–3.341 kg |
| C05-WQ | Te 4.36 °C、Tc 48.05 °C；Qe 13.82 kW；P 4.40 kW；主機 COP 3.139；系統 COP 2.022（部分邊界） |
| C05-WS | 冷桶 8.99 °C；主機 COP 2.537；雙效 COP 5.269（部分邊界） |
| C05-AQ／AS | 氣冷示範；主機 COP 2.195／2.171（部分邊界，室外風機未知） |
| C06 | 運轉點延伸在 2125 s 降到 0.98 °C，超出適用範圍而停止 |
| C07 | 敏感度前四名：頻率 31.0 %、η_is 24.7 %、η_em 23.5 %、熱水流量 12.2 % |
| C08 | 單位冷凝熱 +3.9 %、COP_h 4.32 vs 4.15；水側／空氣側比 2.11（原樣揭露） |

## 入庫內容

- 程式：`domain/engineering/`、`application/engineering/`、`infrastructure/engineering_reports/`、`Flet_ui/engineering/`、`Flet_ui/ui/views/engineering/`（八分頁元件）、`scripts/run_engineering_phase1.py`、`tests/engineering/`。
- 輸入：版本化案例 C01–C08 與全域參數。
- 文件：本目錄的開發文件。
- 不入版控（列於 `.gitignore`，另以壓縮檔交付）：參考執行 `reference_run/`（五份老師文件 MD＋PDF、圖表、結果 JSON）與介面截圖 `ui_screenshots/`；參考執行可用上方命令重新產生。
- `outputs/` 不入版控。

## 後續資料需求（實機驗證前）

1. 歷史資料原始量測（目前只有二手摘要）：量測位置、儀器、時間同步。
2. 壓縮機原廠性能表（不同壓縮比與頻率），取代單點校正。
3. 壓縮機殼體內容積、儲液器容積、實際管長與管徑 → 完整冷媒存量。
4. 室外風機、FCU 風機電力；泵效率與功率因數 → 完整邊界 COP。
5. 換熱器 UA（或幾何）與濕盤管資料。
6. 可引用的 R410A 物性表 → 關閉 V01 兩列待驗證。
7. 人工核對：在 Flet「人工驗證」頁逐列填寫核對者、方式與結論。

## 狀態

- 軟體：**PARTIAL**（功能與測試完成；人工核對未進行、桌面模式未測）。
- 模型：**未經實機驗證**。
- PR #17：未修改、未合併、未關閉。PR #18 未合併。

## 桌面／Windows 驗收清單（尚未測試）

本環境只有 Linux 無頭瀏覽器，以下項目**全部未測**，需在 Windows 桌面模式逐項確認：

- [ ] `uv run python run.py` 開啟桌面視窗，側欄只有一個「工程建模與驗證」
- [ ] 中文字型（系統字型，不隨附）在八分頁、對話框與圖表正確顯示
- [ ] 「計算全部」背景執行時視窗不凍結，可切換分頁；「取消計算」在目前案例後停止
- [ ] 基礎解讀／完整工程切換不重算，重新開啟程式後保留選擇
- [ ] 「?」說明對話框開啟、捲動、關閉正常
- [ ] 存檔、另存為代號、載入；工作目錄路徑含中文或空白時正常
- [ ] 匯出報告（MD＋PDF）寫入成功，PDF 中文字型正確
- [ ] 高 DPI（125 %／150 %）縮放下表格與卡片不重疊

## 重現命令

```bash
uv sync --locked
uv run pytest -q
uv run python scripts/run_engineering_phase1.py --run-id reference_phase1 --reference-copy docs/engineering_phase1/reference_run
uv run python scripts/measure_engineering_ui.py --output docs/engineering_phase1/ui_performance_headless.json
# 瀏覽器走查：先啟動 scripts/ui_walkthrough/web_launch.py，再
UI_SHOTS_DIR=ui_shots UI_TIMING_LOG=ui_timing.log node scripts/ui_walkthrough/walkthrough.js
```
