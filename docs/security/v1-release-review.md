# V1 release security review

Issue: RM-092 / GitHub issue #43
Review date: 2026-10-03
Profile: `rm092-v1-release-review`

## Executive summary

The V1 local Compose release profile passed the authorization, restricted-data,
input/upload, provider-egress, container and dependency gates. No Critical, High,
Medium or Low security finding was identified within that declared scope. The
machine-readable finding record is
[`tests/security/findings.json`](../../tests/security/findings.json).

This is an engineering release review, not a professional penetration test. It does
not claim that the local Compose topology is a production deployment. TLS, host
allowlisting, response security headers, managed secrets, private networking,
scheduled off-site encrypted backups and production ingress remain subject to a
separate production review.

## Authorization and visibility

[`tests/security/authorization-matrix.json`](../../tests/security/authorization-matrix.json)
defines 18 protected or public actions for the anonymous public plus all seven
canonical institutional roles. Its 144 role/action cells are checked against the
canonical capabilities and an explicit concealment policy. Every cell records a
concrete successful status, `401`, `403`, or `404` as its expected HTTP outcome and links directly to an
executable production backend test; matrix metadata cannot use its own contract test
as enforcement evidence.

Negative evidence covers every required leakage surface: API responses, UI,
submission files, logs, search scores/facets, aggregate counts, notifications,
graph traversal and the anonymous `PublicationRecord` projection. Hidden resources
remain indistinguishable from missing resources, and public reads are constructed
only from approved projection fields.

## Input, upload and provider boundaries

- Pydantic request schemas and stable problem responses reject malformed input.
- Submission uploads are streamed under an API limit and an nginx body limit,
  stored under generated identifiers, quarantined, scanned and served only as
  checksum-verified attachments.
- The document parser runs as a non-root, read-only, no-network service with dropped
  capabilities and process, memory, CPU, descriptor and output limits.
- GitHub requests use a fixed API host after canonical URL validation. Optional AI
  egress is default-deny, provider/task/data-class specific, bounded by timeouts and
  a circuit breaker, and cannot write authoritative academic state.
- Provider error bodies, document contents, credentials and tokens are excluded from
  client failures and structured logs.

## Container and supply-chain review

The application services run non-root with read-only filesystems where applicable,
`no-new-privileges`, dropped capabilities and explicit networks. The parser has no
network. Runtime dependencies are locked, frozen installs are enforced in images and
CI, and dependency audits are scheduled.

The release review ran the production dependency audits on 2026-10-03:

- `pnpm audit --prod`: no known vulnerabilities.
- frozen backend runtime plus intelligence export with `pip-audit --disable-pip`:
  no known vulnerabilities.

## RM-094 addendum: university-email sign-in

Review date: 2026-10-05. Decision record: ADR-015.

- **New anonymous surface:** `POST /auth/email-code`, `POST /auth/email-code/sign-in` and `GET /auth/sign-in-options`.
- **Domain:** only exact configured domains qualify. Look-alikes, subdomains and suffixes are refused (`test_other_domains_are_refused`, `test_only_the_exact_configured_domain_is_allowed`).
- **Enumeration:** code requests answer identically for new, existing, password and inactive addresses (`test_requests_reveal_nothing_about_accounts`). Existence is revealed only after a correct code proves mailbox ownership.
- **Brute force:** about 60-bit codes, stored as Argon2id hashes, with a five-failure, 15-minute lockout per address and unlock by an administrator (`test_wrong_codes_lock_the_address_until_an_administrator_unlocks_it`). Resends are limited to one every 10 minutes per address.
- **Secrets:** codes and SMTP credentials never reach audit records, logs or responses (`test_codes_and_secrets_never_reach_audit_records_or_logs`). SMTP failures log only the exception type. Production refuses unencrypted SMTP.
- **Accepted by the owner:**
  - the code never expires;
  - first sign-in creates a researcher without approval;
  - security rests on the university mailbox.

  A self-enrolled researcher sees only their own and their team's work.
- **Mailpit:** a development and test mail catcher. Its image runs as root, so Compose drops every capability, mounts it read-only with `no-new-privileges`, and publishes only its web inbox. A pilot must point `SMTP_HOST` at its real mail server.

No new finding was raised.

## Finding disposition

There are no open, accepted or unresolved findings in this review. Any future
Critical or High finding makes the release gate fail until it is resolved; it cannot
be waived without a named human and an acceptance reference. Accepted lower-severity
findings must also name their owner and decision reference.
