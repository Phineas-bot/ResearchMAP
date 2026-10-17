# Demonstration data and V1 journeys (RM-093)

The demonstration seed fills a clean stack with **ICT University**, its **Faculty of ICT** and **Faculty of BMS (Business Management and Sustainability)**, and fictional people and research. The university's name is used with its agreement (owner decision on #44, 2026-10-16). Every person, proposal, thesis and publication is invented, and every address ends in the reserved `ictuniversity.test` domain, so no email can reach anyone. The generated documents say "Demonstration data" on their first page.

The journeys then prove the four V1 outcomes over real HTTP on the same stack.

## Seed a clean stack

From the repository root, with Python 3.12 or later and no extra packages:

```bash
docker compose up -d --build --wait
docker compose exec -T api alembic upgrade head
RESEARCHMAP_DEMO_PASSWORD='<a password for every account>' \
  python -m tests.e2e.seed_institution --api http://localhost:8000 --report seed.json
```

It takes about 5 minutes and prints every account at the end. All accounts share the password you set. Without `RESEARCHMAP_DEMO_PASSWORD`, a stack on this machine uses `researchmap-demo-only`; any other address is refused, so a reachable demonstration always has a password you chose.

The seed refuses to run when:

- the stack's `RESEARCHMAP_ENV` is not `development` or `test`;
- the stack already has a system administrator, so it never mixes with real data;
- `--api` is not the stack that `--compose` checked, for example a remote URL or a port-forward while Compose reaches a local stack;
- no password is set for a stack that is not on this machine.

The checks run in the stack that `--compose` reaches (`docker compose` by default), so point both at the same stack. The first administrator comes from the supported `bootstrap-admin` command there, with a fresh one-time password. Before writing anything, the seed must sign in with that password through `--api`. Only the database that was just checked knows it, so any other target refuses and the seed stops having written nothing through the API. Everything else goes through the public API as the role a person would use, so every validation, authorization and audit rule applies. The seed never writes SQL. To seed again, start from an empty stack (`docker compose down --volumes`, then the commands above).

The content is fixed, so every run creates the same institution. Only dates follow the calendar: semesters cover the academic year containing today and the next one, September to August.

## What it contains

**People (28 accounts)**

| Role | Accounts |
| --- | --- |
| System administrator | `admin@ictuniversity.test` |
| Research administrator | `research.admin@ictuniversity.test` |
| Faculty administrator / Dean | `dean.ict@…`, `dean.bms@…` |
| Department coordinator | `coordinator.se@…`, `coordinator.ns@…`, `coordinator.bm@…`, `coordinator.sd@…` |
| Researchers (BSc, Master's, faculty) | `<dept>.bsc@…`, `<dept>.masters@…`, `<dept>.faculty@…` |
| Supervisors, who also examine | `<dept>.supervisor1@…`, `<dept>.supervisor2@…` |

`<dept>` is `se` (Software Engineering) or `ns` (Networks and Security) in the Faculty of ICT, and `bm` (Business Management) or `sd` (Sustainable Development) in the Faculty of BMS.

**Research (38 works).** Each department has one work at every stage:

1. a draft proposal;
2. a proposal awaiting the coordinator;
3. a proposal returned for revision;
4. a Master's dissertation in examiner review;
5. a BSc draft with corrections requested;
6. a completed BSc project, published with its full text;
7. a completed faculty research output, published;
8. a completed BSc project, published, then archived.

Each department also shows one more publication outcome: an embargoed dataset (SE), a rejected request (NS), a withdrawn record (BM) and a request awaiting the Dean (SD). Software Engineering and Business Management each have three past works from a historical import. The public portal shows 12 published works. Research areas and technologies are verified as people would verify them; a few French titles exercise the multilingual search.

## Run the journeys

On a seeded stack, with the same password:

```bash
RESEARCHMAP_DEMO_PASSWORD='<the same password>' \
  python -m tests.e2e.journeys --api http://localhost:8000 --report journeys.json
```

| Journey | What it proves |
| --- | --- |
| Proposal to ResearchWork | A draft stays private, the coordinator returns it, the revision keeps the first version readable, and approval creates exactly one ResearchWork, even when retried. |
| Submission, correction and review | Corrections create a new version and leave the first one byte for byte unchanged; the supervisor-examiner and the Dean's final approval complete the work; another department and faculty cannot open it. |
| Authorized discovery and coverage | The owner, coordinator and Dean find the work in search and in the coverage drill-down; another department's coordinator, another faculty's Dean and the public do not; researchers cannot open coverage. |
| Governed public publication | A pending request is not public; an approved one is, with its exact file; rejected and embargoed records are not; a withdrawal removes the page, file and search result at once. |

Each run tags its work with a fresh identifier, so the journeys can run again on the same stack. A failure stops the journeys that build on it and names what went wrong. Two behaviours are covered by their own tests, not here: embargo release over time (it needs the clock to move) and email-code sign-in.

CI runs the seed and the journeys on a clean stack in the `journeys` job of `.github/workflows/integration.yml`, and prints both JSON reports in the job log for the release evidence.

## Running a second stack beside another

`compose.yaml` names its **project** `researchmap`, so any `docker compose` command without `-p` acts on that stack, including `down --volumes`. Give every other stack its own project name with `-p`. Each project then gets its own network (`<project>_researchmap`, since RM093-F001), so its services never reach another project's database. Also give it its own host ports: `API_PORT`, `FRONTEND_PORT`, `MAILPIT_UI_PORT`, `POSTGRES_PORT`, `NEO4J_HTTP_PORT` and `NEO4J_BOLT_PORT`.

```bash
API_PORT=8100 FRONTEND_PORT=3500 MAILPIT_UI_PORT=8125 POSTGRES_PORT=5532 \
NEO4J_HTTP_PORT=7574 NEO4J_BOLT_PORT=7787 docker compose -p researchmap-e2e up -d --build --wait
```

Pass the same command to the seed with `--compose "docker compose -p researchmap-e2e"`. The smoke test (`tests/smoke/walking_skeleton.sh`) uses its own project, `researchmap-smoke` (or `SMOKE_PROJECT`). It refuses `researchmap`, or any project that already has containers, because it deletes its project's volumes when it ends.
