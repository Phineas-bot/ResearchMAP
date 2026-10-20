# Changelog

All notable changes to ResearchMAP are recorded here. Versions follow [Semantic Versioning](https://semver.org/).

## 1.1.0

Answers grounded in the user guide and in the thesis under review, and a public demonstration server. Evidence and accepted exceptions: [docs/release/v1.1.0-evidence.md](docs/release/v1.1.0-evidence.md).

### Help and guidance

- The user guide for every role is one Markdown source, served at `/docs` (RM-118, part 1).
- A help assistant answers questions about using ResearchMAP from the guide only, with links to the sections it used; otherwise it says the guide does not cover the question. Signed-in users, 20 questions an hour (RM-118, ADR-020).

### Review

- Ask this thesis: the assigned supervisor or examiner asks questions about the version under review, and answers cite the passages and pages they came from. Unanswerable questions are reported as not found. Requests for a verdict are declined by a deterministic rule before any model call, and an answer that judges the work is declined whatever the model returns (RM-119, ADR-020; RM119-F001, #145).
- Recorded evaluation `thesis-questions-v1`: the answer page is retrieved for 20 of 20 questions, and 39 of 39 answer statements cite a passage.

### Deployment

- A demonstration server on one Azure virtual machine behind Caddy with automatic HTTPS, with a health check that proves HTTPS end to end and an update procedure that migrates before the new release starts (RM-117).

### Fixes

- Help questions may wait up to 300 seconds for a slow AI provider instead of failing at the proxy's 60-second default.
- The guide version and evaluation dataset digests no longer depend on line endings, so they match on Windows and Linux.

## 1.0.0

The first release: ResearchMAP V1, as scoped in [docs/product/v1-scope.md](docs/product/v1-scope.md). Its evidence, known limitations and sign-off are in [docs/release/v1.0.0-evidence.md](docs/release/v1.0.0-evidence.md) and [docs/release/v1-release-checklist.md](docs/release/v1-release-checklist.md).

### Accounts and access

- Institutional sign-in with resource-aware roles: researchers, supervisors (who also examine), department coordinators, faculty administrators (Deans), research administrators and system administrators. Hidden resources answer as if missing (RM-013, RM-100).
- University-email sign-in with an emailed code, and account and role management in the interface (RM-094).
- Self-service password reset from an emailed link (RM-104).
- Users can connect their own AI agents over MCP, with OAuth, consent and confirmation of every decision (RM-098, ADR-016). Off by default.

### From proposal to governed research

- Researchers draft and version proposals. Coordinators review them, with explainable related-work evidence. Approval creates exactly one `ResearchWork` (RM-020 to RM-023).
- Works follow versioned workflow templates for BSc projects, Master's theses and faculty research, with team views and actionable queues (RM-024, RM-025).
- Semesters, with dashboards and queues by research type and semester (RM-105).

### Outputs, submissions and review

- Outputs and governed submission requirements. Immutable, virus-scanned `SubmissionVersion` records, processed into traceable text (RM-030 to RM-032).
- PDF-only submissions and imports, opened in the browser under the download safeguards (RM-103).
- Metadata extraction with human validation (RM-033).
- Versioned standards with deterministic compliance checks, including length, count and tolerant-heading rules and the IT faculty's standards (RM-040, RM-107, RM-108).
- Review with separate evidence panels; similarity is explainable and human-controlled (RM-041, RM-042).
- Multilingual, paraphrase-aware similarity with confirmation (RM-106, ADR-018).

### Discovery and institutional insight

- Authorized hybrid keyword and semantic search; new research is classified (RM-050, RM-096).
- A Neo4j knowledge graph rebuilt from PostgreSQL; related work and lineage (RM-051, RM-052).
- Coverage Explorer, recognition and collaboration requests, and GitHub metadata for software outputs (RM-060 to RM-062).
- Research areas are verified by the assigned supervisor; technologies need no approval (RM-101).
- Published literature for a proposal's owner from OpenAlex. Only the title and keywords are sent (RM-115, ADR-019). Off by default.

### Publication

- Governed publication requests, Dean decisions, embargo and withdrawal. The public portal and homepage read only approved `PublicationRecord` projections (RM-070, RM-071, RM-097, RM-114).
- A public footer, an in-app user guide, a privacy notice and terms of use (RM-116).

### Notifications, audit and AI

- Role-aware notifications and append-only audit history. Audit is searched by institution administrators only (RM-072, RM-102).
- A provider-independent AI Gateway. Evidence-linked, advisory AI assistance that cites its sources (RM-080, RM-081). Off by default.
- Cloud AI (Google Gemini) for demonstrations only (RM-099, ADR-017).

### Interface

- The Ledger design system, dark mode, institution branding and a public homepage with a photo slideshow (RM-026, RM-109, RM-110, RM-113, RM-114).

### Operations and release

- Docker Compose deployment. Historical pilot import from a spreadsheet or manifest (RM-082, RM-095).
- Backup, restore, projection rebuild and reconciliation, proven by recorded drills (RM-091).
- Reproducible evaluation of the intelligence claims, and release gates for security, visibility, accessibility and resilience (RM-090, RM-092).
- A deterministic demonstration institution, four automated V1 journeys, an operator guide and these release notes (RM-093).

### Fixed during the release

- Backups now stop the similarity workers, so a backup can no longer disagree with its own manifest (#134).
