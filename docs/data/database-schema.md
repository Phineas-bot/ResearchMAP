# Database schema policy

Use the baseline ERD and schema as the starting relational contract. Every table has an explicit owner module, primary key, required foreign keys, lifecycle/audit timestamps where appropriate, and constraints that enforce durable invariants.

Schema changes require an Alembic migration, realistic upgrade test, index/constraint rationale, data backfill strategy, compatibility analysis, and recovery notes. Avoid polymorphic ownership without database-enforced integrity and avoid soft deletion unless its visibility and uniqueness effects are specified.

## RM-032 document processing

documents_submissions owns document_processing_runs, document_processing_texts,
extracted_sections and extracted_references. research_knowledge owns document_chunks
through its public projection interface. Runs reference one immutable submission version;
retries additionally reference their terminal predecessor.

Partial unique indexes enforce one initial run per version and one retry idempotency key per
requesting user. Check constraints enforce the lifecycle, terminal timestamps, provenance
summary, coordinate shape and COMPLETE-only activation. PostgreSQL triggers reject update
or delete of a terminal run and reject insert, update or delete of artifacts once their run
is terminal.
Migration 20261004_0013 may roll back only these rebuildable tables and triggers; it does
not touch source versions, scan evidence, stored source bytes or upload audit history.

## RM-033 metadata validation

documents_submissions owns metadata_candidates (one per COMPLETE processing run and
field: FOUND or NOT_FOUND, extracted text, normalized keywords, page and offsets,
confidence label, extractor), metadata_candidate_supersessions, metadata_decisions (one
per candidate) and validated_submission_metadata (append-only revisions per submission
and field). All four are immutable by trigger. The downgrade refuses while any decision
exists.

## RM-040 standards and compliance

quality_integrity owns standard_profiles (one per exact faculty, research type and
submission requirement code), standard_versions (DRAFT or VALIDATED; frozen once
validated), standard_activations (append-only, one per version, unique effective time per
profile), compliance_runs and compliance_findings (ordered, one per configured rule).
Runs reference the exact submission version, processing run, standard version and
activation, with the engine version and input digest. Partial unique indexes allow one
first run per digest, one retry per failed run and one request key per user. Triggers
reject changes to a profile, to a frozen version, to activations, and to a terminal run or
its findings.
Migration 20261006_0015 may be removed only in a development or test environment, and
only while every one of its tables is empty.

## RM-061 collaboration requests and recognition

collaboration_recognition owns collaboration_requests (work, optional output, department,
kind, requester, recipient, status, current revision, clarification rounds and a version
counting transitions), collaboration_request_revisions (immutable structured content per
revision), collaboration_request_transitions (append-only state history with actor, role,
note and idempotency key) and recognitions (category, title, awarding body, achievement
date, evidence, verifier and a single revocation). A partial unique index allows one open
request per requester and work; unique keys make every command idempotent per actor.
Triggers keep revisions and transitions append-only, let a request change only its state
columns, and let a recognition change only to record its revocation once.
Migration 20261013_0022 may be removed only in a development or test environment, and only
while every one of its tables is empty.
