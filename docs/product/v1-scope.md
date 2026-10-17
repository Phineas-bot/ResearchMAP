# V1 scope

The approved BSc implementation demonstrates an institutional platform that supports BSc projects, Master's theses and faculty research. A controlled pilot may begin with one department and an authorized or synthetic historical collection.

## Included

- Authentication and resource-aware access for researchers, supervisors (who also examine since RM-100), coordinators, faculty/research administrators and public users.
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
- University-email sign-in with an emailed code, self-service password reset, and account, role, organization, taxonomy and spreadsheet-import management in the interface.
- Semesters, with dashboards and queues separated by research type and semester.
- Hybrid keyword and semantic search, classification by research areas (verified by the assigned supervisor) and technologies, and multilingual paraphrase similarity with confirmation.
- PDF-only submissions viewed in the browser, and compliance checks with length, count and tolerant heading rules, including the IT faculty's standards.
- A public homepage of published research, a public footer, an in-app user guide, a privacy notice and terms of use.
- User-directed AI agents over MCP, and optional published-literature search from OpenAlex for a proposal's owner.

### Added to V1 since 5 October 2026

The owner added these outcomes after the original baseline. Each one shipped with its tests and acceptance criteria:

| Outcome | Issues |
| --- | --- |
| University-email sign-in; account management in the interface | RM-094 (#94) |
| Organization, taxonomies and spreadsheet imports without specialists | RM-095 (#95) |
| Genuinely hybrid search; new research is classified | RM-096 (#96) |
| A public homepage of published research | RM-097 (#97), refreshed in RM-114 (#127) |
| User-directed AI agents over MCP | RM-098 (#98), ADR-016 |
| Temporary cloud AI (Gemini) for demonstrations only | RM-099 (#104), ADR-017 |
| Supervisors also examine: one role replaces Supervisor and Reviewer/Examiner | RM-100 (#105) |
| Technologies need no approval; research areas are verified by the assigned supervisor | RM-101 (#106) |
| Audit restricted to institution administrators, searched by action, role and name | RM-102 (#107), delivered in RM-112 (#121) |
| PDF-only submissions and imports, opened in the browser | RM-103 (#108), delivered in RM-111 (#120) |
| Self-service password reset from an emailed link | RM-104 (#109), delivered in RM-112 (#121) |
| Semesters; dashboards by research type and semester | RM-105 (#110), delivered in RM-113 (#122) |
| Paraphrase-aware similarity with multilingual models and confirmation | RM-106 (#111), ADR-018 |
| Length, count and tolerant-heading compliance rules; the IT faculty's standards | RM-107 (#112), RM-108 (#113), delivered in RM-111 (#120) |
| Dark mode; no service-status card on dashboards | RM-109 (#114), RM-110 (#115), delivered in RM-113 (#122) |
| Published literature for proposals from OpenAlex | RM-115 (#128), ADR-019 |
| Public footer, user guide, privacy notice and terms of use | RM-116 (#130) |

## Explicit boundaries

- No automatic proposal rejection, academic approval, grading or misconduct decision.
- No autonomous supervisor assignment.
- No paid AI service as a core dependency. Every AI feature and OpenAlex are optional and off by default. Cloud AI is approved for demonstration data only (ADR-017); using it in production needs a new owner decision.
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
