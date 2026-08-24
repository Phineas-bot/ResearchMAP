# Security threat surface

Security review is required for changes affecting:

- authentication, session/token handling, password reset, or role grants;
- resource authorization and department/project/document visibility;
- file upload, PDF/DOCX parsing, OCR, extracted content, or download paths;
- GitHub credentials, webhook/API metadata, or repository visibility;
- administrator and bulk-import operations;
- collaboration requests and notification recipients;
- semantic search, graph traversal, analytics aggregation, or cache keys that may leak restricted records;
- SQL, Cypher, template, command, path, or prompt injection surfaces;
- audit logs, personal data retention, backups, and deletion workflows;
- new dependencies or container images.

Minimum review includes abuse cases, least privilege, input/output validation, failure behavior, auditability, sensitive logging, and authorization tests. Security issues should include a regression test whenever safely reproducible.
