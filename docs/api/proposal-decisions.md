# Proposal decisions and ResearchWork creation (RM-023)

A Department Coordinator approves, rejects or requests revision of one exact submitted proposal revision. Approval creates exactly one ResearchWork from that revision. Authority follows `docs/product/v1-implementation-policies.md`, section 1.3. Proposal states and resubmission are described in [proposals.md](proposals.md).

## Rules

- **Who decides:** only an active Department Coordinator of the proposal's department, and never on a proposal they own.
- **One outcome per revision:** each submitted revision receives exactly one outcome.
  - `approve` ends the proposal as `APPROVED` and creates its ResearchWork.
  - `reject` ends the proposal as `REJECTED`.
  - `request_revision` returns it to the owner as `REVISION_REQUESTED`. A later revision can then be submitted and reviewed.
- **Rationale:** `reject` and `request_revision` require a rationale of 10 to 2,000 characters after trimming. An approval note is optional and capped at 2,000 characters. Line endings are normalized and surrounding space is trimmed before the rationale is checked and stored.
- **Retries:** a request is an idempotent retry only when the revision, the actor, the decision and the normalized rationale all match. It then returns the recorded outcome with `200`. Any other request for a decided revision, including one from a second coordinator, gets `409`.
- **Concurrency:** the proposal row is locked from the lookup to the commit, and a unique constraint allows one decision per revision. Concurrent approvals therefore create exactly one decision and one ResearchWork.
- **ResearchWork:**
  - It is built from the exact approved revision: its title comes from that revision, and its type, department and owner from the proposal, which never change after creation.
  - It starts `active`.
  - It records the proposal, the revision and the decision it came from. A PostgreSQL trigger rejects any change to that provenance and any delete.
  - In the same transaction it starts its workflow at `ACTIVE_RESEARCH`, pinned to the research type's active template version. See [research-works.md](research-works.md).
- **Immutability:** decisions are append-only; a PostgreSQL trigger rejects updates and deletes.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `POST /api/v1/proposal-versions/{id}/reviews` | Record a decision on this submitted revision: `{"decision": "approve" \| "request_revision" \| "reject", "rationale": string \| null}`. Returns `201` with the decision, or `200` for an exact retry. |
| `GET /api/v1/proposals/{id}/decisions` | Every decision on the proposal, newest first, for its owner and the department's coordinators |

A decision response includes:
- the proposal and revision, with the revision number;
- the decision and its rationale;
- `decided_by` (`id`, `display_name`) and `decided_by_role`;
- the previous and next status, the policy version and the time;
- `research_work` (`id`, `title`, `research_type`, `status`, `proposal_version_id`, `created_at`) for an approval, otherwise `null`.

| Response | When |
| --- | --- |
| `401 authentication_required` | Not signed in |
| `403 forbidden` | The active role has neither `workspace.research` nor `workspace.department` |
| `404 not_found` | The caller may not read the revision. This covers another department's proposals, drafts, and revisions other than the one currently submitted, for coordinators. |
| `403 decision_not_permitted` | The caller can read the proposal but is not its department's coordinator, for example its owner |
| `403 self_decision_forbidden` | The coordinator owns the proposal |
| `422 decision_invalid` | The rationale breaks the rules above. `details.field_errors` names the field. |
| `409 proposal_already_decided` | The revision already has a different outcome, or one recorded by another coordinator |
| `409 revision_not_under_review` | The revision is not awaiting a decision |

Every decision needs the `X-CSRF-Token` header.

## Audit and events

The decision, the proposal transition, any ResearchWork, the audit records and the events commit in one transaction.

- **Audit `proposal.decided`:** the actor and their role, the decision ID, the decision, the revision ID and number, the previous and next status, the department and faculty, the policy version (`v1-implementation-policies@2026-09-21`), whether a rationale was recorded, and the ResearchWork ID.
- **Audit `research_work.created`:** records the ResearchWork's provenance, the policy version, and the workflow template, version and first stage. It is written on approval only.
- **Event `review_supervision.proposal_decided`**, version 1: the decision, proposal and revision, the outcome, the next status, the department, the owner and any ResearchWork. It carries no rationale or research text.
- **Event `research_lifecycle.research_work_created`**, version 1: the ResearchWork, proposal, revision and decision, the department, the research type and the owner.

Notification delivery (RM-072) will consume the events.

## Module boundaries

`review_supervision` owns decisions and changes proposals only through `research_lifecycle.public`:
- `decision_target()` locks the proposal and reports the caller's access;
- `apply_proposal_decision()` performs the transition and creates the ResearchWork.

`research_lifecycle` never imports `review_supervision`. The ResearchWork keeps the decision ID without a foreign key, so neither module's schema depends on the other.

## Browser client

- **Coordinator review page:** a Decision panel beside the submitted revision and its related-work check. It holds the three choices, the rationale with a character count and the rules above, and a notice that approval and rejection are final. Afterwards the panel shows the recorded decision.
- **Review queue:** To review, Awaiting resubmission and Decided tabs.
- **Researcher proposal page:**
  - a revision request shows who asked, when and why, with "Resubmit for review" and "Edit draft";
  - an approval shows the ResearchWork it created, linked to its page;
  - a rejection shows its reason and a link to start a new proposal.
