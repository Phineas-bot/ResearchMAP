# Identity and authorization (RM-013)

This page documents how identity endpoints behave. The endpoint baseline is `../baseline/03-rest-api-contract.md` §2 and §4. All failures use the error envelope described in `api-contract.md`.

## Sign-in and sessions

V1 uses ResearchMAP accounts that administrators create; there is no self-registration. Institutional SSO will be added once the provider is named. Passwords are hashed with Argon2id and must be 12 to 256 characters with no leading or trailing whitespace. Accounts created or reset by an administrator carry a temporary password: until the user changes it, every endpoint except `/me`, `/auth/password` and `/auth/sign-out` returns `403 password_change_required`.

| Method and path | Purpose |
| --- | --- |
| `POST /api/v1/auth/sign-in` | Sign in with email and password. Sets the session cookie and returns the `/me` payload. |
| `POST /api/v1/auth/sign-out` | Revoke the current session and clear the cookie. |
| `POST /api/v1/auth/password` | Change your own password. Revokes your other sessions. |
| `GET /api/v1/me` | Your identity, valid roles, active role, capabilities, researcher profile and CSRF token. |
| `PUT /api/v1/me/active-role` | Switch the active role to one of your own valid assignments. |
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

## Roles, scope and capabilities

A user may hold several role assignments. Each assignment has an organizational scope and effective dates. A session exercises **one active role at a time**, and capabilities come only from that role (least privilege). Switching to an assignment you don't hold, one that is revoked or expired, or one belonging to someone else returns the same `403 role_assignment_unavailable` response. Revoking an assignment clears it from any session using it.

| Role | Scope | Capabilities |
| --- | --- | --- |
| Researcher | Department | `workspace.research` |
| Supervisor | Department | `workspace.supervision` |
| Reviewer / Examiner | Department | `workspace.review` |
| Department Coordinator | Department | `workspace.department`, `users.read_scoped` |
| Faculty Administrator / Dean | Faculty | `workspace.faculty`, `users.read_scoped` |
| Research Administrator | Institution | `workspace.research_administration` |
| System Administrator | Institution | `identity.administration`, `users.read_scoped` |

Technical administration grants no academic workspace capability. The frontend may use capabilities to choose navigation, but every rule is enforced by the backend.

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
| `GET /api/v1/admin/users` | Paged user list with valid roles |
| `POST /api/v1/admin/users` | Create a user with a temporary password (`409 email_in_use`) |
| `PATCH /api/v1/admin/users/{id}` | Change display name or status. Deactivation revokes sessions. |
| `POST /api/v1/admin/users/{id}/password` | Set a new temporary password and revoke sessions |
| `POST /api/v1/admin/users/{id}/role-assignments` | Grant a role. The scope must match the role's level (`422 invalid_role_scope`); duplicates return `409 role_already_assigned`. |
| `DELETE /api/v1/admin/users/{id}/role-assignments/{assignment_id}` | Revoke an assignment |
| `PUT /api/v1/admin/users/{id}/researcher-profile` | Create or update a researcher profile |
| `POST /api/v1/admin/faculties`, `/admin/departments`, `/admin/academic-periods` | Create organization units (`409 code_in_use`) |

Two guards protect administrator access:
- `409 cannot_deactivate_self`: administrators cannot deactivate their own account.
- `409 last_administrator`: at least one active system administrator must remain.

## Audit evidence

Every administration change is written to `audit_records` in the same transaction: user and organization changes, role grants and revocations, and password resets. So are sign-in, sign-out, lockout, password change and role switching.

Each record holds:
- the actor and the actor's active role;
- the action;
- the affected resource;
- the request ID (matching the `X-Request-ID` response header);
- minimal details, with no password material.

A PostgreSQL trigger rejects any `UPDATE` or `DELETE` on the table.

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
