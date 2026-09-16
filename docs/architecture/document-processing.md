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
