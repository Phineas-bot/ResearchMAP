# ADR-009: Human validation of AI output

- Status: Accepted
- Date: 2026-08-23
- Basis: Approved V1 product and intelligence requirements

## Decision

Treat extracted metadata, compliance assistance, similarity, AI-authorship risk, supervisor relevance and related intelligence as explainable advisory output. Authorized humans validate metadata and make academic decisions.

## Consequences

Interfaces and APIs must represent draft, confidence, evidence, provider/model/policy version, reviewer, validation state and overrides. Automated tests must prove models cannot directly approve, reject, assign, grade, determine misconduct, recognize or publish gated output.
