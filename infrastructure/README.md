# Infrastructure

The Compose environment starts the browser client, FastAPI service, worker, PostgreSQL with pgvector, Neo4j Community, and a shared local document-storage volume.

## Start services

1. Copy `.env.example` to `.env` and keep it untracked.
2. Run `docker compose up -d --build --wait`.
3. Run `docker compose exec -T api alembic upgrade head` to apply the locked migration chain.
4. Open `http://localhost:3000` and confirm every dependency is ready.
5. Optionally run `docker compose exec -T api python -m app.system.devtools seed`, then `... status <correlation_id>` to watch the worker verify a stored diagnostic document. `... reset --confirm` clears development work state and refuses to run in production.
6. Run `docker compose ps` to inspect container health. Process health and dependency readiness are intentionally separate so the browser can explain degraded startup.
7. Run `docker compose down` to stop services without deleting data.

The API is available at `http://localhost:8000`; its OpenAPI documentation is at `/api/docs` and dependency readiness is at `/api/v1/system/readiness`. Override host ports with `FRONTEND_PORT`, `API_PORT`, `POSTGRES_PORT`, `NEO4J_HTTP_PORT`, or `NEO4J_BOLT_PORT` in the untracked `.env` file.

## Smoke test

From the repository root, run:

```bash
bash tests/smoke/walking_skeleton.sh
```

The script builds the complete stack and round-trips migrations. It runs the PostgreSQL-backed backend tests against a disposable `researchmap_test` database. It then queues diagnostic work while the worker is stopped and confirms the job completes after the restart with one correlation path in status and logs. It also checks that development reset is refused in production. Finally it verifies the browser shell and ready API response, then stops Neo4j and verifies the API reports a degraded state. It removes only the Compose resources it created.

Named volumes preserve local data. Removing volumes is destructive and requires an explicit, verified target and user approval.

The credentials in `.env.example` are development-only. Deployment must use managed secrets, private service networking, backups, and a separately reviewed production configuration.
