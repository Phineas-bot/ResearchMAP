# Related work and lineage

These authenticated endpoints expose only institutional research visible to the
caller's active role:

- `GET /api/v1/research-works/{id}/related`
- `GET /api/v1/research-works/{id}/lineage`
- `GET /api/v1/graph/research-areas/{id}`

The source ResearchWork is authorized before graph or search retrieval. PostgreSQL
builds the permitted work-ID set and Neo4j traverses only that allowlist. The API then
rechecks every returned endpoint before resolving display metadata. A concealed source
or area returns the same `404` shape as a missing resource. Graph-provider failures use
the sanitized `graph_unavailable` reason and never expose Cypher, paths or content.

Every relationship includes:

- `relationship_type` and a specific `basis`;
- `kind`, either `RECORDED` or `ADVISORY`;
- source-record, projection and optional search-index provenance; and
- `VERIFIED` or `UNVERIFIED` validation state.

Only recorded, verified `EXTENDS` and `INSPIRED_BY` relationships are lineage.
Similarity and shared-keyword results remain advisory `RELATED_TO` suggestions and do
not update the authoritative relationship tables or Neo4j lineage.

Responses never include file URLs. Counts, snippets and navigation are produced only
from the authorized response set, so filtered works leave no observable topology or
dangling edges.
