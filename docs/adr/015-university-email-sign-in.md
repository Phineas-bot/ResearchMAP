# ADR-015: University-email sign-in with an emailed personal code

- Status: Accepted
- Date: 2026-10-05
- Owners: ResearchMAP project owner
- Related issue: RM-094 (#94)

## Context

V1 accounts were created by an administrator with a temporary password. That does not scale to a student body: every account needs an administrator, a password handed over, and resets that only an administrator can do.

Institutional single sign-on (OIDC or SAML against the university's identity provider) is the intended long-term answer. The university's provider is not yet known. The owner wants students to sign in now with their university email, any address at `ictuniversity.edu.cm`, and accepts a deliberately simple mechanism for V1.

Checking only the email's domain would let anyone act as anyone at that domain. Something has to prove the person reads that mailbox.

## Decision

- **Allowed addresses:** an address whose domain exactly equals a configured domain (`EMAIL_SIGN_IN_DOMAINS`, case-insensitive) may request an **emailed personal code**. Subdomains, look-alikes and suffixes never match. With no domain configured, the feature is off.
- **The code:**
  - 12 characters from a 32-symbol alphabet with no `0`/`O`/`1`/`I`, about 60 bits;
  - stored only as an Argon2id hash, in `email_sign_in_codes`, one row per address;
  - the same code signs the person in every time;
  - asking for a new one replaces it, at most every 10 minutes per address;
  - five wrong codes lock the address for 15 minutes, as for passwords.
- **First sign-in:** the code is checked first, then the person chooses a department and researcher type. The account is then created with the `researcher` role in that department and a matching researcher profile. No one approves it (owner decision). A researcher sees only their own and their team's work, so this grants no access to other people's research.
- **No disclosure:** a code request always gets the same answer for an allowed address. Only a correct code, which proves mailbox ownership, reveals whether an account exists.
- **One sign-in method per account:** accounts created this way have no password. Administrator-created password accounts keep their password. A code request for a password account emails an explanation instead of a code.
- **Outgoing email:** a replaceable `MailSender` gateway in `integrations` (ADR-013) sends plain-text email over SMTP. Settings and credentials come from the environment and never appear in logs, audit records or responses. The email is sent before the transaction commits, so a delivery failure leaves no code and no account behind.
- **Development and tests:** they use a Mailpit container, which never delivers mail.
- **Remembered role:** a session starts in the role the person last switched to, while it is still valid (`users.last_active_role_assignment_id`).

## Consequences

- Students sign in without an administrator. Lost codes are replaced by the student, so administrators only unlock or correct profiles.
- Security rests on the university mailbox, which the university protects with its own sign-in. Anyone who can read a student's mail, now or later, can sign in as that student. The code does not expire, by owner decision. This is weaker than SSO and is accepted for V1.
- ResearchMAP now depends on an outgoing mail server for this feature. If it is down, new codes cannot be sent; existing codes keep working.
- The new endpoints are anonymous. The audit trail records code requests, account creation, sign-ins with their method, lockouts and unlocks.
- The migration adds one table and one column. Its downgrade refuses while accounts without a password exist, because they could no longer sign in.

## Alternatives considered

- **Domain check only:** rejected, because it allows trivial impersonation.
- **Self-registration with a password and an email-verification link:** rejected, because it brings back passwords and their resets.
- **A fresh one-time code at every sign-in:** more secure, but the owner chose a reusable personal code for simplicity.
- **An access-request queue for coordinators:** rejected by the owner for V1.
- **Real SSO now:** blocked until the university names its identity provider.

## Rollout and rollback

- **Rollout:**
  - The feature is off until `EMAIL_SIGN_IN_DOMAINS` is set.
  - Startup refuses a configured domain without `SMTP_HOST` and `MAIL_FROM`, and production refuses unencrypted SMTP.
  - Enable it with Mailpit in development, then point SMTP at the pilot's mail account.
- **Rollback:** clear `EMAIL_SIGN_IN_DOMAINS`. Existing code accounts then cannot sign in until an administrator gives them a password or the feature returns.
- **SSO later:** a new provider can authenticate the same accounts by email or subject, with no data migration.

## Approval record

Accepted by the ResearchMAP project owner (decision owner) on 2026-10-05, as part of the RM-094 implementation plan approved "with defaults" and recorded on issue #94 before implementation. The domain, code reuse, automatic researcher role and department choice are owner decisions from the same day.
