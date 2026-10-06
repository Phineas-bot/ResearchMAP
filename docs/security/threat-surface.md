# Security threat surface

Security review is required for changes affecting:

- authentication, session/token handling, password reset, or role grants;
- resource authorization and faculty/department/ResearchWork/SubmissionVersion visibility;
- file upload, PDF/DOCX parsing, OCR, extracted content, or download paths;
- GitHub credentials, webhook/API metadata, or repository visibility;
- administrator and bulk-import operations;
- academic reviews, standards, integrity evidence and workflow transitions;
- publication approval, embargo, withdrawal and public projection;
- collaboration requests and notification recipients;
- semantic search, graph traversal, analytics aggregation, or cache keys that may leak restricted records;
- external AI/integrity providers, document egress policy and provider credentials;
- user-directed agent access: MCP tools, OAuth clients and tokens, consent, and decisions agents prepare (ADR-016);
- SQL, Cypher, template, command, path or prompt injection surfaces;
- audit logs, personal data retention, backups, and deletion workflows;
- new dependencies or container images.

Minimum review includes abuse cases, least privilege, input/output validation, failure behavior, auditability, sensitive logging, and authorization tests. Security issues should include a regression test whenever safely reproducible.

Provider egress, public-field exposure, retention, exceptional removal and
historical-import controls must satisfy the approved
[V1 implementation policies](../product/v1-implementation-policies.md).
