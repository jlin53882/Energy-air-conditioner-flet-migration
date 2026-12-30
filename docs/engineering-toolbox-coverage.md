# 工程工具整合追蹤表

以 67 個需求主題追蹤範圍。相同計算共用表單及服務，主題數與工具數不同。入口欄的英文鍵可在首頁搜尋，也用於測試及存檔。末欄為設計參考或可延伸的專案，不代表已引入該套件或取得其型錄資料。

主線基準為 [6a43bff](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/tree/6a43bff1d3479c1179f9075624f53431e8f9b664)。[PR #26](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/pull/26) 的內容以獨立副本驗證，並未納入這組提交。工作方法及範例見 [操作與架構](engineering-toolbox.md)。


## 共用能力

| 主題 | 入口或程式鍵 | 可用範圍與缺口 | 參考 |
|---|---|---|---|
| 01　案例與單位 | ToolSuite／案例 A、B|連動 SI 與 Imperial 輸出，工具內保存原欄位，跨工具核對單位。未統一全域 SI 案例與來源鏈。 | [R1](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/Flet_ui/flet_app.py) · [R2](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/architecture.md) |
| 02　計算依據與適用性 | Tool.basis、source|報告附前提與方法。仍缺逐值假設與量測來源註記。 | [R3](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/piping_design/user_guide.md) · [R5](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/98f77cb56d46126f9757eb32851ba671627a2c39/domain/engineering/piping_design/oem_rules.py) |
| 03　管規與零件庫 | 既有 B280 與 split、duct、round|沿用已核對銅管，局部損失用 ΣK。缺完整零件幾何資料庫。 | [R3](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/piping_design/user_guide.md) · [R4](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/split_ac/reference_digest.md) · [FL](https://github.com/CalebBell/fluids/tree/7737f7051109d4de62cfccfc38af37a9214c3103) |
| 04　台灣機型與規則 | 另見 #26|主線不內建台灣機型資料庫，需以原廠手冊和銘牌核對。 | [R5](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/98f77cb56d46126f9757eb32851ba671627a2c39/domain/engineering/piping_design/oem_rules.py) · [TW1](https://data.gov.tw/dataset/16451) |
| 05　設備性能曲線庫 | map、joint|雙線性內插，不外推。缺跨機型、轉速及回氣條件庫。 | [D2](https://assets.danfoss.com/documents/latest/56229/BC257834920738en-000302.pdf#page=20) · [AH](https://www.ahrinet.org/system/files/2023-06/AHRI_Standard_540_%28I-P_and_SI%29_2020_Standard_for_Performance_Rating_of_Positive_Displacement_Refrigerant_Compressors_and_Compressor_Units.pdf#page=9) · [HV](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) |
| 06　氣象與設計條件 | weather|讀取連續序號或完整逐時 EPW。顯示時區和海拔，僅保存轉換後的數值表。 | [TW3](https://opendata.cwa.gov.tw/dataset/observation/O-A0001-001) · [WX](https://climate.onebuilding.org/WMO_Region_2_Asia/default.html) · [EP](https://github.com/NatLabRockies/EnergyPlus/tree/37a55e095704cdb4fd862b398e85e983e35a2764) |
| 07　報告與跨頁傳值 | Result、ToolSuite|CSV、案例 JSON 與明確傳值。沒有跨全站 PDF、雙向同步及連動失效。 | [R1](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/Flet_ui/flet_app.py) · [R3](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/piping_design/user_guide.md) · [D1](https://www.danfoss.com/zh-cn/service-and-support/downloads/dcs/coolselector-2/) |

## 冷媒與家用分離式

| 主題 | 入口或程式鍵 | 可用範圍與缺口 | 參考 |
|---|---|---|---|
| 08　冷媒查表與現場過熱過冷 | 既有冷媒性質及過熱過冷頁|保留舊頁面，未改寫冷媒端點。 | [R1](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/Flet_ui/flet_app.py) · [R3](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/piping_design/user_guide.md) · [CP](https://github.com/CoolProp/CoolProp/tree/e965eb08983991dc7c35515c43b9b594508bffec) |
| 09　一對一冷房管徑 | 既有冷媒管路設計頁|沿用主線 25 組比較與沿程模型。 | [R3](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/piping_design/user_guide.md) · [R4](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/split_ac/reference_digest.md) |
| 10　原廠與模型差異表 | 另見 #26、charge|存量與規則對照。缺品牌候選及差異原因表。 | [R4](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/split_ac/reference_digest.md) · [R5](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/98f77cb56d46126f9757eb32851ba671627a2c39/domain/engineering/piping_design/oem_rules.py) |
| 11　一對一暖房 | 另見 #26|主線未複製未合併的暖房求解器，合併前需審查該分支。 | [R5](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/98f77cb56d46126f9757eb32851ba671627a2c39/domain/engineering/piping_design/oem_rules.py) |
| 12　冷媒存量與追加 | charge|依氣相體積率計元件質量，長度或高差超限停止。原廠資料與沿程庫存另見 #26。 | [R5](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/98f77cb56d46126f9757eb32851ba671627a2c39/domain/engineering/piping_design/oem_rules.py) · [R6](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/engineering_phase1/model_limitations.md) |
| 13　最低負載回油檢查 | split、既有回油評估|使用者指定低載比例。支路簡化為單段，無機型最低轉速資料。 | [R3](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/piping_design/user_guide.md) · [R4](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/split_ac/reference_digest.md) |
| 14　一對多星狀直連 | split|各支冷量、流率、長度與低載速度。未聯立冷媒分流壓力。 | [R4](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/split_ac/reference_digest.md) · [R8](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/split_ac/design_template.md) |
| 15　單一分歧盒 | split|共用管只計一次，尚無分歧盒閥控與壓降。 | [R4](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/split_ac/reference_digest.md) · [R8](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/split_ac/design_template.md) |
| 16　保溫、防結露與管路得熱 | insulate|圓筒穩態熱阻與露點裕量，未模擬熱橋。 | [R4](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/split_ac/reference_digest.md) · [HT](https://github.com/CalebBell/ht/tree/85e0ee686ec91b35919925fd31d73d140a9de135) · [PS](https://github.com/psychrometrics/psychrolib/tree/3066345dc8cf91bf59134147cf917f982c1fce13) |
| 17　現場冷量實測 | coil|以入口比容計算空氣側全熱差。未整合儀表不確定度。 | [PS](https://github.com/psychrometrics/psychrolib/tree/3066345dc8cf91bf59134147cf917f982c1fce13) · [R6](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/engineering_phase1/model_limitations.md) |
| 18　兩相壓降方法比較 | twophase|可按冷媒與絕壓取得兩相物性。三種水平光滑管摩擦式，固定乾度，未計加速及重力。 | [R3](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/piping_design/user_guide.md) · [FL](https://github.com/CalebBell/fluids/tree/7737f7051109d4de62cfccfc38af37a9214c3103) · [F1](https://fluids.readthedocs.io/fluids.two_phase.html) |

## 建築與空氣處理

| 主題 | 入口或程式鍵 | 可用範圍與缺口 | 參考 |
|---|---|---|---|
| 19　坪數與冷房能力快估 | quick|坪數與自訂負荷密度，顯示 kW、RT 及 BTU/h。 | [K1](https://www.cky.com.tw/tools/tonnage-calculator) · [B10](https://github.com/chenguangwu/chenguangwu.github.io/blob/d4ba69a56a0bc6c88bdf20c5652e6b05ed6dfdb3/tools/hvac/pressure-18.html) |
| 20　逐室冷暖負荷 | rooms|逐室穩態顯潛熱與顯熱供暖。未做每面逐時日射或蓄熱。 | [B07](https://github.com/chenguangwu/chenguangwu.github.io/blob/d4ba69a56a0bc6c88bdf20c5652e6b05ed6dfdb3/tools/hvac/cooling-load.html) · [HV](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) · [EP](https://github.com/NatLabRockies/EnergyPlus/tree/37a55e095704cdb4fd862b398e85e983e35a2764) |
| 21　換氣次數與新風 | vent|人員加面積、換氣及補排氣取大值，未套特定用途規範。 | [K3](https://www.cky.com.tw/tools) · [B01](https://github.com/chenguangwu/chenguangwu.github.io/blob/d4ba69a56a0bc6c88bdf20c5652e6b05ed6dfdb3/tools/hvac/fresh-air-load.html) · [R1](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/Flet_ui/flet_app.py) |
| 22　送風與風口配置 | supply|風量與風口數量，未計射程與噪音。 | [B03](https://github.com/chenguangwu/chenguangwu.github.io/blob/d4ba69a56a0bc6c88bdf20c5652e6b05ed6dfdb3/tools/hvac/supply-air.html) · [R1](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/Flet_ui/flet_app.py) |
| 23　除濕與加濕 | state、coil、既有空氣處理|濕度、含濕量、加除濕量，無蒸汽設備庫。 | [B06](https://github.com/chenguangwu/chenguangwu.github.io/blob/d4ba69a56a0bc6c88bdf20c5652e6b05ed6dfdb3/tools/hvac/dehumidifier.html) · [PS](https://github.com/psychrometrics/psychrolib/tree/3066345dc8cf91bf59134147cf917f982c1fce13) · [R1](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/Flet_ui/flet_app.py) |
| 24　空調箱與濕盤管 | coil、既有空氣處理|盤管兩端熱濕平衡。未做濕盤管分區設計。 | [R1](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/Flet_ui/flet_app.py) · [R6](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/engineering_phase1/model_limitations.md) · [HV](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) |
| 25　全熱交換與換氣節能 | recovery|溫度及含濕量效率、風機增耗，過飽和停止。 | [HT](https://github.com/CalebBell/ht/tree/85e0ee686ec91b35919925fd31d73d140a9de135) · [EP](https://github.com/NatLabRockies/EnergyPlus/tree/37a55e095704cdb4fd862b398e85e983e35a2764) |

## 通風工程

| 主題 | 入口或程式鍵 | 可用範圍與缺口 | 參考 |
|---|---|---|---|
| 26　風管尺寸與摩擦計算尺 | duct、round|依溫濕度及絕壓求密度、黏度與 Re，可手動指定物性。固定高度掃描偶數寬度。圓管指定直徑，未做可拖拉的計算尺。 | [A1](https://handbook.ashrae.org/handbooks/f17/si/F17_Ch21/f17_ch21_si.aspx) · [FL](https://github.com/CalebBell/fluids/tree/7737f7051109d4de62cfccfc38af37a9214c3103) · [HV](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) · [B09](https://github.com/chenguangwu/chenguangwu.github.io/blob/d4ba69a56a0bc6c88bdf20c5652e6b05ed6dfdb3/tools/hvac/duct-calculator.html) |
| 27　風管局部阻力 | duct、round|同一參考動壓的 ΣK，未收錄各型接頭圖表。 | [A1](https://handbook.ashrae.org/handbooks/f17/si/F17_Ch21/f17_ch21_si.aspx) · [HV](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) |
| 28　風管網路與平衡 | branches|共用段加並聯路徑設計壓差，無任意網路迭代。 | [A1](https://handbook.ashrae.org/handbooks/f17/si/F17_Ch21/f17_ch21_si.aspx) · [HV](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) |
| 29　風機工作點與耗電 | fan、curve|平方曲線交點及風機耗電，效率為指定常數。 | [B04](https://github.com/chenguangwu/chenguangwu.github.io/blob/d4ba69a56a0bc6c88bdf20c5652e6b05ed6dfdb3/tools/hvac/fan-selector.html) · [A1](https://handbook.ashrae.org/handbooks/f17/si/F17_Ch21/f17_ch21_si.aspx) · [HV](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) |
| 30　濾網面風速與壓降 | filter|固定風量初終阻力與增耗上限，未做積塵時序。 | [B12](https://github.com/chenguangwu/chenguangwu.github.io/blob/d4ba69a56a0bc6c88bdf20c5652e6b05ed6dfdb3/tools/hvac/air-filter.html) |
| 31　鈑材、補強與工程量 | sheet|展開、耗損、重量與補強數。板厚與間距由使用者指定。 | [A1](https://handbook.ashrae.org/handbooks/f17/si/F17_Ch21/f17_ch21_si.aspx) · [C11](https://icherng.com.tw/cooltool/index.html) |
| 32　特殊空間風量平衡 | balance|各股風量收支，未模擬房間壓差或潔淨度。 | [K3](https://www.cky.com.tw/tools) · [HV](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) |

## 水系統

| 主題 | 入口或程式鍵 | 可用範圍與缺口 | 參考 |
|---|---|---|---|
| 33　冰水與冷卻水流量 | water|給定熱量及溫差，依水溫和絕壓取得密度與比熱，支援手動。 | [K9](https://www.cky.com.tw/tools/pipe-sizing) · [CP](https://github.com/CoolProp/CoolProp/tree/e965eb08983991dc7c35515c43b9b594508bffec) |
| 34　水管選徑與阻力 | pipe|依水溫求密度及黏度，逐管徑計算 Re、流速與摩擦。無公稱規格庫。 | [K9](https://www.cky.com.tw/tools/pipe-sizing) · [FL](https://github.com/CalebBell/fluids/tree/7737f7051109d4de62cfccfc38af37a9214c3103) · [HV](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) |
| 35　泵浦揚程與工作點 | pump、curve|揚程、功率及有界交點，不含泵群控制。 | [A2](https://handbook.ashrae.org/Handbooks/A23/IP/A23_Ch04/A23_Ch04_ip.aspx) · [B05](https://github.com/chenguangwu/chenguangwu.github.io/blob/d4ba69a56a0bc6c88bdf20c5652e6b05ed6dfdb3/tools/hvac/pump-calculator.html) |
| 36　吸入條件與膨脹桶 | npsh、tank|吸入裕量與氣囊等溫下限，非安全設計認證。 | [A2](https://handbook.ashrae.org/Handbooks/A23/IP/A23_Ch04/A23_Ch04_ip.aspx) · [CP](https://github.com/CoolProp/CoolProp/tree/e965eb08983991dc7c35515c43b9b594508bffec) |
| 37　平衡閥與水網 | valve、branches|Kv、權度與並聯壓差。未做閥開度網路解。 | [HV](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) · [PP](https://github.com/e2nIEE/pandapipes/tree/722f4961d5e81c0258774815d385aafdc7597fc8) |
| 38　冰水主機與機房效率 | plant|主機及機房邊界分開，輔機為總量輸入。 | [B02](https://github.com/chenguangwu/chenguangwu.github.io/blob/d4ba69a56a0bc6c88bdf20c5652e6b05ed6dfdb3/tools/hvac/chiller-efficiency.html) · [EP](https://github.com/NatLabRockies/EnergyPlus/tree/37a55e095704cdb4fd862b398e85e983e35a2764) |
| 39　冷卻塔與補水 | tower|蒸發、飛散、排污及補水，未計顯熱散熱。 | [B08](https://github.com/chenguangwu/chenguangwu.github.io/blob/d4ba69a56a0bc6c88bdf20c5652e6b05ed6dfdb3/tools/hvac/cooling-tower.html) · [EP](https://github.com/NatLabRockies/EnergyPlus/tree/37a55e095704cdb4fd862b398e85e983e35a2764) |

## 冷庫

| 主題 | 入口或程式鍵 | 可用範圍與缺口 | 參考 |
|---|---|---|---|
| 40　冷庫庫體與圍護熱 | cold|各面積、U 值和相鄰溫度逐列加總。 | [A3](https://handbook.ashrae.org/handbooks/R22/IP/R22_Ch24/R22_ch24_ip.aspx) · [K6](https://www.cky.com.tw/tools/cold-storage-sizing) · [D3](https://assets.danfoss.com/documents/latest/184239/BC380553550476en-000101.pdf#page=15) |
| 41　貨物降溫與凍結 | product|凍結前後顯熱與跨凍結點潛熱，常比熱近似。 | [A3](https://handbook.ashrae.org/handbooks/R22/IP/R22_Ch24/R22_ch24_ip.aspx) · [D3](https://assets.danfoss.com/documents/latest/184239/BC380553550476en-000101.pdf#page=15) |
| 42　呼吸熱與包裝 | product|依庫存與呼吸熱率計算，未收錄食品物性庫。 | [A3](https://handbook.ashrae.org/handbooks/R22/IP/R22_Ch24/R22_ch24_ip.aspx) |
| 43　門開滲風與結霜 | cold|每日滲風量由外部提供，析水凍結取上限。 | [A3](https://handbook.ashrae.org/handbooks/R22/IP/R22_Ch24/R22_ch24_ip.aspx) · [PS](https://github.com/psychrometrics/psychrolib/tree/3066345dc8cf91bf59134147cf917f982c1fce13) |
| 44　除霜與設備負荷 | cold|回熱比例與每日可用時間，無除霜排程模擬。 | [A3](https://handbook.ashrae.org/handbooks/R22/IP/R22_Ch24/R22_ch24_ip.aspx) · [D3](https://assets.danfoss.com/documents/latest/184239/BC380553550476en-000101.pdf#page=15) |
| 45　冷庫負荷轉設備需求 | product → cold → expansion|依有效時數及裕量轉需求，未自動匹配全組設備。 | [D3](https://assets.danfoss.com/documents/latest/184239/BC380553550476en-000101.pdf#page=15) · [C07](https://icherng.com.tw/cooltool/index.html) · [A3](https://handbook.ashrae.org/handbooks/R22/IP/R22_Ch24/R22_ch24_ip.aspx) |

## 設備與循環

| 主題 | 入口或程式鍵 | 可用範圍與缺口 | 參考 |
|---|---|---|---|
| 46　壓縮機性能表 | map|定速單一工況矩形網格。無多項式、多轉速或質量流率圖。 | [D2](https://assets.danfoss.com/documents/latest/56229/BC257834920738en-000302.pdf#page=20) · [AH](https://www.ahrinet.org/system/files/2023-06/AHRI_Standard_540_%28I-P_and_SI%29_2020_Standard_for_Performance_Rating_of_Positive_Displacement_Refrigerant_Compressors_and_Compressor_Units.pdf#page=9) · [HV](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) |
| 47　蒸發器與冷凝器選型 | hx、joint|乾式逆流與兩器有效斜率，未含翅片幾何、風阻或結霜修正。 | [HT](https://github.com/CalebBell/ht/tree/85e0ee686ec91b35919925fd31d73d140a9de135) · [HV](https://github.com/TomLXXVI/python-hvac/tree/94247560a667905bfbf67e45a58965a58254fce8) · [R6](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/engineering_phase1/model_limitations.md) |
| 48　膨脹閥選型 | expansion|依可用壓差及已修正能力篩選樣本，無原廠閥庫。 | [D2](https://assets.danfoss.com/documents/latest/56229/BC257834920738en-000302.pdf#page=20) · [D3](https://assets.danfoss.com/documents/latest/184239/BC380553550476en-000101.pdf#page=15) |
| 49　串聯閥件與附件 | expansion|串聯壓損合計由使用者提供，還沒有逐件選型。 | [D2](https://assets.danfoss.com/documents/latest/56229/BC257834920738en-000302.pdf#page=20) · [C14](https://icherng.com.tw/cooltool/index.html) |
| 50　四大元件共同運轉點 | joint|熱平衡有界求根。節流閥假設能維持表列工況，未解閥開度與管路。 | [TE](https://github.com/oemof/tespy/tree/3a1fa4a0d463d7f74df327504cf6eaac3f066702) · [VC](https://github.com/RWTH-EBC/vclibpy/tree/606de54ba998e3250c9a8c2eada26f25eda7258b) · [R6](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/engineering_phase1/model_limitations.md) |
| 51　雙段、經濟器與噴氣 | two_stage|R32 中間閃發分離與噴氣，未含經濟器換熱器。 | [C02](https://icherng.com.tw/cooltool/index.html) · [VC](https://github.com/RWTH-EBC/vclibpy/tree/606de54ba998e3250c9a8c2eada26f25eda7258b) · [TE](https://github.com/oemof/tespy/tree/3a1fa4a0d463d7f74df327504cf6eaac3f066702) |
| 52　商用多蒸發器系統 | rack|同一焓基準的吸氣混合，未求各蒸發器控制閥開度。 | [C03](https://icherng.com.tw/cooltool/index.html) · [C04](https://icherng.com.tw/cooltool/index.html) · [C05](https://icherng.com.tw/cooltool/index.html) · [C13](https://icherng.com.tw/cooltool/index.html) |
| 53　新冷媒與高壓循環 | co2、既有性質查詢|R744 跨臨界氣冷器。可掃描高壓，無自動最適化。 | [CP](https://github.com/CoolProp/CoolProp/tree/e965eb08983991dc7c35515c43b9b594508bffec) · [VC](https://github.com/RWTH-EBC/vclibpy/tree/606de54ba998e3250c9a8c2eada26f25eda7258b) |

## 能源與驗證

| 主題 | 入口或程式鍵 | 可用範圍與缺口 | 參考 |
|---|---|---|---|
| 54　能效與耗電換算 | plant|COP、英制 EER、kW/RT 與用電，不由單一工況推算 CSPF。 | [K5](https://www.cky.com.tw/tools/eer-cop-converter) · [TW1](https://data.gov.tw/dataset/16451) · [B02](https://github.com/chenguangwu/chenguangwu.github.io/blob/d4ba69a56a0bc6c88bdf20c5652e6b05ed6dfdb3/tools/hvac/chiller-efficiency.html) |
| 55　台電增量電費 | bill|固定版住宅非時間流動費估算，手動月數和夏月天數。無完整帳單調整。 | [K8](https://www.cky.com.tw/tools/electricity-cost) · [TW4](https://www.taipower.com.tw/media/dhuhrppu/%E7%B0%A1%E8%A6%81%E9%9B%BB%E5%83%B9%E8%A1%A8.pdf?mediaDL=true#page=3) |
| 56　部分負載與年耗電 | bins|輸入各分箱可用能力與實際 COP。未自動匹配機型。 | [RS](https://github.com/bigladder/resdx/tree/40214152a5f9ef1813a743db9237106f0bc8399b) · [C12](https://icherng.com.tw/cooltool/index.html) · [EP](https://github.com/NatLabRockies/EnergyPlus/tree/37a55e095704cdb4fd862b398e85e983e35a2764) |
| 57　節能改善與回收期 | payback|等額年金、維護費、折現率、淨現值及簡單回收。 | [C10](https://icherng.com.tw/cooltool/index.html) · [C12](https://icherng.com.tw/cooltool/index.html) |
| 58　需量與時間電價 | demand|輸入每 15 分鐘平均 kW 與單價，不含契約超約條款。 | [TW4](https://www.taipower.com.tw/media/dhuhrppu/%E7%B0%A1%E8%A6%81%E9%9B%BB%E5%83%B9%E8%A1%A8.pdf?mediaDL=true#page=3) |
| 59　電力排碳與冷媒逸散 | carbon|自訂電力係數、GWP、充填量及逸散率，無年度係數資料庫。 | [TW5](https://www.moeaea.gov.tw/ECW/populace/news/News.aspx?kind=1&menu_id=41&news_id=34473) · [C05](https://icherng.com.tw/cooltool/index.html) |
| 60　量測與節能驗證 | mv|單變量度日迴歸，標出外推。非正式量測驗證報告。 | [TW3](https://opendata.cwa.gov.tw/dataset/observation/O-A0001-001) · [EP](https://github.com/NatLabRockies/EnergyPlus/tree/37a55e095704cdb4fd862b398e85e983e35a2764) |
| 61　熱泵熱回收與熱水 | hotwater|同時利用冷熱的理想估算，無儲槽熱損時序。 | [R6](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/engineering_phase1/model_limitations.md) · [R7](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/pull/19) · [C10](https://icherng.com.tw/cooltool/index.html) |
| 62　逐時建築與動態控制 | dynamic|單區 1R1C 與啟停控制，未串接 EnergyPlus 或外部控制器。 | [R7](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/pull/19) · [EP](https://github.com/NatLabRockies/EnergyPlus/tree/37a55e095704cdb4fd862b398e85e983e35a2764) · [MB](https://github.com/lbl-srg/modelica-buildings/tree/a81f60acc3fbf98909a3437970e68d2475cb419c) |

## 交付與現場

| 主題 | 入口或程式鍵 | 可用範圍與缺口 | 參考 |
|---|---|---|---|
| 63　系統圖與狀態追蹤 | co2、既有圖表及管路頁|列四個狀態與既有 P-h、T-s 圖，尚無可互動全系統管線圖。 | [R3](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/piping_design/user_guide.md) · [C09](https://icherng.com.tw/cooltool/index.html) |
| 64　材料清單與報價介面 | bom|數量、單價、耗損、工資與未稅報價。無外部客戶資料串接。 | [C11](https://icherng.com.tw/cooltool/index.html) · [D1](https://www.danfoss.com/zh-cn/service-and-support/downloads/dcs/coolselector-2/) |
| 65　現場資料匯入 | read_table|UTF-8 CSV／TSV、EPW。未接現場通訊設備或校正檔。 | [R2](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/architecture.md) · [R6](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/docs/engineering_phase1/model_limitations.md) |
| 66　方案比較與敏感度 | ToolSuite|案例 A、B 差額與單參數掃描。未做跨方案多目標排序。 | [R1](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/Flet_ui/flet_app.py) · [C12](https://icherng.com.tw/cooltool/index.html) |
| 67　冷凝水與排水初估 | coil|凝結水量與排水設計流量估算，尚缺管徑、坡度和提升泵。 | [R1](https://github.com/jlin53882/Energy-air-conditioner-flet-migration/blob/6a43bff1d3479c1179f9075624f53431e8f9b664/Flet_ui/flet_app.py) · [PS](https://github.com/psychrometrics/psychrolib/tree/3066345dc8cf91bf59134147cf917f982c1fce13) |
