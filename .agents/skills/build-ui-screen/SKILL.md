---
name: build-ui-screen
description: Use when adding or changing any ResearchMAP frontend screen, component or style. Builds from the approved Ledger UI system and stops for a design decision when the system does not cover the work.
---

# Build a UI screen

1. Read `docs/design/ui-system.md` and open the closest reference screen in `docs/design/screens/`. Note which parts of that image are not built yet.
2. List each part of the screen and the shared component or pattern it will use. A part with no match is a design gap: stop that part and follow "When the system has no answer" in the UI system. Do not invent a component, pattern, token or style.
3. Build with the components in `frontend/src/ui/` and tokens only. Feature stylesheets hold layout; they never add colours, font families, text sizes or radii.
4. Give every data view distinct loading, empty, error (with request reference) and success states, and state who can see each record.
5. Build forms with React Hook Form and Zod: `noValidate`, `shouldFocusError: false`, an `ErrorSummary`, and `applyServerErrors` for API validation errors.
6. Test the states and the key interactions, and add the screen to `frontend/src/a11y.test.tsx`.
7. Check the running screen at 1280px and 390px wide: it matches the reference screen, nothing scrolls sideways at 390px, and keyboard focus stays visible.
8. Attach screenshots at both widths to the pull request, and name any design gap you stopped on.

Finish with `verify-change`.
