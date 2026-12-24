<h1 align="center">Rashii: A Multi-Agent System for Rent Estimation and Viewing Schedules</h1>

<p align="right">
  <b>English</b> | <a href="README.zh-TW.md">繁體中文</a>
</p>

<p align="center">
  <img src="docs/demo.gif" alt="Rashii demo: estimating rent from photos, evaluating a 591 listing URL, and scheduling three viewings at once" width="800">
  <br>
  <a href="https://youtu.be/SNpX64L8qGs">▶ Watch the full demo video (YouTube)</a>
</p>

Renters face three common problems: they can't tell whether an asking price is fair, listing photos may not match the actual condition of the place, and it's hard to work out what a month will really cost once utilities and commuting are added. Rashii has several AI agents work together: they read the property's condition from photos, compare it against Taiwan's official rental transaction records and 591 (Taiwan's largest rental listing site) to estimate a fair rent range, and calculate the true monthly cost of living there, including utilities, subsidies and commuting. It then plans a viewing route around the user's available times and writes up the reasoning behind every judgment in a report, so rental decisions are backed by evidence.

This is the final project for the course "Agentic AI Applications in Finance" (fall 2026, academic term 115-1). For the architecture and technology choices, see [docs/architecture.md](docs/architecture.md); for future improvements, see [docs/roadmap.md](docs/roadmap.md). Both documents are in Traditional Chinese.

> [!WARNING]
> **A production launch requires switching to a Google Maps basemap.** The current basemap is MapLibre + OpenFreeMap, but the map draws routes from the Google Routes API and coordinates from the Geocoding API. Under the Google Maps Platform terms, this data may not be used with a non-Google map (Terms of Service 3.2.3(e); Service Specific Terms B.20.2 and B.6.2). For any public deployment beyond a classroom demo, first switch to a Google Maps basemap (for example, the Maps JavaScript API), or remove the Google routes and coordinates from the map and show travel times as text only. See [issue #39](https://github.com/Chu-c-git/Rashii/issues/39).

---

## Quick start

### 1. Install the tools

| | Windows | Mac |
|---|---|---|
| Docker | Install WSL2 (in an administrator PowerShell: `wsl --install`), then install Docker Desktop and enable the WSL2 backend | Install Docker Desktop |
| Editor | VS Code + the "WSL" and "Dev Containers" extensions | VS Code + the "Dev Containers" extension |

> **Important on Windows**: clone the repo into the **WSL file system** (for example `~/code/rashii`), not onto `C:\` or `D:\`.
> On a Windows drive, the containers can't detect file changes, so hot reload stops working and everything is slow.
> Open the project by running `code .` in a WSL terminal.

### 2. Set the environment variables

```bash
cp .env.example .env
# Edit .env and fill in at least GOOGLE_API_KEY and GEMINI_MODEL
```

### 3. Start (choose one)

**Option A: Docker Compose (recommended)**

```bash
docker compose up --build
```

- Frontend: http://localhost:4000 (main app)
- Map test page: http://localhost:4000/ui_test (the original map + panel, for checking map behavior and responsive layouts)
- Backend API docs: http://localhost:6001/docs

Source changes reload automatically. **After adding a dependency**, rebuild:

```bash
docker compose up --build -V   # -V recreates the anonymous node_modules volume
```

**Option B: Dev Container**

In the VS Code command palette, run "Dev Containers: Reopen in Container". Once it's built, run these in two terminals:

```bash
cd backend && uv run uvicorn app.main:app --port 6001 --reload
cd frontend && npm run dev
```

### 4. Common commands

```bash
# Backend (in backend/)
uv add <package>           # add a dependency (updates pyproject.toml and uv.lock)
uv run pytest              # tests
uv run ruff check . --fix  # lint
uv run langgraph dev       # open LangGraph Studio to debug the agent graphs visually

# Frontend (in frontend/)
npm install <package>
npm run build              # type-check + build
npm run gen:api            # generate TypeScript types from the backend OpenAPI schema (backend must be running)
```

In Docker Compose mode, run these inside the containers, for example `docker compose exec backend pytest`.

---

## Project structure

```
.
├─ docker-compose.yml
├─ .env.example
├─ backend/
│  ├─ app/
│  │  ├─ main.py            FastAPI entry point
│  │  ├─ config.py          environment settings
│  │  ├─ api/routes.py      HTTP / SSE endpoints
│  │  ├─ agents/
│  │  │  ├─ state.py        State contract shared between agents
│  │  │  ├─ graph.py        estimation graph (spatial → market → critic)
│  │  │  ├─ supervisor/     supervisor graph that connects the seven agents
│  │  │  ├─ llm.py          LLM factory
│  │  │  ├─ dispatcher/     task dispatcher agent
│  │  │  ├─ spatial/        spatial inspection agent (reads photos)
│  │  │  ├─ market/         market analysis agent
│  │  │  ├─ critic/         critic agent (reviews estimates)
│  │  │  ├─ finance/        finance agent (true monthly cost)
│  │  │  ├─ scheduler/      scheduling agent (viewing routes)
│  │  │  └─ reporter/       report agent
│  │  ├─ tools/             pure-function calculations: electricity, water, gas, subsidies, fares, route solving
│  │  └─ data/              data access layer (Repository)
│  ├─ tests/
│  ├─ eval/                 evaluation experiments (see docs/evaluation.md)
│  └─ langgraph.json        LangGraph Studio config
├─ frontend/src/
│  ├─ main.tsx              routes by URL: /ui_test → App.tsx (map test), anything else → prototype
│  ├─ prototype/            main app
│  ├─ api/                  backend calls
│  └─ components/
│     ├─ layout/AppShell    responsive layout
│     ├─ map/               MapLibre + deck.gl
│     └─ panel/             control panel
├─ data/                    data and ETL (raw data is not committed)
└─ docs/                    architecture, evaluation and future improvements
```

## Contributing

Pick an item from [docs/roadmap.md](docs/roadmap.md) and open an issue or PR. Development conventions (branch names, commit format, checks that must pass before a PR) are in [AGENTS.md](AGENTS.md). Never commit `.env` or API keys; when you add an environment variable, update `.env.example` too.

## Contributors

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

## License

[MIT License](LICENSE)
