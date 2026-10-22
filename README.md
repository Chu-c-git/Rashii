# Rashii：租金推理與動態排程 Agent 系統

115-1 Agentic AI 在金融領域的應用 期末專案。

- 前端：React + Vite + TypeScript + Tailwind，地圖使用 MapLibre GL（3D 底圖）+ deck.gl
- 後端：FastAPI + LangGraph，LLM 使用 Google Gemini，追蹤與評估使用 LangSmith
- 資料庫：Supabase（尚未接入，POC 階段讀取 `data/processed/` 的檔案）

**前端 Prototype**：<https://rashii-rental-platfo-i9l7.bolt.host/>（暫時版本，之後會調整；已複製到 `frontend/src/prototype/`）

架構說明與技術選擇理由見 [docs/architecture.md](docs/architecture.md)，開發練習清單見 [docs/exercises.md](docs/exercises.md)。

---

## 快速開始

### 1. 安裝工具

| | Windows | Mac |
|---|---|---|
| Docker | 安裝 WSL2（系統管理員 PowerShell：`wsl --install`），再安裝 Docker Desktop 並啟用 WSL2 backend | 安裝 Docker Desktop |
| 編輯器 | VS Code + 「WSL」與「Dev Containers」擴充 | VS Code + 「Dev Containers」擴充 |

> **Windows 重要**：請把 repo clone 到 **WSL 的檔案系統**（例如 `~/code/rashii`），不要放在 `C:\` 或 `D:\`。
> 放在 Windows 磁碟上，容器偵測不到檔案變更，熱重載會失效，而且很慢。
> 在 WSL 終端機執行 `code .` 開啟專案。

### 2. 設定環境變數

```bash
cp .env.example .env
# 編輯 .env，至少填入 GOOGLE_API_KEY 與 GEMINI_MODEL
```

### 3. 啟動（擇一）

**方式 A：Docker Compose（推薦）**

```bash
docker compose up --build
```

- 前端：http://localhost:4000（prototype 畫面）
- 地圖測試頁：http://localhost:4000/ui_test（原本的地圖 + 面板，用來確認地圖動態調整與 RWD 視窗）
- 後端 API 文件：http://localhost:6001/docs

修改原始碼會自動重載。**新增依賴後**需要重建：

```bash
docker compose up --build -V   # -V 會重建 node_modules 的匿名 volume
```

**方式 B：Dev Container**

VS Code 指令面板 →「Dev Containers: Reopen in Container」，建好後在兩個終端機分別執行：

```bash
cd backend && uv run uvicorn app.main:app --port 6001 --reload
cd frontend && npm run dev
```

### 4. 常用指令

```bash
# 後端（在 backend/）
uv add <套件>              # 新增依賴（會更新 pyproject.toml 與 uv.lock）
uv run pytest              # 測試
uv run ruff check . --fix  # lint
uv run langgraph dev       # 開啟 LangGraph Studio，視覺化除錯 Agent 圖

# 前端（在 frontend/）
npm install <套件>
npm run build              # 型別檢查 + 打包
npm run gen:api            # 從後端 OpenAPI 產生 TypeScript 型別（後端需在執行中）
```

在 Docker Compose 模式下，指令要在容器內執行，例如 `docker compose exec backend pytest`。

---

## 專案結構

```
.
├─ docker-compose.yml
├─ .env.example
├─ backend/
│  ├─ app/
│  │  ├─ main.py            FastAPI 入口
│  │  ├─ config.py          環境變數設定
│  │  ├─ api/routes.py      HTTP / SSE endpoints
│  │  ├─ agents/
│  │  │  ├─ state.py        ★ 共用 State 契約（改動前先討論）
│  │  │  ├─ graph.py        主圖組裝
│  │  │  ├─ llm.py          LLM 工廠
│  │  │  ├─ spatial/        1. 空間鑑識 Agent
│  │  │  ├─ market/         2. 市場分析 Agent
│  │  │  ├─ critic/         3. 決策審查 Agent
│  │  │  ├─ scheduler/      4. 行程管家 Agent
│  │  │  └─ finance/        5. 財務精算 Agent
│  │  ├─ tools/             電費、補貼、路徑求解、地圖、實價登錄查詢
│  │  └─ data/              資料存取層（Repository）
│  ├─ tests/
│  └─ langgraph.json        LangGraph Studio 設定
├─ frontend/src/
│  ├─ main.tsx              依網址切換：/ui_test → App.tsx（地圖測試），其他 → prototype
│  ├─ prototype/            前端 prototype（暫時版本）
│  ├─ api/                  後端呼叫
│  └─ components/
│     ├─ layout/AppShell    RWD 版面
│     ├─ map/               MapLibre + deck.gl
│     └─ panel/             操作面板
├─ data/                    資料與 ETL（原始資料不進 git）
└─ docs/
```

## 開發練習（TODO）

程式碼中以 `TODO(練習 N)` 標記待實作位置，可在 VS Code 用 Ctrl+Shift+F 搜尋 `TODO(練習 2)` 找出所有相關檔案。每個練習的步驟、提示與驗證方式見 [docs/exercises.md](docs/exercises.md)。

<details>
<summary><b>點此展開 TODO 清單（共 11 項）</b></summary>

<br>

| # | 主題 | 要修改的位置 | 建議負責 | 狀態 |
|---|---|---|---|---|
| 1 | **State 契約**：補齊 Agent 之間傳遞的資料欄位 | [state.py](backend/app/agents/state.py) | 全員一起 | ⬜ |
| 2 | **主圖與 Critic 迴圈**：串起 spatial → market → critic 與退回邏輯 | [graph.py](backend/app/agents/graph.py)、[critic/node.py](backend/app/agents/critic/node.py)、[market/node.py](backend/app/agents/market/node.py)、[test_graph.py](backend/tests/test_graph.py) | Critic 負責人 | ⬜ |
| 3 | **空間鑑識接 Gemini**：多模態輸入與結構化輸出 | [spatial/node.py](backend/app/agents/spatial/node.py)、[spatial/prompts.py](backend/app/agents/spatial/prompts.py) | 空間鑑識負責人 | ⬜ |
| 4 | **LangSmith 追蹤與照片遮蔽** | `.env`、[llm.py](backend/app/agents/llm.py)（見 exercises.md） | 任一人 | ⬜ |
| 5 | **SSE 即時串流**：前端看到 Agent 每一步進度 | 後端 [routes.py](backend/app/api/routes.py)；前端 [client.ts](frontend/src/api/client.ts)、[EstimatePanel.tsx](frontend/src/components/panel/EstimatePanel.tsx) | 前端 + 後端各一 | ⬜ |
| 6 | **電費與補貼工具**（先寫測試再實作） | [electricity.py](backend/app/tools/electricity.py)、[subsidy.py](backend/app/tools/subsidy.py)、[test_electricity.py](backend/tests/test_electricity.py)、[finance/node.py](backend/app/agents/finance/node.py) | 財務精算負責人 | ⬜ |
| 7 | **3D 地圖** 與 deck.gl 圖層；進階：可拖曳 bottom sheet | [RentMap.tsx](frontend/src/components/map/RentMap.tsx)、[AppShell.tsx](frontend/src/components/layout/AppShell.tsx) | 前端 | ⬜ |
| 8 | **看房路線排程**（OR-Tools VRPTW） | [route_solver.py](backend/app/tools/route_solver.py)、[maps.py](backend/app/tools/maps.py)、[scheduler/node.py](backend/app/agents/scheduler/node.py) | 行程管家負責人 | ⬜ |
| 9 | **資料管線**：租屋資料 → 比較案例查詢 | [data/etl/](data/etl/)、[repository.py](backend/app/data/repository.py)、[real_estate.py](backend/app/tools/real_estate.py)、[market/node.py](backend/app/agents/market/node.py) | 市場分析負責人 | ⬜ |
| 10 | **人機協作（interrupt）**：信心不足時請使用者補照 | [graph.py](backend/app/agents/graph.py)、[routes.py](backend/app/api/routes.py) | — | ⬜ |
| 11 | **評估實驗**：報告第六節的三組對照（MAPE、區間命中率） | 新增 `backend/eval/`（見 exercises.md） | 全員 | ⬜ |

建議順序：**1 → 2** 先完成（其他 Agent 都依賴 State 契約），之後 3、6、7、8 可平行開發。完成後把狀態改成 ✅。

</details>

## 協作流程

1. 從 `main` 開分支：`feat/<agent>-<描述>`，例如 `feat/critic-routing`
2. 發 PR，CI（ruff、pytest、tsc、build）通過後請一位組員 review 再合併
3. 改動 `backend/app/agents/state.py` 前先在群組討論，因為它是所有 Agent 之間的介面
4. `.env` 與 API key 不進 git；新增環境變數時同步更新 `.env.example`
