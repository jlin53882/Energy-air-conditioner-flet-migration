# 家用分離式空調擴充：參考資料整理

整理日期：2026-12-22。本文件只用自己的話記錄可引用的事實與出處。原廠手冊、ASHRAE 章節等原件有版權，不納入 Git，存放在本機 Obsidian `🏗️ 工程知識/冷凍空調/`（`冷媒管路設計/` 與 `家用分離式空調擴充/`）。

標記：**已核**＝本次直接在原件中查到；**轉錄**＝由資料蒐集工具整理、尚未逐字覆核；**二手**＝非原始標準；**待核對**＝沒有足夠依據，程式不得當成事實使用。

原廠資料全部是歐洲、紐西蘭、北美版本。**不能代表台灣販售機型**。

## 1. 冷房時細管裡是什麼

| 事實 | 狀態 | 出處 |
|---|---|---|
| 大金 RXM42A 的主膨脹閥（Y1E）在室外機，冷房時細管位於節流後 | 轉錄 | D1 第 19 頁冷媒流向圖 |
| 大金 2MXM50 兩支路各有一只室外機內的電子膨脹閥（EV A、EV B），支路獨立節流 | 轉錄 | D2 第 21、26 頁 |
| 其他品牌、機型的節流位置 | 待核對 | 需各機型流向圖 |

推論（非原廠陳述）：上述機型冷房時，室外到室內的細管流的是**節流後的氣液兩相**，不是過冷液。現行工具假設細管是膨脹閥前的過冷液，只適用「節流元件在室內側」的系統。

## 2. 原廠配管上限與追加充填

L 為液管（細管）長度。多聯取各支路合計。

| 機型（R32） | 細／粗管 mm | 長度 m（最短～最長／全機） | 高差 m | 免追加 m、超過後每 m | 狀態 | 出處 |
|---|---|---|---|---|---|---|
| 大金 RXM25A（一對一） | 6.4／9.5 | 1.5～20 | 15 | 10 m，20 g | 追加量已核 | D1 第 12–14 頁 |
| 大金 RXM42A（一對一） | 6.4／9.5 | 1.5～30 | 20 | 10 m，20 g | 追加量已核 | D1 |
| 大金 2MXM40／50（一對二） | 6.4／9.5（50 的 B 埠 12.7） | 3～20／30 | 依室內外相對高低 15 或 7.5 | 20 m，20 g | 容量上限已核 | D2 第 18–20 頁 |
| Panasonic CU-XZ9（一對一） | 6.35／9.52 | 3～20 | 15 | 7.5 m，10 g | 已核 | P1 |
| Panasonic CU-XZ15（一對一） | 6.35／12.7 | 3～20 | 15 | 7.5 m，15 g | 轉錄 | P1 |
| Panasonic CU-2Z18／3Z22（一對多） | 6.35／9.52 | 3～25／50、60 | 依相對高低 15 或 7.5 | 30 m，20 g | 追加量與最大充注量已核 | P2 |
| 三菱電機 MXZ-2F52VF（一對二） | 6.35／9.52 | ～20／30 | 15（部分配置 10） | 30 m | 轉錄 | M2 |
| 日立 | — | — | — | — | 缺資料 | — |

結論：

- 追加係數**依機型而異**（同為 6.35 mm 細管就有 10、15、20 g/m），不能做成通用常數。
- 出廠充填量要看銘牌。上述手冊多數只給追加量或最大量。
- 超過長度或高差上限時，不能靠加冷媒解決。
- 合計容量上限例：2MXM40 ≤ 6.0 kW、2MXM50 ≤ 8.5 kW（室內機級別加總，已核）。逐組同開能力表尚缺。

## 台灣販售機型（2026-12-22 追加）

原件在 Obsidian `家用分離式空調擴充/台灣機型/`。大金多聯表列數值已抽查原件；其餘為轉錄，寫入規則檔前要逐筆覆核。

| 品牌・型號 | 冷媒 | 出廠充填 kg | 總長／單室 m | 追加 | 高差 m | 其他 |
|---|---|---|---|---|---|---|
| 大金 2MXM56YVLT | R32 | 1.30 | 30／20 | 超過 20 m，20 g/m | 內外 15／室內間 7.5 | 室內合計 ≤ 6.4 kW |
| 大金 2MXM75YVLT | R32 | 1.95 | 50／25 | 超過 40 m，20 g/m | 同上 | ≤ 8.6 kW |
| 大金 3MXM90YVLT | R32 | 2.15 | 70／25 | 超過 40 m，20 g/m | 同上 | ≤ 15.6 kW |
| 大金 4MXM110YVLT | R32 | 2.80 | 70／25 | 超過 40 m，20 g/m | 同上 | ≤ 15.6 kW |
| 大金一對一大關 Z 22～36 | R32 | 0.70／0.95 | 15～20 | 待核對 | 12～15 | 6.4／9.5 |
| 三菱電機 一對一 GA/HA | R32 | 待核對 | 20～30 | 待核對 | 12～15 | 液管 6.35 |
| 三菱電機 MXZ-6D／8D NAM | R410A | 3.5 | 120／分歧盒後 25 | 待核對 | 50（室外機較低 30） | **分歧盒內含電子膨脹閥**，9.52／15.88，容量比 50～130 % |
| Panasonic 一對一 CU-LJ | 未標 | 待核對 | 20～30 | 超過 8 或 10 m，12 g/m | 15～20 | 室內機較低且高差 > 10 m 時，每 10 m 做回油彎 |
| Panasonic 多聯 CU-2J～4J | R32 | 1.36～2.30（最大 1.74～2.89） | 待核對 | 待核對 | 待核對 | |
| 日立 N/JK | R32 | 待核對 | 20～30 | 超過 10 m，數量未列 | 15～20 | 網頁轉述，未核原件 |

### 一對一逐頁核對結果（2026-12-26）

以下 55 個型號已逐頁對照台灣原廠文件並寫入 `domain/engineering/piping_design/oem_rules.py`。文件名稱、頁碼與網址記在各筆規則的 `source`、`page`、`url`。

| 品牌・系列 | 長度上限 m | 高差上限 m | 免追加與追加量 | 備註 |
|---|---|---|---|---|
| 大金 RXM 22～36／41～90 | 20／30 | 15／20 | 型錄未列，待核對 | |
| 大金 RXV 22～28／36／41～71 | 15／20／30 | 12／15／20 | 型錄未列，待核對 | |
| Panasonic LJ、LX、PX 22～50 | 20 | 15 | 8 m，12 g/m | 最短 2 m；室內機較低時每 10 m 做存油彎 |
| Panasonic LJ、LX、PX 63～71 | 30 | 20 | 10 m，12 g/m | CU-PX63 粗管是 12.7 mm |
| Panasonic PX 80～90／110 | 30 | 20 | 10 m，20／25 g/m | |
| 富士通 AOCG 022～063 CMTC | 20 | 15 | 15 m，20 g/m | R32（PDF 第 2 頁） |

其餘型號（富士通 071、聲寶 AU-T 系列）見程式內的規則表。

仍缺：全部品牌的最短配管長與銅管壁厚；日立安裝說明書（官網擋自動下載）；Panasonic 多聯配管限制；三菱家用小型 MXZ。
冷暖機與冷專機在查到的型錄上配管與充填欄位相同。

## 3. 銅管

| 分 | 外徑 mm | 軟質盤管壁厚／內徑 mm | 備註 |
|---|---:|---|---|
| 2 | 6.35 | 0.762／4.826 | 現行管規。**大金要求 6.4 mm 退火管壁厚至少 0.8 mm（已核，D1 第 12 頁）**，此列不符 |
| 3 | 9.53 | 0.813／7.904 | |
| 4 | 12.70 | 0.813／11.074 | |
| 5 | 15.88 | 0.889／14.102 | |
| 6 | 19.05 | 0.889／17.272 | |

尺寸來源為廠商轉列的 ASTM B280 表（二手，T 第 11 頁），與現行 `catalog.py` 一致。外徑相符不代表耐壓合格。

## 4. 冷媒與物性（本專案 CoolProp 8.0.0 實測）

| 冷媒 | 可用性 | 限制 |
|---|---|---|
| R32、R134a、R290、R600a | 完整 | 可燃性等安全限制不在本工具範圍 |
| R410A（pseudo-pure） | 可用，快 | 中間乾度 T-Q 不可解；不能畫相包絡線 |
| R407C（pseudo-pure） | 可用，快 | 同上；1 MPa 時滑移約 5.6 K，泡點與露點必須分開 |
| R454B、R410A.MIX、自訂混合物（HEOS） | 實驗性 | 單次 P-H 約 110–280 ms；部分飽和點求解失敗；黏度可能回傳 NaN；基準只能用 DEF |

- 混合物字串使用**莫耳分率**，乾度 Q 也是莫耳基準；存量與空隙率要換成質量乾度。
- R454B（R32／R1234yf 質量 68.9／31.1）的莫耳分率為 0.82925／0.17075。
- 改參考基準會影響整個行程內的物性物件，背景計算中不得切換。
- REFPROP 本機不可用。
- 冷媒安全分類（R32 A2L、R410A A1）為二手摘要（ASHRAE Fundamentals 2025 第 29 章）。

量測腳本與條件由 Codex 執行，正式採用前要在本專案測試中重現。

**兩相段不需要 P-H 閃蒸**（2026-12-22 追加實測）：各壓力只查泡點液與露點氣兩個端點，乾度用槓桿定律。R410A、R407C（pseudo-pure）端點 0.04 ms；R454B（HEOS）0.7 ms，與完整閃蒸差密度 0.31 %、溫度 0.17 K。這是與後端自身比較，不是實驗驗證。

混合物模型的**液體黏度不可信**：5 °C 時 R454B 給 770 μPa·s，純成分對數混合約 155。R410A／R407C 用 pseudo-pure 黏度；R454B 用純成分質量分率對數混合並標示估算。

## 5. 兩相流與存量

- 均相（HEM）：空隙率 α = 1／[1 + (1−x)/x · ρv/ρl]，x 為質量乾度。
- 滑移模型：上式分母第二項乘 S。Zivi 取 S = (ρl/ρv)^(1/3)（原文未取得，二手）。
- 管段存量 m = ∫ A [α ρv + (1−α) ρl] ds。
- 兩相摩擦可用 HEM 搭配混合黏度模型作基線；Friedel、Müller-Steinhagen–Heck 原文未取得。
- **沒有找到** R32／R410A 小徑家用銅管的驗證資料。兩相壓降與存量一律標示研究級。

### 追加充填量不等於管內存量

R32，冷凝 45 °C、蒸發 7 °C、SC 5 K，2 分軟管（本次以 CoolProp 計算）：

| 細管內容 | 每公尺存量 |
|---|---:|
| 過冷液（節流元件在室內） | 約 16.4 g |
| 節流後兩相，HEM（節流元件在室外；入口乾度約 0.21） | 約 2.2 g |
| 大金 RXM 追加規則 | 20 g |

原廠追加量是整套系統在各種工況下的充填要求，不是該段管子穩態時裝的冷媒。兩個數字要分開顯示，不可互相校正。

## 6. 回油

| 速度 | 狀態 |
|---|---|
| 垂直吸氣管 7.62 m/s（1500 ft/min） | 已核：Copeland AE-104 第 30 頁，歷史名目值；原文明示實際需求可能更高或更低 |
| 6、8 m/s | 待核對，只作敏感度比較 |

變頻機要用**最低運轉負載**檢查，且一對多要逐支路與共用段檢查。暖房時粗管是高壓排氣，不套吸氣回油準則；提醒值取 Copeland AE-104 第 18 節的排氣管說明：壓降 10 psi 以內對性能影響不大，流速 3000 ft/min 以上可能有噪音。

## 7. 保溫與熱傳

- 保溫材導熱係數：大金指定聚乙烯泡棉 0.041–0.052 W/(m·K)；6.4、9.5 mm 管厚度至少 10、13 mm（已核 D1 第 13 頁的厚度表）。Armaflex AF 約 0.033 W/(m·K)（0 °C）。
- 水平圓柱自然對流：Churchill–Chu 型式（ASHRAE Fundamentals 第 4 章）。
- 戶外風場強制對流與輻射的適用式：待核對。

## 8. R410A 一對一壁掛機的細管尺寸

2026-12-22 蒐集。占比是本工具計算 2 分管（6.35 mm）在 15 m、上升 5 m、Te 7 °C、Tc 45 °C 時，總壓降占冷凝與蒸發壓差的比例，不是原廠數據。

| 額定冷房 | 占比 | 細管 2 分 | 細管 3 分 |
|---|---|---|---|
| 7.1 kW | 41% | 日立 RAC-71NB（使用者提供）、三菱重工 SRK71ZMA（P1）、富士通 24 級（P2） | 三菱電機 MUZ-GE71（P3，能力由型號推定） |
| 約 7.6 kW | 45% | Panasonic CU-E28NKE，7.65 kW（P4） | 大金 FTN80，26,000 Btu/h（P5） |
| 8.0 kW | 47% | 日立 RAC-81NK（使用者提供，賣場頁一致，二手）、三菱重工 SRK80ZMA（P1） | 富士通 30 級（P2） |
| 8.7 kW | 52% | 日立 RAC-90NK（經銷商頁摘要，二手） | — |
| 8.8 kW | 53% | — | 大金 FTXS30，30,000 Btu/h（P6） |
| 9.2 kW | 56% | 三菱重工 SRK92ZMA（P1） | — |

- 同樣能力各廠尺寸不同，沒有一個占比能對上全部 12 台：上限 43% 有 6 台不符，48% 有 5 台不符，其中包括日立 RAC-90NK（原廠 2 分，本工具選 3 分）。James 於 2026-12-22 同意 R410A 用 48%，R32 維持 43%。RAC-90NK 是同意之後才補查到的。
- 占比不是物理極限：三菱重工 8.0 kW 用 2 分可配到 30 m（P1），同模型在 30 m 算出約 69%。管子較長時，本工具會比原廠更早改用 3 分。
- 沒有找到膨脹閥後兩相細管的壓降設計標準。液管（膨脹閥前過冷液）的壓降建議值不適用。

## 9. 缺口（需使用者提供）

1. 台灣實售機型（大金、日立、三菱、Panasonic）的一對一與一對多安裝手冊、室外機銘牌照片。日立只有使用者提供的管徑，沒有原廠文件。
2. 冷凍工程設計講義第 27–47 頁原件（需求文件提到，本機沒找到）。
3. 若要驗證細管相態與壓降：同一工況下的量測（閥後、管末壓力溫度，負載，運轉支路）。
4. 一對多逐組同開能力表。

## 10. 來源代號

| 代號 | 文件 |
|---|---|
| D1 | [Daikin R32 split 安裝手冊 3P645642-7N](https://www.daikin.eu/content/dam/document-library/installation-manuals/ac/split/arxm-a/ARXM25-35A.RXM20-42A_Installation%20manual_3PEN645642-7N_English.pdf) |
| D2 | [Daikin 2MXM 安裝手冊 3P600450-2D](https://www.daikin.eu/content/dam/document-library/installation-manuals/ac/split/2mxm-m/2MXM-M9%2C2AMXM-M%2C2AMXF-A%2C2MXF-A%2C2MXM-N_3PEN600450-2D_Installation%20manual_English.pdf) |
| P1 | [Panasonic 單聯安裝說明（北美）](https://na.panasonic.com/hubfs/PCI%20-%20Panasonic%20North%20America%20Canada/IAQ/HVAC%20Resources/Installation%20Manual%20-%20HVAC%20-%202-%3F%3F%3F%3F.pdf?hsLang=en) |
| P2 | [Panasonic 多聯室外機安裝說明（北美）](https://na.panasonic.com/hubfs/PCI%20-%20Panasonic%20North%20America%20Canada/IAQ/HVAC%20Resources/Mutli-Zone%20Outdoor%20and%20Indoor/English/Panasonic_Installation_%20Instructions_ODU_CU-2Z18ABUC%20CU-3Z22ABUC__II_EN.pdf?hsLang=en) |
| M2 | [三菱電機 Multi Room 型錄（紐西蘭）](https://mitsubishi-electric.co.nz/materials/aircon/brochures/%40multiroomsystems.pdf) |
| T | [Nungwon 銅管型錄（轉列 ASTM B280）](https://images.nuernbergmesse.de/files/00c29324-e47b-7eec-c14b-5ec4be165169.pdf) |
| AE | [Copeland AE-104](https://media.copeland.com/2c65d92c-bb4b-48e1-96e4-b1aa011847e5/AE104-System%20Design.pdf) |
| ASHRAE | [2026 Refrigeration 第 1 章](https://handbook.ashrae.org/handbooks/R26/SI/R26_Ch01/r26_ch01_si.aspx) |
| CoolProp | [Mixtures](https://coolprop.org/fluid_properties/Mixtures.html)、[High-Level API](https://coolprop.org/coolprop/HighLevelAPI.html) |
| P1 | [三菱重工 SRK63–92ZMA-S 技術手冊](https://media.truelocal.com.au/7/7/7F47955D-D7CB-4105-B2EF-8928E7CD8D47/1507255185582_Mitsubishiheavyindustrymanual.pdf) |
| P2 | [富士通 ASYG30LFCA 設計技術手冊](https://www.viacomvs.com/wf-doc/fujitsu-klima-uredjaj-zidni-inverter-asyg30lfca-aoyg30lft-design-technical-manual.pdf) |
| P3 | [三菱電機 MUZ-GE25–71VA 維修手冊 OBH516](http://www.mitsubishitech.co.uk/Data/M-Series/MSZ/2012/MUZ-GE-VA/MUZ-GE25-71VA_SM_%28OBH516revC%29.pdf) |
| P4 | [Panasonic CS-E24／E28NKES 維修手冊](https://www.csportal.panasonic-la.com/descargaspla/PLA/ACON.%20AIRE/ACON.%20AIRE/SPLIT%2024/CS-E24NKES/DOCUMENTO/MANUAL%20DE%20SERVICIO/CS-E24NKES.pdf) |
| P5 | [大金 R410A 壁掛機型錄（J 系列）](http://macsons-me.com/cms/assets/files/pdf/r410a_wall_mounted.pdf) |
| P6 | [大金 FTXS30LVJU 規格表](https://cdn.daikincloud.io/PIM/Assets/Documents/SDS-DC_FTXS30LVJU.pdf) |

完整清單、下載檔與雜湊見 Obsidian 的 `資料索引.md`。
