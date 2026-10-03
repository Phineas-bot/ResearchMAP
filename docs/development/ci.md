# Continuous integration

CI is split by responsibility:

- Repository governance validates required repository assets, harness rules, and whitespace, and runs the recovery tool's unit tests (`tests/recovery`).
- Backend quality installs the frozen `uv.lock`, runs Ruff, formatting, type checking, validates the Alembic graph, and runs pytest.
- Frontend quality installs the frozen `pnpm-lock.yaml`, then runs lint, formatting, TypeScript, Vitest, and the production build.
- Service integration validates Compose, applies/reverses/reapplies the Alembic chain against PostgreSQL, exercises the browser/API readiness path, and verifies degraded dependency behavior.
- Dependency security audits backend and frontend locked dependencies and runs weekly.

Required checks should be configured as branch protection in GitHub. The scaffold is executable, so backend, frontend, integration, dependency, and harness jobs fail rather than silently skipping missing manifests or commands.

The same clean-setup contract is available locally:

```bash
cd backend && uv sync --all-groups --frozen
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest
cd ../frontend && corepack enable && pnpm install --frozen-lockfile
pnpm lint && pnpm format:check && pnpm typecheck && pnpm test --run && pnpm build
cd .. && bash tests/smoke/walking_skeleton.sh
python tools/harness.py verify --scope all
python -m unittest discover -s tests/recovery -p "test_*.py"
```
