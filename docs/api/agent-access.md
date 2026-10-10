# Agent access through MCP (RM-098)

People can connect an AI agent of their choice to ResearchMAP: Claude Code, Claude Desktop, the MCP Inspector, or any client that speaks remote MCP with OAuth. The agent works as that person, in one of their roles, with the same rules as the web app.

- **Can do:** read everything the role can see, and do the role's non-decision work.
- **Prepares only:** decisions. They run only when the person confirms them in ResearchMAP.

The decision record is [ADR-016](../adr/016-user-directed-agent-access.md), and the egress policy is §4.1 of the [V1 implementation policies](../product/v1-implementation-policies.md).

> Your agent can do anything your role can do. Decisions it prepares (approvals, rejections, reviews, publication, validations, assignments, and account and role changes) run only after you confirm each one here. What your agent reads leaves ResearchMAP and goes to the provider you chose, including other people's work your role can see. You are responsible for what your agent reads and does.

## Turning it on

Agent access is off by default. To turn it on, set these in `.env` and restart the `api` service:

| Setting | Meaning |
| --- | --- |
| `AGENT_ACCESS_ENABLED=true` | Turns on the MCP server, OAuth and the Connected agents screen. |
| `PUBLIC_BASE_URL` | The address people and agents reach ResearchMAP at, such as `https://research.example.edu` or, locally, `http://localhost:3000`. It must be an origin with no path. http is allowed only for this computer. |
| `AGENT_TOOL_CALLS_PER_MINUTE` | Tool calls per connection per minute (default 60). |

Startup fails when agent access is on and `PUBLIC_BASE_URL` is missing, uses http for another computer, or has a path. While it is off:

- `/api/mcp`, `/api/oauth/*` and discovery answer `404`;
- the routes below answer `404 agent_access_disabled`;
- the account menu has no Connected agents item.

## Connecting a client

The MCP endpoint is `PUBLIC_BASE_URL` + `/api/mcp`; on the Compose stack that is `http://localhost:3000/api/mcp`. Clients discover the rest themselves. Each client opens ResearchMAP's consent screen once. Sign in if asked, choose the role the agent acts in, choose **Read and write** or **Read only**, and select **Allow**.

**Claude Code**

```sh
claude mcp add --transport http researchmap http://localhost:3000/api/mcp
```

Then run `/mcp` in Claude Code, choose `researchmap` and authenticate. Your browser opens the consent screen.

**MCP Inspector**

```sh
npx @modelcontextprotocol/inspector
```

Choose the Streamable HTTP transport, enter the endpoint, and use **Open Auth Settings** then **Quick OAuth Flow**.

**A script with the MCP Python SDK.** [`examples/mcp_client.py`](examples/mcp_client.py) registers itself, opens the consent screen, waits for your answer on `http://127.0.0.1:33418/callback`, then lists its tools and calls `get_me`:

```sh
pip install "mcp>=2.3,<3"
python docs/api/examples/mcp_client.py http://localhost:3000/api/mcp
```

## OAuth

ResearchMAP is the authorization server. The SDK's handlers implement the protocol; identity owns every rule.

| Path | Purpose |
| --- | --- |
| `GET /.well-known/oauth-protected-resource/api/mcp` | The resource, `PUBLIC_BASE_URL/api/mcp`, its authorization server and scopes (RFC 9728). |
| `GET /.well-known/oauth-authorization-server/api/oauth` | The authorization server metadata (RFC 8414). The issuer is `PUBLIC_BASE_URL/api/oauth`. |
| `POST /api/oauth/register` | Dynamic client registration (RFC 7591). |
| `GET /api/oauth/authorize` | Starts consent: answers `302` to `PUBLIC_BASE_URL/connect-agent#request=…`. |
| `POST /api/oauth/token` | Exchanges an authorization code, or a refresh token. |
| `POST /api/oauth/revoke` | Revokes a token, which ends the whole connection (RFC 7009). |

- **Clients:**
  - Every client is public: PKCE with S256 is required, and no client secret is issued, even when one is asked for.
  - A redirect address must be https, http on this computer (`localhost`, `127.0.0.1`, `[::1]`), or a private-use app scheme such as `com.example.agent:/callback`. Other schemes and fragments get `400 invalid_redirect_uri`.
- **Resource:** every authorization request must name `PUBLIC_BASE_URL/api/mcp` as its `resource` (RFC 8707). A request naming another resource, or none, gets `error=invalid_target`.
- **Scopes:**
  - `researchmap.read` is always granted.
  - `researchmap.write` is granted only when the client asks for it and the person allows writing.
- **Consent:**
  - The request expires after 10 minutes.
  - The person chooses one of their current roles (`422 invalid_role` otherwise).
  - Denying returns `error=access_denied` to the client.
- **Tokens:**
  - Consent requests, codes and tokens are opaque and stored only as SHA-256 hashes. They have recognisable prefixes (`rmq_`, `rmc_`, `rma_`, `rmr_`) and are never logged.
  - Codes work once, for 5 minutes. Presenting a used code again revokes the connection it created.
  - Access tokens last 1 hour.
  - Refresh tokens last 30 days and are replaced at every use. Presenting a replaced refresh token revokes the connection.
- **Unauthenticated MCP requests:** they get `401` with `WWW-Authenticate: Bearer … resource_metadata="…/.well-known/oauth-protected-resource/api/mcp"`.

A **connection** is one person, one role and one client. It stops working when any of these happens:

- the person revokes it;
- the account is deactivated or an administrator resets its password (both revoke every connection);
- the role ends;
- its refresh token expires unused, in which case the client simply connects again.

## Tools

There is one tool per API operation, named after it, for example `search_research`, `create_proposal` and `decide_proposal`. Each tool's input is:

- the operation's path and query parameters;
- `body`, for a JSON body, with the API's own schema;
- `idempotency_key`, optional, for any tool that changes something. One is generated when it's left out; reusing a key retries safely.

The result is the API's own response, as JSON text and `structuredContent`. Errors are the API's problem, with its HTTP status (`isError: true`, `{"status": 404, "error": {…}}`). Secrets such as `csrf_token` and temporary passwords read `[hidden]`.

| Kind | What the agent gets |
| --- | --- |
| Read | Everything the role can see in the web app, with the same 403 and 404 answers. |
| Write | Non-decision work, done at once. Examples: drafting, revising and submitting own proposals; uploads and outputs; repository links; collaboration requests; checks and retries; notifications; organization, taxonomy and standards; and import staging, validation and reconciliation. |
| Decision | Only prepared: see below. Covers proposal, review and publication decisions, withdrawals, classification and metadata validation, supervisor, examiner and team changes, recognitions, import approval and commit, and account creation and changes, password resets, unlocks, researcher profiles, and role grants and revocations. |
| Workflow step | `take_workflow_step` runs at once for a researcher's own step; for any other role it is a decision. |

Never tools: sign-in and sign-out, changing one's own password, switching role, health probes, viewing a PDF in the browser (agents read the same file with `download_submission_file`), and this page's agent routes. Those routes refuse agent requests outright.

A tool is listed only when the role holds the capability its route requires, and read-only connections list only reads. Routes that check the role in their service are listed for every role. They answer exactly as the web app does.

**Files:**

- `upload_submission_version` and `upload_import_record_file` take `file_name`, `media_type`, `content_base64` and an optional `sha256`.
- `download_submission_file` and `download_public_full_text` return the file as a base64 resource.
- Files over 10 MB are refused; use the web app for them.

**Limits:** each connection may make `AGENT_TOOL_CALLS_PER_MINUTE` calls a minute. Further calls return the error `rate_limited`.

### Decisions the agent prepares

A decision tool doesn't decide. It stores the exact request and returns:

```json
{
  "action_id": "…",
  "tool": "decide_proposal",
  "status": "pending",
  "confirm_url": "https://research.example.edu/connected-agents/actions/…",
  "expires_at": "…",
  "message": "Prepared, not done. Ask the user to open the confirm_url, signed in to ResearchMAP, and confirm it. It expires unconfirmed after 24 hours."
}
```

- **The person decides.** They open the link, signed in, and see:
  - what will run, as whom and in which role;
  - a link to the record it concerns, where one exists;
  - every value it sends.

  Then they confirm or decline. Confirming is recorded first. The stored request then runs at once, as them, in the connection's role, and its result is recorded; a closed browser can't interrupt either step.
- **If the server stops mid-run:** the decision shows as running.
  - Five minutes after the run started, it counts as interrupted and waits for the person again, who can **Confirm again**.
  - That sends exactly the same request, with the same idempotency key. The API never applies one request twice: routes with idempotency keys answer with the result they recorded, and the others refuse what has already happened, for example `proposal already decided`.
  - If the connection has ended by then, the decision can't be finished. It is marked `interrupted`, and the person checks the record it concerns.
- **The agent follows up.** `get_prepared_action` reports the status and the result. The status is `pending`, `running`, `completed`, `failed`, `declined`, `expired`, `cancelled` or `interrupted`. `cancel_prepared_action` takes the decision back while it is pending.
- **Unconfirmed decisions:** a decision expires after 24 hours, and is cancelled when its connection ends.

## Browser routes

These routes need the person's own session and its CSRF token. Agent requests get `403 agent_not_allowed`.

| Method and path | Purpose |
| --- | --- |
| `POST /api/v1/agent-authorizations/lookup` | `{token}` → `client_name`, `redirect_target` (scheme and host), `requested_write`, `expires_at`. `404 agent_authorization_not_found` once expired or answered. |
| `POST /api/v1/agent-authorizations/approve` | `{token, role_assignment_id, allow_write}` → `{redirect_to}`, the client's redirect with the code. |
| `POST /api/v1/agent-authorizations/deny` | `{token}` → `{redirect_to}` with `error=access_denied`. |
| `GET /api/v1/agent-connections` | The person's connections: client, role, access, created, last used, and status (`active`, `role_ended` or `expired`). |
| `DELETE /api/v1/agent-connections/{id}` | Revokes at once (`204`). It also cancels the connection's pending decisions. |
| `GET /api/v1/agent-actions?pending=true` | Decisions waiting for the person: pending ones, and confirmed ones still running or interrupted. |
| `GET /api/v1/agent-actions/{id}` | One prepared decision with its values (secrets hidden) and, once decided, its result. `can_confirm` and `can_decline` say which answers are open; `stalled` marks an interrupted run. |
| `POST /api/v1/agent-actions/{id}/confirm` | Runs it now, or runs an interrupted one again. `409 agent_action_running` while it runs; `409 agent_action_decided` once it is settled. |
| `POST /api/v1/agent-actions/{id}/decline` | Declines a pending decision; nothing runs. A confirmed decision can't be declined. |

## Audit

- **Agent requests:** every audit record written during one carries the connection (`agent_connection_id`). The audit search returns this as `via_agent`, shown as a "Via agent" badge.
- **Tool calls:** every call within the rate limit is recorded as `agent.tool_called`, with the tool name and HTTP status only. A prepared decision records `202`; a call refused before reaching the API records `403` (tool not available) or `422` (invalid arguments). Calls over the rate limit aren't recorded, so a runaway agent can't flood the log.
- **Connection events:** `agent.client_registered`, `agent.authorized`, `agent.authorization_denied`, `agent.connected` and `agent.connection_revoked` (with the reason).
- **Decision events:** `agent.action_prepared`, `agent.action_declined`, `agent.action_confirmed` (recorded before the request runs, with the attempt number) and `agent.action_finished` (with the HTTP status).
