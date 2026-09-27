# Frontend agent instructions

Read the root `AGENTS.md`, UI/UX baseline, API contract, role rules, and the issue before editing this subtree.

Build every screen with the Ledger UI system in [`docs/design/ui-system.md`](../docs/design/ui-system.md): semantic tokens only (no raw colours, font families, text sizes or radii outside `src/design/tokens.css`), the shared components in `src/ui/`, and its eight design rules. When adding or changing a screen, component or style, follow the `build-ui-screen` procedure in `.agents/skills/build-ui-screen/SKILL.md`.

- Use React with TypeScript. Avoid `any`; keep public component and API types explicit.
- Use React Router for routes, TanStack Query for server state, React Hook Form with Zod for forms, and the Ledger components in `src/ui/` (built on Radix UI primitives) for consistent UI.
- Keep backend business policy and authorization out of the client. UI permission checks improve presentation but never replace server enforcement.
- Centralize the API client and problem-response handling. Do not scatter raw fetch logic or duplicate cache keys.
- Every data view has accessible loading, error, empty, stale, and success states. Mutations show progress and preserve actionable errors.
- Meet keyboard, focus, labeling, contrast, semantic HTML, and reduced-motion expectations. Interactive graph alternatives must expose useful non-visual information.
- Never render extracted documents or external metadata as trusted HTML.
- Test role-aware navigation, forms, failure states, accessibility behavior, and regressions. Use contract-generated or explicitly synchronized API types when available.
