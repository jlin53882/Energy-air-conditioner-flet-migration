# 冷凍循環與冷媒管路設計：架構共識（實作前版）

> 狀態：**待 James 檢視，尚未開始實作。** 本文件由 Claude 與 codex 三輪討論整理而成（基準：`master` 06057c3；UI 範本 `origin/docs/ui-template-v2` af09d8a，未合併）。
> 數值標示「探索性」者是討論中的記憶體內試算，不是驗證結果，不得當作金標準。

## 1. 目標與範圍

在側欄「工程模型」分區新增獨立工具「**冷凍循環與管路設計**」（路由 `piping_design`），與既有「工程建模與驗證」（`engineering_phase1`）並列。
物理模型沿用已定案規格，**不增加新模型**：純冷媒（預設 R32）單級蒸氣壓縮、八狀態點（2≡3、6≡7）、液管／吸氣管各一條（水平＋單調垂直）、絕熱穩態單相、忽略動能、保留位能、Darcy 摩擦、彎頭 Le/D=30。

## 2. 既有基礎與取捨

| 既有元件 | 決定 |
|---|---|
| `TracedPropertyProvider`、`ThermodynamicStateService`、`CalculationTrace`、`formulas.PIP_*`／`GEN_*`、`darcy_friction`、`FletCalculationRunner`、`JsonDocumentStore`、`fingerprint()` | 直接重用 |
| `solve_vapor_compression_cycle` | 只用於「無管路基準」與交叉比對；**不修改** |
| `domain/engineering/piping.py`（`single_phase_segment`、`size_pipe`、`max_allowable_length`、`scan_pipes`、HEM） | 不作主求解器（固定物性、ΣK、無沿程推進）；**行為不變** |
| `EngineeringSession`／C01–C08 | 不繼承（案例依賴圖固定為 C01–C08，且 C03 的管損不回饋循環）；另建輕量 `PipingDesignSession`，只重用指紋與 begin/execute/commit 工作模式 |
| `STANDARD_COPPER_ID_M`（piping.py 示範管徑） | **不使用**（註記為示範資料） |
| UI：`EngineeringCard`、`PagedTable`、`TOKENS`、`calculation_runner` | 重用；`FigureSlot`、`TabContext` 依賴 `EngineeringSession`，抽出共用部分或新建輕量版 |

## 3. 模組切分

```text
domain/engineering/piping_design/        純計算；不匯入 CoolProp／UI／繪圖；物性經注入
  inputs.py results.py                   輸入、結果聯集型別
  catalog.py                             管規（ASTM B280）：TubeCatalogEntry → ResolvedTube | DataMissing
  geometry.py                            水平／垂直、方向、分段分配、彎頭分配
  formulas.py                            本工具新增公式（沿用既有 Formula／量綱檢查）
  phase.py                               單相判定、飽和邊界、閃蒸事件定位
  marching.py                            分段推進（顯式中點 RK2）
  cycle.py                               八狀態點循環
  oil_return.py                          上升段回油
domain/units/engineering_units.py        長度、流速、質量流率、溫差、功率的純換算
application/engineering/piping_design/
  service.py                             基準＋10 條管路求解＋25 組組裝
  session.py                             PipingDesignSession（目前案例、搜尋、掃描、手算、快照）
  comparison.py                          A/B 可比較資格與差異
  manual_guide.py                        ManualStep／ManualAttempt
  verification.py                        獨立驗算（不得匯入被測模型）
  presentation.py                        欄位物理量、SI/IP 單位、精度、公式代入資料
infrastructure/engineering_reports/piping_design/   圖表 PNG、CSV、JSON（共用 _MPL_LOCK）
Flet_ui/engineering/piping_design_composition.py    組合根
Flet_ui/ui/views/piping_design/          六任務區元件（每檔 < 400 行，約 15–22 檔）
examples/piping_design/{historical,literature,verification}/   版本化資料（LF）
tests/engineering/piping_design/         確定性測試
docs/piping_design/                      規格、來源、數值方法、驗證、限制
```

目錄樹是責任切分，小模組可合併，不為了符合目錄樹建立空殼。

## 4. 計算規格（共識）

**座標與符號**：沿流向位置遞增、向上為正；Δz = z_out − z_in；摩擦壓降恆非負；上升靜壓為正、下降為負；總壓降可為負。
設 Z = z_室內機 − z_室外機：液管 Δz = +Z、吸氣管 Δz = −Z。

**能量方程**（絕熱、忽略動能、無軸功）：h_{i+1} = h_i − gΔz_i（g = 9.80665；內部 J/kg，報告換 kJ/kg）。摩擦不再另從焓扣除。以解析高程關係累計 h，數值積分只負責壓力。

**彎頭**：每管 4 個，Le/D=30，依段長比例分配：n_i = 4ΔL_i/L，K_i = f_i·30·n_i（用該段局部 f，**不需迭代**）；摩擦與彎頭壓降分開保存。等效長度只用於壓降，不用於容積、高程、位置座標；不接受額外 ΣK。無管路基準三項壓降來源全部直接歸零。

**分段推進（顯式中點 RK2）**：每小段由入口預測中點壓力 → 以 (P_m, h_m) 重新取物性 → 用中點壓降推進到出口。預設每管 N=200（有長度的區段至少 1 段、零長度區段 0 段、水平／垂直交界落在網格節點）；收斂研究用 50／100／200／400。摩擦因子沿用既有 `darcy_friction`（層流 64/Re、紊流 Colebrook、2300–4000 線性內插），**不另做平滑**；收斂測試容許跨轉捩區時階數改變。

**物性查詢契約**：蒸發／冷凝飽和 (T,Q)；狀態 4、8 (P,T)；沿程實際狀態 (P,H) 且明確 DEF 基準；當地飽和 (P,Q)；已確認單相的黏度 (T,D)；等熵壓縮 (P,S)。原因：既有 `transport_properties_si` 與基準無關，但以 (P,H) 查黏度會受基準影響（探索性實測：改變基準後同一數字 (P,H) 黏度由 92.9 變 17.4 μPa·s）；CoolProp 在兩相仍會回傳黏度，**不得用「黏度查得到」或 Q=−1 判斷單相**。

**八狀態點與計算順序（單向相依，無外層迭代）**

```text
Te,Tc,SC4,SH8,Qe → 狀態 4、8 → h5 = h4 − gZ → h6 = h7 = h5
→ ṁ = Qe/(h8 − h4 + gZ)  （與管徑、壓降無關）
→ 5 種液管推進（全程單相？否→記錄閃蒸/失敗；是→）
→ 5 種吸氣管推進 → h1 = h8 + gZ、P1 → s1 → h2 = h(Pc, s1)
→ W = ṁ(h2 − h1)、Qc = ṁ(h2 − h4)、COP = Qe/W
```

- **25 組只需 10 次管路推進**；同一吸氣管欄位中所有有效液管組合的 COP 相同（物理結果，可作回歸測試）。
- 強制不變量：Q_c − Q_e − W ≈ 0（兩管高差相反，位能抵消）。
- 研究質量流率 ṁ_study = Qe/(h8 − h4 + gZ)；無管路 ṁ₀ = Qe/(h8 − h4)。**回油比例的分母用 ṁ_study**。
- 無管路基準 = 管長、彎頭等效長度、高差皆 0；既有四點 solver 作交叉核對（探索性：Qe 5 kW 下基準 COP 約 5.9106）。「COP 高於基準」是資訊，**不得作為驗證條件**（探索性：80% 垂直、室內機在上時吸氣總壓降為負、COP 略高於基準）。

**閃蒸判定**：以飽和液焓裕度 M_h = h_f(P) − h 為事件判斷（數值帶 ε_h = 1 J/kg，非工程安全過冷度），SC 為呈現。M_h > ε 確認過冷；|M_h| ≤ ε 記為 `SATURATION_LIMIT`（保守，不列入「全程過冷」尺寸）；M_h < −ε 越界。入口有效、下一點無效時縮短小段並二分定位第一次到達飽和邊界的位置，之後停止下游，不借用兩相黏度、不切 HEM。最低 SC 取全程（入口、轉折、中點、出口），**禁止以 SC₅ 代替最低 SC**，兩者與位置分開保存。

**回油**：只在吸氣上升段（室內機在下）。主門檻 7.62 m/s（Kaisai R32），敏感度 6.0（ASHRAE 2026 Table 3）、8.0（Danfoss VZF）；三組同時算、切換顯示不重查 CoolProp；ṁ_min = max(ρᵢ·A·V_min) 取上升段各取樣點；無上升段時顯示「不適用」（不是 0、不是通過）。水平段只列 3.5–20 m/s 參考，下降段只報流速。門檻標為研究判定依據，不宣稱實機合規。

**失敗型別**（不可做成大量 Optional 的單一物件，避免「閃蒸卻有 COP」）：

```python
type CaseResult = ValidCombination | LiquidFlash | SaturationLimit | DataMissing | SolverFailure | InvalidPhysicalState
```

吸氣管也可能失敗（探索性：15 m、50% 垂直、室內機在上，1/4 in 吸氣管推進遇非正壓力試算點）→ 先縮步長，確認無解才回報失敗，**不得裁切負壓、速度或 COP**。某管徑失敗仍是完整的 `StudyResult`；只有未預期例外才走 `CalculationOutcome.error`。保留「忽略動能」假設，只顯示實際速度並標示超出參考範圍，不新增可壓縮流或阻塞流修正。

## 5. 資料：管規與歷史驗證

**ASTM B280 盤管（內徑＝(OD − 2t)×0.0254，一律用英制欄位）**

| 分 | OD | 已核對 ID | 狀態 |
|---|---|---:|---|
| 2 | 1/4 in | 0.190 in | 可計算 |
| 3 | 3/8 in | 0.311 in | 可計算 |
| 4 | 1/2 in | 0.436 in | 可計算 |
| 5 | 5/8 in | 0.555 in | 可計算 |
| 6 | 3/4 in | 0.680 | 已核對：ASTM B280-23 Table 2 軟質盤管，壁厚 0.035 in（追加修復 ADD-01；catalog 版本 table2/2） |

候選 0.680 in（壁厚 0.035 in）只記在資料檔備註，不被任何 fallback 讀取。兩個二手來源（Engineering ToolBox、MM Kembla）一致，但**尚未用原標準核對**；另有 0.666 in（壁厚 0.042 in）的候選。
結果：25 個矩陣位置全保留；6 分補入標稱內徑後 25 格皆進入評估（有效性由物理決定，不保證全有效）；缺資料走通用 DataMissing 防護。若 2–5 分液管全閃蒸，顯示「已核對的 2–5 分均閃蒸，6 分待核對，無法確認全部不可行」，**不得顯示「五種全部閃蒸」**。

**歷史驗證資料**（`examples/piping_design/historical/`，唯讀、`assessment: descriptive_only`、`acceptance_threshold: null`）
來源為 James 的 `r32-calc/validation.csv`（CoolProp 8.1.0、Python 3.13、roughness 1.5e-6 m、Le/D=30、4 彎頭、200 段）；目前依 James 提供的摘要轉錄，**未讀原檔、不虛構 checksum**。每個 `ReferenceValue` 各自帶 `EvidenceKind`（教材印刷／教材讀圖／自行推算／歷史模型／混搭／新版模型／外部物性）與來源 locator。

Ex 19-4 分類（範本把「教材印刷」與「自行推算」混標，需修正）：

| 類別 | 摩擦 psi | 靜壓 psi | 總壓降 psi |
|---|---:|---:|---:|
| 教材印刷 | 1.00 | 11.0 | 12.0 |
| 教材表值自行推算（1.8×0.6；重量密度×高程） | 1.08 | 10.94 | 12.02 |
| 舊版純模型 | 0.906 | 10.951 | 11.857 |
| 混搭（教材摩擦表值＋CoolProp 靜壓） | 1.08 | 10.951 | 12.031 |

Ex 19-2 另存歷史粗糙度敏感度（光滑管 0.819、ε=0.01 mm 0.97），不與主結果混用。**±10% 是事後設定**，只記錄帶號偏差，不判通過；驗證頁**不顯示整體通過率**。
CoolProp 版本：歷史資料 8.1.0，`uv.lock` 鎖定 8.0.0；每份基準資料保存引擎版本，跨版本差異只產生差異報告、由人工審查，**CI 不自動重產期待值**。

## 6. 資料流（application）

`PipingDesignSession`（不繼承 `EngineeringSession`）拆三個維度，不用單一狀態 Enum：

| 維度 | 值 |
|---|---|
| 背景工作 `JobState` | idle／running／cancelling／cancelled／failed |
| 新鮮度 `Freshness` | empty／current／stale |
| 結果 `CaseResult` | 見 §4 聯集；搜尋另有 `SearchConclusion`（has_valid／no_valid／incomplete） |

**指紋**：`conditions_fp`（冷媒、Qe、Te、Tc、SC₄、SH₈、ηis）、`geometry_fp`（L、r、方向）、`physics_fp`（工況＋幾何＋模型／管規／物性版本＋分段設定＋固定假設）、`current_fp`（＋目前兩管徑）、`search_fp`（＋候選範圍）、`scan_fp`、`manual_fp`。顯示單位、選取點、回油門檻顯示、展開列、圖表種類**不進物理指紋**。
**失效規則**：改工況／幾何 → 目前案例與搜尋皆待更新；改目前管徑 → 只有目前案例待更新；改搜尋範圍 → 只有搜尋待更新；預覽候選、切 SI/IP、切回油門檻 → 皆不影響；套用候選 → 目前案例待更新、搜尋有效。結果用 immutable snapshot；過期搜尋可檢視，但禁止套用、禁止匯出為目前結果。
**背景工作**：提交時凍結 workspace_id／token／輸入快照／指紋，完成時四者都核對才發布；單一重計算槽（避免互搶 CoolProp 鎖），取消後已完成管路可進內部快取，未算組合不標失敗或有效、不建立「最小液管」結論；進度依實際管路更新（每 250–500 ms），取消檢查每 10 小段。
**快取鍵**：`BoundaryKey`（工況＋冷媒＋EOS 版本＋基準）→ `LineKey`（physics_fp＋管別＋管徑 ID＋實際內徑）→ `CombinationKey` → `FigureKey`。三種操作：`solve_current`、`search_candidates`、`run_scan`（掃描須使用者明確啟動，不因切換任務區自動執行）。
**案例**：schema `piping-design-case/1.0`，`JsonDocumentStore`，前綴 `pipedesign_`；以實際總長與垂直長度為權威資料（r 為衍生值，避免 5 m 重載變 4.9995 m）；保存解析後內徑與管規版本。A/B 比較資格放 application（`comparison.py`）：工況／模型／管規／數值設定不同、任一方待更新或失效、新舊模型 → 不可歸因（差異欄 —）。

## 7. UI 對應（v2 範本 → Flet）

單一主路由，六任務區由工作區內部管理（穩定 area key：`cycle/pipe/ana/manual/verify/case`，可程式化跳轉；第一版不做 URL hash、不新增 AppShell 路由）；`owns_header = True`，自有頁首含案例摘要、計算狀態、SI/IP、存快照、計算／取消；Ctrl+Enter＝計算目前案例，Ctrl+S＝存快照；比較候選與掃描各有明確按鈕，不綁快捷鍵。

| 任務區 | 內容 | 資料來源 |
|---|---|---|
| 冷凍循環模型 | 八狀態點圖＋表（來源標籤）、元件說明卡、輸入驗證 | `cycle.py` 結果、`presentation.py` |
| 管路配置與選型 | 幾何輸入、液管／吸氣管五列表（可展開分段）、25 組矩陣（不以顏色表達 COP 高低）、候選預覽／套用 | 搜尋結果 |
| 性能與沿程分析 | 管徑／總長 1–40 m／垂直比例與方向／SC₄ 0–10 K 掃描；COP、ΔP、流速、最低 SC、需求比例；沿程剖面 | 掃描結果、`LineProfile` |
| 手動計算與查表 | 鎖定案例 Ex 19-2（5 步）、Ex 19-4（5 步）、R32（6 步）；參考答案預設隱藏（連同模型輸出、已代入公式、可反推的誤差） | `ManualStep`、獨立參考 |
| 工程驗證 | 分層總覽、分段收斂、極限條件、既有驗證與誤差、AI 除錯紀錄、資料來源 | 版本化 JSON |
| 案例與報告 | 案例清單、A/B 比較、12 項報告素材、PNG／CSV 匯出 | 快照 |

- SI/IP 為**純顯示**（輸入固定工程 SI，內部 canonical SI，切換不使結果失效，與 AppShell 全域偏好共用 `"SI"`/`"Imperial"`）；回油門檻只存一份 SI，IP 顯示換算；單位換算放 `domain/units`、決定欄位與精度放 `application/presentation.py`、View 只排版。
- 圖表：正式資料圖用 Matplotlib PNG（`FigureSlot` 重用其設計，解開 session 依賴）；互動（取樣點、展開、矩陣）用 Flet 控件；不維護第二套 flet-charts；P-h 需補八點編號、重合點標籤、含/不含管路兩組、閃蒸中斷、SI/IP 軸、對數壓力軸；每張圖附等價資料表。
- 沿程：求解 200 段、完整有效點作曲線、13 個「快速選點」位置由結果建立（內插則標示）、事件點（閃蒸、轉折、最低 SC、回油控制點）取實際位置；回油與最低 SC 一律用完整取樣，不用 13 點。
- 無障礙：`ft.Semantics`（label／selected／expanded／live_region）對應 aria；矩陣格可讀出「液管 3 分、吸氣管 5 分、有效、目前預覽」；Enter／Space 選取、Esc 關閉面板並還焦點；窄視窗沿用 AppShell 斷點（<800／800–1199／≥1200）與工程頁 900 px 內容斷點。
- 既有護欄約束：View 內不得有物理常數與公式（範本 JS 的 `COMP`、`T(k)`、`VM`、`errs()` 臨界溫度、`MC` 答案、`verify()` 歷史數字都要改由 application DTO／公式目錄／版本化 JSON 提供）；單檔 < 400 行；`hasattr(view, "adapter")` 被既有首頁統計當作分析 View 判斷，新工作區**不用 `adapter` 當欄位名**；視窗關閉保護由組合根統一協調（避免覆蓋 `window.on_event`）。

### 範本需修正（不照搬）

1. 初始搜尋指紋不一致（`srch.snap` 缺 `lm/sm`），正式版預設 EMPTY。
2. 背景工作完成時才複製目前輸入；正式版提交時凍結快照並核對 token。
3. 過期矩陣內部仍回傳 ok；正式版過期搜尋禁止套用與匯出。
4. IP 模式把 5 K 顯示成 5 °R（應為 9 °R）；`/1000` 代入式需由 application 提供量綱一致的版本。
5. 閃蒸時只隱藏 6、7 點；正式版隱藏 1、2、3、5、6、7、SC₅、COP、W、Qc，保留 4、8 與閃蒸位置。
6. 「找不到有效液管＝全部閃蒸」須依實際覆蓋範圍表述（6 分待核對）。
7. Ex 19-4 數字來源混標（見 §5）。
8. Tc ≥ 78.1 °C 以物性服務的實際臨界溫度判斷（探索性：CoolProp 8.0.0 R32 Tc,crit = 351.255 K ≈ 78.105 °C），不在 View 寫死。
9. `L < |Z|` 的掃描點幾何不可行，不建立；SH₈ 與負載掃描依範本標延伸／暫緩。
10. `demo.flash/fail/missing` 示範邏輯只留在測試 fixture，不進正式計算。

## 8. 測試計畫（確定性）

- **Domain**：彎頭分配總和 = 4、Σ Le = 120D；分段前後長度與高程守恆；液管／吸氣管高差相反；無管路三種壓降來源為零；同吸氣管欄位 COP 一致；25 組唯一且齊全；任何失敗組合無 COP；液管失敗無下游狀態與 trace；Q_c − Q_e − W ≈ 0；instrumented provider 確認失敗後未要求兩相黏度；每種管徑只做一次正式推進。
- **摩擦**：Colebrook／Moody 已知點（Re 1000→0.064、2300→0.027826087、4000 且 ε/D=1e-4→0.0400084312、1e5 光滑→0.0179897731、1e5 且 1e-4→0.0185138661、1e5 且 1e-3→0.0221745359；紊流點為 codex 以獨立二分法算出，實作時再獨立重算確認）；2300／4000 連續；3150 為兩端算術平均；非法 Re 拒絕。
- **收斂**：N=50/100/200/400；200 與 400 的差異門檻（提案，待掃描後凍結）：摩擦與靜壓 ≤ max(1 Pa, 0.05%)、最低 SC ≤ 0.005 K、COP ≤ 0.01%、最高流速與回油比例 ≤ 0.05%、閃蒸位置 ≤ 0.01 m（臨界案例要求定位區間收斂，不只比布林）。案例涵蓋純水平、純垂直上升／下降、50% 上升／下降、第一個小管徑失敗、最接近閃蒸的有效管徑、已閃蒸組合。（探索性：15 m、垂直 50%、室內機在上、液管 1/4 in、吸氣管 1/2 in 的單一案例，N=50 起 COP 已穩定到約 1e-8，**不可據此推論所有案例已收斂**。）
- **獨立驗算**：R32-01 無管路（固定查表）、R32-02 固定入口物性單段 Darcy 手算、R32-03 完整兩管，以標準函式庫＋注入物性＋獨立數學式；不得匯入 `marching`、`cycle`、`darcy_friction`、`piping_design`、`piping`、`formulas`、service；第 3、4 步固定物性手算與沿程變物性模型有近似差異，不用極小容差強制相等。NIST 資料未補齊時，物性獨立對照保持 `pending`。
- **教材**：A 教材算式重現（用教材的 ρ、μ、f、管徑）＋B 同條件 CoolProp 比較，差異分物性來源／摩擦方法／管徑精度／分段更新／四捨五入；容差由原書有效位數決定；缺原題資料顯示 `pending`，不預訂 ±5%。R12 在本機 CoolProp 可用。
- **容差策略**：純代數 rel=1e-10；同版本物性回歸 rel=1e-7（零值另設 abs）；Colebrook rel=1e-9；能量守恆 abs ≤ 1e-4 W（實作時確認）。
- **歷史資料**：唯讀、`descriptive_only`、無通過標籤、不把混搭歸為純模型、頁碼未知保持 null、報告偏差與重算偏差分開保存。
- **三種驗收分開記錄**：(1) 畫面測試（注入結果 fixture，涵蓋 12 個情境）、(2) 真實求解測試（真實閃蒸／失敗條件）、(3) 教材與外部資料驗證；三者不互相取代。
- **UI 契約**：工程模型分區含兩個正確路由、原 17 個入口與九分頁順序不變、六任務區可進入、首頁導航、快捷鍵、編輯後舊結果失效、取消／過期工作不發布、閃蒸格無 COP／W、無上升段回油「不適用」、未修改 `engineering_phase1` 案例、兩個工作區的未儲存保護。
- **架構護欄**：既有三個 `.glob("*.py")` 改 `.rglob`；UI 規則參數化涵蓋兩個工作區；新增六任務區與單檔 < 400 行檢查；新驗證模組禁止匯入被測模型、service、solver、SymPy、SciPy、NumPy；AST 檢查補相對匯入與 `from package import module`。
- **CI**：ruff 範圍隨各 PR 擴充新路徑（只加當時已存在者）；compileall 與 pytest 自動涵蓋；新檔 LF、既有檔不動換行；`git diff --check`。

## 9. PR 切分（每個 CI 綠、與既有行為零變更，PR-E 才公開路由）

| PR | 範圍 | 資料缺口影響 |
|---|---|---|
| A | 領域契約、管規與 `DataMissing`、單位、資料 schema、遞迴架構護欄、ruff 路徑；不增路由 | 無阻擋 |
| B | 數值核心：物性查詢契約、單相／閃蒸事件、RK2、三種壓降、回油（三門檻）、收斂與摩擦已知點測試 | 6 分走缺資料；**最高風險，單獨審查** |
| C | 八狀態點循環、無管路基準、10 條管路→25 組、`PipingDesignSession`、搜尋／預覽／套用／掃描、背景與取消（headless 測試） | 四種已核對尺寸即可 |
| D | 手算 16 步、歷史資料與證據分類、獨立驗算、案例快照與比較資格、收斂資料 | 缺來源項目維持 pending |
| E | 六任務區 Flet UI、正式圖表、側欄路由與既有斷言修改、快捷鍵、未儲存保護、12 情境自動化驗收 | 資料不足畫面可完整實作 |
| F | 圖表 PNG、25 組／沿程／掃描／驗證 CSV、案例 JSON、12 項報告素材對照、過期匯出保護、效能與回歸驗收、使用文件 | 未補資料於匯出標示 |

Markdown／PDF 全自動整編可延後。AI Prompt、D1–D13、影片流程只保存真實資料與清單，不自動生成不存在的研究紀錄。

PR-A 至 PR-D 不依賴 UI；v2 範本維持在 `docs/ui-template-v2` 分支，不合併進 `master`（PR-E 實作時以 `git show` 讀取）。

## 10. 已由共識決定的事項（不再詢問）

| 項目 | 決定 |
|---|---|
| 路由／標籤 | `piping_design`／「冷凍循環與管路設計」（採範本字樣） |
| 預設案例 | 15 m＝水平 10＋垂直 5、室內機在上、液管 2 分、吸氣管 4 分；管徑持久化用穩定 ID（不用索引） |
| 可編輯工況 | Qe、Te、Tc、SC₄、SH₈ 可編輯；冷媒可手動輸入 CoolProp 純流體名稱或別名，ηis=100% 固定 |
| L=0 | 一般輸入不接受（須 L>0），無管路參考由案例區獨立建立 |
| 垂直比例 | 允許 0% 與 100%（零長度區段略過） |
| SC=0 | 視為飽和邊界，停止正常下游輸出 |
| 預設參數 | N=200、基準 DEF、顯式中點 RK2 |
| 掃描預設 | 總長 1–40 m 每 1 m；垂直比例 0–100% 每 5% 兩方向；SC₄ 0–10 K 每 0.5 K；無效點斷線不跨區內插；ΔP 欄明寫「吸氣管總壓差」並另列液管壓差 |
| 回油 | 三門檻同時計算、可切換／並列；分母 ṁ_study |
| 卡諾 COP | 合理性參考，非強制驗證條件 |
| 匯出 | PNG／CSV／JSON 納入首版（PR-F）；PDF 自動整編延後 |
| 6 分管規 | 資料待核對，真實 DataMissing 路徑，不阻擋任何 PR |
| 報告 PDF | 若需新作者字樣，在 `pdf.py` 加可選 author 參數、預設維持舊值 |

## 11. 需要 James 提供／核對的資料（其餘由我們自行決定）

| 優先 | 項目 | 影響 |
|---|---|---|
| P1 | 6 分（3/4 in）盤管正式內徑與可引用來源（候選 0.680 in 未用原標準核對） | 完整五種管徑與 25 組正式研究；不阻擋實作 |
| P1 | Ex 19-2、19-4 教材書名、版本、頁碼與相關圖表 | 教材重現與新版定量驗證；缺時維持 pending |
| P2 | 原始 `r32-calc/validation.csv`（要逐列匯入與檔案雜湊時） | 歷史資料完整追溯 |
| P2 | 指定的 NIST 查表版本或既有 R32 手算稿 | 與原研究手算一致；沒有指定則由我們自查公開資料並記錄版本 |
| P2 | 報告架構 v2 的 D1–D12 內容與 Prompt 演進紀錄 | 工程驗證與報告素材 |
| P2 | D13（本人實際發現與修正的問題） | 不代為虛構 |
| 核對 | Kaisai 7.62 m/s 的手冊版本（codex 在公開版第 20 頁找到相符文字，與 James 的 p17 頁碼不同）；Danfoss 8.0 m/s（codex 報告官方文件 AB503529860416en-000101 第 56 頁圖例列立管 8–12 m/s，**我尚未自行核對原文**）；ASHRAE 固定引用 2026 版 Table 3 | 來源註記，不阻擋實作 |

## 12. 開發流程（James 的工作規則）

每個 PR：開分支（不直推 `master`）→ 實作與測試 → 推送前檢查 diff 與 LF／CRLF 未被改動 → 開 PR → 確認無衝突（有則 rebase）→ 等 CI 全綠 → 以 codex CLI 審查（最多 6 輪，盡量 3 輪內）→ 審查通過後以 `lessons-to-guard-checks` 整理問題寫入紀錄。以繁體中文回報。
