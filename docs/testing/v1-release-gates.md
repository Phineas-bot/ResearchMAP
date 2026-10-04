# V1 security, accessibility and resilience gates

Issue: RM-092 / GitHub issue #43
Evidence date: 2026-10-03

These checks are deterministic release-regression gates for the seeded local Compose
profile. Their thresholds are not production capacity or availability SLOs.

## Reproduce the contracts

From the repository root:

```text
python -m unittest tests.security.test_release_security tests.accessibility.test_accessibility_release tests.performance.test_bounded_load tests.resilience.test_resilience_release
```

The suite validates the full authorization matrix and evidence links, every required
restricted-data surface, six accessibility journeys, approved load thresholds,
outage contracts, cleanup finalizers and provider failure-test references.

## Automated release path

Repository governance runs the four deterministic contract modules on every pull
request and push to `main`. A security-matrix change also triggers the complete
backend suite that owns its production API evidence. The service-integration workflow
watches all four release-gate directories and, after the walking-skeleton smoke test,
starts a fresh seeded Compose stack and runs both the bounded-load and controlled
outage probes. Its unconditional cleanup step removes the disposable stack and
volumes even when a probe fails.

## Accessibility gate

The journey manifest covers sign-in, the role-aware workspace, submission,
academic review, institutional discovery and the anonymous public portal. Every
journey must link to production component/CSS evidence for semantics, keyboard use,
focus and responsive behavior and to a serious/critical axe case. The frontend suite
also checks WCAG contrast token pairs, reduced motion, skip links, focus summaries,
phone navigation and the structured non-visual graph alternative.

Recorded result:

- ESLint, Prettier and TypeScript: passed.
- Vitest: 30 files and 286 tests passed, including the full axe suite. One unchanged
  compliance test timed out on the first parallel run; it passed alone and the full
  suite then passed on rerun.
- Production frontend build: passed.
- Live browser spot check: sign-in exposed labelled email/password controls and a
  level-one heading; the first Tab focused the email field. The public portal exposed
  its navigation, search form, visibility statement, empty state and skip link; the
  first Tab focused the skip link.

## Bounded-load gate

Configuration: [`tests/performance/thresholds.json`](../../tests/performance/thresholds.json)

```text
python -m tests.performance.bounded_load --base-url http://127.0.0.1:8000 --output <temporary-report.json>
```

The probe performs one warm-up per target, then 200 mixed readiness, authenticated
workspace, authorized search and public-projection reads with 10 concurrent clients.
It requires zero unexpected responses, zero 5xx responses, p95 at or below 1000 ms
and every measured request below 3000 ms. The report records a safely quoted replay
command and never records credentials. It refuses an output that aliases its
configuration, including equivalent symlink or hard-link paths.

Recorded result on the seeded Compose stack:

- 200/200 expected responses; zero 5xx.
- median 91.706 ms; p95 152.835 ms; maximum 226.867 ms.

## Resilience gate

Configuration: [`tests/resilience/scenarios.json`](../../tests/resilience/scenarios.json)

```text
python -m tests.resilience.compose_outages --base-url http://127.0.0.1:8000 --output <temporary-report.json>
```

The live probe stops only the named, rebuildable/optional services and always restarts
them in a `finally` block. During each outage it exercises health, authenticated
workspace, authorized search and public reads five times each. Provider timeout,
circuit-breaker, redaction, scanner and parser retry behavior remains covered by
deterministic adapter tests.

Recorded results:

- Neo4j outage: readiness became unavailable in 3.056 seconds, all 20 core reads
  returned 200, and readiness recovered in 8.558 seconds.
- Parser plus scanner outage: all 20 core reads returned 200; readiness remained
  truthful for its declared dependencies and was ready 0.038 seconds after restart.
- Every observed core request completed below 50 ms, against the 2000 ms bound.

## Broad regression evidence

- Backend: 461 passed, 1 expected skip, 0 failed. The skipped test inspects the
  repository-level Compose file, which is intentionally outside the backend-only test
  image; the dedicated security contract inspects that file from the repository root.
- Dependency audits: frontend and frozen backend-plus-intelligence sets reported no
  known vulnerabilities.
- `python tools/harness.py verify --scope all`: run as the final repository gate; its
  result must be recorded in the pull request.
