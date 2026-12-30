# Repository Guidelines

## Project Structure & Module Organization

- `api_gateway/` – FastAPI REST API, endpoints, middleware, error handlers.
- `core_engine/` – Tick-based simulation engine, scheduler, dispatcher, rulebook, heat system, LLM client, prompt builder.
- `agent_service/` – CRUD for agents and federations, database session management.
- `llm_abstraction/` – Multi-provider LLM interface (OpenAI, Ollama, custom).
- `models/` – Pydantic entities and SQLAlchemy DB models.
- `web-ui/` – React/Vite frontend; production hosting still requires verification.
- `docs/` – Current status plus long-form documentation (usage, architecture, historical audits, and proposals). Use `docs/STATUS.md` for active limitations and priorities.
- `scripts/` – Demo and helper scripts (e.g. `demo.py`, `demo_multi.py`).
- `tests/` – Pytest suite (validation, security, engine, CRUD, LLM, heat, etc.).
- `config.py` – Environment-based config (database URL, API host/port, etc.).

## Build, Test, and Development Commands

Run from the repository root. Prefer an editable install so imports resolve from any working directory:

```bash
pip install -e .
# or: pip install -r requirements.txt  (then run from repo root)
```

**Backend (FastAPI)**

```bash
uvicorn api_gateway.main:app --host 0.0.0.0 --port 8091 --reload
```

Or with `uv`:

```bash
uv run uvicorn api_gateway.main:app --host 0.0.0.0 --port 8091 --reload
```

**The whole game** (server, web app and database) at http://localhost:8091; see `docs/HOSTING.md`:

```bash
docker compose up --build
```

**Database init**

```bash
python -c "import asyncio; from agent_service.database import init_db; asyncio.run(init_db())"
```

**Web UI (React/Vite)**

From `web-ui/`:

```bash
npm ci
npm run dev
```

The Vite dev server runs on http://localhost:3000 and proxies `/game`, `/scheduler`, `/worlds`, and `/ws` to `http://localhost:8091`.

Web UI checks (from `web-ui/`):

```bash
npm test
npm run lint
npm run build
npm run test:e2e
```

**Demo** (from repo root)

```bash
python scripts/demo.py
```

**Tests**

```bash
python -m pytest tests/ -v
```

## Coding Style & Naming Conventions

- Python: 4-space indentation, type hints preferred. Snake_case for modules and functions. Keep FastAPI routers lean; put helpers in `api_gateway/` or relevant packages.
- Commit messages: concise summary; emoji optional (e.g. `🎉 Release: ...`).

## Testing Guidelines

- Backend: hit critical endpoints (e.g. `/health`, `/game/auth/register`, `/game/worlds`, and `/engine/advance`) via curl or the web UI. Run strategy/engine logic via API or scripts before merge.
- Frontend (`web-ui/`): run `npm test`, `npm run lint`, `npm run build`, and `npm run test:e2e` (Playwright browser tests against the backend) from `web-ui/`. Include screenshots and manual verification notes for UI changes in PRs.

## Commit & Pull Request Guidelines

- Commits: focused; describe feature and scope (e.g. `🚀 UI: council presets + streaming fixes`).
- PRs: summary, screenshots for UI changes, reproduction steps. Note backend or dependency changes (e.g. `pip install -e .`, `uv sync`). For notable changes, add a change note under `changes/` (see `changes/README.md`) instead of editing DEVLOG.md.

## Merging (applies to every agent)
- Never merge a pull request until every hosted check on its current head commit has finished and passed. Queued or running is not passed. A local test run does not replace them.
- Read the automated review first. Fix each finding, or get the owner's explicit OK to ignore it.
- Combining many PRs into one integration branch does not skip this: the integration PR itself has to be green before it merges.
- If checks are red, stuck or queued, stop and tell the owner. Do not merge and fix afterwards.
