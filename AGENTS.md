# Repository Guidelines

## Project Structure & Module Organization

- `api_gateway/` – FastAPI REST API, endpoints, middleware, error handlers.
- `core_engine/` – Tick-based simulation engine, scheduler, dispatcher, rulebook, heat system, LLM client, prompt builder.
- `agent_service/` – CRUD for agents and federations, database session management.
- `llm_abstraction/` – Multi-provider LLM interface (OpenAI, Ollama, custom).
- `models/` – Pydantic entities and SQLAlchemy DB models.
- `frontend/` – Legacy static single-page UI (`index.html`); serve with any static file server.
- `web-ui/` – supported React/Vite frontend candidate; production hosting still requires verification.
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

**Legacy frontend**

Static only. From `frontend/`:

```bash
python -m http.server 8080
```

Then open http://localhost:8080 (or use any static server).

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

- Backend: hit critical endpoints (e.g. `/health`, `/game/auth/register`, `/game/worlds`, and `/engine/advance`) via curl or the frontend. Run strategy/engine logic via API or scripts before merge.
- Frontend: manual verification (create agents, advance engine, check narrative). No automated frontend test suite yet; document manual checks in PRs.

## Commit & Pull Request Guidelines

- Commits: focused; describe feature and scope (e.g. `🚀 UI: council presets + streaming fixes`).
- PRs: summary, screenshots for UI changes, reproduction steps. Note backend or dependency changes (e.g. `pip install -e .`, `uv sync`). For notable changes, add a change note under `changes/` (see `changes/README.md`) instead of editing DEVLOG.md.
