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

## RM-098 addendum: user-directed agent access

Review date: 2026-10-06. Decision record: ADR-016. The feature is off unless
`AGENT_ACCESS_ENABLED` is set.

- **New surfaces:**
  - the MCP endpoint `/api/mcp`;
  - OAuth under `/api/oauth` (registration, authorization, token, revocation);
  - the two discovery documents under `/.well-known/`;
  - the session-only routes `/agent-authorizations/*`, `/agent-connections` and `/agent-actions`.
- **Identity:**
  - Agent requests reach the API in process, with an identity in the ASGI scope that no HTTP client can set. It is good only for the exact method and path built for it (`test_an_agent_identity_is_good_only_for_the_request_it_was_made_for`).
  - A read-only connection is refused every unsafe method, even when the request is forged (`test_a_read_only_connection_cannot_write`).
- **Visibility:** for every role, each RM-092 read through a tool gives exactly the browser's answer: the same data, the same 403 and the same 404 (`test_tools_answer_exactly_what_the_user_sees_in_each_role`).
- **Decisions:**
  - Every academic, publication and authorization decision is only prepared; it runs when its user confirms it (`test_decisions_are_prepared_and_run_only_when_the_user_confirms`).
  - Declined, expired and cancelled ones never run (`test_declined_expired_and_cancelled_actions_never_run`).
  - A run the server stopped is recorded as confirmed. It can be confirmed again without applying twice, or is marked interrupted once its connection has ended (`test_an_interrupted_confirmation_runs_again_without_applying_twice`, `test_an_interrupted_run_whose_connection_ended_says_so`).
  - A test enumerates the decision operations (`test_every_decision_is_only_prepared`).
  - Agents can't consent, confirm, manage connections, sign out, change the password or switch role (`test_agents_never_sign_out_switch_role_consent_or_confirm`).
- **OAuth:**
  - Only public clients with PKCE S256; no secret is issued.
  - Redirects are https, or loopback for http, with no dangerous schemes or fragments.
  - Tokens are bound to this resource (`test_clients_register_as_public_clients_for_this_server_only`, `test_codes_work_once_with_the_right_pkce_verifier`).
  - The official SDK client completes the whole flow over HTTP (`test_an_sdk_client_connects_with_oauth_and_uses_tools`).
- **Secrets:**
  - Consent requests, codes and tokens are stored only as SHA-256 hashes and never logged.
  - Refresh tokens rotate, and a reused one revokes the connection (`test_tokens_are_hashed_rotated_expiring_and_never_logged`).
  - Prepared temporary passwords are hidden from the agent and the screen, and removed once settled.
- **Revocation:** revoking takes effect on the next request. Deactivation, an administrator password reset or an ended role cut agents off (`test_revoking_a_connection_stops_the_agent_at_once`, `test_deactivation_password_resets_and_ended_roles_cut_agents_off`).
- **Abuse:**
  - 60 tool calls a minute per connection (`test_tool_calls_are_limited_per_connection`).
  - nginx caps MCP bodies at 16 MB, and files at 10 MB.
  - Host and Origin checks stop DNS rebinding.
  - Every page sends `frame-ancestors 'none'`, so the consent screen can't be clickjacked.
- **Audit:**
  - Every record an agent causes carries its connection and shows "Via agent".
  - Every tool call within the rate limit records the tool and status only, prepared decisions (`202`) and refused calls (`403`, `422`) included.
- **Dependencies:**
  - `mcp` 2.3, which brings `httpx2`, and `jsonschema` are locked.
  - `uvx pip-audit --disable-pip` on the frozen export (runtime and intelligence): no known vulnerabilities on 2026-10-06.
- **Accepted by the owner (2026-10-05 and 2026-10-06):**
  - What an agent reads leaves ResearchMAP for the provider its user chose, including other people's work the role can see. The user is responsible, and the consent screen says so.
  - Non-decision writes, administration included, run without confirmation, so a prompt-injected agent can act within its user's role.

No new finding was raised.

## RM-099 addendum: temporary cloud AI for demonstrations

Review date: 2026-10-08. Decision record: ADR-017; policy §4.2.

- **Egress:** Google Gemini receives content only in explicit `cloud` mode, under a demonstration-only approval. Every other mode keeps the no-egress policy (`test_other_modes_keep_the_no_egress_policy`, `test_without_the_demonstration_policy_nothing_reaches_the_cloud`).
- **Redaction:** emails, ORCID iDs and phone numbers are still removed before sending (`test_cloud_gateway_runs_every_data_class_under_the_demonstration_policy`).
- **Secret:** the API key goes only in the `Authorization` header. It never appears in request bodies, provenance, logs, configuration errors or object representations (`test_adapter_calls_gemini_with_the_key_only_in_the_authorization_header`, `test_cloud_configuration_is_checked_without_echoing_the_key`).
- **Availability:** quota errors degrade to "unavailable" (`test_a_quota_failure_degrades_to_unavailable`).
- **Accepted by the owner:** demonstration content may be used by Google under free-tier terms. Real student work needs a new decision.

No new finding was raised.

## Finding disposition

There are no open, accepted or unresolved findings in this review. Any future
Critical or High finding makes the release gate fail until it is resolved; it cannot
be waived without a named human and an acceptance reference. Accepted lower-severity
findings must also name their owner and decision reference.
