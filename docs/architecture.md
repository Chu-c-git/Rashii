# 架構說明

```
┌──────────────── docker compose ────────────────┐
│  frontend (Vite + React + TS)   :4000          │
│     │  /api/* 由 Vite proxy 轉發（開發時）       │
│     ▼                                          │
│  backend (FastAPI + LangGraph)  :6001          │
│     ├─ /api/estimate  → SSE 串流 Agent 進度     │
│     └─ tools: 實價登錄 / Maps / OR-Tools /      │
│              電費 / 補貼（純 Python 函式）       │
└────────────────────────────────────────────────┘
        │                 │               │
   Gemini API        LangSmith      Supabase
```

## 技術選擇

| 決策 | 選擇 | 理由 |
|---|---|---|
| 前端框架 | React + Vite（不用 Next.js） | 後端已是 FastAPI，不需要 SSR |
| 底圖 | MapLibre GL + OpenFreeMap | 開源、免 token；支援 3D 建物與地形 |
| 資料視覺化 | deck.gl（`MapboxOverlay`，interleaved） | 比較案例散點、熱度、看房路線 |
| RWD | Tailwind；手機用 bottom sheet，桌機用側邊面板 | 看房現場多半用手機 |
| Agent 框架 | LangGraph | 條件邊實現 Critic 迴圈、`interrupt()` 讓使用者介入、checkpointer 做短期記憶、Store 做長期記憶 |
| LLM | Gemini（模型名稱放 `.env`） | 多模態；之後可切換模型做對照實驗 |
| 觀測與評估 | LangSmith | 只需設定環境變數即可追蹤；Dataset + Experiment 用於報告第六節的三組對照 |
| Python 套件管理 | uv | 快、lock 檔可重現 |
| 基底映像 | `python:3.13.17-slim` | alpine 上 ortools/numpy 缺少預編譯 wheel |

## 報告設計 ↔ 實作對照

| 報告 | 實作 |
|---|---|
| 5 個 Agent 分工 | `agents/<name>/`，各自可做成 subgraph |
| Critic 退回、最多 2 輪 | `add_conditional_edges` + `revision_count` |
| 請使用者補照/補資料 | `interrupt()` + checkpointer |
| 短期記憶 | checkpointer（MemorySaver → PostgresSaver） |
| 長期記憶（偏好、反思紀錄） | LangGraph Store |
| 試算不由 LLM 心算 | `tools/` 純函式 + 單元測試 |
| 七個 Agent 串接（分派 → 估價 → 財務 ∥ 行程 → 報告彙整） | `agents/supervisor/graph.py` 總控主圖；中間五個 Agent 以子圖或轉接節點接入，不改其程式 |
| A2A、MCP | A2A 只用在最外層（`langgraph.json` 的 `rashii`）；系統內部直接呼叫；工具統一註冊在單一 MCP server `rashii-tools` |

## 已知風險

1. **隱私 vs LangSmith**：LangSmith 預設會記錄傳給 LLM 的圖片（base64），與「照片不持久化保存」衝突。必須在 trace 中遮蔽圖片（評估流程已遮蔽，見 `backend/eval/redact.py`；主程式尚未套用，見 [roadmap.md](roadmap.md)）。
2. **評估資料配對**：實價登錄有成交價但沒有照片；591 有照片但只有刊登價。需要儘早決定評估資料集如何組成。
3. **照片定位準確度不穩定**：以使用者輸入地址為主要路徑，照片推位置為加分功能。實價登錄地址為區段化，座標是近似值。
4. **Google Maps 費用**：後端要做快取；API key 只能放後端。
5. **資料庫**：透過 `RentalRepository` 介面隔離，之後換成 Supabase/PostGIS 不需要改 Agent。
