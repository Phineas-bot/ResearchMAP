# Backend

The backend follows the FastAPI modular-monolith architecture and the scoped instructions in `backend/AGENTS.md`. Add capabilities as bounded increments with focused tests and repository verification.

The walking skeleton exposes two system endpoints:

- `GET /api/v1/system/health` reports process liveness and is used by Compose.
- `GET /api/v1/system/readiness` queries PostgreSQL, Neo4j, and local document storage. It returns `200` only when all dependencies are ready and `503` with actionable dependency states otherwise.

Runtime configuration is validated when the application imports. Development defaults are local-only; production startup rejects those credentials, malformed service URLs, relative storage paths, and invalid dependency timeouts with the responsible environment variable named in the error.

GitHub enrichment works for public repositories without credentials. Set the optional
server-side `GITHUB_TOKEN` when private or higher-rate access is approved. The token is
held only by the backend adapter and must never be exposed to the browser or logs.

The AI Gateway is optional and disabled by default. Set `AI_GATEWAY_MODE=local` with
`AI_LOCAL_ENDPOINT`, `AI_LOCAL_MODEL` and `AI_LOCAL_MODEL_REVISION` to use an
OpenAI-compatible model server on institutional infrastructure; `AI_TIMEOUT_SECONDS`,
`AI_MAX_ATTEMPTS`, `AI_CIRCUIT_FAILURE_THRESHOLD`, `AI_CIRCUIT_RESET_SECONDS` and
`AI_MAX_OUTPUT_TOKENS` tune it. No setting permits external egress. See
`docs/intelligence/ai-gateway.md`.

Alembic owns the PostgreSQL migration history. With `DATABASE_URL` set, apply the current schema before starting a new environment:

```bash
uv run alembic upgrade head
```

The migration contract test applies, reverses, and reapplies the revision chain against an isolated test database.

Background work is durable and PostgreSQL-backed: a transactional outbox, leased jobs with retries and idempotency keys, checksum-verified local storage, and JSON logs that carry one correlation identifier. See `docs/architecture/durable-work.md`. The worker (`python -m app.worker`) relays outbox events and runs jobs; `WORKER_POLL_SECONDS` and `JOB_LEASE_SECONDS` tune polling and the lease after which a stalled job is resumed.

Non-production developer commands exercise the reference storage diagnostic:

```bash
RESEARCHMAP_ENV=development uv run python -m app.system.devtools seed
uv run python -m app.system.devtools status <correlation-id>
RESEARCHMAP_ENV=development uv run python -m app.system.devtools reset --confirm
```

Run backend checks from this directory:

```bash
uv sync --all-groups --frozen
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

Tests marked `postgres` need a disposable, migratable database and skip without one. Point `TEST_DATABASE_URL` at it (the tests downgrade and upgrade its schema); set `RESEARCHMAP_REQUIRE_POSTGRES_TESTS=1` to fail instead of skipping. The Compose smoke test runs them through the Dockerfile `test` stage.
