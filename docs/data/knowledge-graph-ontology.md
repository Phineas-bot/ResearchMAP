# Knowledge graph ontology

The graph projects permitted institutional entities such as ResearchWork, Researcher, ResearchArea, Technology, Department, ResearchOutput, Repository and approved PublicationRecord. Relationships include `CONTRIBUTED_TO`, `SUPERVISED`, `REVIEWED`, `USES`, `BELONGS_TO`, `EXTENDS`, `RELATED_TO`, `INSPIRED_BY`, `PRODUCED`, `PUBLISHED_AS` and `RECEIVED` as defined in the baseline.

Every projected node carries its PostgreSQL identifier and projection version. Relationship direction and meaning are stable contracts. Similarity-derived candidate edges identify method/model/version and remain distinguishable from human-validated lineage. Authorization is applied before traversal and graph rendering.

## RM-051 verified projection

PostgreSQL remains authoritative. V1 projects only these current, verified facts:

- `ResearchWork` nodes from canonical ResearchWork records;
- `Researcher` nodes for the lead researcher, active co-researchers, active supervisors and active examiners;
- `ResearchOutput` nodes for recorded outputs;
- `CONTRIBUTED_TO`, `SUPERVISED`, `REVIEWED` and `PRODUCED` relationships from the corresponding active PostgreSQL records.

Extracted metadata candidates, unverified structure, similarity suggestions and inferred taxonomies are not eligible. Nodes contain stable PostgreSQL IDs, `rm-051-v1` as the projection version, and only the categorical properties required for graph exploration. Relationships retain the authoritative source-record ID. Neo4j driver details remain inside the graph adapter.

## RM-052 authorized exploration

RM-052 extends the verified projection to `rm-052-v1` with governed `ResearchArea`
nodes and the `BELONGS_TO`, `RELATED_TO`, `EXTENDS` and `INSPIRED_BY`
relationships already defined by the baseline. Their authoritative records live in
PostgreSQL. Only rows in the `VERIFIED` validation state enter Neo4j; every edge
retains its basis, source type, source-record identifier and validation time.

Read APIs first derive the caller's visible ResearchWork IDs from authoritative
PostgreSQL access rules and pass that allowlist into the Neo4j traversal. Returned IDs
are checked against the same allowlist before PostgreSQL supplies display metadata.
Counts are calculated from that final authorized set. A hidden work therefore cannot
produce a node, edge, snippet, count, navigation target or dangling relationship.

Semantic related-work suggestions are computed only from already-authorized RM-050
search projections. They are labelled `ADVISORY` and `UNVERIFIED`, include search
configuration/index provenance, and are never persisted as lineage. Only verified
`EXTENDS` and `INSPIRED_BY` records appear in the lineage API.

Committed ResearchWork, team, workflow and output events queue a per-work background job. The job re-reads the complete PostgreSQL snapshot and uses its deterministic SHA-256 digest as the idempotency boundary. A Neo4j transaction removes that work's stale managed relationships, merges the current nodes and relationships, and removes stale managed outputs. Duplicate events and worker retries therefore converge on one graph shape.

`graph_projection_states` is the operator checkpoint. It records the desired and last projected digest, status (`QUEUED`, `PROCESSING`, `SYNCED` or `FAILED`), attempt count, correlation ID and a sanitized failure code. A failed or unavailable Neo4j never rolls back or changes the ResearchWork, team or output records. Logs and checkpoints do not contain credentials, Cypher, driver traces or research content.

## RM-096 technologies

The projection is now `rm-096-v1`. Verified technologies project as `Technology` nodes,
linked from their work by `USES`. Like `BELONGS_TO`, each `USES` edge keeps its basis,
source, validator and validation time. Only `VERIFIED` classifications are projected:
proposals and rejected entries never are.

**Where classifications come from:** researcher proposals (technologies are verified when proposed) and the assigned supervisor's research-area decisions, described
in [research classification](../api/research-classification.md).

**When the graph updates:** any decision that changes what is verified queues the work's
re-projection. Area exploration still traverses `BELONGS_TO` only.

**Upgrading to `rm-096-v1`:** the new version changes every work's digest, but existing
checkpoints would stay `SYNCED` until something re-queued their work. Migration
`20261022_0031` therefore queues the worker's one-time catch-up job
(`catch_up_graph_projection`, keyed by the projection version). The job queues every work
whose graph is out of date and skips works already current. No manual step is needed,
and Neo4j isn't touched until each work's normal projection job runs.

A future projection-version change should ship the same kind of migration.

## Operations and recovery

Run commands inside the API container so they use the configured private database connections:

```text
docker compose exec -T api python -m app.research_knowledge.graph_cli status
docker compose exec -T api python -m app.research_knowledge.graph_cli reconcile
docker compose exec -T api python -m app.research_knowledge.graph_cli rebuild --confirm-derived-rebuild
```

`status` reads PostgreSQL only. `reconcile` is read-only and reports missing, extra and divergent managed elements. `rebuild` reads a stable, ID-ordered PostgreSQL snapshot and replaces only nodes labeled `ResearchMAPProjection` in one Neo4j transaction. It then records synchronized checkpoints and audit records. The rebuild command refuses to run without confirmation. Production additionally requires the separately approved `--production-authorization RM-051-PRODUCTION-DERIVED-REBUILD`; supplying that flag documents execution intent but does not replace the required human Critical-risk approval and recovery plan.

Rollback disables the graph event/job wiring and operator writers while retaining PostgreSQL checkpoints and audit evidence. Managed Neo4j data may be discarded and rebuilt. Migrations `20261010_0019` and `20261011_0020` refuse production downgrade and refuse development/test downgrade while owned rows exist; source ResearchWorks, participation, assignments, outputs, governed classifications, verified relationships and their audit history are never removed by this rollback.
