# ADR-016: User-directed AI agents work through MCP, and people confirm every decision

- Status: Accepted
- Date: 2026-10-06
- Owners: ResearchMAP project owner
- Related issue: RM-098 (#98)

## Context

People want to use ResearchMAP through AI agents they already use, such as Claude Code, Claude Desktop or a local model with an MCP client. Typical uses are finding research, following a work's status, drafting and submitting, and preparing administrative work. The Model Context Protocol (MCP) is the common way agents call tools. Its authorization part uses OAuth 2.1 with PKCE, dynamic client registration and protected resource metadata.

The constraints come from `AGENTS.md` and the accepted ADRs:

- AI output is advisory and cannot make academic, authorization or publication decisions (ADR-009).
- Core workflows run without paid AI APIs, and external providers stay replaceable (ADR-006, ADR-013).
- The backend is a modular monolith (ADR-001), and every protected action is audited.

The issue's first scope (owner decisions of 2026-10-05) kept every decision and all administration out of reach of agents. The owner then changed it on 2026-10-06:

- Every role, researchers and every administrative role alike, gets read and write access, with "little or no restrictions".
- The responsibility stays with the user, and the product must say so clearly.
- Agents get the full reach, but they can only *prepare* a decision. The final click is the user's, after explicit validation in ResearchMAP.
- Account administration and role grants are included, as decisions.

## Decision

**Off unless a deployment turns it on.** `AGENT_ACCESS_ENABLED` enables agent access. It needs `PUBLIC_BASE_URL`, which must use https outside the local computer. While it is off, the MCP endpoint, the OAuth endpoints and discovery do not exist, and the agent routes answer `404 agent_access_disabled`.

**ResearchMAP is both the OAuth authorization server and the MCP resource server.** It uses the official MCP Python SDK's handlers; identity owns every rule and record.

- **Clients:** they register themselves (dynamic client registration) as public clients. PKCE (S256) protects the code exchange, and no client secret is ever issued or stored.
- **Redirects:** a redirect address is https, http only to this computer (loopback), or a private-use app scheme. `javascript:`, `data:`, `file:` and similar schemes are refused, and so is any address with a fragment.
- **Resource:** an authorization request must name this server's MCP endpoint as its resource (RFC 8707). A request naming another resource, or none, is refused.
- **Consent:** the user signs in on a ResearchMAP screen and consents there. They choose one of their roles for the agent (decision D1) and either read and write, or read only. The consent request travels in the URL fragment, so it never reaches a server log. The page cannot be framed.
- **Secrets:** consent requests, codes and tokens are random, opaque and stored only as SHA-256 hashes. None is ever logged.
  - Codes are single-use and last 5 minutes. A replayed code revokes the connection it created.
  - Access tokens last 1 hour.
  - Refresh tokens last 30 days and rotate on every use. Presenting a replaced one revokes the connection.
- **Discovery:** the authorization server is described at `/.well-known/oauth-authorization-server/api/oauth` and the resource at `/.well-known/oauth-protected-resource/api/mcp`. An unauthenticated MCP request gets `401` with a `WWW-Authenticate` header pointing to the resource's metadata.

**A connection is one user, one role and one client.** Each MCP tool call becomes the matching REST API request, sent in process through the whole application, middleware included. The request acts as that user in that role, so every visibility, scope, validation, idempotency and domain rule applies unchanged. Tool results are the API's own responses.

- The agent identity rides in the ASGI scope, which no HTTP client can set.
- It is honoured only for the exact method and path it was built for.
- Without the write scope, only safe methods pass.

**Every API operation is classified, and tools are generated from OpenAPI, one per operation.** A test fails when an operation is unclassified or a classification matches no route.

| Kind | Operations | Behaviour |
| --- | --- | --- |
| Read | Everything the role can see in the UI | Runs at once |
| Write | Work that isn't a decision: own proposals, submissions, uploads, outputs, links, collaboration requests, notifications, checks and retries, organization, taxonomy and standards, import staging, validation and reconciliation | Runs at once |
| Confirm | Proposal, review and publication decisions, withdrawals, classification and metadata validation, supervisor, examiner and team changes, recognitions, import approval and commit, account creation and changes, password resets, unlocks, researcher profiles, role grants and revocations | Prepared; runs only when the user confirms |
| Workflow step | `take_workflow_step` | A researcher's own step runs at once; for any other role it is a decision |
| Never | Sign-in and sign-out, the user's own password, switching role, health probes, and agent access itself | No tool. The routes also refuse agent identities. |

A tool is listed only when the role holds the capability the route requires. Routes that check the role in their service are listed for every role, and the API refuses them exactly as it would in the browser.

**Decisions are prepared, never made, by agents.**

- A Confirm tool stores the exact request (method, path, query, body and idempotency key) and returns a link to it.
- The user opens the link signed in. They see what will run, as whom and in which role, then confirm or decline.
- Confirming is the final click. It is audited first. The stored request then runs at once, as the user, in the connection's role, and the result is recorded. Cancellation can't interrupt the run or its record.
- **If the server stops mid-run,** the decision stays running. After a 5-minute run lease it waits for the user again, who can confirm again:
  - That sends the same request with the same idempotency key, and the API never applies one request twice. Keyed routes answer with their recorded result; the others refuse what already happened.
  - If the connection has ended meanwhile, the decision is recorded as interrupted, because its outcome can't be learned there.
- A prepared decision expires after 24 hours (decision D10). It is cancelled when the agent takes it back or the connection ends.
- Secrets in a prepared body, such as a temporary password, are hidden on screen and from the agent, and removed once the decision is settled.
- No agent can consent, confirm, decline, revoke, or list connections: those routes refuse agent identities outright.

**Revocation is immediate.** The MCP transport is stateless, so every request is authenticated on its own.

- The user can revoke a connection on the Connected agents screen at any time.
- Deactivating an account or resetting its password revokes all of its connections (decision D8).
- A connection whose role has ended stops working.

**Audit.**

- Every audit record written during an agent request carries the connection's identity, shown as "Via agent".
- Each tool call within the rate limit is recorded as `agent.tool_called`, with the tool name and HTTP status only, never arguments or results. A prepared decision records `202`, and a call refused before the API records `403` or `422`. Calls over the limit aren't recorded.
- Consents, denials, connections and revocations are recorded. So are decisions: prepared, declined, confirmed (before the run) and finished (with the result's status).

**Limits.**

- Each connection may make 60 tool calls a minute (decision D6, `AGENT_TOOL_CALLS_PER_MINUTE`).
- Files up to 10 MB pass through tools as base64 (decision D7). Larger files go through the web app.

**Egress is the user's choice and the user's responsibility.** What an agent reads leaves ResearchMAP for the provider the user chose, including other people's work that the user's role can see. `docs/product/v1-implementation-policies.md` §4 records this category. The consent and Connected agents screens state it in the owner's approved wording.

**Clients identified by a metadata document (CIMD) are deferred** (decision D9). Dynamic registration covers today's MCP clients.

## Consequences

- **Positive:**
  - People automate routine work from agents of their choice, local or external. ResearchMAP itself calls no AI provider.
  - No rule is duplicated: agents go through the same API and every rule in it. A mirror test checks that tools answer exactly what the browser answers for every role.
  - A human still makes every academic, publication and authorization decision, so the `AGENTS.md` invariant holds.
- **Negative and accepted risks:**
  - **Egress:** data leaves the institution on a user's choice, and the institution can't control what the provider does with it. The owner accepted this on 2026-10-05.
  - **Prompt injection:** an agent may be steered by text in the research it reads. Decisions need the user's confirmation, but non-decision writes run at once: drafts, uploads, checks, links, and organization, taxonomy and standards changes. The user is responsible for their agent.
  - **Tool lists:** they are long, and include operations the role's service will refuse.
- **Operational:**
  - New dependencies: `mcp`, which brings `httpx2`, and `jsonschema`.
  - nginx proxies `/api/mcp` with a 16 MB body limit and a 60-second timeout, and proxies the discovery paths.
  - Rate limits are kept in memory per API process, so with several API replicas the effective limit multiplies.
- **Security:**
  - Bearer tokens never reach a browser, so the agent path needs no CSRF token. The browser routes keep CSRF.
  - Host and Origin checks protect the MCP endpoint against DNS rebinding.
  - Every page sends `frame-ancestors 'none'`.
- **Data:**
  - Six tables: `agent_clients`, `agent_authorization_requests`, `agent_authorization_codes`, `agent_connections` and `agent_tokens` (identity), and `agent_actions` (agents).
  - One column: `audit_records.agent_connection_id`.
  - The downgrade refuses while any connection exists.
- **Testing:**
  - Database-backed tests for every rule above.
  - A contract test in which the SDK's own OAuth client connects over real HTTP.
  - Rule tests for the catalogue and settings.
  - Frontend and accessibility tests for the three screens.
  - Matrix rows `agent.connect` and `agent.manage`, and the `agent_access` leakage surface.

## Alternatives considered

- **Personal access tokens:** simpler, but MCP clients have no standard way to discover or consent to them, and they are long-lived secrets in files.
- **Letting agents make decisions behind an extra scope:** rejected. It breaks the `AGENTS.md` invariant and ADR-009.
- **Read-only agents, or no administration:** this was the issue's first scope. The owner rejected it on 2026-10-06.
- **A separate MCP gateway service:** rejected. It would duplicate authorization outside the monolith.
- **Hand-written tools:** rejected. They would drift from the API. Generated tools take the API's own schemas.
- **CIMD instead of dynamic registration:** deferred until MCP clients support it widely (D9).

## Rollout and rollback

- **Rollout:**
  - Off by default.
  - Turn it on per deployment with `AGENT_ACCESS_ENABLED=true` and the public address in `PUBLIC_BASE_URL`. Startup refuses http outside the local computer, and a base address with a path.
  - `docs/api/agent-access.md` explains connecting Claude Code, the MCP Inspector or an SDK script.
- **Observability:** use the audit search (`agent.` actions and "Via agent" records) and the Connected agents screen.
- **Rollback:**
  - Turn it off. The endpoints disappear, and connections stay recorded but can't be used.
  - The migration's downgrade refuses while connections exist, so their history is kept until it is removed deliberately.

## Approval record

Accepted by the ResearchMAP project owner (decision owner) on 2026-10-06, when they approved the RM-098 implementation plan ("I approve this updated plan. You can proceed"). The plan is recorded in the RM-098 pull request. Owner decisions:

- **2026-10-05:** read and write tools, option C (agents read everything the role sees), and the user's responsibility for egress.
- **2026-10-06:**
  - Every role gets read and write access with "little or no restrictions", and the responsibility stated clearly.
  - Decisions are prepared by the agent and run only after the user's explicit confirmation.
  - Account administration and role grants are included, as decisions.
  - Decisions D1 to D10 as recorded above.

The issue's criterion "No decision or administration action is reachable through MCP" is replaced by: no decision runs without the user's confirmation in ResearchMAP, and other administration runs directly.
