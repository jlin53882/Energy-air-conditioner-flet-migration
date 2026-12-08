# 模型規格與程式架構

完整的工程方程、假設與閉合條件寫在老師文件〈工程模型說明書〉（由公式目錄自動產生）；本文件說明程式結構與介面。

## 1. 分層

```
domain/engineering/          純計算（不匯入 CoolProp、Flet、Matplotlib；物性經注入的 provider）
  trace.py                   Calculation Trace（步驟 ID、公式、代入、輸入來源、輸出、量綱、警示；JSON 往返）
  dimensions.py              量綱向量（M, L, T, Θ, I）與運算式量綱推導
  formulas.py                SymPy 公式目錄（57 條，皆通過量綱檢查）；compute／evaluate／solve_for；Colebrook
  parameters.py              參數 registry（來源 A–F、驗證狀態、上下限需依據、未知為 None）
  properties.py              TracedPropertyProvider（物性查詢寫入 Trace，快取鍵含流體／輸入／基準）
  cycle.py                   模型 A：指定設計點循環（重用 vapor_compression，逐關係式與公式交叉核對 1e-12）
  equipment.py               壓縮機、相變換熱器 ε-NTU、UA 反推、等焓節流、泵、FCU（指定狀態／乾盤管）
  piping.py                  單相正算、選管、最大長度、掃描；兩相 HEM；飽和溫降
  charge.py                  分元件冷媒存量（單相、兩相 Simpson 積分、未知、重複容積、分區閉合）
  cop.py                     COP 邊界（完整／部分／無法定義）
  system.py                  模型 B：共同運轉點（準穩態／整體穩態；水冷／氣冷）
  tank.py                    水桶 Euler 與解析解
  sensitivity.py             單參數掃描、組合、排序（失敗點保留）
application/engineering/
  cases.py                   案例文件 schema、參數合併、輸入指紋（SHA-256）、綁定
  runner.py                  C01–C08 執行器；EngineeringPhase1Service.operating_point（第二階段介面）
  verification.py            V01–V22（獨立算式；AST 測試保證不匯入被測模型）、人工核對紀錄
  session.py                 工程頁工作階段（修改、過期、核對、存檔、匯出）
infrastructure/engineering_reports/
  figures.py, markdown.py, pdf.py, writer.py
Flet_ui/engineering/composition.py   組合根（CLI 與 Flet 共用）
Flet_ui/ui/views/engineering/ 工程建模與驗證頁（主 View＋八個分頁元件；只呈現，不計算，見 ui_architecture.md）
scripts/run_engineering_phase1.py    命令列入口
examples/engineering_phase1/         版本化輸入（parameters.json + C01–C08.json）
```

## 2. 模型 A 與模型 B

- **模型 A（指定設計點）**：給定 Te、Tc、SH、SC、η_is 與 ṁ_r（或冷量），求狀態點與性能。Te 為露點、Tc 為泡點。
- **模型 B（共同運轉點）**：壓縮機（η_v、η_is、η_em、排氣容積、頻率）決定 ṁ_r；蒸發器／冷凝器 ε-NTU 與冷媒側
  熱量相等決定 Te、Tc。準穩態時桶溫為邊界；整體穩態時桶溫為未知數並加入桶能量平衡。未知數變換
  Te = T_e,in − e^z、Tc = T_c,in + e^z 保證溫差為正；SciPy `root(hybr)`，失敗改 `least_squares`；三組初值；
  驗收：殘差 ≤ max(1 W, 1e-3 Q)、多初值解差 ≤ 1e-3 K、Te < Tc、桶溫 0.5–40 °C。求解器的試探點不寫入
  正式演算書，只在 SOLVER 步驟資料中保存每次函數評估；最終解以完整演算重新代回。

## 3. 第二階段介面

```python
service = Flet_ui.engineering.composition.build_service()
spec = service.system_spec(case, registry, variant, trace)     # 或直接建 SystemSpec
result = service.operating_point(spec)                         # 純計算、無全域可變狀態
```

`SystemSpec` 為 frozen dataclass，`with_spec(spec, **changes)` 產生新輸入；第二階段動態模型可在每個時間步更新桶溫
後呼叫 `operating_point`（準穩態模式）。物性快取綁定流體、輸入與參考基準，不跨基準污染。

## 4. 資料契約

| schema | 用途 |
|---|---|
| `engineering-parameters/1.0` | 參數文件 |
| `engineering-case/1.0` | 案例文件（必須明確指定 reference_state 與 fluid） |
| `engineering-trace/1.0` | Calculation Trace |
| `engineering-results/1.0` | results.json |
| `engineering-verification/1.0` | 驗證結果 |
| `engineering-manual-check/1.0` | 人工核對紀錄 |
| `engineering-session/1.0` | 工程頁存檔 |

## 5. 新增依賴

| 套件 | 版本（uv.lock） | 用途 |
|---|---|---|
| numpy | 2.5.3 | 求解器向量（直接匯入，故明確宣告） |
| scipy | 1.18.1 | `optimize.root`／`least_squares` |
| sympy | 1.14.0 | 公式、變形、LaTeX、量綱檢查 |
| reportlab | 4.5.1（限制 < 5，避免連帶升級 Pillow 13） | PDF |

皆為純 Python 或提供 Windows／macOS／Linux wheel 的套件。
