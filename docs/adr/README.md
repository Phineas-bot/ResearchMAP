# Architecture Decision Records

ADRs capture durable architecture decisions. Historical decisions already approved in the V1 baseline are recorded as Accepted below. New ADRs begin as Proposed; only a human decision owner changes their decision status.

| ADR | Status | Decision |
| --- | --- | --- |
| [001](001-modular-monolith.md) | Accepted | FastAPI modular monolith |
| [002](002-postgresql-source-of-truth.md) | Accepted | PostgreSQL owns institutional state |
| [003](003-pgvector-semantic-retrieval.md) | Accepted | pgvector supports semantic retrieval |
| [004](004-neo4j-graph-projection.md) | Accepted | Neo4j is a rebuildable projection |
| [005](005-docker-compose-development.md) | Accepted | Docker Compose is the local service contract |
| [006](006-local-open-source-intelligence.md) | Accepted | Core intelligence runs without paid AI APIs |
| [007](007-domain-event-notifications.md) | Accepted | Notifications originate from domain events |
| [008](008-github-rest-integration.md) | Accepted | GitHub integration uses a server-side REST adapter |
| [009](009-human-validation-of-ai-output.md) | Accepted | Academic and extracted outputs remain human-gated |

Use [the template](template.md) for future decisions. Never renumber an existing ADR; supersede it with a new one.
