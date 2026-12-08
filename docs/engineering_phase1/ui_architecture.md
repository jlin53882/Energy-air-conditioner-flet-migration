# 工程建模與驗證頁：UI 架構、共用狀態、重用、效能與限制

> 依「第一階段追加開發規格：UI 架構與功能分頁」§10 撰寫。本頁是理論工程建模與計算驗證的操作介面，不是實機性能認證。

## 1. UI 架構與檔案配置

左側導覽只新增**一個**主入口：「工程模型 → 工程建模與驗證」（路由 `engineering_phase1`）。主分支原有的 17 條路由全部保留
（`tests/engineering/test_workspace_ui.py::test_sidebar_has_single_phase1_entry_and_keeps_existing_routes`）。第二階段「動態模擬與性能
改善」日後會是另一個主頁面，所以這次**沒有**建立空白頁或預留分頁。

```
Flet_ui/
  engineering/composition.py          組合根：建立 EngineeringSession，注入 CoolProp 服務、驗證、匯出、圖表、公式圖
  ui/navigation.py                    單一路由「工程建模與驗證」
  flet_app.py                         建立頁面（EngineeringWorkspaceView + FletCalculationRunner）
  ui/views/engineering/
    __init__.py           匯出 EngineeringWorkspaceView、AREAS、TAB_CLASSES、TAB_KEYS
    workspace_view.py     主 View：分頁切換、捲動位置、內容寬度、返回來源頁（沒有工程計算）
    run_control.py        背景計算、取消、快捷鍵、桌面視窗關閉保護
    header.py             固定頁首：案例、存檔狀態、模式、計算狀態、主要按鈕、更多選單
    case_flow.py          新建／載入／存檔／另存／撤銷與離開前保護的對話框流程
    area_nav.py           五個任務區與子分頁列
    layout.py             依內容寬度決定單欄或雙欄
    context.py            TabContext 與分頁基底
    presentation.py       顯示格式與單位換算
    widgets.py            PagedTable、FigureSlot、panel、kpi 等共用元件
    collapsible.py        可收合區塊
    explain.py            術語與解讀、顯示模式切換
    search_box.py         延遲套用的搜尋欄（不重建輸入欄）
    parameter_table.py    唯讀參數表：搜尋、篩選、基礎／完整欄位、詳情、「編輯／試算」
    tab_whatif.py         試算工作區：選參數、草稿、版面
    whatif_form.py        試算表單：預覽、暫時試算、正式套用、恢復與撤銷
    whatif_results.py     暫時試算卡與正式前後比較
    whatif_rows.py        比較列與輸入解析（純函式）
    scan_view.py          單參數掃描
    tab_overview.py       總覽：情境、適用性、KPI、流程、下一步
    overview_flow.py      系統流程示意
    overview_sections.py  總覽的收合區塊
    guide_view.py         人工驗算工作區（主題清單、草稿、記錄）
    guide_steps.py        人工驗算四步驟的畫面
    tab_parameters.py     設備參數
    tab_equipment.py      設備模型
    tab_piping.py         管路設計
    tab_charge.py         冷媒存量
    tab_steady.py         穩態求解
    tab_verification.py   計算驗證
    tab_analysis.py       研究分析
    report_view.py        報告匯出
    comparison_view.py    修改前後比較
    assumption_panel.py   工程假設與文獻
    uncertainty_view.py   不確定參數敏感度
    trace_viewer.py       Calculation Trace 瀏覽
application/engineering/
    session.py                        共用工程案例（狀態、依賴追蹤、增量執行、執行世代、快取、存取、重現比對）
    session_state.py                  存檔狀態與防覆寫、撤銷／恢復原值、人工草稿、單一計算槽、整體計算狀態
    exploration.py                    暫時試算與單參數掃描（在輸入副本上計算，不寫回案例）
    param_tools.py                    參數搜尋、範圍、影響案例、新值檢查
    catalog.py                        公式目錄與 SymPy 變形（按需、lru_cache）
    runner.py / cases.py              run_cases（增量）、CASE_DEPENDENCIES、依賴指紋
    verification.py                   V01–V22 驗證矩陣與人工核對紀錄（第一階段既有，本頁只呈現）
```

導覽分成五個任務區（`area_nav.AREAS`）：總覽、參數試算（試算、參數）、系統細節（設備模型、管路、冷媒存量、穩態求解）、
驗證、研究與報告。任務區只決定導覽與子分頁列；分頁的建立與切換仍由 `workspace_view.py` 負責。九個分頁依 `TAB_CLASSES` 的順序註冊。

原本的單檔 `Flet_ui/ui/views/engineering_view.py` 已刪除。架構測試會檢查：九個分頁各自一個檔案、每檔少於 400 行，UI 套件不匯入
CoolProp、domain 的計算模組（formulas、system、cycle、equipment…）、numpy、scipy、sympy，也沒有物理常數或算式（273.15、4186、9.81、π、log、sqrt 等）
（`test_architecture_and_independence.py`）。

### 分層

```
Flet UI（ui/views/engineering）──呼叫──> EngineeringSession（application）──注入函式──> run_cases / build_verification / write_run / render_figure
          │ 只呈現 session 的結果                              │ 不匯入 infrastructure、Flet
          └─ 背景執行：FletCalculationRunner（既有）            └─ domain/engineering：純模型（不匯入 CoolProp、Flet、matplotlib）
```

## 2. 共用狀態

九個分頁共用**同一個** `EngineeringSession`（同一個工程案例），分頁本身不保存結果的副本。

| 狀態 | 位置 | 說明 |
|---|---|---|
| 參數與案例文件 | `session.params`、`session.cases` | 修改經 `set_parameter`：理由必填，來源改為 E（研究假設），並保留原值 |
| 結果 | `session.outcomes` | 每個案例一份 `CaseOutcome`，含 trace、讀取到的參數、依賴指紋、執行時間 |
| 有效性 | `session.case_validity(cid)` | `not_run`／`valid`／`stale`；目前依賴指紋 ≠ 結果的指紋 → stale |
| 修改版本 | `revision`、`result_version` | 每個分頁以 `(workspace_id, revision, result_version, running, 分頁本身選項)` 判斷是否需要重建 |
| 工作案例 | `workspace_id`、`case_key`、`case_title` | 新建或載入時換新的 `workspace_id`，進行中的舊案例計算結果一律丟棄 |
| 快取 | `session._cache`（鍵：種類＋依賴案例指紋） | 圖表、結果 JSON 轉換；commit 時清除過期項目 |

**依賴追蹤**：`ParameterRegistry` 會記錄每個案例實際讀到的參數（`accessed`），以及只檢查「是否已知」的參數（`presence_accessed`）。
依賴指紋包含：案例文件、讀到的參數完整內容、presence 參數的已知旗標、上游案例指紋
（`CASE_DEPENDENCIES`：C03←C01、C04←C01+C03、C06←C05、C07←C01+C05）。實測：
- 改 C03 管徑（`C03.LIQ.D`）只會使 C03、C04 失效。
- 改 `P.EVAP.UA` 會使 C02、C05、C06、C07 失效；C08 只讀取參數「是否已知」，所以不失效。
  但 C08 會列出所有未知參數（`unknown_ids`），所以**任何**參數由已知改為未知（或反過來）都會使 C08 失效（測試：P.EVAP.UA 設為未知時 C08 失效）。
- 改 `P.CYC.SH_DEMO` 會使 C01–C07 失效。

修改前，表單會依目前輸入預覽會使哪些有效結果失效。正式套用經確認對話框，重算範圍由相依關係決定（不限 C05）。

**暫時試算與掃描**：與正式計算共用同一個計算槽（同時只有一個模型計算）；以參數與案例的副本計算，不改正式參數、outcomes、
比較基準、人工紀錄、dirty 與報告。結果帶工作案例 ID 與輸入指紋，不一致時標示作廢；表單輸入改變時標示「仍是舊值的結果」。

**存檔狀態**：`dirty` 以內容摘要判斷（參數、案例、修改紀錄、人工核對、人工草稿、人工比較基準，以及使用者清除自動基準的動作）。試算草稿只在工作階段內，頁首與存檔
訊息會標明沒有寫入檔案。覆寫本次沒有開過的存檔需確認；寫入失敗時留在原案例並保留對話框輸入。

**失效顯示**：受影響的分頁不顯示舊數值，改顯示「參數已變更，需重新計算。失效結果不顯示，請重新計算。」並附上該分頁的計算按鈕；
分頁列標示 ⚠；頁首列出需要重算的案例。驗證列與人工核對依「列所屬案例」的指紋判斷，報告匯出要求全部有效。

**快照與背景工作**：匯出在按下按鈕時取得輸入、結果、人工紀錄與各列指紋的快照（`prepare_export`）；切換案例後完成的匯出、試算、
掃描與繪圖回呼都不套到新案例。研究（類比擬合、UA）由「計算研究」按鈕啟動並佔用單一計算槽。掃描圖在背景繪製。人工驗算草稿在
同一列另外記錄過核對後，需經確認才能用草稿覆寫。

**切換分頁**：分頁物件第一次選取時才建立，之後保留（選擇的變體、子區段、頁碼都不會遺失）。狀態沒有變時直接回傳原本的控制項，
不重建也不重算。狀態改變後，重建時會換一個新的根控制項。這是瀏覽器實測找到的問題：在已卸載的控制項上直接替換內容再重新掛載，
Flet 網頁用戶端會拋出例外，畫面變成空白。已加入回歸測試 `test_rebuilt_tab_uses_new_root_and_unchanged_tab_keeps_it`。

**背景計算與執行世代**：`begin_run` 會建立 `RunJob`，帶有 token 與 workspace_id，並只計算失效或未算的案例及其失效上游；
同一時間只允許一個執行。`commit` 會拒絕兩種結果：
1. 已切換案例（workspace_id 不同）。
2. 較新的執行已開始（token 不同）。

計算中如果修改參數，回填的結果依指紋判斷會直接標成失效。取消在案例之間生效。

## 3. 重用清單（沒有複製公式）

| 重用項目 | 來源 | 在本頁的用途 |
|---|---|---|
| CoolProp 狀態服務 | `infrastructure` 既有物性服務（經 `build_service`） | 所有冷媒物性（C01–C08） |
| 濕空氣服務 | 既有 psychrometric service | FCU／空氣側（C02、C05-AQ／AS） |
| `generate_thermo_diagram` | 既有 P-h／T-s 圖模組 | 03 設備模型的 P-h、T-s 圖 |
| `CanonicalUnitConverter` | 既有單位換算 | 顯示用 K→°C、Pa→kPa、J/kg→kJ/kg |
| `EngineeringCard`、theme（TOKENS、chip、style_*） | 既有 UI 元件 | 全部卡片、按鈕、下拉、文字欄位 |
| `FletCalculationRunner`／`run_work` | 既有背景執行器 | 計算、圖表、SymPy 變形、公式圖 |
| `JsonDocumentStore` | 既有使用者工作區存取（新增 `names(prefix)`） | 工程案例存檔／載入（`engcase_<代號>`） |
| Calculation Trace、公式目錄 | `domain/engineering`（第一階段） | 07 逐步演算、公式目錄；畫面只呈現 trace，不重算 |
| SymPy 公式與變形 | `domain/engineering/formulas` | 公式變形（`catalog.formula_variants`，按需計算＋快取） |
| matplotlib 圖表 | `infrastructure/engineering_reports/figures.py`（拆成單張建構函式） | 畫面圖表與報告圖表使用同一組函式 |
| 報告輸出 | `write_run` | 08 匯出與命令列入口使用同一份輸出 |

畫面、trace、圖表與報告都引用同一份 `session.outcomes`。`test_screen_report_and_session_use_the_same_results` 會檢查畫面上的 COP、報告輸入，
以及 session 的結果是否一致。

## 4. Lazy loading 與快取

- 分頁：進入頁面時只建立框架與 01 系統總覽，其他分頁第一次被選取時才建立（測試：`test_lazy_tabs_only_first_built_on_entry`）。
- 表格：`PagedTable` 一次只建立一頁（40 列）。1000 列的表格只建立 40 列。
- Trace：每頁 30 步。實測最大的 trace 是 C03（466 步）：一頁 3.5 ms；全部建立需要 57 ms。
- 圖表：`FigureSlot` 已在快取時直接顯示；否則在背景產生，同一組有效結果只產生一次。
- 公式：LaTeX 圖與 SymPy 變形在選取公式時才在背景計算（開發時一次求出全部 57 條約需 3.6 s，所以不預先計算；單條實測見 §5）。
- 完整結果表（扁平化）：可收合，展開時才建立。

## 5. 效能結果（實測）

環境：本工作階段的雲端容器（`nproc` = 4、x86_64、Python 3.13），使用真實 CoolProp。量測工具（原始輸出不入版控）：
`scripts/measure_engineering_ui.py`（無頭）、
`scripts/ui_walkthrough/`（Flet 網頁模式＋無頭 Chromium）。

| 項目 | 無頭（Python 端，真實控制項） | 瀏覽器（網頁模式） |
|---|---|---|
| 應用程式載入到側欄出現 | — | 1.55 s |
| 建立 session／工程頁框架 | 0.33 s／0.023 s | 伺服器端 select 0.5 ms |
| 完整計算 C01–C08 | 43.8 s（主要為 C07 敏感度掃描） | 41.2 s（背景執行，期間可切換分頁） |
| 分頁第一次切換（有結果） | 0.4–96 ms（最慢：06 穩態求解） | 伺服器端：02–08 為 8–24 ms；01 在進入頁面時已建立，0.6 ms |
| 分頁第二次切換（狀態未變） | 0.1–0.2 ms（不重建） | 伺服器端 0.4–1.9 ms |
| 增量重算：改 C03 管徑 | C03＋C04，0.16 s | — |
| 增量重算：改 `P.EVAP.UA` | C02、C05、C06、C07，43.1 s（C08 不重算） | — |
| 增量重算：改 `P.CYC.SH_DEMO` | — | C01–C07，41.4 s（C08 不重算） |
| 顯示模式切換（基礎↔完整） | 每分頁 5–127 ms；0 次重算、0 次 CoolProp 呼叫、0 次新快取未命中 | 伺服器端 83–88 ms（06 穩態求解） |
| 套用參數修改後重繪 | — | 伺服器端 6 ms |
| 大型 trace（C03，466 步）一頁 | 3.5 ms（全部建立 57 ms） | 開啟逐步演算 10 ms |
| 圖表第一次產生／快取命中 | 0.10–0.57 s／< 0.1 ms | — |
| 公式變形第一次／快取 | 67 ms／< 0.1 ms | — |

說明：
- 瀏覽器欄的「伺服器端」時間取自工程頁的 debug log（`select`、`run`）。Playwright 以 50 ms 間隔輪詢 log，所以 `wall_s` 約 0.05 s
  只是輪詢的解析度，**不含瀏覽器繪製時間**；繪製狀況以截圖人工確認。
- 計算時間主要來自 C07 敏感度掃描（每個掃描點都重解 C05）。分頁切換與失效標示與計算時間無關。

## 6. 測試與回歸

新增或改寫的測試：
- `tests/engineering/test_workspace_ui.py`（20 項）：
  - 單一側欄入口；九個分頁與子區段都能 render。
  - lazy 建立；切換不重算也不重建；重建時換新的根控制項。
  - 跨分頁失效與預覽。
  - 依賴追蹤：只影響讀到該參數的案例；soundness。
  - 增量執行與從頭重算結果相同。
  - 背景結果防覆寫（舊案例、舊執行、計算中修改、重複執行），以及 view 的「已丟棄」訊息。
  - 圖表按需產生並快取；trace 與表格分頁；畫面、報告、session 一致；存檔後載入能重現結果。
- `test_architecture_and_independence.py`：UI 套件禁止的匯入、常數與公式樣式、元件拆分。
- `test_session_writer_view.py`：改用新的 session API；人工核對依列所屬案例過期；以案例代號存檔與載入。

完整回歸結果見 [delivery.md](delivery.md)「UI 追加開發」一節。

**實際 UI 操作測試**：Flet 網頁模式＋無頭 Chromium 1440×960。走查內容如下：
1. 從側欄進入，計算全部。
2. 依序走過八個分頁兩輪。
3. 檢查設備圖表、逐步演算、驗證矩陣、誤差比較、設備匹配、水桶、報告圖表。
4. 在 03 設備模型修改 `P.CYC.SH_DEMO`。
5. 確認 01、04 等分頁顯示失效。
6. 增量重算。

截圖在 `ui_screenshots/`（不入版控，另以壓縮檔交付）。已逐張檢視版面、文字換行、捲動與圖表，發現並修正的問題：
- 失效分頁重新掛載時空白（見 §2）。
- 參數下拉選單選項太多，改成可輸入篩選。
- 「新 SI 值」欄位標籤換行，已加寬。
- 「使用案例」欄出現重複的案例代號。
- 修改預覽把只讀取「是否已知」的 C08 也列為失效，改為分開列出。

| 截圖 | 內容 |
|---|---|
| 01_overview_before_run／01_overview／01_overview_diagram | 計算前；計算後（8/8 有效、各案例執行時間）；KPI 與架構圖 |
| 02_parameters | 來源分布、未知參數、分組篩選 |
| 03_equipment／03_equipment_figures | C01 狀態點；P-h／T-s 圖 |
| 04_piping | 管段結果（修正欄寬後重拍，整張表完整顯示）、兩相剖面 |
| 05_charge | HEM 示範、三種存量情境 |
| 06_steady | C05 變體、邊界條件 |
| 07_verification／07_trace／07_matrix／07_errors | 公式目錄、逐步演算（每頁 30 步）、驗證矩陣、誤差比較 |
| 08_analysis／08_matching／08_tank／08_report | 敏感度、設備匹配、水桶響應、報告與圖表 |
| 03_edit_form／03_after_edit | 修改表單（含失效預覽）、修改後的失效提示 |
| 04_stale／01_partial_stale／01_after_incremental | 其他分頁的失效顯示；增量重算後恢復有效（C08 沒有重算） |

### 追加規格：術語、解讀與雙模式

- 術語、欄位名稱、案例名稱、按鈕名稱、分頁導引與操作導引全部來自 `application/engineering/glossary.py`；解讀規則在
  `application/engineering/interpretation.py`（固定規則，不呼叫 AI 服務）。UI 只負責呈現（`explain.py`：說明按鈕、對話框、導引卡、
  解讀區塊、術語瀏覽、模式切換）。
- 顯示模式存在 session 的 `display_mode`，偏好寫入工作區文件 `engineering_ui_preferences`；切換只重建目前分頁（`state_key` 含模式）。
- 解讀以 `cached()` 指紋快取；結果快照 `ResultSnapshot` 在鎖內深複製參數，背景研究計算讀快照，避免讀到計算中修改的參數。
- 追加走查步驟：穩態基礎模式（摘要、能量流向、解讀）、切到完整工程（求解紀錄）、切回基礎、開啟並關閉術語對話框、總覽狀態與導引、
  驗證閱讀順序、研究頁類比擬合與敏感度導讀。新增截圖：06_steady_basic*、06_steady_full*、06_term_dialog、06_after_dialog、
  01_status_and_guide、07_reading_order、08_studies、08_sensitivity_guide。檢視後修正：穩態摘要 KPI 每張佔滿一列（改為 `tight` 列，
  可換行排列）；走查關閉對話框後以分頁標籤是否可見確認已關閉。

### UI/UX 重構（2026-12）

- **量測**（Windows 11、Python 3.13.18、無頭、真實控制項；同一腳本跑基準 `2f36729` 與本版）：分頁重建 p95 4–26 ms、快取切換
  p95 2.0 ms、模式切換 p95 18 ms、試算頁搜尋 p95 7.7 ms（不含 debounce）、存檔／載入 p95 14／8 ms；上述非計算操作的
  CoolProp 呼叫數為 0。完整計算 30.1 s／18114 次（基準 29.8 s／18114 次）。暫時試算 p50 3.2 s（模型本身）。
- **走查**：`scripts/ui_walkthrough/walkthrough.js` 以 12 步走完 開啟→計算→分頁→搜尋→暫時試算→掃描→正式套用→離開保護→
  人工驗算→存檔→重載→匯出，在 800×600、1000×760、1280×720、1366×768、1920×1080 的網頁模式執行。
- **網頁渲染器**：`prefer_canvaskit()` 讓網頁模式用 CanvasKit（`FLET_WEB_RENDERER` 可覆寫）；桌面視窗不受影響。
- **最低支援視窗**：800×600。此尺寸固定頁首約佔一半高度，建議 1280×720 以上。
- **版面斷點**：內容寬度 900 px 以下改單欄（規格參考值 800／1200；依側欄收合後 1280、1366 視窗實測調整）。

## 7. 未解決問題與限制

- **重現容差**：同一程序內 CoolProp 的呼叫歷史會帶來約 1e-13–1e-12 的雜訊，經過相減的差值可放大到約 1e-7。所以「存檔後載入
  重現比對」使用相對容差 1e-6、絕對容差 1e-9，字串內的數字也以容差比對。這是數值雜訊，不是模型差異。
- **重現比對的絕對容差**：絕對容差 1e-9（SI）會讓量級小於 1e-9 的真實變化被視為一致。本模型沒有這種量級的有意義輸出，但比對結果不適用於這類量。
- **失敗時整批不採用**：多案例執行中只要有一個案例拋出例外，整批結果都不採用（已完成的案例也要重算）。這是保守處理。
- **並行測試**：自動化測試使用同步執行器，沒有真正的多執行緒。背景計算的保護靠執行世代、工作案例 ID 與鎖的設計，加上瀏覽器實測。
- **寬表格**：網頁版的滑鼠滾輪不會水平捲動，所以表格都有常駐水平捲軸，需拖曳捲軸查看右側欄位。
- **取消**：只能在案例之間取消。C07 單一案例約 38 s，執行中無法中斷。
- **只測過網頁模式**：桌面（Flet 原生視窗）、Windows 125 %／150 % DPI、中文輸入法組字與真人可用性都沒有驗收；清單見 delivery.md。
- **只有淺色主題**：本專案的 theme tokens 沒有深色版本，深色模式未做。
- **網頁分頁崩潰根因未確認**：走查中偶發 `Page crashed`（含一次 Chromium GPU 行程 `0xC0000005`）。改用 CanvasKit 後沒再重現，但不能視為已修好；走查預設 `--disable-gpu`，硬體 GPU 路徑沒有自動測試。分頁崩潰會遺失未存檔內容。
- **網頁模式無法攔截關閉分頁**；沒有實作自動復原草稿。
- **圖表寬度**只在分頁重建時更新，調整視窗大小後需切換分頁或重算。
- **可選取文字不在 Flutter web 的語意樹中**，螢幕閱讀器與自動化只能讀到按鈕、欄位等控制項。
- **修改前後比較**：自動基準為套用修改前擷取的結果，也可手動「設為比較基準」。比較只描述數值差異；多參數同時改變時不歸因於單一參數。
- **瀏覽器量測不含繪製時間**：見 §5 說明。
- **存檔格式**：工程案例以 `engcase_<代號>` 存在使用者工作區。前一版單一工作階段檔（`engineering_phase1_session.json`）不會自動
  轉移（第一階段之前沒有正式發布）。
- **人工核對**仍需由人填寫；介面不會自動標示「已核對」。
- C07 的計算時間是目前的主要等待；改成每個掃描點平行計算或縮小掃描範圍，留待第二階段評估。
