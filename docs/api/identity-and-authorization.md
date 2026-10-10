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

Every administration change is written to `audit_records` in the same transaction: user and organization changes, role grants and revocations, and password resets. So are sign-in (with its `method`), sign-out, lockout, unlock, password change, role switching, code requests (`identity.email_code_requested`), code lockouts (`identity.email_code_locked`) and accounts created by email sign-in (`identity.user_enrolled_by_email`). No code is ever recorded.

Each record holds:
- the actor and the actor's active role;
- the action;
- the affected resource;
- the request ID (matching the `X-Request-ID` response header);
- minimal details, with no password material.

A PostgreSQL trigger rejects any `UPDATE` or `DELETE` on the table.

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
