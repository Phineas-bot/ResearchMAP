# ADR-017: A temporary cloud AI provider for demonstrations

- Status: Accepted
- Date: 2026-10-08
- Owners: ResearchMAP project owner
- Related issue: RM-099 (#104)

## Context

ResearchMAP's AI features go through the AI Gateway (RM-080), which today supports only a disabled mode and a local model server. These features are summaries, metadata and research-area suggestions, change summaries, related-work explanations, section analysis and faculty insight.

A local model needs hardware the project doesn't have for now. On the available machine, a 7B model takes 30 to 90 seconds per task. The owner wants every AI feature working at full capacity for the defence.

Policy §4 approves no external provider, so any external call is refused before it leaves (`egress_denied`).

## Decision

- **A `cloud` gateway mode** uses Google Gemini through its OpenAI-compatible endpoint (default model `gemini-2.5-flash`, free tier). It shares the protocol code with the local adapter.
- **Off by default.** Cloud mode needs `AI_GATEWAY_MODE=cloud` and `AI_CLOUD_API_KEY`.
- **A temporary demonstration egress approval** (policy §4.2) lets Gemini receive every task and every data class. It is attached **only** in cloud mode; every other mode keeps the no-egress V1 policy. Every call records the policy version `v1-implementation-policies-2026-10-08-demonstration`.
- **Personal identifiers are still redacted** before anything leaves (emails, ORCID iDs, phone numbers).
- **Outputs keep every gateway guarantee:** strict schemas, citations of supplied inputs only, advisory only.
- **The API key is a secret.** It is read from `.env`, sent only in the `Authorization` header, excluded from object representations, and never logged, stored, returned or committed.
- **Failures degrade.** Quota limits and outages become "AI assistance unavailable" through the gateway's retries and circuit breaker; nothing else breaks.
- **The local option is unchanged,** and switching to it later is configuration only.

## Consequences

- **Benefit:** all AI features work for demonstrations with no hardware cost.
- **Data leaves the institution.** Content goes to Google, and the free tier may use inputs to improve Google's products. This is acceptable only for demonstration data, which is why the approval is scoped to demonstrations and to an explicit mode.
- **Limits:** free-tier rate limits can make AI tasks briefly unavailable during heavy use.
- **Production:** using cloud AI with real student work requires a new owner decision and policy revision: provider terms on training and retention, data classes and residency.

## Alternatives considered

- **Local model now:** too resource-intensive for the current hardware. It stays the long-term option.
- **Groq:** faster, but with tighter daily limits and shorter context.
- **Abstracts and metadata only:** rejected by the owner, who wants full capacity for the defence.

## Rollout and rollback

- **Rollout:** set the mode and key in `.env` and restart the API and worker.
- **Rollback:** set `AI_GATEWAY_MODE=disabled` or `local`. Earlier reports keep their recorded provenance.

## Approval record

Approved by the ResearchMAP project owner on 2026-10-08 ("This AI setup is approved"; provider Gemini), during the planning of RM-099, which is recorded on issue #104.
