# Controlled publication (RM-070)

An internal `ResearchOutput` never becomes public by itself. RM-070 records a governed request and faculty decision, then creates an allowlisted `PublicationRecord` projection only after approval. PostgreSQL is authoritative. Anonymous browsing and file delivery are in [public research](public-research.md) (RM-071).

## Lifecycle and authority

- An active lead researcher or co-researcher, acting as a researcher, may request publication for an output of a `completed` or `archived` ResearchWork.
- A Faculty Administrator/Dean acting in the owning faculty may approve or reject. Department, research-administration and system-administration roles have no decision authority.
- The request freezes the selected metadata fields, optional public summary, rights basis, exact file intent, eligibility evidence and embargo. Only `TITLE`, `PUBLIC_SUMMARY`, `RESEARCH_TYPE`, `OUTPUT_TYPE`, `FACULTY` and `DEPARTMENT` are accepted.
- Full-text intent must identify one clean, immutable `SubmissionVersion` belonging to the same ResearchWork. The request stores its exact storage identity and SHA-256 provenance.
- Approval atomically records one immutable decision, exactly one `PublicationRecord`, an audit entry and an identifier-only outbox event. Rejection records no public projection.
- Requests, decisions and publication records cannot be updated or deleted. Withdrawal and embargo release (RM-071) are appended facts; correction still requires a follow-up governed workflow. No historical record is silently rewritten.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `POST /api/v1/research-outputs/{id}/publication-requests` | Create the frozen request with `metadata_fields`, `public_summary`, `rights_basis`, `full_text_permission`, `source_submission_version_id`, `embargo` and, optionally, ordered `author_user_ids` and `research_area_ids` (RM-071). Requires `Idempotency-Key` and `X-CSRF-Token`; returns `201`, or `200` for an exact retry. |
| `GET /api/v1/research-outputs/{id}/publication-options` | The authors and verified research areas the requester may select (RM-071). Same access as creating a request. |
| `GET /api/v1/research-outputs/{id}/publication-requests` | The current researcher's requests for an output. Faculty reviewers use the scoped review queue. |
| `GET /api/v1/publication-requests?state=PENDING\|DECIDED&research_type=&semester=` | Faculty-scoped review queue, optionally for one research type and the semester of the work (RM-105). |
| `GET /api/v1/publication-requests/{id}` | Frozen request, terminal decision and projection provenance, when visible. |
| `POST /api/v1/publication-requests/{id}/decisions` | Record `APPROVED` or `REJECTED` with a 102,000-character rationale. Requires `Idempotency-Key` and `X-CSRF-Token`; returns `201`, or `200` for an exact retry or the identical terminal decision. |
| `POST /api/v1/publication-records/{id}/withdrawals` | Withdraw an approved record with a `rationale` of 10 to 2,000 characters (RM-071). Requires `Idempotency-Key` and `X-CSRF-Token`; returns `201`, or `200` for an exact retry or the identical withdrawal. |

Embargo scope is `NONE`, `FULL_TEXT` or `ALL_CONTENT`. An embargo requires a future UTC time; `FULL_TEXT` requires full-text permission. An audited release, recorded by the worker, lifts it: see [public research](public-research.md#embargo-release).

The `publication_record` in request and decision responses also carries `authors`, `research_areas`, `embargo_released_at` and `withdrawal` (RM-071).

## Authors and research areas (RM-071)

The request may name public authors and research areas, in display order. They are validated in the same transaction and frozen with the request, so the Dean approves exactly what will be shown:

- **Authors:** at most 50, each once, chosen from the work's lead researcher and active co-researchers. Supervisors and examiners are not authors of the work. Each author's display name is copied at request time; contact details and account identifiers are never copied.
- **Research areas:** at most 20, each once, chosen from active areas a person has verified for this work. Unverified, rejected, AI and similarity suggestions cannot be selected.

Approval copies only the display values into the projection. A later change to the team or to area verification does not change a request or record. Both lists are optional, and requests made before RM-071 have neither; their request digests are unchanged.

## Withdrawal (RM-071)

A Faculty Administrator/Dean acting in the record's faculty may withdraw an approved record. Other roles, including the requester, get `404`. Withdrawal appends one immutable `publication_withdrawals` row (unique per record), the audit action `publication.withdrawn` on the record, and the identifier-only event `PUBLICATION_WITHDRAWN`. The rationale stays internal: it is never in events or public responses.

Public search, the public page and the file stop at once (see [public research](public-research.md)), and a withdrawn record is never released by a later embargo sweep. The record, its request, decision and withdrawal remain visible to the requester and the faculty reviewers. Withdrawal is final in V1: the output keeps its record, so `409 output_already_published` still applies to a new request. Republishing would need the follow-up correction workflow.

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
| `409 publication_already_withdrawn` | The record was already withdrawn with a different rationale. |
| `409 idempotency_key_reused` | The key was used with different request, decision or withdrawal input. |
| `422 publication_request_invalid` | Metadata, rights, file intent, embargo, author or research-area evidence is invalid. Field errors are safe and contain no document content or filesystem details. |
| `422 publication_withdrawal_invalid` | The withdrawal rationale is missing or out of range. |

Outbox payloads carry only request, decision and record identifiers, outcome, actor role, timestamps and correlation data. They never carry rights text, titles, summaries, filenames, paths or extracted content.

## Rollback

Production rollback disables publication writers and the reviewer UI while preserving requests, decisions, PublicationRecords, audit history and events. The migration refuses to drop non-empty publication tables and refuses all production downgrades. Schema removal is limited to an empty development or test database; destructive production removal requires separate Critical-risk approval and a tested recovery plan.
