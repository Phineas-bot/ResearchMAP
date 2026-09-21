# V1 scope

The approved BSc implementation demonstrates an institutional platform that supports BSc projects, Master's theses and faculty research. A controlled pilot may begin with one department and an authorized or synthetic historical collection.

## Included

- Authentication and resource-aware access for researchers, supervisors, reviewers, coordinators, faculty/research administrators and public users.
- `ResearchProposal`, `ResearchWork`, participants, supervision and simple versioned workflow templates.
- `ResearchOutput`, governed `Submission` and immutable `SubmissionVersion` records.
- Automatic metadata extraction with provenance and human validation.
- Versioned standards, deterministic compliance checks and human academic review.
- Internal institutional similarity evidence; optional external integrity providers.
- Hybrid semantic discovery with PostgreSQL/pgvector and mandatory Neo4j projection.
- Research lineage, Coverage Explorer, recognition and collaboration requests.
- Publication approval, embargo and a public portal backed only by `PublicationRecord` projections.
- Provider-independent AI assistance and optional Crossref/ORCID integrations.
- GitHub metadata for software outputs, role-aware in-app notifications and audit history.
- Docker Compose development environment and testable import/reset/rebuild workflows.

## Explicit boundaries

- No automatic proposal rejection, academic approval, grading or misconduct decision.
- No autonomous supervisor assignment.
- No paid AI service as a core dependency.
- No claim that semantic similarity or AI-risk proves plagiarism, duplication, quality or novelty.
- No multi-university or enterprise-scale rollout requirement for the BSc V1.
- No Neo4j-owned institutional records.
- No public traversal of internal submissions, reviews or integrity evidence.
- No full journal platform, DOI service, universal web crawler, generic BPM designer, real-time editor or microservice requirement.
- No product feature is considered delivered until its tests and acceptance criteria pass.

Detailed requirements and priorities remain in the product specification and implementation backlog under `docs/baseline/`.
The approved workflow authority, demonstration standard, publication allowlist,
provider-egress, retention and historical-import decisions are defined in
[V1 implementation policies](v1-implementation-policies.md).
