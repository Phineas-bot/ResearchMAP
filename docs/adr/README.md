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
| [010](010-research-work-central-aggregate.md) | Accepted | ResearchWork is the central institutional aggregate |
| [011](011-immutable-submission-versions.md) | Accepted | Governed submission versions are immutable |
| [012](012-controlled-publication-projection.md) | Accepted | Public access uses approved PublicationRecords only |
| [013](013-provider-independent-integration-gateways.md) | Accepted | External services use replaceable adapters and gateways |
| [014](014-imported-research-works.md) | Accepted | Imported ResearchWorks carry an import origin instead of a proposal |
| [015](015-university-email-sign-in.md) | Accepted | University-email sign-in with an emailed personal code, upgradeable to SSO |
| [016](016-user-directed-agent-access.md) | Accepted | User-directed AI agents work through MCP, and people confirm every decision |
| [017](017-temporary-cloud-ai-for-demonstrations.md) | Accepted | A temporary cloud AI provider (Gemini) for demonstrations |
| [018](018-multilingual-paraphrase-similarity.md) | Accepted | BGE-M3 everywhere, and paraphrase similarity confirmed by a reranker and entailment |
| [019](019-openalex-published-literature.md) | Accepted | OpenAlex finds published literature for a proposal, from its title and keywords on the owner's request |
| [020](020-answers-grounded-in-passages.md) | Accepted | Questions are answered only from retrieved passages, with citations: the help assistant and examiner thesis questions |

Use [the template](template.md) for future decisions. Never renumber an existing ADR; supersede it with a new one.
