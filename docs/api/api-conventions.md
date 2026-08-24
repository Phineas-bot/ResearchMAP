# API conventions

The detailed endpoint baseline is `docs/baseline/03-rest-api-contract.md`.

- Prefix V1 routes with `/api/v1`.
- Use plural resource nouns and stable identifiers.
- Validate request and response bodies with explicit schemas.
- Enforce authorization in the application layer, not only in UI routing.
- Use cursor pagination for mutable/high-volume collections unless the baseline explicitly requires offset pagination.
- Return consistent problem details with a stable machine code, human message, correlation identifier, and field errors where relevant.
- Support idempotency for retried commands that can create duplicate workflow effects.
- Do not expose internal paths, stack traces, model secrets, tokens, or unrestricted extracted text.
- Update OpenAPI examples and contract tests when a public schema changes.

Breaking contract changes require versioning and an approved issue; architecture-impacting changes require an ADR.
