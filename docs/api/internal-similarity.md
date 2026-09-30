# Internal similarity reports

RM-042 exposes advisory, exact-version evidence. It does not expose a threshold,
misconduct classification, combined integrity score, or workflow decision.

## Endpoints

| Endpoint | Contract |
| --- | --- |
| `GET /api/v1/submission-versions/{id}/similarity-reports` | Immutable runs newest first, with corpus/configuration provenance and only matches whose exact target and source versions the caller may currently open |
| `POST /api/v1/submission-versions/{id}/similarity-runs` | Queues an append-only rerun for an active lead/co-researcher, current assigned reviewer/examiner, or Faculty Administrator; requires `Idempotency-Key` |

The initial run is queued automatically once the exact version is workflow-submitted
and has an active `COMPLETE` extraction. Delivery of either prerequisite event may be
duplicated or reordered; the initial report remains unique for that version.

## Provenance and exclusions

Every report identifies the target `SubmissionVersion`, processing run, immutable
corpus version, local model index version, algorithm version, configuration and input
digests, timestamps, and rerun predecessor. The corpus contains only other bound,
active-`COMPLETE` versions in the target faculty at queue time. It explicitly excludes:

- the target version;
- every version of the same `Submission` (the V1 same-document identity); and
- chunks matching the versioned approved-template hash set.

PDF match coordinates are page number plus offsets in that processing run's normalized
page text. DOCX coordinates are Unicode character offsets in the immutable normalized
document text. Excerpts are returned only after rechecking the caller's access to the
exact source version; hidden sources contribute no returned IDs, excerpts, or counts.

## Lifecycle and failures

Runs progress `QUEUED → PROCESSING → COMPLETE | FAILED`. A rerun creates a new row linked
by `rerun_of_report_id`; terminal reports, corpus snapshots and matches are immutable.
The worker rechecks the target checksum, extraction and every frozen corpus member before
comparison. Failures expose only allowlisted reason codes and safe explanations—never
parser traces, filesystem paths, or extracted text.

Production rollback disables writers/workers/UI while preserving reports and provenance.
Schema removal is limited to an empty development or test database.
