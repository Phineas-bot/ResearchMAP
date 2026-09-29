# Standards and compliance evidence

Faculty standards are versioned, exact-scope records keyed by faculty, research type and submission requirement code. Wildcards and overlapping profiles are not supported. Faculty Administrators/Deans may create a draft, validate it once, and append an activation with a future UTC effective time and rationale. Each action is audited separately. Validation freezes a version; activations and historically used records are append-only.

Rules use allowlisted schema version 1 types: required section, minimum reference count and maximum PDF page count. Rule order is authoritative. Structure and reference evidence from document processing is explicitly unverified and advisory. Missing evidence and DOCX pagination produce `NOT_EVALUATED`, never an inferred pass or failure.

Submitted-version reports bind the activation effective at submission time. Explicit pre-submission checks bind the activation effective at request time and are labelled accordingly. The immutable report provenance includes the source version, complete processing run, standard version, activation, engine version and semantic digest. Identical provenance returns the existing report; an eligible retry creates a linked run. Later activations never rewrite or silently rerun historical reports.

Every finding is `PASS`, `FAIL` or `NOT_EVALUATED`. There is no overall grade, misconduct result, or authoritative compliant/non-compliant decision. If no activation applies, the terminal result is `NO_APPLICABLE_STANDARD`.

Report visibility is exactly the source `SubmissionVersion` visibility. Active standards are readable by authorized members within the faculty; drafts and lifecycle management are restricted to the faculty's active Faculty Administrator/Dean. System administration grants no management authority.

## Rollback

In production, disable the standards writers, compliance worker and related UI while preserving profiles, versions, activations and historical reports. Schema removal is permitted only in an empty development or test database. Destructive production removal requires a separate Critical-risk approval and a tested recovery plan.
