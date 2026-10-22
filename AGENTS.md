# AGENTS.md

Shared instructions for every AI coding agent on this repo (Claude Code, Codex, Gemini CLI).
Keep it short. Change it through a PR like any other code.

## Project

Rashii — rent estimation & viewing-schedule multi-agent system (NCCU Agentic AI final project).

- `backend/`: FastAPI + LangGraph, Python 3.12, uv, Gemini
- `frontend/`: React 19 + Vite + TypeScript + Tailwind 4, MapLibre + deck.gl
- `data/`: ETL scripts only; `data/raw/` and `data/processed/` are not committed
- Architecture & design decisions: `docs/architecture.md` — read before structural changes
- Task list: `docs/exercises.md`; code locations are marked `TODO(練習 N)`

## Commands

- Start everything: `docker compose up --build` → frontend :4000, backend :6001 (`/docs`)
- Backend (in `backend/`; uv lives in the container, so prefix `docker compose exec backend` if uv is not installed locally):
  - `uv run pytest` · `uv run ruff check .` · `uv run ruff format .`
- Frontend (in `frontend/`):
  - `npm run build` (type-check + build) · `npm run format`
  - `npm run gen:api` after backend schema changes (backend must be running)

## Rules

- **`backend/app/agents/state.py` is the team contract.** Only edit fields owned by the agent you are working on. Any other change: stop and tell the user (需先在群組討論), and tick the box in the PR template.
- Calculations (rent, electricity, subsidy, routing) are pure functions in `backend/app/tools/` with unit tests. Never let the LLM do the arithmetic.
- Data access goes through `RentalRepository` (`app/data/repository.py`); agents never read files or the DB directly.
- Model IDs, keys and URLs come from `.env` via `app/config.py`. Never hardcode a model ID.
- `GOOGLE_MAPS_API_KEY` and `SUPABASE_KEY` are backend-only — never expose them via `VITE_*` or frontend code. Never commit `.env`.
- Dependencies: `uv add <pkg>` (never pip) / `npm install <pkg>`. Commit `uv.lock` and `package-lock.json` with the change.
- Identifiers in English; comments/docstrings in 繁體中文 like the existing code. Put units on numeric fields (元/月, 坪, 分鐘).
- Stay in scope: no drive-by refactors or reformatting of unrelated files.

## Git

- Branch: `<name>/ex<N>-<desc>`, e.g. `drew/ex6-electricity`. Never commit to `main`, never force-push.
- Commit/push only when the user asks. Conventional Commits: `feat(spatial): ...`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`.
- Before committing, the checks CI runs must pass: backend `pytest` + `ruff check` + `ruff format --check`; frontend `build` + `format:check`.
- One PR per exercise/topic; fill in `.github/pull_request_template.md`. Report anything you could not verify.

## Skills

Step-by-step playbooks live in `.agents/skills/<name>/SKILL.md`. When a task matches one, read it first and follow it.

- `add-tool` — add a calculation tool to `backend/app/tools/` (pure function + tests)
