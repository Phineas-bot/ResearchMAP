# ADR-011: Immutable submission versions

- Status: Accepted
- Date: 2026-09-16
- Basis: Revised approved V1 domain and governance baseline

## Decision

Every accepted governed upload creates an immutable `SubmissionVersion` with version number, storage reference, checksum, uploader and timestamp. Corrections create a new version. Reports and AcademicReviews reference the exact version evaluated.

## Consequences

Normal update/delete operations cannot replace submitted evidence. Retention, archival or exceptional removal requires explicit policy, authorization and audit. Storage and database recovery must preserve version identity.
