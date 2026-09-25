# Continuous integration

CI is split by responsibility:

- Repository governance validates required repository assets, harness rules, and whitespace.
- Backend quality runs Ruff, formatting, type checking, and pytest once Sprint 0 creates `backend/pyproject.toml`.
- Frontend quality runs lint, formatting, TypeScript, Vitest, and production build once `frontend/package.json` exists.
- Service integration validates Compose and waits for PostgreSQL/pgvector and Neo4j health. Sprint 0 extends this job with migration and backend integration tests once the executable backend and configuration contract exist.
- Dependency security audits backend and frontend locked dependencies and runs weekly.

Required checks should be configured as branch protection in GitHub. Skipped pre-scaffold jobs are transitional and must be removed or made mandatory as part of the corresponding Sprint 0 scaffold issue.
