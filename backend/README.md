# Backend

The backend follows the FastAPI modular-monolith architecture and the scoped instructions in `backend/AGENTS.md`. Add capabilities as bounded increments with focused tests and repository verification.

The walking skeleton exposes two system endpoints:

- `GET /api/v1/system/health` reports process liveness and is used by Compose.
- `GET /api/v1/system/readiness` queries PostgreSQL, Neo4j, and local document storage. It returns `200` only when all dependencies are ready and `503` with actionable dependency states otherwise.

Run backend checks from this directory:

```bash
uv sync --all-groups --frozen
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```
