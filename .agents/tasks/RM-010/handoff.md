# Agent handoff

## Issue and goal

Issue #12 / RM-010 provides a real browser-visible ResearchMAP walking skeleton through the complete local runtime stack.

## Task contract, status, owner, and branch

- Contract: `.agents/tasks/RM-010/task.toml`
- Status: `in_progress` (implementation complete; Docker smoke verification pending)
- Owner: `implementation-agent`
- Branch: `feat/rm-010-walking-skeleton`
- Risk: medium; human review is required before merge.

## What changed

- Added a FastAPI application with distinct liveness and dependency-readiness endpoints.
- Added real PostgreSQL, Neo4j, and writable document-storage probes with safe degraded responses.
- Added a worker process with dependency reporting and a Compose health heartbeat.
- Added a React, React Router, and TanStack Query shell with accessible loading, ready, degraded, and unreachable states.
- Expanded Compose to run frontend, API, worker, PostgreSQL/pgvector, Neo4j, and shared document storage.
- Added locked dependencies, backend and frontend tests, a full-stack smoke script, and local setup documentation.

## Files changed

The exact file list is recorded in `.agents/tasks/RM-010/state.toml`.

## Decisions and specification references

- `docs/architecture/deployment.md` and ADR-005 establish Compose as the local runtime contract.
- `docs/architecture/system-architecture.md` establishes FastAPI, React, PostgreSQL/pgvector, Neo4j, and a worker.
- `docs/testing/test-strategy.md` requires deterministic adapter, API, frontend-state, and end-to-end coverage.
- Process liveness is kept separate from dependency readiness so the shell remains reachable and truthful during dependency failure.

## Validation performed

| Command/check | Result |
| --- | --- |
| Harness context routing | Passed |
| Intentional behavior-test red phase | Passed |
| Frozen backend sync, Ruff, Pyright, Pytest (5 tests) | Passed |
| Frozen frontend install, ESLint, Prettier, TypeScript, Vitest (3 tests), build | Passed |
| Smoke script syntax and static Compose structure | Passed |
| pnpm and Python dependency audits | Passed; no known vulnerabilities |
| `python tools/researchmap.py verify --scope all` | Passed; 17 tests |
| GitHub Actions on `8043698` | Passed; all 5 workflows green |

## Not run or incomplete

`docker compose config --quiet` and `bash tests/smoke/walking_skeleton.sh` were not run because Docker is unavailable in the implementation environment. The first acceptance criterion remains pending until a Docker-capable reviewer or CI runner confirms every container becomes healthy.

## Known risks and limitations

- The existing integration workflow starts only PostgreSQL and Neo4j after validating Compose, so it does not replace the full-stack smoke test.
- This slice intentionally contains no authentication, domain workflow, cloud deployment, or optional provider behavior.

## Human decisions required

- Run and review the full-stack smoke test.
- Approve the medium-risk implementation before merge.

## Task-state record

See `.agents/tasks/RM-010/state.toml` for durable status, evidence, risks, and next actions.

## Recommended next action

Run `bash tests/smoke/walking_skeleton.sh` on a Docker-capable workstation, inspect the browser shell and degraded Neo4j state, then complete human review before merge.
