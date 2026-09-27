# Proposals: drafts, revisions and submission (RM-020, RM-021)

This page documents how the proposal endpoints behave. The endpoint baseline is `../baseline/03-rest-api-contract.md` §5. All failures use the error envelope described in `api-contract.md`. Review decisions and overlap analysis are out of scope so far.

## Model

- **Proposal (mutable head).** A proposal records:
  - its owner and department (from the owner's active Researcher role);
  - its research type: `BSC_PROJECT`, `MASTERS_THESIS` or `FACULTY_RESEARCH`;
  - its status and title;
  - a pointer to its current revision.

  It starts as `draft`. Submission sets `submitted_at`, `submitted_by` and `submitted_version_id` together with the status `submitted`. A database check rejects any other combination, so a half-applied submission cannot be stored.
- **Revision (immutable).** Every save appends a revision numbered 1, 2, 3 and so on. Each revision holds the title, abstract, keywords and methodology summary as they were saved. A PostgreSQL trigger rejects any `UPDATE` or `DELETE`, so an earlier revision always reads back exactly as it was saved.

## Visibility

| Status | Who may see it | Implemented |
| --- | --- | --- |
| `DRAFT` | The owner only, acting in the Researcher role for the proposal's department | Yes (RM-020) |
| `SUBMITTED` / `UNDER_REVIEW` | Active Department Coordinators for exactly the proposal's department, plus explicitly assigned reviewers. The owner keeps access. | `SUBMITTED` for coordinators (RM-021). Reviewer access and `UNDER_REVIEW` come with RM-025. |
| `REVISION_REQUESTED` | The coordinator keeps the previously submitted revision. The owner's new working draft stays private until it is resubmitted. | With the review decision |
| `APPROVED` / `REJECTED` | Visible within the authorized organizational scope, subject to the retention policy | With the review decision |

The product owner approved this policy on 2026-09-26. Submission is the boundary where a proposal enters the review queue.

- **The owner** must act in an active role with `workspace.research` whose department is the proposal's department. They see every revision.
- **A Department Coordinator** (an active role with `workspace.department`) sees submitted proposals in exactly their department, and only the submitted revision. Titles, revision numbers and times in their responses come from that revision, never from the owner's working state.

| Caller | Outcome |
| --- | --- |
| Not signed in | `401 authentication_required` |
| Active role with neither `workspace.research` nor `workspace.department` | `403 forbidden` on every proposal endpoint |
| Department Coordinator | Read access to submitted proposals as above; `403 forbidden` on every write |
| Anyone else, or the owner acting in another department | `404 not_found`, identical to a missing proposal; lists exclude it |

**Drafts never leak.** Drafts are excluded from coordinator and reviewer results, counts, notifications and dashboards, so titles and research topics are not exposed before submission. The coordinator's list filters on `status = 'submitted'` and their department in the query itself, not after retrieval. Any future aggregate or queue query must do the same.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/proposals` | For the owner: their proposals in the active scope, newest first. For a coordinator: the review queue of submitted proposals in their department, oldest submission first. Both use the standard list envelope. |
| `POST /api/v1/proposals` | Create a draft and its revision 1 (`201`) |
| `GET /api/v1/proposals/{id}` | Proposal, its current revision and the history the caller may read |
| `POST /api/v1/proposals/{id}/versions` | Save the next immutable revision (`201`) |
| `POST /api/v1/proposals/{id}/submit` | Submit the current revision for review (`200`) |
| `GET /api/v1/proposal-versions/{id}` | One revision, exactly as saved |

Proposal responses include `owner` (`id`, `display_name`), `submitted_at` and `submitted_version_number`. The last two are `null` for a draft.

**Saving a revision.** The request sends `base_version_number`, the revision being edited, together with the full content.

- `409 stale_revision`: a newer revision exists, for example one saved from another tab. Reload before saving.
- `409 revision_unchanged`: the content is identical to the current revision.
- `409 proposal_not_editable`: the proposal is no longer a draft. Submitted proposals are frozen.

**Submitting.** The request sends `base_version_number`, the revision being submitted. The status, submission fields, audit record and event are written in one transaction, and a row lock makes concurrent submissions of one proposal serial. A proposal can be submitted once, and there is no withdrawal; a separate explicit transition may add one later.

| Response | When |
| --- | --- |
| `404 not_found` | The caller is not the owner acting in their Researcher role for the proposal's department |
| `409 proposal_already_submitted` | The proposal is not a draft. A retried request gets this answer without any duplicate effect. |
| `409 stale_revision` | A newer revision was saved |
| `422 proposal_incomplete` | The revision lacks a nonblank title, abstract or methodology summary, or at least one keyword. `details.field_errors` lists each missing field. |
| `409 department_unavailable` | The proposal's department no longer exists or is inactive |

Successful submission writes the audit record `proposal.submitted` (with the revision number and ID) and appends the `research_lifecycle.proposal_submitted` outbox event, version 1:

- **Payload:** the proposal and revision IDs, the revision number, the department, the research type, the owner and the submission time. It never includes titles or text.
- **Actor:** `user:<id>`.
- **Correlation ID:** the request ID.

Notification delivery (RM-072) will consume the event. Viewing a submitted proposal never changes its status.

**Validation (`422`).**

- The title is required and at most 300 characters, after trimming.
- The abstract and methodology summary are each at most 5,000 characters.
- There can be at most 10 keywords, each 1 to 50 characters and unique regardless of case.
- Unknown fields are rejected.

Creating a proposal, saving a revision and submitting each write an audit record with the revision number and request ID. Every change needs the `X-CSRF-Token` header (see `identity-and-authorization.md`).

## Browser client

`frontend/src/features/proposals` provides:

- the list (`/proposals`);
- the new-draft editor (`/proposals/new`);
- the detail page with revision history (`/proposals/{id}`);
- the revision editor (`/proposals/{id}/edit`), which offers "Load the latest revision" after a stale save;
- the review-and-submit page (`/proposals/{id}/submit`), which checks completeness and states who will see the proposal;
- a read-only view of an earlier revision (`/proposals/{id}/revisions/{revisionId}`).

`frontend/src/features/reviews` gives Department Coordinators the review queue (`/review-queue`) and a read-only view of each submitted proposal (`/review-queue/{id}`).

Each view has loading, empty, not-found and failure states. Client-side validation mirrors the server rules for fast feedback, and the server's field errors are shown as returned.

Related-work checks on proposal revisions are described in [related-work.md](related-work.md).
