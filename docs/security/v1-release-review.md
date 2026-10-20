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

## RM-093 addendum: changes since the release review

Review date: 2026-10-17. Scope: everything merged after the 2026-10-03 review that RM-098 and RM-099 above do not already cover, from RM-094 to RM-116. Each change was read for new boundaries, then checked against its tests.

- **RM-104, password reset by emailed link:**
  - Reset tokens come from `secrets.token_urlsafe` and are stored only as SHA-256 hashes.
  - A link lasts 30 minutes and works once. Using it ends every session and every agent connection (`test_a_reset_link_sets_a_new_password_once_and_ends_every_session_and_agent`).
  - Every address gets the same answer, and only password accounts get a link (`test_every_address_gets_the_same_answer_and_only_password_accounts_get_a_link`).
  - Requests are limited to one every 2 minutes and 5 an hour per account, and a new link cancels the last (`test_requests_are_limited_per_account_and_a_new_link_cancels_the_last`).
  - The link points to the configured `PUBLIC_BASE_URL`, never to the request's Host header. Reset is off without that address, and refused for http outside localhost (`test_reset_is_off_without_a_public_address`, `test_settings_need_an_origin`).
  - Expired links, weak passwords and failed emails change nothing (`test_an_expired_link_or_a_weak_password_changes_nothing`, `test_a_failed_email_leaves_no_link`).
- **RM-094, university-email sign-in:**
  - Codes go only to exactly configured domains (`test_only_the_exact_configured_domain_is_allowed`, `test_other_domains_are_refused`).
  - Requests reveal nothing about accounts (`test_requests_reveal_nothing_about_accounts`).
  - Wrong codes lock the address until an administrator unlocks it (`test_wrong_codes_lock_the_address_until_an_administrator_unlocks_it`).
  - Codes and secrets never reach audit records or logs (`test_codes_and_secrets_never_reach_audit_records_or_logs`).
- **RM-102, audit for institution administrators only:** researchers, coordinators and Deans get 403. Research administrators see every record except account records, and system administrators see only account records (`test_governance_audit_search_is_authorized_scoped_and_minimal`). Audit records remain append-only (`test_audit_records_are_append_only`).
- **RM-103, PDF only, opened in the browser:**
  - Uploads must pass the PDF signature and structure check; Word files are refused (`test_word_uploads_are_refused_with_a_clear_message`).
  - Only a clean-scanned PDF opens inline. It is re-authorized on every request, recorded as viewed, and served with `Content-Security-Policy: sandbox; default-src 'none'`, `X-Content-Type-Options: nosniff` and `Cache-Control: private, no-store` (`test_a_pdf_version_opens_in_the_browser_under_the_download_safeguards`).
  - Quarantined and infected files never open (`test_an_infected_file_stays_quarantined_and_unavailable`).
- **RM-095, organization, taxonomies and spreadsheet imports:**
  - Only research administrators administer them (`test_other_roles_cannot_administer_the_organization_or_taxonomies`).
  - The spreadsheet is a CSV that the browser converts into the existing, server-validated import manifest, so the server gains no spreadsheet parser.
- **RM-100, supervisors also examine:**
  - Review authority moved from the retired role without being lost or widened (`test_migration_moves_reviewer_grants_to_supervisor_and_reverses`, `test_migration_refuses_to_bridge_a_gap_between_grant_periods`).
  - A supervisor examines only where assigned (`test_a_supervisor_examines_only_where_assigned`).
- **RM-096 and RM-101, classification:**
  - Only the assigned supervisor decides research areas, with audit. A supervisor who takes part in the work decides nothing (`test_the_assigned_supervisor_decides_research_areas_with_audit`, `test_a_supervisor_who_takes_part_in_the_work_decides_nothing`).
  - Only verified classifications reach coverage, the graph and publication (`test_only_verified_classifications_reach_coverage_graph_exploration_and_publication`).
- **RM-106, paraphrase similarity:**
  - Labels, coverage and explanations follow what the viewer may see (`test_labelled_groups_coverage_and_explanations_follow_what_the_viewer_may_see`).
  - An explanation must cite both passages (`test_an_explanation_must_cite_both_passages`).
- **RM-097, RM-114 and RM-116, public pages:** the homepage's figures and lists come only from published records. Hidden research never reaches the homepage data (`test_hidden_research_never_reaches_the_homepage_data`). The footer, guide, privacy notice and terms are static pages.
- **RM-115, OpenAlex (ADR-019, policy §4.3):**
  - Off by default.
  - Only the owner can search or read; everyone else gets 404 (`test_only_the_owner_can_search_or_read`).
  - Exactly the title and keywords are sent, at most 500 characters. What is stored and audited is exactly what was sent (`test_the_owner_finds_published_literature_from_title_and_keywords_only`, `test_a_long_title_and_keywords_store_exactly_what_was_sent`).
  - Only https links are kept, and malformed replies are recorded as unavailable (`test_nested_values_of_the_wrong_shape_are_ignored_not_fatal`, `test_an_adapter_defect_is_recorded_as_a_failure_not_left_searching`).
- **RM-105, RM-107 to RM-113:** semesters, compliance rules, dark mode and dashboards add no new boundary. Their filters reuse the existing visibility predicates (`test_portfolio_and_summary_filter_by_research_type_and_semester`, `test_the_system_administrator_sees_no_research`).
- **Recovery (found during RM-093):** backups did not stop the similarity workers, so a similarity job committing between the table digests and the dump made a backup that a restore then rejected. This was an integrity problem, not a security one. Fixed in #134: `tools/recovery.py` now stops every `similarity-worker` replica, with a test.
- **Dependencies, 2026-10-17:**
  - `uv tool run --from pip-audit pip-audit --disable-pip` on the frozen runtime and intelligence export (65 packages): no known vulnerabilities.
  - `pnpm audit --prod` on the frontend: no known vulnerabilities.

Two new findings, both resolved in this release. Details, reproductions and retests are in [`findings.json`](../../tests/security/findings.json).

- **RM093-F001 (Low, resolved):**
  - *What it was:* the Compose network's fixed name let a second Compose project on the same host reach the first one's services, including its database.
  - *How it was found:* during RM-093, when a disposable test stack read the development database. That database was confirmed unchanged afterwards.
  - *Fix:* the network is now scoped to its project.
- **RM093-F002 (Medium, resolved):**
  - *What it was:* `compose.yaml` names its project `researchmap`, and the smoke test ran without a project name. On a host with a `researchmap` stack, it took that stack over, migrated it down and deleted its volumes.
  - *How it was found:* on 2026-10-17 it deleted the development stack's demonstration data, which was then reseeded.
  - *Fix:* the smoke test now runs on its own project. It refuses the `researchmap` project, or any project that already has containers, before changing anything.

## RM-117 to RM-119 addendum: grounded answers and the demonstration server

Release 1.1.0 (20 October 2026). Reviewed in each pull request (#140 to #143) and re-checked for the release.

- **Help assistant (RM-118).** Only signed-in people ask, at most 20 times an hour, and the count is taken under a lock so simultaneous questions cannot pass it together. The question's text is not stored; answers are cached by a digest of the normalised question, the guide version and the prompt. The question goes through the AI Gateway as personal data, so its redaction and egress policy apply. An answer that cites no real guide section is reported as not covered, and the assistant cannot read or change the person's records. Tested in `backend/tests/test_help_assistant.py`.
- **Ask this thesis (RM-119).** Only the assigned supervisor or examiner of a review case can ask, about the exact version under review; a faculty administrator reading an escalated case cannot. Only the asker reads their questions. The limit is 30 an hour, counted one question at a time. Only the top passages of that version go to the provider, and no model is called when no passage scores at least the not-found threshold. A request for a verdict is declined by a deterministic rule before any model call, and an answer that judges the work is declined whatever the model returns (RM119-F001 below). Instructions inside the thesis stay data, and asking never changes a review, a decision or a workflow. Tested in `backend/tests/test_thesis_questions.py` and `test_thesis_verdicts.py`, including a planted instruction, an adversarial provider that returns a cited verdict, and concurrent asks.
- **Demonstration server (RM-117).** Only Caddy publishes ports (80 and 443); the API listens on the machine's loopback address, and PostgreSQL, Neo4j and the frontend publish nothing. The Azure network security group allows SSH only from the operator's address. After deployment, ports 5432, 7474, 7687 and 8000 did not answer from the internet. Secrets live only in the untracked `server.env`. Caddy is healthy only when HTTPS answers end to end, and updates migrate before the new release starts.
- **Cloud AI.** Gemini remains approved for demonstration data only ([ADR-017](../adr/017-temporary-cloud-ai-for-demonstrations.md)). Its free-tier terms allow inputs to be used to improve Google's products, which is why no real student work may be sent to it.

- **RM119-F001 (Medium, resolved):**
  - *What it was:* refusing a verdict depended on the model choosing `kind="declined"`. A provider that answered a verdict request with a schema-valid, cited `kind="answer"` had its verdict shown to the examiner, against the rule that AI output never makes academic decisions. The test scripted only a provider that declined.
  - *How it was found:* in review of the 1.1.0 release pull request (#144).
  - *Fix (#145):* two deterministic checks in `backend/app/research_knowledge/verdicts.py`. A question asking for a judgement is declined before retrieval, with no model call. An answer whose statements judge the work is declined and its statements discarded. Tests use an adversarial provider and fail on the previous code. The rule matches wording, so a verdict phrased in a way it doesn't know can still reach the model, which remains the last layer; answers stay advisory, with their passages shown.

## Finding disposition

There are no open or accepted findings. RM092-F001, RM093-F001, RM093-F002 and RM119-F001 are resolved, and none was Critical or High. Any future Critical or High finding makes the release gate fail until it is resolved; it cannot be waived without a named human and an acceptance reference. Accepted lower-severity findings must also name their owner and decision reference.
