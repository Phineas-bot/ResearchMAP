# Document processing

1. Validate filename, declared/observed type, size, checksum and authorization.
2. Store the original binary and create an immutable `SubmissionVersion` through the authoritative transaction.
3. Queue independent processing jobs after that transaction commits.
4. Extract text with the approved parser; use OCR only for qualifying scanned content.
5. Store extraction status, method, tool version, warnings, and derived text under document visibility.
6. Generate metadata suggestions with confidence/evidence and chunk/embed permitted text.
7. Run applicable versioned compliance and internal-similarity checks independently.
8. Run optional AI analysis only when institutional policy and provider availability permit.
9. Require an authorized human to validate metadata and make academic decisions.
10. Update graph/search/notification projections only after authoritative records commit.

Parsing occurs in a constrained worker and treats documents as hostile input. Failures are visible and retryable without duplicating artifacts. Failure of one optional report does not invalidate the immutable submission or unrelated evidence.

## RM-032 processing contract

SUBMISSION_VERSION_CLEARED is the only initial trigger. Duplicate events converge on one
initial run. The worker rechecks both CLEAN status and the exact source checksum
immediately before parsing.

An initial run moves QUEUED to PROCESSING and then COMPLETE, PARTIAL or FAILED. A retry is
a new run linked by retry_of_run_id; RETRYING is the API/UI view of that queued retry.
Terminal runs and their text, evidence suggestions and chunks are immutable. A controlled
downgrade may remove only these rebuildable records.

Only COMPLETE chunks are active for downstream retrieval. PARTIAL text and suggestions
remain inspectable and traceable, but inactive. PDF chunks never cross pages: coordinates
are page number plus start/end offsets in that run's normalized page text. DOCX coordinates
are Unicode character offsets in the immutable normalized document text. Sections and
references retain the same coordinate scheme and UNVERIFIED state.

Lead researchers and active co-researchers may retry PARTIAL or transient FAILED runs.
Retries require an idempotency key and obey a configurable cooldown and ceiling. Permanent,
unsafe and unsupported failures are not user-retryable; authorized staff remain read-only.

## Parser isolation

The worker sends only a random storage identifier, media type and limits through bounded
request/result volumes to the separate document-parser service. That service:

- has no network and receives no database, provider or application secrets;
- mounts clean source storage and requests read-only, with only bounded result and temporary
  output writable;
- runs as UID 10001 with all capabilities dropped and no-new-privileges;
- has container CPU, memory and process limits, plus child limits for CPU time, address
  space, processes, file descriptors and output size;
- enforces page-count, extracted-text and response-size limits and forcibly terminates the
  child on timeout.

PDF extraction uses exactly pypdf 6.19.0 from the lockfile. DOCX extraction uses the
standard-library ZIP/XML parser after package limits. Failures cross the boundary only as
allowlisted reason codes. Parser traces, paths and document content never enter API errors,
events or durable job errors.
