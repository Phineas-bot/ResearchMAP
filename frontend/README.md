# Frontend

The ResearchMAP workspace: React with TypeScript, React Router for routes, TanStack Query for server state, and React Hook Form with Zod for forms. Screens are built with the Ledger UI system; see [`docs/design/ui-system.md`](../docs/design/ui-system.md) for tokens, components, design rules and accessibility requirements.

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

Institution branding (name, logo and accent colour) is set at build time with `VITE_INSTITUTION_NAME`, `VITE_INSTITUTION_LOGO_URL` and `VITE_INSTITUTION_ACCENT`, which the Docker image accepts as build arguments.
