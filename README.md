<h1 align="center">Rashii：租金推理與動態排程 Agent 系統</h1>

<p align="right">
  <b>繁體中文</b> | <a href="README.en.md">English</a>
</p>

<p align="center">
  <img src="docs/demo.gif" alt="Rashii 展示：照片估租金、591 網址評估、一次排三間看房" width="800">
  <br>
  <a href="https://youtu.be/SNpX64L8qGs">▶ 觀看完整展示影片（YouTube）</a>
</p>

租屋時常遇到三個難題：不知道開價合不合理、照片和實際屋況可能有落差、加上水電與通勤後每月到底要花多少也算不清楚。Rashii 讓多個 AI Agent 分工合作，從照片判讀屋況，比對實價登錄與 591 行情估出合理租金區間，再算出含水電、補貼與通勤的每月真實居住成本。最後依使用者的時間自動排好看房路線，並把每個判斷的依據整理成報告，讓租屋決定有憑有據。

本專案為 115-1「Agentic AI 在金融領域的應用」期末專案。架構與技術選擇見 [docs/architecture.md](docs/architecture.md)，後續可改善方向見 [docs/roadmap.md](docs/roadmap.md)。

> [!WARNING]
> **若要正式上線，需改用 Google Maps 底圖。** 目前底圖是 MapLibre + OpenFreeMap，但地圖上畫了 Google Routes API 的路線與 Geocoding API 換算的座標。依 Google Maps Platform 條款，這些資料不可與非 Google 地圖搭配使用（主條款 3.2.3(e)、服務專屬條款 B.20.2、B.6.2）。課堂展示以外的公開部署，請先改用 Google Maps 底圖（例如 Maps JavaScript API），或拿掉地圖上的 Google 路線與座標、只用文字顯示交通時間。詳見 [issue #39](https://github.com/Chu-c-git/Rashii/issues/39)。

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

- 前端：http://localhost:4000（主畫面）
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
│  │  │  ├─ state.py        Agent 之間共用的 State 契約
│  │  │  ├─ graph.py        估價主圖（空間鑑識 → 市場分析 → Critic）
│  │  │  ├─ supervisor/     總控主圖，串起七個 Agent
│  │  │  ├─ llm.py          LLM 工廠
│  │  │  ├─ dispatcher/     任務分派 Agent
│  │  │  ├─ spatial/        空間鑑識 Agent
│  │  │  ├─ market/         市場分析 Agent
│  │  │  ├─ critic/         決策審查 Agent
│  │  │  ├─ finance/        財務精算 Agent
│  │  │  ├─ scheduler/      行程管家 Agent
│  │  │  └─ reporter/       報告彙整 Agent
│  │  ├─ tools/             電費、水費、瓦斯、補貼、交通費、路徑求解等純函式試算
│  │  └─ data/              資料存取層（Repository）
│  ├─ tests/
│  ├─ eval/                 評估實驗（見 docs/evaluation.md）
│  └─ langgraph.json        LangGraph Studio 設定
├─ frontend/src/
│  ├─ main.tsx              依網址切換：/ui_test → App.tsx（地圖測試），其他 → prototype
│  ├─ prototype/            主畫面
│  ├─ api/                  後端呼叫
│  └─ components/
│     ├─ layout/AppShell    RWD 版面
│     ├─ map/               MapLibre + deck.gl
│     └─ panel/             操作面板
├─ data/                    資料與 ETL（原始資料不進 git）
└─ docs/                    架構、評估與後續改善方向
```

## 參與貢獻

歡迎從 [docs/roadmap.md](docs/roadmap.md) 挑一項開 issue 或 PR。開發規範（分支命名、commit 格式、送 PR 前要通過的檢查）見 [AGENTS.md](AGENTS.md)。請勿把 `.env` 與 API key 提交進 git；新增環境變數時同步更新 `.env.example`。

## 貢獻者

<table>
  <tr>
    <td align="center" width="20%">
      <a href="https://github.com/Chu-c-git">
        <img src="https://wsrv.nl/?url=github.com/Chu-c-git.png%3Fsize%3D160&mask=circle&w=160" width="80" alt="@Chu-c-git"><br>
        <sub><b>Drew Chen</b></sub>
      </a>
    </td>
    <td align="center" width="20%">
      <a href="https://github.com/Nocab0819">
        <img src="https://wsrv.nl/?url=github.com/Nocab0819.png%3Fsize%3D160&mask=circle&w=160" width="80" alt="@Nocab0819"><br>
        <sub><b>Penny Tsai</b></sub>
      </a>
    </td>
    <td align="center" width="20%">
      <a href="https://github.com/lavender0330">
        <img src="https://wsrv.nl/?url=github.com/lavender0330.png%3Fsize%3D160&mask=circle&w=160" width="80" alt="@lavender0330"><br>
        <sub><b>Jiayun Tsai</b></sub>
      </a>
    </td>
    <td align="center" width="20%">
      <a href="https://github.com/hsu0694">
        <img src="https://wsrv.nl/?url=github.com/hsu0694.png%3Fsize%3D160&mask=circle&w=160" width="80" alt="@hsu0694"><br>
        <sub><b>Chenyen Hsu</b></sub>
      </a>
    </td>
    <td align="center" width="20%">
      <a href="https://github.com/shu-an-chen">
        <img src="https://wsrv.nl/?url=github.com/shu-an-chen.png%3Fsize%3D160&mask=circle&w=160" width="80" alt="@shu-an-chen"><br>
        <sub><b>Shuan Chen</b></sub>
      </a>
    </td>
  </tr>
</table>

## 授權

[MIT License](LICENSE)
