# Backend agent instructions

Read the root `AGENTS.md`, relevant ADRs, API baseline, domain/data baseline, and the issue before editing this subtree.

- Use FastAPI, Pydantic, SQLAlchemy 2.x patterns, Alembic, and psycopg through the project-managed dependency set.
- Organize by domain module. Routes translate HTTP concerns; application services enforce use cases; repositories isolate persistence. Do not place business policy in route handlers or ORM model callbacks.
- Use explicit request, response, command, and persistence schemas. Never return ORM objects accidentally.
- Enforce authorization and visibility in services/repositories for every protected operation, including search, analytics, graph, document, and notification reads.
- Keep transactions at application-use-case boundaries. Publish projection/notification work from committed state using the approved event mechanism.
- Add forward migrations for schema changes. Include constraints and indexes intentionally; test upgrades against realistic existing data.
- Use structured logs with correlation identifiers. Never log secrets, tokens, passwords, document bodies, embeddings, or unnecessary personal data.
- Map domain failures to stable API problem codes; do not leak stack traces or database details.
- Unit-test domain policy and integration-test persistence, migrations, authorization, and adapters. Every bug fix needs a regression test.
- Keep Neo4j, model, file-storage, and GitHub details behind adapters.
