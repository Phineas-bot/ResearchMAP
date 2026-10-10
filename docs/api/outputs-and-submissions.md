# Research outputs, submissions and versions (RM-030, RM-031)

`documents_submissions` owns what a ResearchWork must deliver, the immutable file versions delivered for it, and what the work produces. It reads ResearchWorks and their workflows only through `research_lifecycle.public`, and it uses their visibility rules unchanged ([research-works.md](research-works.md)). The endpoint baseline is `../baseline/03-rest-api-contract.md` §7 and §8. All failures use the error envelope described in `api-contract.md`. The decisions were approved on issues #22 (requirements and outputs) and #23 (versions).

## Submission requirements

A workflow-template version defines what must be delivered and at which stage. The definitions are immutable (a PostgreSQL trigger), pinned to the template version, and stored apart from the immutable template rows.

| Template | Stage | Requirement | Label | Reopened by corrections from |
| --- | --- | --- | --- | --- |
| BSc project v1 | Draft submission | `DRAFT_REPORT` | Draft report | Supervisor review |
| | Final submission | `FINAL_REPORT` | Final report | Final review |
| Master's thesis v1 | Dissertation submission | `MASTER_THESIS` | Master's thesis | Examiner review, Final approval |
| Faculty research v1 | Output submission | `RESEARCH_OUTPUT` | Research output | Faculty review |

- **Creation:**
  - Each ResearchWork gets one submission per requirement of its pinned template. The worker creates them when it handles `RESEARCH_WORK_CREATED`, and migration `20261001_0010` created them for existing works.
  - A unique constraint on `(research_work_id, requirement_definition_id)` keeps worker retries and races to one row.
  - A failed handler is retried with backoff, and the error type is recorded on the outbox row.
- **States:** derived when read, never stored.
  - `UPCOMING`: the workflow has not reached the stage.
  - `MISSING`: the workflow is at the stage, and no clean version has been uploaded in this round.
  - `READY`: the requirement is open and a version uploaded in this round passed its malware scan.
  - `SUBMITTED`: the workflow's submission transition left the stage, binding the exact version submitted. Work submitted before RM-031 has no bound version (`submitted_version_id: null`), and the interface says "no file attached".
  - `CORRECTIONS_REQUESTED`: the step that led to the current stage was a correction request from a review stage mapped to this requirement. It is not simply the latest submission.
- **Open requirements and rounds:** a requirement is open while it is `MISSING`, `READY` or `CORRECTIONS_REQUESTED`. Its round began when the workflow entered the current stage; only versions uploaded since then can be submitted in it.
- **Next deliverable:** the first open requirement has `is_next: true`.

## Submission versions (RM-031)

Every accepted upload becomes an immutable `SubmissionVersion` (ADR-011): its number, stored file, SHA-256 checksum, uploader and time never change. Corrections are new versions; nothing is overwritten or deleted.

- **Who uploads:** the lead researcher and active co-researchers, acting in their researcher role. A staff member uploads only as an active participant acting in that capacity.
- **When:** only while the requirement is open. Several uploads per round are allowed; each gets the next number.
- **Formats:** PDF only, for new submissions and historical imports (RM-103, owner decision 2026-10-08/09). A Word file is refused with `415 pdf_required`, which says how to save it as a PDF. Word versions uploaded before RM-103 stay readable as extracted text and downloadable. The content decides: its signature and structure must agree with the extension and with the declared type (a generic type such as `application/octet-stream` defers to the content).
  - **PDF:** a `%PDF-` header, a `startxref` offset inside the file that points at a cross-reference table or stream, a document catalogue, and `%%EOF` at the end. Encrypted PDFs are rejected.
  - **DOCX** (only where Word is still accepted, which no deployment does since RM-103): an Office Open XML ZIP package whose content types declare a Word document, with its relationships and main part present. Rejected: macros or macro-enabled types, encrypted entries or password-protected (OLE) packages, absolute, `..`, backslash or duplicate paths, more than 2,000 entries, an entry over 100 times its compressed size, and more than 256 MiB uncompressed. Every entry is decompressed under a hard cap, so declared sizes are never trusted on their own.
- **Size:** `SUBMISSION_MAX_BYTES`, 50 MiB by default, with a hard ceiling of 200 MiB. It is enforced while the body streams (a declared `Content-Length` over the limit is refused before reading) and by the proxy.
- **Limits:** `SUBMISSION_UPLOADS_PER_HOUR` accepted uploads per person in a rolling hour (20 by default), and `SUBMISSION_WORK_QUOTA_BYTES` of stored versions per ResearchWork (1 GiB by default), counting every version whatever its scan state.
- **Duplicates:** content whose SHA-256 matches any version of the same requirement is refused. The database enforces it too.
- **Numbering:** versions of one work are recorded one at a time under a row lock, and a unique constraint on `(submission_id, version_number)` backs it up, so concurrent uploads never share a number.
- **Storage:** files live under `DOCUMENT_STORAGE_PATH/submissions`, outside any web root, under 32-character random identifiers; the original filename is kept for display only. A received file is written to `incoming/`, moved into `quarantine/` when its version is recorded, and moved to `clean/` when its scan is clean. Every failure removes the files the request stored.
- **Malware scanning:** each version starts `PENDING_SCAN`. The worker verifies the stored checksum and scans the file with ClamAV. The result is recorded once:
  - `CLEAN`: the file moves out of quarantine and can be downloaded, submitted and processed (`SUBMISSION_VERSION_CLEARED`).
  - `INFECTED`: the file stays in quarantine, unavailable (`SUBMISSION_VERSION_QUARANTINED`).
  - When the scanner can't give a verdict, the version stays pending and the job retries with backoff for about four hours; `scan_unavailable` is then true. A production-like deployment refuses the fake scanner, so without ClamAV nothing becomes available.
- **Visibility:** participants acting as researchers see every version. Everyone else who can see the work (assigned supervisors and examiners, the department coordinator, the faculty administrator, and research administrators for completed or archived work) sees requirement states and only versions a submission step has bound. Other versions don't exist for them (`404`).
- **Downloads:** authorized again on every request and served only for clean versions. The server re-hashes the stored file before sending anything; a mismatch returns `500 stored_file_integrity_failed` and is logged. Files are sent as attachments with `X-Content-Type-Options: nosniff`, `Content-Security-Policy: sandbox`, `Cache-Control: private, no-store` and `Repr-Digest: sha-256=:…:`. Every download is audited.

### Submitting

A transition that submits a deliverable (`SUBMIT_DRAFT`, `SUBMIT_FINAL_VERSION`, `SUBMIT_DISSERTATION`, `SUBMIT_OUTPUT` and each template's `SUBMIT_CORRECTIONS`) needs a clean version. The workflow view marks these actions `requires_submission: true`. The generic transition endpoint refuses them with `409 submission_file_required`; they go through `POST /submissions/{id}/submit`, which records the workflow step and binds the exact version in one transaction. The binding is immutable and one per workflow revision.

## Outputs

| Research type | Allowed output types |
| --- | --- |
| BSc project | `ARTICLE`, `SOFTWARE`, `DATASET`, `POSTER`, `PRESENTATION` |
| Master's thesis | `THESIS`, `ARTICLE`, `SOFTWARE`, `DATASET`, `POSTER`, `PRESENTATION` |
| Faculty research | `ARTICLE`, `DATASET`, `SOFTWARE`, `POSTER`, `PRESENTATION` |

- **Types:** `DISSERTATION` stays in the global list for future institutional variants but no V1 research type enables it. A BSc final report is a submission, not a dissertation output.
- **One thesis:** a Master's ResearchWork has at most one `THESIS`. Later corrections become submission versions. A partial unique index guards against races.
- **Who adds outputs:** the lead researcher and active co-researchers, acting in their researcher role. A staff member can add one only as an active participant acting in that capacity. Everyone else who can see the work reads its outputs.
- **When:** outputs can be added to active and completed work, not archived work.
- **Fields:** a type, a title of 1 to 300 characters after trimming, and an optional description of up to 2,000.
- **Changes:** none in this release. A trigger keeps an output's work, author, time and key, and rejects deletes.
- **Visibility:** outputs are internal, with the work's visibility. They never become public on their own; publication needs the governed publication workflow.
- **Retries:** creation carries an `Idempotency-Key`. An exact retry returns the recorded output with `200`. The same key with different input returns `409 idempotency_key_reused`.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/research-works/{id}/submissions` | `{prepared, items, upload_policy}`. Each item gives the requirement, its stage, its state, `submitted_at`, `corrections_from`, `is_next`, `can_upload`, `submitted_version_id`, `submittable_version_id` (the newest clean version of the current round, for participants) and the `versions` the caller may see, newest first. `upload_policy` gives `max_bytes` and `allowed_types`. `prepared` is false until the worker has created the work's submissions. |
| `GET /api/v1/submissions/{id}` | One submission, its state and visible versions |
| `POST /api/v1/submissions/{id}/versions` | Upload the next version: `multipart/form-data` with one `file` part and an optional `sha256` field (the client's own checksum), with `Idempotency-Key` and `X-CSRF-Token`. Returns `201`, or `200` for a retry with the same key and file. |
| `GET /api/v1/submission-versions/{id}` | One version: number, filename, media type, size, full `sha256`, uploader, time, `scan_status`, `scan_unavailable`, `submitted` and `can_download` |
| `GET /api/v1/submission-versions/{id}/file` | The original file, for a clean version the caller may see, as an attachment |
| `GET /api/v1/submission-versions/{id}/view` | A clean **PDF** version shown in the browser (RM-103): the same access, scan and checksum checks and the same headers as the file download, with `Content-Disposition: inline`. Audited as `submission_version.viewed`. A Word version gives `409 view_not_available`. |
| `POST /api/v1/submissions/{id}/submit` | Submit the deliverable: `{"submission_version_id", "action", "workflow_revision", "comment"}`, with `Idempotency-Key` and `X-CSRF-Token`. Returns `201`, or `200` for a retry, with the bound version and the workflow revision the step created. |
| `GET /api/v1/research-works/{id}/outputs` | The work's outputs, newest first, with `allowed_types` and whether the caller can add one (`can_create`) |
| `POST /api/v1/research-works/{id}/outputs` | Add an output: `{"output_type", "title", "description"}`, with `Idempotency-Key` and `X-CSRF-Token`. Returns `201`, or `200` for a retry. |
| `GET /api/v1/research-outputs/{id}` | One output |

Checks run in this order: `404` for anything hidden, then an idempotent retry (`200`) or a reused key (`409`), then `403`, then `422`, then `409`. For uploads, everything that doesn't depend on the file (access, the requirement's state, the rate limit, the quota and the declared size) is checked before the body is read, and again under the lock before the version is recorded.

| Response | When |
| --- | --- |
| `401 authentication_required` | Not signed in |
| `404 not_found` | The caller can't see the ResearchWork, the version isn't visible to them, or the record doesn't exist. System administrators and other departments get this too. |
| `403 output_not_permitted`, `403 upload_not_permitted` | The caller can see the work but is not a participant acting as a researcher |
| `403 workflow_action_not_permitted` | Submitting: only the lead researcher performs the step |
| `413 file_too_large` | The file is over `SUBMISSION_MAX_BYTES`. `details.max_bytes` gives the limit. |
| `415 unsupported_file_type` | Not a PDF file |
| `415 pdf_required` | A Word (.docx) file: uploads are PDF only since RM-103 |
| `415 file_type_mismatch` | The content disagrees with the extension or the declared type |
| `422 file_empty`, `422 file_malformed`, `422 file_encrypted`, `422 file_contains_macros`, `422 file_unsafe_package`, `422 checksum_mismatch`, `422 upload_invalid` | The file or the multipart body was refused; `details.field_errors` names `file` |
| `422 output_invalid` | The type isn't allowed for this research type, or the title or description breaks the rules |
| `422 submission_invalid`, `422 transition_invalid` | Submitting: the version isn't one of this deliverable's, or the action doesn't submit a file |
| `422 validation_failed` | An unknown output type, or a malformed request |
| `429 upload_rate_limited` | Too many uploads in the last hour; `details.retry_after_seconds` says when to try again |
| `409 submission_not_open` | The requirement isn't open for uploads, or the step submits a different deliverable |
| `409 duplicate_version` | The content matches an existing version of this requirement; `details.version_number` names it |
| `409 storage_quota_exceeded` | The work has used its storage quota |
| `409 version_not_available` | Downloading a version that is still being scanned or was rejected |
| `409 version_not_clean`, `409 version_from_earlier_round` | Submitting a version that hasn't passed its scan, or one uploaded before the current round |
| `409 submission_file_required` | The generic transition endpoint was asked to perform a submission step |
| `409 workflow_revision_changed` | The workflow changed since the caller loaded it |
| `409 research_work_archived`, `409 thesis_exists` | Outputs: the work is archived, or already has its thesis |
| `409 idempotency_key_reused` | The key was already used for a different request |
| `500 stored_file_integrity_failed` | The stored file no longer matches its checksum; nothing is sent |

**Audit and events:** outputs write `research_output.created` and `RESEARCH_OUTPUT_CREATED`. Versions write `submission_version.uploaded`, `.scanned`, `.submitted` and `.downloaded`, and the events `SUBMISSION_VERSION_UPLOADED`, `SUBMISSION_VERSION_CLEARED`, `SUBMISSION_VERSION_QUARANTINED`, `SUBMISSION_VERSION_SUBMITTED` and `DOCUMENT_PROCESSING_COMPLETED` ([event model](../architecture/event-model.md)). The submission step's own `research_work.transitioned` audit record names the bound version. No event carries a title, description, filename or file content.

## Storage reconciliation

A crash can leave a stored file without a record. `python -m app.documents_submissions.reconcile` reports, and with `--apply` removes, only files older than `SUBMISSION_ORPHAN_RETENTION_HOURS` (24 by default): unfinished uploads in `incoming/`, quarantine or clean files no version references, and the quarantine copy of a clean version whose clean copy matches its checksum. It never touches a file a version references, including infected ones. It also re-queues scans whose retries are exhausted. Run it from the API or worker container, for example daily.

## Software repository links

A `SOFTWARE` output may have one optional GitHub repository link. The link is owned by
`collaboration_recognition`, while the external call remains behind the replaceable
`integrations` adapter. The owning ResearchWork's lead researcher must be acting in the
researcher role to link, sync or unlink it. Other people who may view the ResearchWork see
the cached metadata and current health but no mutation controls.

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/research-outputs/{id}/repository-link` | Link, cached allowlisted metadata, health and `can_manage`; `link` is null when none exists |
| `POST /api/v1/research-outputs/{id}/repositories` | Link `{"repository_url"}` with `Idempotency-Key` and `X-CSRF-Token` |
| `POST /api/v1/repository-links/{id}/sync` | Fetch metadata through the configured adapter and return the updated cache/health |
| `GET /api/v1/repository-links/{id}/sync-status` | Read current health, provenance and timestamps |
| `DELETE /api/v1/repository-links/{id}` | Unlink with `X-CSRF-Token`; the ResearchOutput is unchanged |

The cache allowlist is repository ID, canonical URL, owner/name, description, default
branch, primary language, SPDX licence, visibility, archived flag and provider update
time. Activity metrics are not accepted. A provider outage, authentication failure, rate
limit or missing repository returns a safe health state with `200`, retains the previous
cache and never blocks output or ResearchWork endpoints. Failures emit the safe
`collaboration_recognition.repository_sync_failed` event for later notification handling.

Repository links add `repository_link_not_permitted`, `repository_output_ineligible`,
`repository_url_invalid`, `repository_already_linked` and the existing idempotency/not-found
problem codes. No response includes provider error text or credentials.

## Browser client

The ResearchWork page shows:

- **Deliverables:** each requirement with its state, the exact version submitted, and the next deliverable marked. Participants get "Upload file" on an open requirement and see each version with its scan state (Scanning, Scan unavailable, Ready or Rejected), size, uploader, time and shortened checksum; only clean versions have a Download link. While a version is scanning, the section refreshes every 5 seconds. Others see requirement states and submitted versions. It says "Requirements are being prepared" until the worker has run.
- **Outputs:** the work's outputs. Participants get an "Add output" form limited to the allowed types. It notes that outputs are internal and that publishing one needs a separate approval.
- **GitHub repository:** each software output shows a distinct loading, error, unlinked or linked state. Cached metadata remains visible beside degraded health and last-success timing. Only the owning researcher sees link, sync and unlink controls.

The Next step panel names the version a submission action will submit and posts it to the submit endpoint. Until a clean version exists, it explains why and the action is disabled.

## Traceable processing (RM-032)

Processing data inherits the exact source version's visibility. Participants acting as
researchers see unsubmitted-version processing; other authorized ResearchWork viewers see
it only after a submission step binds that version. Derived data never broadens access.

| Method and path | Purpose |
| --- | --- |
| GET /api/v1/submission-versions/{id}/processing | Current and historical immutable runs. Effective state may be RETRYING; failure text is sanitized and can_retry applies the caller, lifecycle, cooldown and retry ceiling. |
| GET /api/v1/processing-runs/{id}/artifacts | Normalized text, UNVERIFIED section/reference evidence spans and traceable chunks under exact-version authorization. |
| POST /api/v1/processing-runs/{id}/retries | Participant-only retry of an eligible terminal run, with Idempotency-Key and X-CSRF-Token. Creates a new linked run and returns 201, or 200 for an exact replay. |

Retry failures include 403 retry_not_permitted; 409 run_not_retryable or
processing_in_progress; and 429 retry_cooldown or retry_limit_reached. Unsafe,
unsupported and other permanent parser outcomes are never user-retryable.

The version list shows queued, processing, retrying, complete, partial and failed states,
refreshing active work every five seconds. Partial text is labelled as inspectable but
excluded from search and analysis. Eligible participants get the explicit retry control;
staff see the same submitted-version status without mutation controls.

## Metadata validation (RM-033)

`documents_submissions` extracts title, abstract and keyword candidates from each `COMPLETE` processing run, and records the human decisions that turn them into validated submission metadata ([metadata extraction](../intelligence/metadata-extraction.md)). Decisions were approved on issue #25. Reading follows the exact source version's visibility: a draft version's candidates are for the work's participants only.

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/research-works/{id}/metadata` | `registered_title` (the ResearchWork's title, which validation never changes), `can_validate`, and per submission: `validated_document_title`, `validated_abstract` and `validated_keywords` (current revisions with validator and time), the full `history`, and the visible `candidates`. Each candidate gives its field, `FOUND`/`NOT_FOUND` outcome, confidence label, extracted text (plain text: clients must never render it as markup), normalized keywords, source version, run, page and offsets, extractor, status (`PENDING`, `ACCEPTED`, `CORRECTED`, `REJECTED` or `SUPERSEDED`), `can_decide`, and any decision or supersession. |
| `POST /api/v1/metadata-candidates/{id}/decisions` | `{"decision": "ACCEPT" \| "CORRECT" \| "REJECT", "corrected_value", "corrected_keywords", "rationale"}` with `Idempotency-Key` and `X-CSRF-Token`. Returns the decision and any new validated revision with `201`, or `200` for an exact replay. |

| Response | When |
| --- | --- |
| `404 not_found` | The work or the candidate's version isn't visible to the caller, or it doesn't exist |
| `409 idempotency_key_reused` | The key recorded a different decision |
| `403 metadata_validation_not_permitted` | A supervisor or examiner tried to validate |
| `403 metadata_self_validation_forbidden` | Staff who take part in the work tried to validate in a staff role |
| `422 metadata_decision_invalid` | A rejection without a 10–2,000-character rationale, a correction without a valid value, or a value of the wrong shape; `details.field_errors` names the field |
| `422 metadata_nothing_to_accept` | Accepting a `NOT_FOUND` result |
| `409 metadata_candidate_decided`, `409 metadata_candidate_superseded` | The candidate is no longer pending |
| `409 metadata_candidate_not_submitted` | The candidate's version hasn't been submitted |

Decisions record the validator, the role they acted in and the time; the audit records are `metadata_candidate.accepted`, `.corrected` and `.rejected`, without values or rationale.
