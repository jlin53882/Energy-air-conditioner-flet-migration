# 冷媒管路設計參考資料

先讀[冷媒管路設計依據與選型算例](../design_basis.md)，再依下表核對原始資料。

| 官方來源 | 查閱位置 | 本機檔名 |
|---|---|---|
| [ASHRAE Handbook 2026 · Refrigeration · SI，第 1 章](https://handbook.ashrae.org/handbooks/R26/SI/R26_Ch01/r26_ch01_si.aspx) | Liquid Lines、Example 1、Suction Lines。用飽和溫差評估摩擦壓降，另檢查液管爬升與吸氣回油。 | `local/ashrae-r26-ch01-si.html` |
| [Danfoss Fitters’ Notes](https://assets.danfoss.com/documents/latest/50971/AX274333437010en-000101.pdf#page=14) | 第 14 頁，過冷不足、液管阻力與膨脹閥前閃蒸。 | `local/danfoss-fitters-notes.pdf` |
| [Danfoss 膨脹閥設計文章](https://www.danfoss.com/en/service-and-support/case-stories/dcs/dimensioning-of-refrigeration-components-part-2-thermostatic-expansion-valves/) | Dimensioning the liquid line。核對流速與液管方向的影響。 | 線上閱讀 |

[選型演算法](../user_guide.md#自動選型)採用 1 K 作為兩管摩擦壓降的等效溫差上限。2 K 剩餘過冷裕量與 100 kPa 總壓降警示為本專案的研究設定。ASHRAE 範例的冷媒與工況不可直接代入其他冷媒。

官方原件僅存於本機 `local/`，未納入 Git。其他工作副本可由上表開啟官方資料。離線閱讀 HTML 時請將 figures 與 equations 子目錄保留在原處。
