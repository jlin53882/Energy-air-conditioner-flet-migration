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
| WP7 | Flet 工程頁、執行腳本、四份老師文件（MD＋PDF） | 完成；只測網頁模式 |
| WP8 | 測試、三輪審查 | 完成（自審清單，未用獨立審查）；見 [implementation_review.md](implementation_review.md) |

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
| 測試 | 871 passed |
| 乾淨環境重現 | 與參考執行 5,386 個浮點值在 rel 1e-9 內一致 |

## 主要結果（示範參數，非實機值）

| 案例 | 結果 |
|---|---|
| C01-D | ṁ 0.072 kg/s；Qe 9.606 kW；W 4.124 kW；Qc 13.730 kW；COP 冷 2.329、熱 3.329；排氣 100.1 °C |
| C03 | 液管 1.66 m/s、Δp 25.8 kPa；吸氣管 9.12 m/s、Δp 9.03 kPa（ΔTsat 0.32 K）；兩相管 4.70 kPa（條件式） |
| C04 | 完整示範 1.576 kg；殼體與儲液器未知時部分小計 1.218 kg；只缺儲液器時 1.576–3.337 kg |
| C05-WQ | Te 3.80 °C、Tc 48.56 °C；Qe 14.48 kW；主機 COP 2.746；系統 COP 1.725（部分邊界） |
| C05-WS | 冷桶 8.49 °C、熱桶 47.36 °C；主機 COP 2.147；雙效 COP 4.623（部分邊界） |
| C05-AQ／AS | 氣冷示範；主機 COP 1.870／1.848（部分邊界，室外風機未知） |
| C06 | 運轉點延伸在 1785 s 降到 0.98 °C，超出適用範圍而停止 |
| C07 | 敏感度前四名：頻率 32 %、η_is 22.7 %、η_em 17.6 %、熱水流量 12.7 % |
| C08 | 單位冷凝熱 +3.9 %、COP_h 4.32 vs 4.15；水側／空氣側比 2.11（原樣揭露） |

## 入庫內容

- 程式：`domain/engineering/`、`application/engineering/`、`infrastructure/engineering_reports/`、`Flet_ui/engineering/`、`Flet_ui/ui/views/engineering_view.py`、`scripts/run_engineering_phase1.py`、`tests/engineering/`。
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

- 軟體：**PARTIAL**（功能與測試完成；缺獨立審查、人工核對未進行、桌面模式未測）。
- 模型：**未經實機驗證**。
- PR #17：未修改、未合併、未關閉。本分支未開 PR。
