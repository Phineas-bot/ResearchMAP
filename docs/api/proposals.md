# Proposal drafts and revisions (RM-020)

This page documents how the proposal endpoints behave. The endpoint baseline is `../baseline/03-rest-api-contract.md` §5. All failures use the error envelope described in `api-contract.md`. Submission, review decisions and overlap analysis are out of scope for this slice.

## Model

- **Proposal (mutable head).** A proposal records its owner, department, research type (`BSC_PROJECT`, `MASTERS_THESIS` or `FACULTY_RESEARCH`), status and title, plus a pointer to its current revision. It is created with status `draft`, and the department comes from the owner's active Researcher role.
- **Revision (immutable).** Every save appends a revision numbered 1, 2, 3 and so on. Each revision holds the title, abstract, keywords and methodology summary as they were saved. A PostgreSQL trigger rejects any `UPDATE` or `DELETE`, so an earlier revision always reads back exactly as it was saved.

## Visibility

In this slice, a draft is visible only to its owner. The owner must be acting in an active role with `workspace.research` whose department is the proposal's department.

| Caller | Outcome |
| --- | --- |
| Not signed in | `401 authentication_required` |
| Active role without `workspace.research` (for example Supervisor or Coordinator) | `403 forbidden` on every proposal endpoint |
| Any other user, or the owner acting in another department | `404 not_found`, identical to a missing proposal; lists exclude it |

### Approved visibility policy by status

The product owner approved this policy on 2026-09-26. Submission is the boundary where a proposal enters the review queue. Later slices must implement the other statuses as listed here.

| Status | Who may see it | Implemented |
| --- | --- | --- |
| `DRAFT` | The owner only, acting in the Researcher role for the proposal's department | Yes (this slice) |
| `SUBMITTED` / `UNDER_REVIEW` | The authorized coordinator for the proposal's department, plus explicitly assigned reviewers; the owner keeps access | With submission (RM-021) |
| `REVISION_REQUESTED` | The coordinator keeps the previously submitted revision. The owner's new working draft stays private until it is resubmitted. | With the review decision |
| `APPROVED` / `REJECTED` | Visible within the authorized organizational scope, subject to the retention policy | With the review decision |

**Drafts never leak.** Before submission, drafts are excluded from coordinator and reviewer search results, counts, notifications and dashboards, so titles and research topics are not exposed. Any future aggregate or queue query must filter out drafts at query time, not after retrieval. In this slice that holds because `GET /proposals` returns only the caller's own drafts, and roles without `workspace.research` receive `403`.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/proposals` | Your proposals in the active scope, newest first, with the standard list envelope |
| `POST /api/v1/proposals` | Create a draft and its revision 1 (`201`) |
| `GET /api/v1/proposals/{id}` | Proposal, current revision, and ordered revision history |
| `POST /api/v1/proposals/{id}/versions` | Save the next immutable revision (`201`) |
| `GET /api/v1/proposal-versions/{id}` | One earlier revision, exactly as saved |

**Saving a revision.** The request sends `base_version_number`, the revision being edited, together with the full content.

- `409 stale_revision`: a newer revision exists, for example one saved from another tab. Reload before saving.
- `409 revision_unchanged`: the content is identical to the current revision.
- `409 proposal_not_editable`: the proposal is no longer a draft.

**Validation (`422`).**

- The title is required and at most 300 characters, after trimming.
- The abstract and methodology summary are each at most 5,000 characters.
- There can be at most 10 keywords, each 1 to 50 characters and unique regardless of case.
- Unknown fields are rejected.

Creating a proposal and saving a revision each write an audit record (`proposal.created`, `proposal.revision_saved`) with the revision number and request ID. Every change needs the `X-CSRF-Token` header (see `identity-and-authorization.md`).

## Browser client

`frontend/src/features/proposals` provides:

- the list (`/proposals`);
- the new-draft editor (`/proposals/new`);
- the detail page with revision history (`/proposals/{id}`);
- the revision editor (`/proposals/{id}/edit`), which offers "Load the latest revision" after a stale save;
- a read-only view of an earlier revision (`/proposals/{id}/revisions/{revisionId}`).

Each view has loading, empty, not-found and failure states. Client-side validation mirrors the server rules for fast feedback, and the server's field errors are shown as returned.
