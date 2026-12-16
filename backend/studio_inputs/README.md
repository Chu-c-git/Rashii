# Studio 測試輸入（7 個 Agent 子圖）

給 LangGraph Studio 單獨測試每個 Agent 用的輸入範例。每個 Agent 一個資料夾、每個情境一個 JSON 檔，
情境盡量對應到 GitHub issues #15～#22 的已知問題，方便修正的人重現與驗收。

```
backend/studio_inputs/
├── 0_dispatcher/ … 6_reporter/   # 情境檔（進版控）
├── build_inputs.py               # 把照片標記換成 data URL，輸出可直接貼的 JSON
├── validate_inputs.py            # schema 驗證＋離線執行（不連任何外部服務）
└── _build/                       # build_inputs.py 的輸出（含照片 base64，已加入 .gitignore）
```

## 情境檔格式

```jsonc
{
  "description": "這個情境測什麼、預期看到什麼（含 issue 編號與代號）",
  "graph": "1_spatial",              // langgraph.json 的圖名稱，必須和資料夾同名
  "issues": ["#17 N1"],              // 對應的 issue（可空）
  "photo_limit": 4,                  // 選填：每個 @photo_set 取前幾張
  "expect_schema_error": true,       // 選填：刻意的錯誤輸入，驗證「失敗」才算通過
  "offline_invoke": true,            // 選填：validate_inputs.py --invoke 會離線執行這個情境
  "offline_expect": {"critic_verdict": "approve"},  // 選填：離線執行後要檢查的欄位
  "input": { ... },                  // 真正貼進 Studio Input 的內容
  "resume": [ ... ]                  // 選填：遇到 interrupt 時依序貼進 Resume 的值
}
```

- `offline_expect` 的 key 用點號表示巢狀與陣列索引，例如 `report.verdict.label`、`critic_feedback.0.code`；
  `"__raises__": "ValueError"` 表示預期節點丟出該例外。這些值是**目前程式（main @ 9116b9d）的行為**，
  修正 issue 後若行為改變，請一併更新 description 與 `offline_expect`。
- 照片不內嵌，用標記表示（路徑相對 repo 根目錄）：
  - `"@photo:data/raw/spatial_sample/set_1_new/00_6c7c05ea.webp"`：單張照片
  - `"@photo_set:data/raw/spatial_sample/set_1_new"`：只能放在陣列裡，展開成資料夾內依檔名排序的前 N 張
    （N = `photo_limit`，沒寫就全部）
- 照片樣本放在 `data/raw/spatial_sample/set_1_new`（新裝潢，14 張）與 `set_2_old`（老舊，7 張），
  `data/raw/` 不進版控，請自行從組內共用位置取得。
- 不含照片標記的情境（2_market、3_critic、4_scheduler、5_finance、6_reporter），`input` 本身就能直接貼。

## 產生可貼上的 JSON

在 `backend/` 執行（只用標準函式庫）：

```bash
uv run python studio_inputs/build_inputs.py                          # 全部
uv run python studio_inputs/build_inputs.py --agent 1_spatial        # 單一 Agent（也可寫 1 或 spatial）
uv run python studio_inputs/build_inputs.py --agent 3 --case approve_normal
uv run python studio_inputs/build_inputs.py --max-photos 2           # 每組照片最多 2 張（貼不進去時用）
```

輸出在 `studio_inputs/_build/<agent>/`：

- `<case>.input.json`：貼進 Studio 的 Input
- `<case>.resume_1.json`、`<case>.resume_2.json`…：第 1、2… 次 interrupt 時貼進 Resume

8 張 webp 約 750 KB；Studio 卡頓時用 `--max-photos` 減少張數。

## 在 Studio 使用

1. 在 `backend/` 執行 `uv run langgraph dev`，開啟終端機印出的 Studio 網址。
2. 左上角選圖（`0_dispatcher` … `6_reporter`）。
3. Input 區切到 JSON 模式，貼上 `<case>.input.json` 的內容（或情境檔 `input` 欄位的內容），按 Submit。
4. 若停在 interrupt（畫面會顯示 interrupt 內容與 Resume 輸入框），依序貼上 `resume_1.json`、`resume_2.json`…
   的內容後繼續。會 interrupt 的圖：`0_dispatcher`（缺照片／網址無法擷取）、`4_scheduler`（缺資料、確認方案）、
   `6_reporter`（有可補齊的缺口）。
5. 對照情境檔的 `description` 檢查輸出。

注意：Studio 會依 State schema 產生表單，刻意型別錯誤的情境（`expect_schema_error`）若被表單擋下，
請改用 JSON 模式貼上，或直接用程式呼叫該圖重現。

## 驗證腳本

```bash
PYTHONUTF8=1 uv run python studio_inputs/validate_inputs.py              # 全部 schema 驗證
PYTHONUTF8=1 uv run python studio_inputs/validate_inputs.py --invoke     # 另外離線執行 offline_invoke 情境
PYTHONUTF8=1 uv run python studio_inputs/validate_inputs.py --agent 5_finance --invoke --show
```

- schema 驗證：`input` 的 key 必須都在該圖的 State 裡；值用 Pydantic `TypeAdapter` 驗證；
  `listing`／`features`／`estimate`／`comparables`／`critic_feedback` 另用 `Listing`、`PropertyFeatures`、
  `RentEstimate`、`Comparable`、`CriticIssue` 的 `model_validate` 驗證；`resume` 檢查 key 是否為該 interrupt 接受的格式。
- 離線執行：import app 前先清空 `GOOGLE_API_KEY`、`GOOGLE_MAPS_API_KEY`、`SUPABASE_*`、`MCP_URL`，關閉 LangSmith tracing，
  並把 Gemini、MCP、Google Maps、Supabase、591 擷取的入口換成「一呼叫就丟例外」的替身，所以不會花錢也不需要金鑰。
  有 interrupt 的圖用 `MemorySaver` 與 thread_id 依序 resume。
- 執行時出現 `Deserializing unregistered type app.agents.state.PropertyFeatures from checkpoint` 警告是正常的
  （Pydantic 物件存進 checkpoint，見 #15 P2-a），不影響結果。

## 各 Agent 情境一覽

「離線」欄：✅ 表示 `validate_inputs.py --invoke` 會實際執行並檢查；其餘只做 schema 驗證（會呼叫外部服務）。

### 0_dispatcher（輸入 schema：SupervisorState）

| 情境 | 測什麼 | 預期結果（目前程式） | 對應 issue |
|---|---|---|---|
| `normal_photo_entry` | 入口 B：3 張照片＋萬壽路＋開價 9,500 | 不 interrupt；`listing.source="user"`、`rent_ntd=9500`；`task_plan=["estimate","finance"]`；有 Maps 金鑰才有 `location` | — |
| `photos_only_no_address` | 只有照片 | interrupt 要地址（`fields` 含 `address`）；resume 補地址後 `listing.address` 為該地址，有 Maps 金鑰才有 `location`；查不到則 `data_conflicts` 多一筆地址說明、不再追問 | #16 D3 |
| `non_591_url_interrupt` | 非 591 網址 | interrupt「目前只支援 591 網址」；resume 補照片＋地址＋開價 7,800 → `listing.rent_ntd=7800` | — |
| `url_591_user_rent_override` | 591 網址＋使用者開價 18,000 | `listing.rent_ntd=18000`（使用者值優先），`data_conflicts` 記錄開價不一致；需連網且換成在架物件 | #16 P1-7 |
| `invalid_rent_format` | `asking_rent_ntd: "18,000"` | 建 `Listing` 時 ValidationError，節點失敗（修正後應解析或 interrupt） | #16 P1-8 |

### 1_spatial（輸入 schema：RentState；會呼叫 Gemini）

| 情境 | 測什麼 | 預期結果（目前程式） | 對應 issue | 離線 |
|---|---|---|---|---|
| `normal_new_interior` | set_1_new 8 張新裝潢照片（可換 set_2_old 當對照組） | `renovation_level≈新裝潢`；坪數／樓層／電梯常為空，信心不穩，約 15 秒 | #17 S3、S4、#18 N5 | |
| `listing_area_s3` | 591 入口，listing 寫明 6 坪 | 採用刊登坪數：`area_ping=6.0`、信心 1.0、`source_photos=[]`，warnings 有「採用刊登資料：坪數」 | #17 S3 | |
| `critic_redo_low_confidence` | 被 Critic 退回，`building_type` 信心 0.40 | prompt 帶入退回意見，只重看被點名欄位（`building_type`），其餘欄位沿用輸入的 features | #17 N1 | |
| `no_photos` | `photos=[]` | 不呼叫 Gemini，`warnings=["未提供照片，無法進行空間鑑識"]` | — | ✅ |
| `invalid_photo_data` | 非 base64 字串、缺逗號的 data URL | 兩張都略過、不送 Gemini，`warnings` 說明第 1、2 張無法讀取 | #17 F9（對照） | ✅ |

#17 F9（Gemini 逾時／429）無法用輸入重現，需模擬 LLM 失敗。

### 2_market（輸入 schema：market/graph.py 的 MarketState；會呼叫 MCP／Supabase）

| 情境 | 測什麼 | 預期結果（目前程式） | 對應 issue | 離線 |
|---|---|---|---|---|
| `normal_nccu_suite` | 萬壽路 7.5 坪套房 | 房型「獨立套房」，comparables ≥ 5，`reasoning=""`；停掉 MCP 可重現 F3 | #18 M5、F3 | |
| `listing_area_fallback_n2` | features 坪數空、listing 6 坪（內湖） | 房型推不出、混入整層住家、區間過寬（修正後用 6 坪） | #18 N2、M3 | |
| `no_location` | `location=null` | 不查詢，`insufficient_sample=true`，`query_log` 有「缺少有效目標座標」 | #16 D3 | ✅ |
| `critic_redo_structured_notes` | 結構化 JSON 的 critic_notes | 零 LLM 解析，排除 `lvr-wenshan-002`、圈數 +1 | #19 N6 | |
| `renovation_old_n5` | 同 normal，屋況改「老舊」 | 估價與 normal 幾乎相同（修正後應較低） | #18 N5 | |

### 3_critic（輸入 schema：RentState；純規則，全部可離線）

| 情境 | 測什麼 | 預期結果（目前程式） | 對應 issue | 離線 |
|---|---|---|---|---|
| `approve_normal` | 6 筆案例、信心 0.62、特徵信心足夠 | `approve`，`critic_issue_count=0` | — | ✅ |
| `low_feature_confidence_redo_features` | `building_type` 信心 0.40 | `redo_features`，`revision_count=1`，feedback `low_feature_confidence` | #17 N1 | ✅ |
| `repeat_low_confidence_c2` | 第 2 輪，`housing_floor` 仍 0.30 | `escalate`，`critic_notes` 註明 `housing_floor` 需使用者確認或補照（C2 已修正） | #19 C2 | ✅ |
| `high_dispersion_n6` | 11,000～35,000、信心 0.2、混入整層住家 | `redo_market`，房型混雜 → feedback `high_dispersion` 點名 2 筆整層住家（N6 已修正） | #19 N6、#18 M3 | ✅ |
| `market_errors_redo_market` | 價格順序錯、引用不存在的案例與特徵、只有 4 筆 | `redo_market`，4 個問題 | — | ✅ |

### 4_scheduler（輸入 schema：scheduler/state.py 的 SchedulerState）

| 情境 | 測什麼 | 預期結果（目前程式） | 對應 issue |
|---|---|---|---|
| `normal_mode_a_three_listings` | 從政大出發看 3 間（模式 A） | confirm interrupt，推薦 `base`、3 則草稿；resume 選推薦 → `done`、3 站、有 ics | — |
| `mode_b_conflict_negotiate` | 3 間已約好但衝突，與財務協商 | 財務 reject 剔除成本最低的物件；resume 房東回覆「改三點半」→ 重排；再 resume → `done` | — |
| `missing_info_ask_user` | 缺出發地與一間物件位置 | need_info interrupt 兩題；resume 補座標 → confirm → `done` | — |
| `photo_entry_this_listing_sc1` | 照片入口候選物件 `this-listing` | 草稿與 itinerary 出現「this-listing」（修正後應顯示地址） | #21 SC1 |
| `invalid_candidates_sc2` | candidates／constraints 是字串 | enrich 丟 ValueError（修正後總控應先驗證） | #21 SC2 |

交通時間：有 `MCP_URL` 走 MCP；有 `GOOGLE_MAPS_API_KEY` 會呼叫 Google Routes（計費），兩者都沒有時用估算值，
推薦方案可能與有金鑰時不同。`request_text` 與規則看不懂的口語時段才會呼叫 Gemini，本資料夾的情境都避開了。

### 5_finance（依 finance_node 實際讀的 listings／tenant／assumptions；確定性，全部可離線）

| 情境 | 測什麼 | 預期結果（目前程式） | 對應 issue | 離線 |
|---|---|---|---|---|
| `normal_two_listings_student` | 兩間資料齊全，一般學生、設籍臺北市 | 雅房第 1、套房第 2，都 `complete` | #20 FI3 | ✅ |
| `missing_fields_questions` | 只有租金與縣市、房客資料空 | 無法排序（`finance_ranking=[]`），列出問房東／房客的問題 | #20 F2、FI3 | ✅ |
| `commute_address_fi2` | tenant 帶 `commute_address` | 地址被忽略，通勤成本為佔位值 0 | #20 FI2、F2 | ✅ |
| `negative_value_error` | 一間租金 -5000 | 不中斷，該筆進 `finance_unranked`，另一筆正常排序 | — | ✅ |
| `duplicate_listing_id_error` | listing_id 重複 | `run_finance` 丟 ValueError | #20 F2 | ✅ |

### 6_reporter（輸入 schema：SupervisorState；規則檢查＋interrupt，全部可離線）

| 情境 | 測什麼 | 預期結果（目前程式） | 對應 issue | 離線 |
|---|---|---|---|---|
| `normal_reasonable` | 開價 9,500 落在 9,000～9,700 | 不 interrupt，「開價合理」，無 flags、無待確認 | #20 F2（格式） | ✅ |
| `wide_interval_n4` | 開價 20,000，區間 11,000～35,000、信心 0.2 | 仍判「開價合理」＋`low_confidence`（修正後「資料不足以判斷」、+42.9%） | #22 N4、#19 C3 | ✅ |
| `empty_finance_r2` | `finance_result={}` 但有通勤地點 | 判「已試算」、無待確認（修正後應列入待確認） | #22 R2、#20 F2 | ✅ |
| `gaps_skip_r3` | 補照請求＋缺通勤地點，resume `{"skip": true}` | 不退回，兩題列入待確認 | #22 R3、R2 | ✅ |
| `gaps_answer_commute` | 同上，resume 只補通勤地點 | `rerun_requests=[finance]`、`rerun_count=1`，不產生 report | #20 FI2、#22 R2 | ✅ |

單節點的 `6_reporter` 只會輸出 `rerun_requests`，不會真的退回其他 Agent；要看退回重跑請用完整主圖 `rashii`。

## 已知限制

- **5_finance 無法在 Studio 輸入（#20 FI3）**：`dev_graphs.py` 的 `finance_graph` 用 `RentState` 包裝，
  `listings`／`tenant`／`assumptions` 不在 schema 中會被丟掉，貼進去只會得到空輸出。
  情境檔仍依 `finance_node` 真正需要的格式製作；修好前的替代測法：
  `PYTHONUTF8=1 uv run python studio_inputs/validate_inputs.py --agent 5_finance --invoke --show`
  （直接呼叫 `finance_node`，印出完整輸出）。FI3 修好後這些檔案應可直接貼進 Studio。
- **財務輸出格式與報告不一致（#20 F2）**：`6_reporter` 情境的 `finance_result` 用報告彙整目前讀的提案格式
  （`monthly_cost.commute_ntd`、`ranking[].total_ntd`），不是 `finance_node` 實際輸出的 `finance_*` 欄位。
- **比較案例與財務數字是手寫假資料**：`comparables`、`estimate`、`finance_result` 都是依政大／內湖周邊行情手寫，
  只用來測規則，不代表真實成交。地點與座標是台北市公開地點的近似值。
- 會呼叫外部服務的圖（0_dispatcher 的 Geocoding／591、1_spatial 的 Gemini、2_market 的 MCP／Supabase、
  4_scheduler 的 Routes）只做 schema 驗證，結果依金鑰與資料庫內容而定，description 寫的是預期方向。
- `url_591_user_rent_override` 的 591 編號取自測試，可能已下架；使用前請換成在架物件。
