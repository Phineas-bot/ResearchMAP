# Document processing

1. Validate filename, declared/observed type, size, and authorization.
2. Store the binary through the storage adapter and persist a checksum/version.
3. Queue extraction after the authoritative transaction commits.
4. Extract text with the approved parser; use OCR only for qualifying scanned content.
5. Store extraction status, method, tool version, warnings, and derived text under document visibility.
6. Generate metadata suggestions with confidence/evidence.
7. Require an authorized human to validate gated metadata before publication.

Parsing occurs in a constrained worker and treats documents as hostile input. Failures are visible and retryable without duplicating artifacts.
