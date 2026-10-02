# Controlled publication (RM-070)

An internal `ResearchOutput` never becomes public by itself. RM-070 records a governed request and faculty decision, then creates an allowlisted `PublicationRecord` projection only after approval. PostgreSQL is authoritative. Public browsing and file delivery belong to RM-071 and are not exposed by these endpoints.

## Lifecycle and authority

- An active lead researcher or co-researcher, acting as a researcher, may request publication for an output of a `completed` or `archived` ResearchWork.
- A Faculty Administrator/Dean acting in the owning faculty may approve or reject. Department, research-administration and system-administration roles have no decision authority.
- The request freezes the selected metadata fields, optional public summary, rights basis, exact file intent, eligibility evidence and embargo. Only `TITLE`, `PUBLIC_SUMMARY`, `RESEARCH_TYPE`, `OUTPUT_TYPE`, `FACULTY` and `DEPARTMENT` are accepted.
- Full-text intent must identify one clean, immutable `SubmissionVersion` belonging to the same ResearchWork. The request stores its exact storage identity and SHA-256 provenance.
- Approval atomically records one immutable decision, exactly one `PublicationRecord`, an audit entry and an identifier-only outbox event. Rejection records no public projection.
- Requests, decisions and publication records cannot be updated or deleted. A later correction, withdrawal or embargo release requires the follow-up governed workflow; no historical record is silently rewritten.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `POST /api/v1/research-outputs/{id}/publication-requests` | Create the frozen request with `metadata_fields`, `public_summary`, `rights_basis`, `full_text_permission`, `source_submission_version_id` and `embargo`. Requires `Idempotency-Key` and `X-CSRF-Token`; returns `201`, or `200` for an exact retry. |
| `GET /api/v1/research-outputs/{id}/publication-requests` | The current researcher's requests for an output. Faculty reviewers use the scoped review queue. |
| `GET /api/v1/publication-requests?state=PENDING\|DECIDED` | Faculty-scoped review queue. |
| `GET /api/v1/publication-requests/{id}` | Frozen request, terminal decision and projection provenance, when visible. |
| `POST /api/v1/publication-requests/{id}/decisions` | Record `APPROVED` or `REJECTED` with a 102,000-character rationale. Requires `Idempotency-Key` and `X-CSRF-Token`; returns `201`, or `200` for an exact retry or the identical terminal decision. |

Embargo scope is `NONE`, `FULL_TEXT` or `ALL_CONTENT`. An embargo requires a future UTC time; `FULL_TEXT` requires full-text permission. RM-070 records the policy evidence but does not implement public release or scheduled lifting.

## Visibility and failures

Hidden resources return `404` so cross-scope existence is not disclosed. The reviewer queue is restricted to the active Faculty Administrator/Dean's faculty. Requesters see only their own requests; the exact output and version visibility checks are reapplied before reads and writes.

| Response | When |
| --- | --- |
| `403 publication_request_not_permitted` | A visible-work viewer is not an active lead or co-researcher acting as researcher. |
| `403 publication_review_not_permitted` | The active role cannot open the faculty review queue. |
| `404 not_found` | The output, request or exact source version is missing, hidden or outside the active faculty. |
| `409 publication_not_eligible` | The ResearchWork is not completed or archived. |
| `409 publication_request_pending` | The output already has a pending request. |
| `409 output_already_published` | The output already has a PublicationRecord. |
| `409 publication_already_decided` | A different terminal decision already exists. |
| `409 idempotency_key_reused` | The key was used with different request or decision input. |
| `422 publication_request_invalid` | Metadata, rights, file intent or embargo evidence is invalid. Field errors are safe and contain no document content or filesystem details. |

Outbox payloads carry only request, decision and record identifiers, outcome, actor role, timestamps and correlation data. They never carry rights text, titles, summaries, filenames, paths or extracted content.

## Rollback

Production rollback disables publication writers and the reviewer UI while preserving requests, decisions, PublicationRecords, audit history and events. The migration refuses to drop non-empty publication tables and refuses all production downgrades. Schema removal is limited to an empty development or test database; destructive production removal requires separate Critical-risk approval and a tested recovery plan.
