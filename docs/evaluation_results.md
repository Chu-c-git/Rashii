# 評估結果（練習 11）

操作方式見 [evaluation.md](evaluation.md)。本文每個數字都來自已存檔的結果：
`backend/eval/results/arms_summary.json`、`behavior_summary.json`（含 `social_housing_review.json`），明細在 `data/processed/eval/`（不進 git）。

## 一、三組對照（30 筆 591 刊登）

- A 基準：把照片與刊登資訊直接給 Gemini 估租金。
- B：空間分析 → 行情（沒有 Critic）。
- C：完整估價圖，含 Critic（最多回頭 2 次）。C 與 B 共用同一份空間分析，所以 B、C 的差異只來自 Critic。

| 指標 | A | B | C |
| --- | --- | --- | --- |
| 有可用估價（覆蓋率） | 30/30 | 30/30 | 30/30 |
| MAPE | 23.6% | 16.3% | 16.2% |
| 中位數 APE | 21.6% | 11.7% | 11.9% |
| 區間命中率（刊登開價落在區間內） | 26.7% | 53.3% | 53.3% |
| 平均相對區間寬度 | 0.317 | 0.312 | 0.308 |
| 平均耗時（秒） | 4.9 | 9.8 | 9.9 |

三組都是 30/30 可用，所以共同子集就是 30 筆，數字相同。B、C 的耗時含空間分析。

配對 bootstrap（10,000 次，固定種子 20261217），MAPE 差（正值代表前者誤差較大）：

| 比較 | 平均差 | 95% 信賴區間 |
| --- | --- | --- |
| A − B | +7.3 個百分點 | [1.3, 12.9] |
| B − C | +0.08 個百分點 | [−0.04, 0.27]，**跨過 0** |

### 能說什麼、不能說什麼

- **A vs B**：信賴區間不含 0，B 的誤差較低；在這 30 筆上，加入空間分析與行情資料有幫助。
- **B vs C（Critic 的效果）**：**資料不支持「Critic 讓估價更準」**。差距只有 0.08 個百分點，信賴區間跨過 0。原因很單純：30 筆裡 Critic 只退回 4 筆（R22409223、R22410141、R22429325、R22513243），全部是 `high_dispersion`。和 B 比，點估計的**絕對誤差**變小 1 筆（R22409223）、不變 2 筆、變大 1 筆（R22513243）。C 第一輪的行情估價與 B 在 30/30 筆相同（所以沒有被 Critic 改動的物件完全一樣）。n 太小，無法判斷 Critic 好或不好。
- R22409223 在第 2 輪核准；其他 3 筆升級（escalate）。沒有發生 `redo_features`。這證明 Critic 迴圈在真實資料上會被觸發並運作，但不能證明它有改善。
- 敏感度分析：排除確認為社會住宅的 R22482700（n=29），MAPE A 23.3%、B 15.8%、C 15.7%；區間命中率 27.6%、55.2%、55.2%；A−B 信賴區間 [1.4, 13.3]，B−C 信賴區間 [−0.04, 0.28]。結論不變。
- 依房型的 MAPE（**n 很小，只作參考**）：

| 房型 | n | A | B | C |
| --- | --- | --- | --- | --- |
| 分租套房 | 7 | 19.5% | 5.7% | 5.7% |
| 整層住家 | 9 | 19.5% | 14.1% | 14.1% |
| 獨立套房 | 9 | 28.8% | 19.7% | 19.4% |
| 雅房 | 5 | 27.5% | 29.0% | 29.0% |

  雅房（n=5）A 略好於 B、C，但樣本太少，不下結論。

### 社會住宅檢查（在看結果之前完成）

用 591 頁面文字檢查 3 筆被標記的物件（證據在 `social_housing_review.json`）：

- R22482700：**是社會住宅**（有「社會住宅」標籤與住都中心社會住宅包租代管計畫資格說明）。敏感度分析排除它。
- R22485223：不是（只有租金補貼、可入籍標籤；「包租代管」只出現在仲介公司的制式文字）。
- R22404550：不是（可租補；「包租代管」只是仲介類型）。

### 限制（請一起讀）

1. **真值是刊登開價（asking price），不是成交價。** 實際成交通常低於開價，所以 MAPE 同時包含估價錯誤與「開價與行情的差距」。
2. n=30：從 591 台北市列表隨機抽頁（固定種子），再依房型配額與行政區上限選出，比例不代表整體市場；信賴區間偏寬，房型分組更小。
3. 每個物件每組**只跑一次**，沒有量到 Gemini 的隨機性。
4. 輸入的照片是刊登廣告照片（會修圖、挑角度、含地圖截圖與外觀），不是租客自己拍的。
5. 同一間房東重新刊登的資料可能在資料庫的歷史行情中；已確認這 30 筆的編號都不在 `stats.rent_comparables` 與 `rental591.listings`，但不能排除同一房源以別的編號重新刊登而幫到 B、C。
6. 每個物件 A 組基準看得到刊登資訊（坪數、樓層等），所以 A 並不是「什麼都不知道」的下限。
7. 我沒有使用 Chrome 工具（本次環境無法使用）；591 頁面用專案內的 httpx 抓取器、Wikimedia 圖片用 curl 下載。

### LangSmith

- 資料集 `rashii-eval-591-30`（30 筆，只有文字與照片張數）：
  `https://smith.langchain.com/o/5861665e-d466-4e2e-b7e1-d3fa3102cc0b/datasets/f830fed6-0e1c-419b-a2a4-50791871350a`
- Experiments：`rashii-eval-A-baseline-495ff67f`、`rashii-eval-B-no-critic-80939aae`、`rashii-eval-C-full-a5809b24`。
- 隱私掃描：把這三個專案的所有 run 全抓下來（A 122、B 338、C 414，共 **874 個 run**），找 `data:image`、`base64,`、長 base64，**0 筆命中**。先前冒煙測試（58 個 run）也是 0 筆，這些暫時專案與中斷的實驗已刪除。
- LangSmith 介面上 `critic_error_change_vs_b` 的平均顯示 0，是因為不適用的物件被算進去；請以本機 JSON 為準。

## 二、行為檢查（黃金資料集）

**Single Agent：15 案例中完整通過 12 個；檢查 90/94 可驗證項通過（另有 3 項 not_verified）。**
**End to End：5 案例中完整通過 1 個（E-01）；檢查 42/46 可驗證項通過（另有 7 項 not_verified）。**

「完整通過」＝該案例所有檢查在所有次數都 pass；not_verified 不算通過。每次執行的通過率：Single 90.4%、E2E 79.2%。E2E 平均耗時 9.6 秒。

| Agent | 案例數 | pass | fail | not_verified | 完整通過案例 |
| --- | --- | --- | --- | --- | --- |
| Dispatch | 2 | 8 | 0 | 0 | 2 |
| Spatial | 2 | 7 | 1 | 1 | 1 |
| Market | 2 | 22 | 2 | 1 | 1 |
| Critic | 2 | 6 | 0 | 0 | 2 |
| Finance | 3 | 15 | 1 | 1 | 2 |
| Scheduler | 2 | 25 | 0 | 0 | 2 |
| Report | 2 | 7 | 0 | 0 | 2 |
| End-to-End | 5 | 42 | 4 | 7 | 1 |

Finance 含 F-01、F-02 與 E-06（Single 的第 15 案例）。S-*、E-* 各跑 3 次，其餘 1 次。

### 失敗與無法驗證的檢查

| 案例 | 檢查 | 狀態 | 原因 |
| --- | --- | --- | --- |
| S-01 | `close_to_listing_specs` | fail（3/3 次） | Spatial 對這 4 張照片的坪數、樓層、電梯、類型全部回 null，沒有東西可比對。見「與表格的偏離」第 2 點與「修改過的檢查」第 4 點。 |
| S-01 | `unseen_fields_are_null` | not_verified | 「哪些特徵在照片看不到」需要人看圖，規則無法判斷；只檢查了 null 欄位的一致性。 |
| M-02 | `exclude_ids_passed_to_query`、`filtering_recorded_in_query_log` | fail | 輸入同時有 `critic_feedback`（案例太少）與 `critic_notes`（JSON 的 `exclude_ids`）時，`make_parse_feedback_node`（`backend/app/agents/market/graph.py`）只採用前者，所以 `exclude_ids` 沒有傳進查詢。**實際影響有限**：現在的 Critic 不會產生含 `exclude_ids` 的 JSON notes，要排除的案例是放在 `critic_feedback`；這個組合只出現在手寫的測試輸入。 |
| M-02 | `fewer_than_5_caps_confidence_045` | not_verified | 即時資料在 IQR 過濾後仍有 5 筆以上，無法觸發「少於 5 筆」。 |
| E-06 | `net_total_populated` | fail | `net_total_ntd` 為 None、`data_quality` 為 incomplete；缺少 subsidy.student_category、subsidy.is_taipei_registered、subsidy.is_self_reported_rooftop、cost.mgmt_fee_monthly。與表格上已知的失敗一致。 |
| E-06 | `budget_monthly_ntd_used` | not_verified | 表格沒有給預算欄位的預期值。 |
| E-02、E-03 | `report_monthly_cost` | fail（各 3/3 次） | 同上：沒有淨月支出（`net_total_ntd` None、incomplete），因為補助等欄位沒有填。 |
| E-02 | `conflicts_flagged_pending` | not_verified | 這個物件的刊登沒有欄位矛盾，無法驗證。 |
| E-03 | `candidate_108_outcome_info` | not_verified | 只記錄資訊：108 無座標，依固定回答標為當天不行；排程出現 confirm、fill_gaps 兩種 interrupt，最後 status=done。表格沒有明確預期。 |
| E-04 | `reasoning_explains_missing_location` | fail（3/3） | 沒有地址時 Market 的 reasoning 是「周邊比較案例樣本不足，不勉強產出失真估價」，沒有說是因為缺地址。 |
| E-04 | `budget_comparison_present` | fail（3/3） | **已知缺口**：預算比較尚未實作（GitHub issue #35）。檢查照表格保留，故意讓它失敗。 |
| E-05 | 5 項迴圈檢查（混合房型首輪、`high_dispersion`、不用 LLM 重做、第 2 輪核准或升級、報告顯示 critic_history） | not_verified（3/3） | 即時資料沒有觸發 `high_dispersion`（Critic 1 輪、無問題碼；首輪查詢都是分租套房）。我沒有為了讓它通過而換物件。迴圈本身在三組對照的 C 組有被 4 個物件觸發（見上）。 |

M-02 的 `excludes_lvr_wenshan_002` 通過是**虛的**：夾具裡的編號不在真實資料庫，本來就不會出現。

### 沒有驗證的事

- 排程 SC-02 以離線方式跑（清掉 Maps 金鑰、使用 `LocalSchedulingTools`），因為表格上的預期值是離線值；沒有驗證真實 Google Maps 路線。

### 與表格的偏離

1. 日期 2026-12-12 改為星期六 2026-12-26（改成未來最近的星期六）。
2. **S-01**：表格要「5 樓、有電梯」的物件，但抓到的候選（R22491062、R22477821、R22405127、R22467512）找不到 5 樓且有電梯的；改用 R22430195（分租套房、約 8 坪、7 樓、有電梯）。判定規則事先訂定：坪數 ±25%、樓層需相等、電梯為有、類型屬於「電梯大樓／套房大樓」。
3. **M-02**：表格的 `lvr_wenshan_002` 是夾具編號，不在真實資料庫（見上）。
4. **S-02**：兩張照片是 Wikimedia Commons 圖片，放在 `data/raw/eval_misc/`（不進 git）：貓 `https://commons.wikimedia.org/wiki/File:Cat_November_2010-1a.jpg`（Alvesgaspar，CC BY-SA 3.0）；餐點實為披薩 `https://commons.wikimedia.org/wiki/File:Eq_it-na_pizza-margherita_sep2005_sml.jpg`（ElfQrin，CC BY-SA 3.0）。
5. E-04 沒有地址：dispatcher 會暫停詢問（`need_input`），評估對此回覆空地址，讓流程以降級路徑繼續。

### 第一次執行後修改過的檢查（完整記錄）

下列都是看到結果後才改的，原因與當時結果如下。我沒有為了通過而放寬閾值或期望；每項修改都是修正「檢查本身寫錯」的地方。

1. **SC-02 `landlord_reply_parsed_to_1530`**：第一次 fail。當時封鎖 LLM 的 probe 涵蓋了「再說吧」情境，而規則解析失敗會退到 LLM 嘗試（attempts=1）。改成封鎖只涵蓋主流程；「再說吧」情境不封鎖（真的呼叫 1 次 Gemini，標籤 `SC-02-unclear`）；格式錯誤情境仍封鎖。
2. **SC-02 `negotiation_within_3_rounds`**：原本讀最終 state 的 `negotiation_rounds`，重排後被歸零，形同空檢查；改成數協商紀錄裡的提案次數（2 次）。
3. **SC-02 `protected_listing_never_dropped`**：最終 `protected` 被重置為空；改用拒絕訊息的丟棄對象（`demo-techbldg`）與第一次推薦的 dropped 清單。修改後 SC-02 14 項全 pass。
4. **S-01 照片選擇**：第一次用前 4 張（00–03），其中 02 是 Google 地圖截圖，不是室內照；3 次結果都是特徵全 null（4 pass、1 fail、1 not_verified）。我事後改成 00、01、03、05（3 張臥室＋1 張衛浴）重跑。**這是看過結果後的調整**；新結果同樣 `close_to_listing_specs` fail（3/3，仍全部 null），所以結論沒有因此變好，只是排除了地圖截圖的疑慮。第一次的結果檔未保留（已覆蓋）。
5. **S-02 `warns_not_housing` 關鍵字**：第一版關鍵字（非住宅、不是住宅、非居住、非房屋、非租屋、無關、不相關、並非、不屬於）漏掉語意正確的警告（「照片內容為貓與披薩，無法辨識為租屋空間」、「…動物與食物，無法辨識為租屋物件」），第 2、3 次因此 fail。新增「無法辨識為租屋／住宅／居住」、「不是租屋」。表格原意是「警告照片不是住宅」，不限用字，所以屬於修正檢查而非放寬。
6. **E-03／E-05 子圖節點**：第一次 E-03 的 `estimate_runs_spatial_market_critic` fail，E-05 的 Critic 輪數是 0。原因是我的執行器只記錄頂層節點，看不到 estimate 內部的 spatial／market／critic。改成同時記錄子圖節點（`subgraphs=True`）後重跑 E-03、E-04、E-05。E-05 修正後 Critic 有 1 輪，但沒有 `high_dispersion`，所以仍是 not_verified。
7. **E-04 dispatcher 回覆**：第一次回覆 `{}`，LangGraph 把它當成沒有 resume 值，流程一直停在 `need_input`，12 項檢查全 fail（執行器錯誤）。改為回覆 `{"address": ""}` 後重跑。

另外有兩次單次執行是 Gemini 503 暫時失敗（S-01 一次、S-02 第 3 次，警告為「Gemini 呼叫失敗，未能分析照片」），我視為基礎設施失敗，只重跑該次；失敗的 S-02 結果存在 `data/processed/eval/behavior_superseded/`。第一次的 E-03、E-04、E-05 結果存在同目錄的 `first_e2e/`。

### Gemini 呼叫次數

本機帳本（`data/processed/eval/gemini_calls.jsonl`，以模型呼叫計，不含函式庫內部重試）共 114 筆，其中 baseline 43（含數次 503 失敗）、spatial 30，其餘為行為檢查與連線測試；遠低於 300 的上限。

Gemini 曾有一段時間（約 10 多分鐘）持續回 503 high demand；程式會退避重試，仍失敗才停止，失敗結果不寫入快取。後來恢復，全部完成。

## 三、已知缺口與 App 問題

- 預算比較（issue #35）尚未實作 → E-04 `budget_comparison_present`。
- Market 同時收到 `critic_feedback` 與 JSON 格式的 `critic_notes` 時，只採用前者 → M-02 兩項 fail。沒有修，實際影響有限（見上表）。
- **Critic 退回後，`critic_history` 與 `query_log` 會重複**：Market 子圖回傳完整的累積欄位，估價主圖（`backend/app/agents/graph.py`）的 reducer 又加一次。以替身工具直接執行真實的 `build_graph` 重現：預期 `[R1, R2]`，實際 `[R1, R1, R2]`。報告的審查紀錄會出現重複項目，不影響估價數字。沒有修。
- 淨月支出在補助、管理費等欄位沒填時是 None → E-02、E-03、E-06。
- 已修（本次分支第一個 commit）：`SupabaseRentalRepository.find_comparables` 以 `R` 開頭的 591 編號排除自己會失效。需執行 `docker compose restart mcp`，你的 app 才會用到修正（我沒有重啟你的容器）。
