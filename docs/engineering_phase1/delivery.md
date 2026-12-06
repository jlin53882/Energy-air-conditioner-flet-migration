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
| 執行腳本 | 8 個案例全部 success；約 1 分鐘 |
| 驗證矩陣 | 98 列：通過 95、未通過 0、待驗證 3（V01 兩列 CoolProp 壓力、V11 泵實功率） |
| 人工核對 | 全部「未核對」 |
| 測試 | 916 passed（含 UI 與文獻追加開發新增測試；約 2 分 31 秒） |
| 乾淨環境重現 | 與參考執行 5,386 個浮點值在 rel 1e-9 內一致 |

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
| 效能（無頭） | 完整計算 43.6 s；改 C03 參數後增量 0.16 s；Trace 一頁 30 步 3.5 ms；圖表首次 0.10–0.57 s、快取 < 0.1 ms；分頁第二次切換 0.1–0.2 ms（[ui_performance_headless.json](ui_performance_headless.json)） |
| 效能（瀏覽器） | 載入 1.85 s；完整計算 53.6 s；分頁第一次切換伺服端 6–41 ms、第二次 0.4–1.2 ms（[ui_performance_browser.json](ui_performance_browser.json)） |
| 截圖 | [ui_screenshots/](ui_screenshots/)：22 張，八分頁、編輯表單、過期提示、增量重算後畫面 |
| 審查 | 三輪獨立審查（子 agent）與處理結果見 [implementation_review.md](implementation_review.md) |
| 狀態 | **PARTIAL**：只測網頁模式；桌面模式未測；人工核對未進行 |

## 文獻依據與工程假設（追加開發）

詳見 [literature_review.md](literature_review.md) 與參考執行報告 05。

| 項目 | 結果 |
|---|---|
| 文獻 | 7 筆（ORNL／AHRI AREP #11、ORNL/TM-2013/414、Lemmon 2003、CoolProp 2014、IAPWS R6-95、Bentley 粗糙度表、NIST PU）；無法取得者列於報告 05 與 literature_review.md |
| 工程假設 | 33 筆（依據：直接 5、類比推估 5、探索情境 16、保留未知 7），22 筆有範圍，其中 20 筆納入敏感度 |
| 類比推估 | 壓縮機 η_is 0.719、η_em 0.915、η_v 0.910、k_rev 0.972：由 AREP #11 表 A1 以 CoolProp 反算（測試重現），同型號重測交叉檢查；**不是本機性能** |
| 管理 | 「02 設備參數」分頁內的「工程假設與文獻依據」卡片（不新增側欄）；文字欄位可編、可把參數恢復為假設值 |
| 不確定參數敏感度 | 一次一個參數、上下限各重算受影響案例（約 29 s）；依未加權最大相對變化排序前五：吸氣管長 177 %、板式冷凝器冷媒側容積 81 %、吸氣管局部損失係數 48 %、η_is 37 %、壓縮機殼體容積 34 %（加權後的實驗優先順序不同，見報告 05 §7；範圍不是統計信賴區間） |
| 限制 | 公式驗證＋文獻支持 ≠ 實機性能驗證 |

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
- 文件：本目錄的開發文件、參考執行 [reference_run/](reference_run/)（含四份老師文件與圖表）、介面截圖 [ui_screenshots/](ui_screenshots/)。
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
- PR #17：未修改、未合併、未關閉。本分支未開 PR。
