# 後續可改善方向

這份清單整理目前尚未實作或刻意簡化的部分，依模組分類。歡迎挑一項開 issue 或 PR。

## 各 Agent

### 任務分派（`agents/dispatcher/`）

- 用 LLM 判斷使用者的話是一般聊天還是要分析；一般聊天直接回覆，不分派任務
- 依使用者目標只排部分任務（例如只問租金是否合理，就不排看房行程）
- 591 擷取完成後，把 `data_conflicts`（資料矛盾）交給 Critic 與報告彙整

### 空間鑑識（`agents/spatial/`）

- 內部「感知 → 規劃 → 行動 → 觀察 → 反思」迴圈：信心不足的欄位重看照片，最多 3 輪；仍不足就請使用者補照（可做成這個 Agent 自己的 subgraph）
- 照片改用 multipart 上傳，取代目前的 base64

### 市場分析（`agents/market/`）

- 讓 LLM 透過 tool calling（`bind_tools`）自行決定比較案例的查詢條件
- 樣本不足時自主放寬半徑、時間或房型，並把理由寫進 `query_log`；放寬到上限仍不足，就標示「樣本不足」，不勉強估價
- 被 Critic 退回時依 `critic_notes` 調整（例如排除屋齡差距過大的案例）

### 決策審查 Critic（`agents/critic/`）

- 改用 LLM 檢核，規則保留作為保底，才能處理「偏離行情但有合理原因」的情況（核可並註記）
- `data_conflicts` 上線後，納入特徵歸因
- 把退回原因寫入長期記憶（Reflexion），同類物件下次優先檢查

### 財務精算（`agents/finance/`）

- 把 `tools/` 的純函式用 `@tool` 包裝，讓 LLM 版節點可以呼叫
- 由 LLM 依對話脈絡改寫問房東／問使用者的問題清單、合併重複問題，並解讀敏感度結果（數字仍由程式計算）
- 決定是否把 `finance_*` 欄位正式放進 `state.py`

### 行程管家（`agents/scheduler/`）

- 想剔除某間物件時，目前由 `finance_proxy.py` 的簡單規則代替財務精算 Agent 回覆。之後改接財務精算 Agent 的真正判斷，介面 `review_drop_proposal` 維持不變

### 報告彙整（`agents/reporter/`）

- 用 LLM 依使用者目標撰寫報告摘要
- 使用者追問時，判斷只需要解釋，還是需要重算

## 工具與資料

- **交通費**（`tools/fares.py`）：計程車費尚未納入延滯計時費；大眾運輸票價目前每段固定以 25 元估計，可改用 Google Routes API 回傳的實際票價

## 後端 API

- `/api/estimate` 改成 SSE 串流（`graph.astream(stream_mode=["updates", "custom"])`）；目前要看各 Agent 的即時進度，需改用 `/api/agui`
- **隱私**：評估流程已在上傳 LangSmith 前遮蔽照片（`backend/eval/redact.py`），但主程式開啟 LangSmith 追蹤時尚未套用同樣的遮蔽

## 前端

主畫面以外的地圖測試頁（`/ui_test`）目前是 2D 底圖，還可以加上：

- 3D 視角、3D 建物（fill-extrusion）、地形（`raster-dem` + `terrain`，高程圖磚已在 `mapConfig.ts` 設定好）、天空與霧化
- 用 `DeckOverlay` 疊上比較案例（`ScatterplotLayer`，依租金上色）與看房路線（`PathLayer`）
- 手機版 bottom sheet 改成可拖曳調整高度（收合／半開／全開）
- 手機上 3D 很吃 GPU：小螢幕降低地形誇張程度，或關閉地形

## 正式上線前

- **地圖條款**：地圖上畫了 Google Routes API 的路線與 Geocoding API 的座標，依 Google Maps Platform 條款不可搭配非 Google 底圖。公開部署前需改用 Google Maps 底圖，或拿掉地圖上的 Google 路線與座標。詳見 [issue #39](https://github.com/Chu-c-git/Rashii/issues/39)
