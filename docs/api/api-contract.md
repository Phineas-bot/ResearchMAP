# API contract

The approved endpoint and payload baseline is preserved at `../baseline/03-rest-api-contract.md`. `api-conventions.md` defines cross-cutting implementation rules.

When code is scaffolded, generated OpenAPI becomes an implementation artifact checked by contract tests. It must remain traceable to the baseline; generated output does not authorize silent breaking changes or requirement changes.

All ordinary API failures use the baseline `error` envelope with a stable code, human message, details object, and UUID request identifier. The same request identifier is returned in the `X-Request-ID` response header. Validation responses list field locations without echoing rejected values, and unexpected failures are redacted. Readiness `503` responses remain typed dependency-state payloads because they are successful readiness observations, not command failures.

Identity, sessions, role scope and identity administration are documented in `identity-and-authorization.md`.
