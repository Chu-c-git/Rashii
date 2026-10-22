# 開發練習清單

骨架已經可以跑（後端 `/api/health`、mock 的空間鑑識節點、2D 地圖、RWD 版面）。
以下練習依建議順序排列，程式碼內以 `TODO(練習 N)` 標記位置。可以用 `grep -rn "TODO(練習 2)"` 找到相關檔案。

| # | 主題 | 主要檔案 | 建議負責 |
|---|---|---|---|
| 0 | 環境與骨架 | — | 全員 |
| 1 | State 契約 | `agents/state.py` | 全員一起 |
| 2 | 主圖與 Critic 迴圈 | `agents/graph.py`, `agents/critic/node.py` | Critic 負責人 |
| 3 | 空間鑑識接 Gemini | `agents/spatial/` | 空間鑑識負責人 |
| 4 | LangSmith 追蹤與隱私 | `.env`, `agents/llm.py` | 任一人 |
| 5 | SSE 串流 | `api/routes.py`, `frontend/src/api/client.ts` | 前端 + 後端各一 |
| 6 | 電費與補貼工具 | `tools/electricity.py`, `tools/subsidy.py` | 財務精算負責人 |
| 7 | 3D 地圖 | `frontend/src/components/map/` | 前端 |
| 8 | 看房路線排程 | `tools/route_solver.py`, `tools/maps.py`, `agents/scheduler/` | 行程管家負責人 |
| 9 | 資料管線 | `data/etl/`, `app/data/repository.py`, `tools/real_estate.py`, `agents/market/` | 市場分析負責人 |
| 10 | 人機協作（interrupt） | `agents/graph.py`, `api/routes.py` | — |
| 11 | 評估實驗 | 新增 `backend/eval/` | 全員 |

---

## 練習 0：環境與骨架

**目標**：每位組員都能在自己的電腦上把系統跑起來。

1. 依 README 安裝 Docker，複製 `.env.example` 成 `.env`
2. `docker compose up --build`
3. 驗證：
   - http://localhost:6001/docs 可以看到 API 文件；在 `/api/estimate` 按 Try it out，會回傳 mock 的 `features`
   - http://localhost:4000 看到文山區地圖，面板顯示綠燈「後端已連線」
   - 把瀏覽器縮到手機寬度（DevTools 的 device toolbar），面板變成底部 bottom sheet
   - 修改 `EstimatePanel.tsx` 的標題，存檔後頁面自動更新（驗證熱重載）
4. `docker compose exec backend pytest` 全數通過

**第一次執行後**：產生 lock 檔並 **commit**，確保全組套件版本一致：

```bash
docker compose exec backend uv lock        # → backend/uv.lock
docker compose exec frontend npm install   # → frontend/package-lock.json
```

---

## 練習 1：State 契約

**目標**：理解 LangGraph 的 State 是 Agent 之間唯一的溝通管道。

- 依報告表 4~8 補齊 `PropertyFeatures`、`Comparable`、`RentEstimate` 與 `RentState` 的 TODO 欄位
- 思考題：
  - 節點回傳 `{"critic_notes": [...]}` 時，預設行為是**覆寫**。如果想要每輪累積，要怎麼做？（提示：`Annotated[list[str], operator.add]`）
  - 為什麼每個欄位都要有 `confidence` 與 `source_photos`？Critic 要如何利用它們判斷「推理依據是否真實」？
- 驗證：`uv run pytest` 仍通過

---

## 練習 2：主圖與 Critic 迴圈

**目標**：實作報告圖 3 的流程，掌握 conditional edge。

1. `market_node` 先回傳 mock 的 comparables 與 estimate
2. `critic_node` 先用簡單規則：`revision_count < 1` 就回 `redo_market`，否則 `approve`
3. 實作 `route_after_critic`
4. 在 `graph.py` 加入節點與條件邊
5. `uv run langgraph dev` 打開 Studio，確認圖的形狀正確，並實際跑一次觀察迴圈
6. 補上 `tests/test_graph.py` 的兩個測試

**想一想**：報告寫「上一輪沒有改善時停止」，要如何定義「改善」？State 需要多存什麼？

---

## 練習 3：空間鑑識接 Gemini

**目標**：學會多模態輸入與 structured output。

- `get_llm().with_structured_output(PropertyFeatures)` 讓 LLM 直接回傳 Pydantic 物件
- 圖片以 `{"type": "image_url", "image_url": "data:image/jpeg;base64,..."}` 放進 HumanMessage
- 撰寫 `prompts.py` 的 system prompt（看不出來就填 null，不要猜）
- 進階：`/api/estimate` 改用 `UploadFile` 接收 multipart 上傳；把內部迴圈（重看照片最多 3 輪）做成 subgraph
- 驗證：準備 3~5 組自己拍的照片，檢查輸出的信心分數是否合理

---

## 練習 4：LangSmith 追蹤與隱私

1. 在 `.env` 設定 `LANGSMITH_TRACING=true` 與 `LANGSMITH_API_KEY`，重啟後端
2. 跑一次估價，在 LangSmith 網站看到完整的節點追蹤
3. **隱私（重要）**：觀察 trace 是否包含照片的 base64。依報告第七節，照片不能被保存
   - 查 LangSmith 文件中的 `hide_inputs` / `process_inputs` 或 Client 的 anonymizer
   - 目標：trace 保留文字與結構，但圖片欄位被替換成 `<image redacted>`

---

## 練習 5：SSE 串流

**目標**：讓使用者看到 Agent 一步步推理，這也是 Demo 的亮點。

- 後端：`routes.py` 的 TODO，使用 `graph.astream(stream_mode=["updates", "custom"])`
- 節點內可以用 `get_stream_writer()` 送出自訂進度訊息（例如「放寬半徑到 1km」）
- 前端：`client.ts` 的 `streamEstimate`，再到 `EstimatePanel` 做表單與進度時間軸
- 驗證：前端可以即時看到「空間鑑識 → 市場分析 → Critic 退回（原因）→ 市場分析 → 核可」

---

## 練習 6：電費與補貼工具（TDD）

**目標**：所有金額都由程式計算，練習先寫測試再實作。

1. 從台電官網查最新住宅費率，填入 `TAIPOWER_RESIDENTIAL_TIERS`，並註明資料日期與來源網址
2. 用台電電費試算器算出標準答案，寫進 `tests/test_electricity.py`（拿掉 skip）
3. 實作到測試通過
4. 補貼規則同樣做法：先查內政部當年度規定，再寫測試與實作
5. 測試通過後，用 `@tool` 包裝給財務精算 Agent 使用

---

## 練習 7：3D 地圖

**目標**：MapLibre 3D 底圖與 deck.gl 圖層。

依 `RentMap.tsx` 的 TODO 步驟：

1. 傾斜視角（pitch 60）
2. 3D 建物（fill-extrusion，先檢查 OpenFreeMap 樣式是否已內建）
3. 地形（`raster-dem` + `terrain`），到貓空一帶觀察效果
4. 天空與霧化
5. 進階：`DeckOverlay` 疊上比較案例 `ScatterplotLayer`（依租金上色）與看房路線 `PathLayer`
6. 進階：bottom sheet 拖曳調整高度；在手機上測試 3D 效能

驗證：分別在桌機與手機（同一個 Wi-Fi 下用 `http://<電腦IP>:4000` 開啟）檢查畫面與流暢度。

---

## 練習 8：看房路線排程

1. `maps.py` 先用直線距離 ÷ 平均速度回傳假的交通時間（省 API 費用）
2. 依 `route_solver.py` 的步驟實作 VRPTW，寫測試：可行案例、必定衝突的案例
3. `scheduler_node`：無解時讓 LLM 依衝突診斷產生替代方案（改搭計程車、剔除物件、改約草稿）
4. 最後才把 `maps.py` 換成真正的 Google API，並加上快取

---

## 練習 9：資料管線

1. 下載 g0v 開放台灣民間租屋資料與實價登錄租賃資料（文山區）到 `data/raw/`
2. 撰寫 ETL，輸出 `data/processed/rentals.parquet`
3. 實作 `FileRentalRepository.find_comparables`
4. 實作 `tools/real_estate.py`，讓市場分析 Agent 用 tool calling 自主放寬查詢條件

---

## 練習 10：人機協作（interrupt）

- `graph.py` 傳入 `MemorySaver()` 作為 checkpointer
- 空間鑑識信心不足時呼叫 `interrupt({"request": "請補一張衛浴照"})`
- API 需要帶 `thread_id`；使用者補件後用 `Command(resume=...)` 繼續執行
- 前端顯示補件請求並讓使用者上傳

---

## 練習 11：評估實驗（報告第六節）

1. 建立 LangSmith Dataset：輸入（照片/地址）＋ 標準答案（租金）
2. 寫 evaluator：MAPE、實際租金落在估價區間內的比例
3. 跑三組 Experiment：
   - baseline：直接請 LLM 看照片猜租金
   - 完整系統但不含 Critic
   - 完整系統（含 Critic）
4. 分析被 Critic 退回的案例中，有多少比例誤差變小
