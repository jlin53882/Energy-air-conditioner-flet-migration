# 權威文獻研究與工程假設管理

> **重要限制：本模型的公式經過量綱與數值驗證，部分參數有文獻支持，但這不代表已完成實機性能驗證。**
> 類比推估取自相似設備的量測，只說明同類設備的合理量級，不是本機實際性能；探索性研究情境沒有可靠來源。
> 範圍是類比設備的量測分布或研究掃描範圍，不是統計信賴區間。

## 1. 交付物位置

七項交付物由同一次執行自動產生，位於參考執行的第五份報告
[reference_run/reports/05_文獻依據與工程假設.md](reference_run/reports/05_文獻依據與工程假設.md)（另有 PDF）：

| # | 交付物 | 報告章節 | 機器可讀資料 |
|---|---|---|---|
| 1 | 參考文獻清單 | §1 | `reference_run/literature_assumptions.json` 的 `references` |
| 2 | 參數來源表 | §2 | `examples/engineering_phase1/parameters.json`（`source_type`、`source_locator`） |
| 3 | 完整工程假設清單 | §3 | `examples/engineering_phase1/literature/assumptions.json` |
| 4 | 模型數值與文獻比對 | §4 | 同上 |
| 5 | 適用範圍與限制 | §5 | 同上（`applicable_conditions`、`condition_difference`、`possible_error`） |
| 6 | 不確定參數敏感度 | §6 | `reference_run/uncertainty_study.json`、`reference_run/figures/uncertainty.png` |
| 7 | 實驗優先順序 | §7 | 同上（`groups.*.priority`） |

介面：「工程建模與驗證 → 02 設備參數 → 工程假設與文獻依據」可檢視、篩選、編輯假設；「08 研究分析 → 不確定參數與實驗優先」
可在背景重新計算。未新增側欄入口。

## 2. 查證方式

每一筆被採用的文獻都實際取得可讀取的內容並核對要引用的數值、表號與條件；取得程度依文獻而不同（ORNL 報告為全文 PDF，Lemmon 2003 只讀摘要頁，CoolProp 為官方引用頁 BibTeX，IAPWS 為規範清單頁），見下表「取得方式」；文獻紀錄分列「已核對」與
「未核對」欄位，未核對欄位（例如未見到的 DOI）不作為依據，也不以記憶補寫。

| 文獻 | 取得方式 | 用途 |
|---|---|---|
| Shrestha、Mahderekal、Sharma、Abdelaziz（2013），ORNL／AHRI Low-GWP AREP Test Report #11 | ORNL 公開 PDF，pdftotext 讀取 | 壓縮機 η_is、η_em、η_v、k_rev 類比推估；額定工況 |
| Shrestha、Sharma、Abdelaziz（2014），ORNL/TM-2013/414，DOI 10.2172/1131502 | OSTI 公開 PDF，pdftotext 讀取 | 同型號壓縮機重測，交叉檢查 η_is、η_em、η_v |
| Lemmon（2003），Int. J. Thermophys. 24(4)，p.991 起 | NIST 公開 PDF | R410A 物性模型適用範圍與精度 |
| Bell 等（2014），Ind. Eng. Chem. Res. 53(6) 2498–2508，DOI 10.1021/ie4033999 | CoolProp 官方引用頁 | 物性程式庫 |
| IAPWS R6-95(2018) | IAPWS 規範清單頁 | 水的 c_p、ρ |
| Bentley HAMMER 說明「Roughness Values-Darcy-Weisbach」 | 廠商線上說明 | 銅管與商用鋼管粗糙度（原始出處未載） |
| NIST「Material Properties: Polyurethane」 | NIST 網頁 | PU 發泡導熱係數的變化寬度 |

ORNL 報告附錄 A 表 A1（R-410A，SH 20 °F、SC 15 °F，66 個工況點）已轉錄為
`examples/engineering_phase1/literature/ornl_arep11_table_a1.json`；測試
`test_compressor_analog_values_reproduce_from_transcribed_table` 由此資料以 CoolProp 重算類比值與範圍：

- 報告的等熵效率可由量測排氣溫度以 (h2s − h1)/(h2 − h1) 重現（66 點最大差 0.0062），與本模型冷媒側 η_is 定義一致。
- 45 °F／130 °F 標準工況：η_is 0.719、η_em = ṁ(h2 − h1)/P_el = 0.915、η_v = ṁ/(ρ_suc·V_d·n) = 0.910；
  n = 150.69 ft³/h ÷ 1.24 in³/rev = 58.33 rev/s → k_rev 0.972。
- 全表範圍：η_is 0.571–0.793、η_em 0.887–0.988、η_v 0.806–0.995（壓縮比 1.69–5.11）。

類比壓縮機為 Copeland ZP21K5E-PFV（名目 21,300 Btu/h ≈ 6.2 kW），本機壓縮機額定 12.9 kW、排氣容積 49 cm³/rev，
型號與效率圖未取得，因此這些值只能標為「類比推估」。

交叉檢查：同型號壓縮機在 ORNL/TM-2013/414（2014）重測，壓力量測點移近壓縮機。附錄 A 表 A1（66 點）轉錄為
`ornl_tm2013_414_table_a1.json`，測試 `test_repeat_test_of_same_compressor_supports_cross_check_note` 重算：
45/130 °F 得 η_is 0.745（報告值；排氣溫度反算 0.748）、η_em 0.901、η_v 0.934；全表 η_is 0.604–0.813、η_em 0.888–0.991、
η_v 0.836–1.013。同一型號在不同量測配置下標準工況 η_is 相差約 0.03，這是類比值本身的量測配置差異，不是本機誤差的估計。
示範值仍取 AREP #11，範圍未改，差異記在三筆假設的備註。

### 嘗試但無法取得（未作為依據）

AHRI Standard 540 原文（網站 HTTP 403）、ASHRAE Handbook（付費）、Colebrook 1939 與 Moody 1944 原文（出版社 403、無公開本）、
SWEP 與 Alfa Laval 板式換熱器容積（503／頁面無數值）、Danfoss 與 Sporlan 過熱度設定指引（403）、Rice 1987 空泡率與存量論文、
ORNL 另一份取得的報告（R-404A 替代冷媒，不適用）。這些項目對應的參數維持探索情境或未知。

## 3. 參數變更

| 參數 | 原值（E 研究假設） | 新值 | 來源 |
|---|---|---|---|
| P.CMP.ETA_IS_DEMO | 0.70 | 0.719 | L 類比推估（A-CMP-ETA-IS） |
| P.CMP.ETA_V_DEMO | 0.95 | 0.910 | L 類比推估（A-CMP-ETA-V） |
| P.CMP.ETA_EM_DEMO | 0.85 | 0.915 | L 類比推估（A-CMP-ETA-EM） |
| P.CMP.REV_PER_HZ | 1.0 | 0.972 | L 類比推估（A-CMP-KREV） |
| P.CMP.RATED_*（4 個） | 數值不變 | — | E → L（A-CMP-RATING，部分核對：AHRI 540 原文未取得） |
| P.W.CP、P.W.RHO | 數值不變 | — | D／E → L（IAPWS-95 以 CoolProp 計算範圍） |
| C03.ROUGH.CU、C03.ROUGH.STEEL | 數值不變 | — | D → L（廠商表；原始出處未核對） |

其餘假設（UA、FCU、過熱度、過冷度、管長、局部損失、換熱器容積、殼體容積、PF、水桶 UA）沒有可靠來源，
數值不變，紀錄標為探索性研究情境；未知參數（儲液器、殼體實際容積、泵效率與 PF、風機電力、回油流速）保留未知。

## 4. 以文獻參數執行的結果（C05 共同運轉點）

| 運轉點 | Te °C | Tc °C | Q_e kW | P_comp kW | 主機 COP | 系統 COP（部分邊界） |
|---|---|---|---|---|---|---|
| C05-WQ（原 → 文獻參數） | 3.80 → 4.36 | 48.56 → 48.05 | 14.48 → 13.82 | 5.27 → 4.40 | 2.746 → 3.139 | 1.725 → 2.022 |
| C05-WS | 2.67 → 3.33 | 55.39 → 53.83 | 12.75 → 12.41 | 5.94 → 4.89 | 2.147 → 2.537 | 1.915 → 2.215 |
| C05-AQ | 5.37 → 5.73 | 62.10 → 60.52 | 12.61 → 12.19 | 6.74 → 5.55 | 1.870 → 2.195 | 1.447 → 1.740 |
| C05-AS | 3.82 → 4.46 | 61.21 → 59.82 | 12.15 → 11.81 | 6.57 → 5.44 | 1.848 → 2.171 | 1.744 → 2.028 |

以 C05-WQ 為例，主機 COP = 循環 COP × η_em：η_em 0.85 → 0.915（+7.6 %），循環 COP 3.231 → 3.431（+6.2 %，η_is 0.70 → 0.719 與較低的 Tc）；冷量下降來自 η_v 0.95 → 0.91 與 k_rev 0.972 使質量流率降低。
這些變化反映的是「改用類比壓縮機量級」，不是本機性能被證實提高。

## 5. 不確定參數敏感度與實驗優先順序（摘要）

方法：一次改一個參數（OAT），代入假設紀錄的範圍上下限，重算讀取該參數的案例（C01、C03、C04、C05-WQ）；
相對變化 = |y(上限) − y(下限)|/|y(基準)|，Te、Tc 另報絕對變化。依輸出分組排序（性能、管路壓降、冷媒存量），
優先分數 = 組內最大相對變化 × 依據權重（探索／未知 1.0、類比 0.6、文獻直接 0.3；工程判斷，非統計量）。
完整數值見第五份報告 §6–§7。

## 6. 限制

- 公式驗證與文獻支持 ≠ 實機性能驗證；模型仍未與本機量測比對。
- 類比推估的壓縮機尺寸、型號、馬達型式與試驗條件（量熱計、壓縮機室 95 °F、外殼未保溫）都與本機不同。
- 範圍沒有統計基礎，排序不含參數交互作用；管路與存量以 C01 設計點計算，未與共同運轉點耦合。
- 粗糙度的廠商表未載原始出處；PU 導熱資料來自低溫絕熱發泡材，只用來設定探索範圍寬度。
