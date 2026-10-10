# Identity and authorization (RM-013)

This page documents how identity endpoints behave. The endpoint baseline is `../baseline/03-rest-api-contract.md` §2 and §4. All failures use the error envelope described in `api-contract.md`.

## Sign-in and sessions

V1 has two ways in. Administrators create password accounts, and people with a university email sign in with an emailed personal code ([below](#university-email-sign-in-rm-094), ADR-015). Institutional SSO will replace the code once the provider is named. Passwords are hashed with Argon2id and must be 12 to 256 characters with no leading or trailing whitespace. Accounts created or reset by an administrator carry a temporary password: until the user changes it, every endpoint except `/me`, `/auth/password` and `/auth/sign-out` returns `403 password_change_required`.

| Method and path | Purpose |
| --- | --- |
| `POST /api/v1/auth/sign-in` | Sign in with email and password. Sets the session cookie and returns the `/me` payload. |
| `POST /api/v1/auth/sign-out` | Revoke the current session and clear the cookie. |
| `POST /api/v1/auth/password` | Change your own password. Revokes your other sessions. |
| `GET /api/v1/me` | Your identity, valid roles, active role, capabilities, researcher profile and CSRF token. |
| `PUT /api/v1/me/active-role` | Switch the active role to one of your own valid assignments. The next sign-in starts in it while it stays valid. |
| `GET /api/v1/auth/sign-in-options` | Whether university-email sign-in is on, and its domains. |
| `POST /api/v1/auth/email-code` | Email a personal code to an allowed university address (`202`). |
| `POST /api/v1/auth/email-code/sign-in` | Sign in with that address and code. |
| `GET /api/v1/users/{id}` | Scoped profile view (see below). |

**Sessions**
- The session token is an opaque random value. Only its SHA-256 hash is stored.
- The token is sent in the `researchmap_session` cookie: `HttpOnly`, `SameSite=Lax`, `Path=/api`, and `Secure` outside development and test.
- A session expires after 30 minutes idle or 12 hours in total.
- Signing out, deactivating the user, or resetting their password revokes sessions immediately.

**CSRF**
- Every `POST`, `PUT`, `PATCH` and `DELETE` from a signed-in session must send the `X-CSRF-Token` header, with the `csrf_token` value from `/me`. Otherwise the request fails with `403 csrf_failed`.

**Failed sign-in**
- Unknown email, wrong password, an inactive account and a locked account all return the same `401 invalid_credentials` response, and take comparable hashing time.
- Five consecutive failures lock the account for 15 minutes. The lock is audited, but the response doesn't reveal it.

## University-email sign-in (RM-094)

This is configured with `EMAIL_SIGN_IN_DOMAINS` (for example `ictuniversity.edu.cm`); it is off when the setting is empty. Only an address whose domain is exactly an allowed domain qualifies. Subdomains and look-alikes get `422 email_domain_not_allowed`.

1. **Request a code.** `POST /auth/email-code` with `{email}` always returns `202 {"status": "accepted"}` for an allowed address, whether or not an account exists.
   - **New address, or an email-code account:** it receives a personal code such as `K7QM-4XPA-9TRC`.
   - **Password account:** it receives an explanation that it signs in with its password.
   - **Inactive account:** it receives nothing.
   - **Asking again** sends a new code that replaces the old one, at most once every 10 minutes.
   - **Mail failure:** if the mail cannot be sent, the response is `503 email_unavailable` and nothing is saved.
2. **Sign in.** `POST /auth/email-code/sign-in` takes `{email, code}`; dashes, spaces and case don't matter in the code. A correct code signs the person in, and the same code works every time.
3. **First sign-in.** When the address has no account yet, a correct code returns `409 enrollment_required`, with `details.departments` (`id`, `name`, `faculty_name`). Repeating the request with `department_id` and `researcher_type` (`bsc_student`, `masters_student` or `faculty_researcher`) creates an account with the `researcher` role in that department and a matching researcher profile. The display name comes from the address (`jane.doe@…` becomes "Jane Doe").

**Failures and lockout:** a wrong code, an unknown address, an inactive or password account, and a locked address all return `401 invalid_credentials`. Five wrong codes lock the address for 15 minutes; an administrator can unlock it.

**Storage:** codes are stored only as Argon2id hashes. Accounts created this way have no password.

**Mail settings:** `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY` (`starttls`, `tls` or `none`; `none` is refused in production), `SMTP_USERNAME`, `SMTP_PASSWORD`, `MAIL_FROM` and `MAIL_FROM_NAME`. `PUBLIC_BASE_URL` adds a sign-in link to the email. Startup fails if a domain is set without `SMTP_HOST` and `MAIL_FROM`. In development, `.env.example` sends all mail to Mailpit at `http://localhost:8025`.

## Forgotten passwords (RM-104)

Owner decisions recorded on #121. Anyone with a password account can reset it from an emailed link. It's on when `PUBLIC_BASE_URL` (where links point) and a mail server (`SMTP_HOST`, `MAIL_FROM`) are both configured, and `PUBLIC_BASE_URL` uses https (plain http only on `localhost`, `127.0.0.1` or `::1`, for development). Otherwise it's off, with a warning in the log, and the sign-in page still says to ask an administrator. `GET /auth/sign-in-options` reports `password_reset_enabled`, and the sign-in page shows "Forgot password?" only then.

| Endpoint | Purpose |
| --- | --- |
| `POST /api/v1/auth/password-reset-requests` | `{"email"}`. Always `202 {"status": "accepted"}`, so it reveals nothing about accounts. An active password account is emailed a link; an account that signs in with a university email code is told so instead; unknown and inactive addresses get nothing. If the email can't be sent, the answer is still `202` (anything else would reveal the account): no link is saved, and the failure is logged. |
| `POST /api/v1/auth/password-resets` | `{"token", "new_password"}`. `204` on success. An invalid, used, cancelled or expired link gets `400 reset_link_invalid`; a weak password gets `422 validation_failed` naming `new_password` and leaves the link usable. |

Both answer `404 password_reset_unavailable` while the feature is off, and neither is an agent tool.

- **The link** is `PUBLIC_BASE_URL/reset-password#token=…`. The token is 256 random bits in the URL fragment, so it never reaches a server log or a `Referer` header; the page removes it from the address bar once read. Only its SHA-256 hash is stored, in `password_reset_tokens` (migration `20261026_0035`).
- **Limits:** a link works once, for 30 minutes. Asking again cancels any earlier unused link. Each account is emailed at most once every 2 minutes and 5 times an hour, whatever the answer says.
- **A reset** sets the new password (same policy as changing it), clears the lockout and failed attempts, ends every session and agent connection (`revoked_reason: password_reset`), and doesn't sign in.
- **Audit:** `identity.password_reset_requested` (for existing accounts, with `outcome` `link_sent` or `email_code_account`) and `identity.password_reset_completed` (actor: the account). Neither the token nor the password is ever recorded.

## Roles, scope and capabilities

A user may hold several role assignments. Each assignment has an organizational scope and effective dates. A session exercises **one active role at a time**, and capabilities come only from that role (least privilege). Switching to an assignment you don't hold, one that is revoked or expired, or one belonging to someone else returns the same `403 role_assignment_unavailable` response. Revoking an assignment clears it from any session using it.

| Role | Scope | Capabilities |
| --- | --- | --- |
| Researcher | Department | `workspace.research` |
| Supervisor | Department | `workspace.supervision`, `workspace.review` |
| Department Coordinator | Department | `workspace.department`, `users.read_scoped` |
| Faculty Administrator / Dean | Faculty | `workspace.faculty`, `users.read_scoped` |
| Research Administrator | Institution | `workspace.research_administration` |
| System Administrator | Institution | `identity.administration`, `users.read_scoped` |

The former Reviewer / Examiner role was retired by RM-100: supervisors also examine, and granting `reviewer` returns `422 unknown_role`. Technical administration grants no academic workspace capability. The frontend may use capabilities to choose navigation, but every rule is enforced by the backend.

**Profile visibility.** `GET /users/{id}` succeeds for:
- your own profile;
- a caller whose active role has `users.read_scoped` and whose scope covers the user's researcher-profile department. Faculty scope covers the faculty's departments; institution scope covers everyone.

Every other case returns the same `404 not_found` as a user that doesn't exist, so records outside your scope are not revealed.

## Organization reference data

`GET /api/v1/faculties`, `/departments?faculty_id=` and `/academic-periods` are available to any signed-in user and return the standard list envelope.

## Privileged administration

Every administration endpoint requires `identity.administration` on the active role. Without it, the endpoint returns `403 forbidden` before looking up any record.

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/admin/users` | Paged user list with valid roles, `sign_in_method` (`password` or `email_code`) and `locked_until` |
| `POST /api/v1/admin/users` | Create a user with a temporary password (`409 email_in_use`) |
| `PATCH /api/v1/admin/users/{id}` | Change display name or status. Deactivation revokes sessions. |
| `POST /api/v1/admin/users/{id}/password` | Set a new temporary password and revoke sessions. Email-code accounts get `409 email_code_account`. |
| `POST /api/v1/admin/users/{id}/unlock` | End a password or email-code lockout early |
| `POST /api/v1/admin/users/{id}/role-assignments` | Grant a role. The scope must match the role's level (`422 invalid_role_scope`); duplicates return `409 role_already_assigned`. |
| `DELETE /api/v1/admin/users/{id}/role-assignments/{assignment_id}` | Revoke an assignment |
| `PUT /api/v1/admin/users/{id}/researcher-profile` | Create or update a researcher profile |

Faculties, departments and academic periods are maintained by the Research Administrator since RM-095; see [reference data](reference-data.md).

Two guards protect administrator access:
- `409 cannot_deactivate_self`: administrators cannot deactivate their own account.
- `409 last_administrator`: at least one active system administrator must remain.

## Audit evidence

Every administration change is written to `audit_records` in the same transaction: user and organization changes, role grants and revocations, and password resets. So are sign-in (with its `method`), sign-out, lockout, unlock, password change, role switching, code requests (`identity.email_code_requested`), code lockouts (`identity.email_code_locked`), accounts created by email sign-in (`identity.user_enrolled_by_email`) and self-service password resets (`identity.password_reset_requested`, `identity.password_reset_completed`). No code is ever recorded.

Each record holds:
- the actor and the actor's active role;
- the action;
- the affected resource;
- the request ID (matching the `X-Request-ID` response header);
- minimal details, with no password material.

A PostgreSQL trigger rejects any `UPDATE` or `DELETE` on the table.

### Searching the audit (RM-102)

Owner decisions of 2026-10-10, recorded on #121. `GET /api/v1/audit-records` is for institution administrators only; every other role gets `403 forbidden`, and the navigation shows Audit only to these two.

| Active role | Sees |
| --- | --- |
| System Administrator | Account, organization and agent records: actions starting `identity.`, `organization.` or `agent.`. |
| Research Administrator | Every other record, across the institution. |

Records an agent caused under another action, such as `proposal.created`, stay with the research administrator and carry `via_agent: true`.

Filters, all optional and combined: `action` (part of the action, ignoring case), `actor_role` (exact role code), `actor_name` (part of the actor's display name, ignoring case), `target_type`, `target_id`, `actor_user_id`, `correlation_id` (the request ID), `occurred_from`, `occurred_to` and `result`. `%` and `_` match literally. Visibility, filters and paging (`page`, `page_size` up to 100) are applied in one query, newest first, so `total` counts exactly the matching records the role may see.

Each item has only `id`, `actor` (`user_id`, `display_name`, `role`), `action`, `target` (`type`, `id`), `occurred_at`, `result`, `correlation_id` and `via_agent`: never the record's details. `result` is the first of the details' `result`, `outcome`, `decision`, `to_status`, `status` or `next_status`, otherwise the action's last part, in lower case.

The Audit page searches by Action, Actor role and Actor name.

## Connected agents (RM-098)

A person can connect an AI agent through MCP and OAuth; see [Agent access](agent-access.md) and ADR-016.

- **Identity:** the agent acts as that person, in the one role chosen at consent, and every rule on this page applies to it.
- **Agent requests:** they carry no session or CSRF token.
- **Refused to agents:** signing out, changing the password and switching role answer agents `403 agent_not_allowed`.
- **Revocation:** deactivating an account or resetting its password revokes its agent connections too.
- **Audit:** records an agent causes carry its connection.

## Operations

```bash
# First administrator; the password is read from the environment, never from arguments.
RESEARCHMAP_BOOTSTRAP_PASSWORD=... python -m app.identity.cli bootstrap-admin \
  --email admin@example.edu --display-name "Admin"

# Demo institution and users (development/test only).
RESEARCHMAP_ENV=development python -m app.identity.cli seed-demo
```

`bootstrap-admin` is refused once an active system administrator exists.

## Browser client

The React client in `frontend/src/features/identity` and `frontend/src/app` works as follows:

- It keeps the session only in the `HttpOnly` cookie.
- It reads `/me` to decide what to render, and sends `X-CSRF-Token` on every change request.
- It sends signed-out visitors to `/sign-in`, and shows the password-change screen while a temporary password is active.
- Navigation comes from the active role's capabilities, and the switcher lists only the roles `/me` returned.
- Switching roles or signing out clears every cached query, so data loaded under one role is never shown under another.
- Routes are not the security boundary. For example, `/admin/users` renders the backend's `403` when the active role lacks `identity.administration`.
