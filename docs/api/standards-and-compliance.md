# Standards and compliance evidence (RM-040)

Faculty standards are versioned, exact-scope records keyed by faculty, research type and submission requirement code. Wildcards and overlapping profiles are not supported. Faculty Administrators/Deans may create a draft, validate it once, and append an activation with a future UTC effective time and rationale. Each action is audited separately. Validation freezes a version; activations and historically used records are append-only.

Rules use allowlisted schema version 1 types: required section, minimum reference count, maximum PDF page count, and (RM-107) the range checks below. Rule order is authoritative.

## Rule types (RM-107)

Owner decisions, 2026-10-09. The engine is `researchmap-compliance-v2`; reports keep the engine version they ran with.

| Type | Fields | What it checks |
| --- | --- | --- |
| `REQUIRED_SECTION` | `severity`, `section_title`, optional `alternatives` (up to 10) | A whole line of the extracted text is the title or one of the alternatives, tolerantly: case, chapter/section/part/appendix prefixes ("Chapter 2", "CHAPTER TWO"), leading numbering ("2.", "2.1", "II."), punctuation and dashes are ignored. A table-of-contents entry doesn't count: a line with dot leaders or a trailing page number, a line followed by a line holding only a page number, or, in a PDF, any line after the "Table of Contents" heading on its page. So "Chapter 2 — Literature Review" matches "Literature Review", and listing `["Related Work"]` accepts that title too. Each match is cited by page and characters. |
| `MIN_REFERENCE_COUNT` | `severity`, `minimum` | Unchanged. |
| `MAX_PDF_PAGE_COUNT` | `severity`, `maximum` | Unchanged; prefer `PDF_PAGE_COUNT` for new standards. |
| `PDF_PAGE_COUNT` | `minimum` and/or `maximum` | The PDF's pages. A Word version is not evaluated. |
| `ABSTRACT_WORD_COUNT` | `minimum` and/or `maximum` | Words from the "Abstract" heading (or a line starting "Abstract:") to the keywords line or the next heading: a known front-matter or chapter heading, or a numbered heading. |
| `KEYWORD_COUNT` | `minimum` and/or `maximum` | Items in the line starting "Keywords", "Key words" or "Index terms" (or the line after such a heading), split on commas, semicolons and bullets. The finding lists them. |
| `MAIN_TEXT_WORD_COUNT` | `minimum` and/or `maximum` | Words from the first "Introduction" or "Chapter 1" heading to the "References" or "Bibliography" heading (or the end), headings included. |

The IT faculty's final-submission standards (RM-108) use these types; see [IT faculty standards](../standards/it-faculty-final-submissions.md).

**Range semantics.** A range rule takes no severity of its own: below the minimum fails with severity `ERROR`; above the maximum fails with severity `WARNING`; otherwise it passes. Limits are whole numbers from 0 to 1,000,000, at least one is required, and the minimum can't exceed the maximum. Words are runs of letters and digits, keeping hyphenated words and contractions whole.

**Evidence.** A PDF's evidence is cited by page and characters within that page, so a stretch crossing pages (such as the main text) is one span per page. Text-based findings are read from the run's normalized text and are advisory and unverified, like extracted structure: a document laid out unusually may need a reviewer's eye. Missing evidence is `NOT_EVALUATED` with a reason (`text_unavailable`, `abstract_not_found`, `keywords_not_found`, `main_text_start_not_found`, or the existing page-count reasons), never an inferred pass or failure. A run without stored text keeps the earlier exact match on extracted headings for `REQUIRED_SECTION`. Structure and reference evidence from document processing is explicitly unverified and advisory. Missing evidence and DOCX pagination produce `NOT_EVALUATED`, never an inferred pass or failure.

Submitted-version reports bind the activation effective at submission time. Explicit pre-submission checks bind the activation effective at request time and are labelled accordingly. The immutable report provenance includes the source version, complete processing run, standard version, activation, engine version and semantic digest. Identical provenance returns the existing report; an eligible retry creates a linked run. Later activations never rewrite or silently rerun historical reports.

Every finding is `PASS`, `FAIL` or `NOT_EVALUATED`. There is no overall grade, misconduct result, or authoritative compliant/non-compliant decision. If no activation applies, the terminal result is `NO_APPLICABLE_STANDARD`.

Report visibility is exactly the source `SubmissionVersion` visibility. Active standards are readable by authorized members within the faculty; drafts and lifecycle management are restricted to the faculty's active Faculty Administrator/Dean. System administration grants no management authority.

## Endpoints

| Endpoint | Purpose |
| --- | --- |
| `POST /api/v1/standard-profiles` | Create a profile for an exact scope, with its version 1 draft: `{"faculty_id", "research_type", "submission_requirement_code", "rules_schema_version": 1, "rules"}`. Returns `201`. |
| `GET /api/v1/standard-profiles?faculty_id=` | The faculty's standard versions. Managers see every version; other members of the faculty see only activated ones. |
| `PATCH /api/v1/standard-versions/{id}` | Replace a draft's rules |
| `POST /api/v1/standard-versions/{id}/validate` | Freeze a draft |
| `POST /api/v1/standard-versions/{id}/activations` | Activate a validated version: `{"effective_at", "rationale"}`. The time must carry a UTC offset. Returns `201`. |
| `POST /api/v1/standard-profiles/{id}/versions` | Start the next draft, copying the latest version's rules |
| `GET /api/v1/submission-versions/{id}/compliance-reports` | Every run for the exact version, newest first, with ordered findings and `can_retry` |
| `POST /api/v1/submission-versions/{id}/compliance-checks` | Request a pre-submission check of an unsubmitted version, with `Idempotency-Key` and `X-CSRF-Token`. Returns `202`. |
| `GET /api/v1/compliance-runs/{id}` | One run |
| `POST /api/v1/compliance-runs/{id}/retries` | Retry a retryable failed run, with `Idempotency-Key` and `X-CSRF-Token`. Returns `202`. A run is retried at most once, so a second request returns the same retry. |

Each finding gives its ordinal, rule identity and type, title, severity, outcome, `expected_value`, `actual_value`, `evidence` (spans with page and character offsets when available) and whether that evidence is unverified advisory structure.

| Error | When |
| --- | --- |
| `403 forbidden` | The caller may see the scope or version but may not act: not the faculty's active Faculty Administrator/Dean, or not an active lead or co-researcher |
| `404 not_found` | The standard, version or run doesn't exist or isn't visible to the caller |
| `409 standard_scope_exists` | A profile already exists for the exact scope |
| `409 standard_version_frozen` | The version is already validated |
| `409 standard_not_validated` | Only validated versions can be activated |
| `409 activation_not_monotonic` | The effective time doesn't follow every earlier activation in the scope |
| `409 draft_exists` | Finish the current draft before starting another |
| `409 extraction_not_complete` | The version has no `COMPLETE` extraction yet |
| `409 version_already_submitted` | Submitted versions are checked automatically |
| `409 run_not_retryable` | Only a retryable failed run can be retried |
| `409 idempotency_key_reused` | The key was already used for a different compliance request |
| `422 backdated_activation` | The effective time is in the past |
| `422 effective_time_must_be_utc` | The effective time has no UTC offset |

## Rollback

In production, disable the standards writers, compliance worker and related UI while preserving profiles, versions, activations and historical reports. Schema removal is permitted only in an empty development or test database. Destructive production removal requires a separate Critical-risk approval and a tested recovery plan.
