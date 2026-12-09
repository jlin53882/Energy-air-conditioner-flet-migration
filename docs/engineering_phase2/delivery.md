# 交付內容與重現方式

## 交付了什麼

| 項目 | 位置 |
|---|---|
| 動態模型 DYN2.QS（狀態、設備、積分、控制、能源帳） | `domain/engineering/dynamic/` |
| 情境建立、執行、比較、驗證、工作區狀態、顯示資料 | `application/engineering/dynamic/` |
| 報告、圖表、成果檔寫出 | `infrastructure/engineering_reports/dynamic_*.py` |
| 介面（一個側欄入口、五個任務區） | `Flet_ui/ui/views/engineering_dynamic/`、`Flet_ui/engineering/dynamic_composition.py` |
| 命令列入口 | `scripts/run_engineering_phase2.py` |
| 參數與情境 | `examples/engineering_phase2/` |
| 測試 | `tests/engineering_dynamic/` |
| 介面截圖 | `docs/engineering_phase2/screenshots/` |

五份報告（MD＋PDF）由命令列或介面「05 驗證與報告」產生，不進版控：

1. 動態模型與系統拓樸說明書
2. 動態工程演算與人工驗算指南
3. 動態模擬與控制策略驗證報告
4. 性能改善及情境比較研究報告
5. 文獻、工程假設、不確定性與第三階段實驗計畫

## 怎麼重現

```
uv sync --locked
uv run python scripts/run_engineering_phase2.py --run-id repro
```

完整執行約 17 分鐘（58 次情境執行；最近一次 1047 s、11402 個時間步、每步約 53 ms，當時同一台機器另有一個完整執行在跑）。成果在 `outputs/engineering_phase2/repro/`。

同一份程式、同一份參數與情境檔，數值結果逐位相同：

- `timeseries/*.csv` 與 `step_trace.json` 兩次執行的檔案雜湊相同，可以直接比對。
- `results.json`、`timeseries/*.json`、`verification_results.json` 的數值相同，但檔案內含執行時間、耗時與 run-id，雜湊會不同。比對時請略過 `created_utc`、`wall_time_s`、`run_id`、`command`。
- PDF 內含產生時間，雜湊不同。

`results.json` 內每個情境都有輸入指紋（模型版本＋參數＋情境的 SHA-256），`manifest.json` 有每個輸出檔的 SHA-256。

指紋的範圍：

- 涵蓋模型版本字串、全部參數與情境內容；改任何一個值指紋都會變。
- 不含 `--cases`、`--limit-duration`、`--skip-sweeps`。縮短的執行另以 `limited_duration_s` 標示，各情境自己的指紋也會不同。
- 模型版本 `DYN2.QS/2.2.2` 是手動維護的常數。**改了計算程式就要升版**，否則舊快照與人工核對紀錄不會標為過期。git commit 記在每份輸出的中繼資料裡。

同一個 `--run-id` 的輸出目錄已有檔案時，命令列會拒絕執行（避免舊檔混進新的清冊）。重現命令不記錄 `--output-root`。

快速檢查（約 1 分鐘）：

```
uv run python scripts/run_engineering_phase2.py --cases D02 --limit-duration 1800 --skip-sweeps --skip-phase1 --no-pdf
```

## 檢查命令

```
uv run pytest -q
uv run ruff check application chart infrastructure domain Flet_ui scripts tests run.py
uv run python -m compileall -q domain application Flet_ui infrastructure
uv lock --check
git diff --check
```

`uv run ruff check .` 會另外回報 `Telegram_bot/` 的既有問題，與本階段無關。

## 驗收狀態

| 層面 | 狀態 |
|---|---|
| 軟體實作 | 完成，自動測試通過 |
| 數學驗證 | DV01–DV18 共 105 列：通過 104、待驗證 1、未通過 0；第一階段回歸 104 列：通過 102、待驗證 2、未通過 0 |
| 工程適用性 | 僅限研究用途；適用範圍與限制見 [limitations.md](limitations.md) |
| 文獻依據 | 公式來源列在報告 05；參數多為歷史量測轉錄或類比推估。冷凝、溫差與排氣限制取自類比機種的原廠技術通報（[sourced_limits.md](sourced_limits.md)） |
| 人工核對 | **未做**。欄位留給使用者填寫 |
| 桌面真人驗收 | **未做**。介面只在網頁模式下以自動操作走查並截圖 |
| 實機驗證 | **未做**。屬第三階段 |

## 已知問題

- DV11（冷媒存量守恆）待驗證：模型沒有存量自由度。
- 冷凝、溫差與排氣限制用的是類比機種（Copeland ZP*K5E）的運轉範圍，不是本機壓縮機的資料。不利工況下冷凝溫度離上限只剩 2–4 K（見 limitations.md）。
- 防凍限制與室外換熱器 UA 沒有找到足以取代基準值的來源，只做成對照情境（D10-FRZ-1C、D10-OUTUA-AHRI）。
- 基準情境 D02-BASE 有 6 次防凍限制事件（約 10% 的時間），來自冰水桶啟停設定與防凍設定的衝突。
- 變頻情境的限制停機結果仍受控制取樣間隔影響；Heun 的預測點可能短暫超過限制（被接受的步初運轉點不會）。
- 乾盤管在進水比空氣熱時會算出反向顯熱，沒有另外處理。
- 雙效加變頻時，頻率調節只看冰水溫度誤差。
- 泵熱與泵實功率沒有寫進逐步演算紀錄，只在能源帳內。
- 示意圖上各台 FCU 的負載分配沿用 PR17 的 UA 比例。
- 情境檔的 `overrides` 值、`initial.room_rh` 與泵頻率的資料範圍，建立情境時沒有逐項檢查。
- 完整執行時記憶體峰值約 840 MB（含完整時間序列與演算紀錄）。
- 全部測試一起跑時，`tests/test_batch.py::test_cycle_metrics_do_not_depend_on_the_reference_state` 會失敗（單獨跑通過）。這是 master 既有的測試順序相依，相對差約 7e-9，與本階段無關。
- 從 PR17 轉錄的量測值尚未對照原始報告。
