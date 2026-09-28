# ResearchWorks and their workflows (RM-024)

An approved proposal becomes a ResearchWork ([proposal-decisions.md](proposal-decisions.md)). Each ResearchWork follows one versioned workflow from the approved templates in `docs/product/v1-implementation-policies.md`, section 1.2. Authority follows section 1.3, as approved on issue #20. The endpoint baseline is `../baseline/03-rest-api-contract.md` §6. All failures use the error envelope described in `api-contract.md`.

## Templates

- **Versions:**
  - One version per research type is active.
  - New versions arrive only through reviewed data migrations. There is no runtime editor or activation API.
  - A version's stages and transitions never change once a workflow uses it. Retiring the version is the only change allowed.
  - PostgreSQL triggers and a partial unique index enforce these rules.
- **Pinning:**
  - Approval attaches the research type's active version, in the same transaction that creates the ResearchWork.
  - Migration `20260929_0008` attached version 1 to every ResearchWork that existed before it.
  - Each workflow starts at `ACTIVE_RESEARCH` and stays on its version: a later version never rewrites it.
- **Authority:** whoever is responsible for the current stage completes it.
  - Actions marked * need a comment of 10 to 2,000 characters after trimming. Other comments are optional and capped at 2,000 characters.
  - Reaching `COMPLETED` or `ARCHIVED` sets the ResearchWork's status to `completed` or `archived`.

| Template | Stage | Who acts | Actions → next stage |
| --- | --- | --- | --- |
| BSc project | `ACTIVE_RESEARCH` | Researcher (owner) | `START_DRAFT_SUBMISSION` → `DRAFT_SUBMISSION` |
| | `DRAFT_SUBMISSION` | Researcher (owner) | `SUBMIT_DRAFT` → `SUPERVISOR_REVIEW` |
| | `SUPERVISOR_REVIEW` | Assigned supervisor | `REQUEST_SUPERVISOR_CORRECTIONS`* → `CORRECTIONS`; `RECOMMEND_FINAL_SUBMISSION` → `FINAL_SUBMISSION` |
| | `CORRECTIONS` | Researcher (owner) | `SUBMIT_CORRECTIONS` → `SUPERVISOR_REVIEW` |
| | `FINAL_SUBMISSION` | Researcher (owner) | `SUBMIT_FINAL_VERSION` → `FINAL_REVIEW` |
| | `FINAL_REVIEW` | Faculty Administrator / Dean | `GIVE_FINAL_APPROVAL` → `COMPLETED`; `REQUEST_FINAL_CORRECTIONS`* → `CORRECTIONS` |
| | `COMPLETED` | Research Administrator | `ARCHIVE` → `ARCHIVED` |
| Master's thesis | `ACTIVE_RESEARCH` | Researcher (owner) | `REQUEST_PROGRESS_REVIEW` → `PROGRESS_REVIEW` |
| | `PROGRESS_REVIEW` | Department Coordinator | `APPROVE_PROGRESSION` → `DISSERTATION_SUBMISSION`; `CONTINUE_RESEARCH`* → `ACTIVE_RESEARCH` |
| | `DISSERTATION_SUBMISSION` | Researcher (owner) | `SUBMIT_DISSERTATION` → `EXAMINER_REVIEW` |
| | `EXAMINER_REVIEW` | Assigned examiner | `REQUEST_EXAMINER_CORRECTIONS`* → `CORRECTIONS`; `RECOMMEND_APPROVAL` → `FINAL_APPROVAL` |
| | `CORRECTIONS` | Researcher (owner) | `SUBMIT_CORRECTIONS` → `EXAMINER_REVIEW` |
| | `FINAL_APPROVAL` | Faculty Administrator / Dean | `GIVE_FINAL_APPROVAL` → `COMPLETED`; `REQUEST_FINAL_CORRECTIONS`* → `CORRECTIONS` |
| | `COMPLETED` | Research Administrator | `ARCHIVE` → `ARCHIVED` |
| Faculty research | `ACTIVE_RESEARCH` | Researcher (owner) | `START_OUTPUT_SUBMISSION` → `OUTPUT_SUBMISSION` |
| | `OUTPUT_SUBMISSION` | Researcher (owner) | `SUBMIT_OUTPUT` → `FACULTY_REVIEW` |
| | `FACULTY_REVIEW` | Faculty Administrator / Dean | `APPROVE` → `COMPLETED`; `REQUEST_FACULTY_CORRECTIONS`* → `CORRECTIONS` |
| | `CORRECTIONS` | Researcher (owner) | `SUBMIT_CORRECTIONS` → `FACULTY_REVIEW` |
| | `COMPLETED` | Research Administrator | `ARCHIVE` → `ARCHIVED` |

Faculty Administrators / Deans act only within the faculty that owns the work.

## Rules

- **Visibility:** decided at query time.
  - The owner sees their work while acting in a role with `workspace.research` for its department.
  - Department Coordinators see their department's work.
  - Faculty Administrators / Deans see their faculty's work.
  - Research Administrators see work only once it is completed or archived.
  - Everyone else gets `404`, as for a missing work. This includes system administrators, other departments and faculties, and supervisors or examiners.
- **Assignments:** supervisor and examiner transitions need an assignment, which arrives with RM-025. Until then nobody can perform them, and nobody stands in for them. The workflow reports `awaiting_assignment: true`.
- **Self-review:** staff may perform owner actions on their own work through their researcher role. They never review, recommend, approve or archive their own work with a staff role; another authorized person must.
- **Submissions:** submission actions record the researcher's step only. They create no files and no `SubmissionVersion` records; RM-031 attaches versions later.
- **Revision:** every transition increments the workflow's `revision`. A request names the revision it was based on, because a workflow can return to an earlier stage.
- **Retries:** every transition carries an `Idempotency-Key` header of 8 to 100 visible ASCII characters. A key belongs to the actor.
  - A retry returns the recorded result with `200` only when the key, actor, workflow revision, action and normalized comment all match.
  - Reusing a key with different input returns `409`.
- **Concurrency:** the workflow row is locked for the whole request. Concurrent requests based on the same revision record exactly one transition.
- **Denials:** a refused request writes no history, audit record or event.
- **History:** append-only. A PostgreSQL trigger rejects updates and deletes. Workflows are never deleted and keep their ResearchWork and template version.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/research-works/{id}` | The ResearchWork: title, type, status, department, owner, the proposal and approved revision it came from, and the caller's `audience` |
| `GET /api/v1/research-works/{id}/workflow` | The template version, the stages with their state, the current stage and `revision`, who it is waiting for, the caller's available `actions`, and the full `history`, newest first |
| `POST /api/v1/research-works/{id}/transitions` | Perform one action: `{"action": "SUBMIT_DRAFT", "workflow_revision": 1, "comment": string \| null}`. Needs the `Idempotency-Key` and `X-CSRF-Token` headers. Returns the updated workflow with `201`, or `200` for a retry. |

Each stage has a `state`:
- `done`: already passed;
- `current`: the stage the workflow is at;
- `upcoming`: still ahead;
- `skipped`: behind the current stage and never entered, such as corrections that were not needed.

Each history entry records the action, the stages it moved between, the actor and their role, the comment and the time. The first entry, revision 0, is the start: it has no action and names the person who approved the proposal.

| Response | When |
| --- | --- |
| `401 authentication_required` | Not signed in |
| `404 not_found` | The work does not exist, or the caller may not see it |
| `403 workflow_action_not_permitted` | The caller can see the work but has no authority for the action. For supervisor and examiner actions, `details.awaiting_assignment` names the missing role. |
| `403 self_review_forbidden` | A staff action on the caller's own work |
| `403 csrf_failed` | The CSRF token is missing or wrong |
| `409 idempotency_key_reused` | The key was already used for a different request |
| `409 workflow_revision_changed` | The workflow moved on since the caller loaded it. `details` gives the current revision and stage. |
| `409 workflow_transition_not_allowed` | The action does not leave the current stage |
| `422 transition_invalid` | The action is not in this workflow, or the comment breaks the rules. `details.field_errors` names the field. |
| `422 validation_failed` | The request or the `Idempotency-Key` header is malformed |

## Audit and events

The history entry, the new stage and revision, any ResearchWork status change, the audit record and the event commit in one transaction.

- **Audit `research_work.transitioned`:** the actor and role, the action, the previous and next stage, the previous and new revision, the previous and new ResearchWork status, the template ID and version, the research type, the department and faculty, the policy version, and whether a comment was recorded.
- **Audit `research_work.created`:** now also records the workflow template and version, and the first stage.
- **Event `research_lifecycle.workflow_transitioned`**, version 1: the ResearchWork, workflow, template and version, action, stages, revision, department, owner and time. It carries no comment text.

## Browser client

`frontend/src/features/research_works` shows `/research-works/{id}`:
- the title, status, research type and department, and who can see the work;
- the stage tracker;
- the full history, newest first, with exact times and comments;
- a Next step panel with the caller's actions and a comment field. Until RM-025 it says a stage is awaiting assignment of a supervisor or examiner, without implying anyone is assigned.

The researcher's approval notice and the coordinator's recorded decision link to the page. ResearchWork lists and dashboards come with RM-025.
