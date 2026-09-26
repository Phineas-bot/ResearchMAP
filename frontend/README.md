# Frontend

The React shell polls `GET /api/v1/system/readiness` through a centralized API client and shows loading, ready, degraded, and unreachable states. React Router owns browser routing and TanStack Query owns server state.

Run frontend checks from this directory:

```bash
corepack enable
pnpm install --frozen-lockfile
pnpm lint
pnpm format:check
pnpm typecheck
pnpm test --run
pnpm build
```
