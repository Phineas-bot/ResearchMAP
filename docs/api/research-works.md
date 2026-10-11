# ResearchWorks: workflows, teams and portfolios (RM-024, RM-025)

An approved proposal becomes a ResearchWork ([proposal-decisions.md](proposal-decisions.md)). Each ResearchWork follows one versioned workflow from the approved templates in `docs/product/v1-implementation-policies.md`, section 1.2. Authority follows section 1.3, as approved on issues #20 and #21. The endpoint baseline is `../baseline/03-rest-api-contract.md` §6. All failures use the error envelope described in `api-contract.md`.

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
  - The assigned supervisor or examiner sees the work while acting in that role in its department.
  - Active co-researchers see the work while acting in a role with `workspace.research` for its department.
  - Research Administrators see work only once it is completed or archived.
  - Everyone else gets `404`, as for a missing work. This includes system administrators, other departments and faculties, unassigned supervisors and examiners, and people whose assignment or participation has ended.
- **Assignments:** supervisor and examiner transitions need an eligible assignee: an unended assignment whose holder has the matching role in the work's department now. Only that person, acting in that role, performs them, and nobody stands in for them. Without one, the workflow reports `awaiting_assignment: true`.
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
| `POST /api/v1/research-works/{id}/transitions` | Perform one action: `{"action": "START_DRAFT_SUBMISSION", "workflow_revision": 0, "comment": string \| null}`. Needs the `Idempotency-Key` and `X-CSRF-Token` headers. Returns the updated workflow with `201`, or `200` for a retry. |

Actions that submit a deliverable are marked `requires_submission: true`. They need a clean file bound to the step, so this endpoint refuses them with `409 submission_file_required`; they are performed through `POST /api/v1/submissions/{id}/submit` ([outputs-and-submissions.md](outputs-and-submissions.md#submitting)), which applies the same workflow rules. The step's `research_work.transitioned` audit record then names the bound version.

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
| `409 submission_file_required` | The action submits a deliverable; use the submission's submit endpoint |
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
- a Next step panel with the caller's actions and a comment field. When a supervisor or examiner stage has no eligible assignee, it says the stage is awaiting assignment, without implying anyone is assigned.

The researcher's approval notice, the coordinator's recorded decision and the research portfolio link to the page. Its deliverables and outputs are described in [outputs-and-submissions.md](outputs-and-submissions.md).

## Teams (RM-025)

`research_lifecycle` owns ResearchWork-level participants, supervisors and examiners. Assignments to review a specific submission belong to `review_supervision` (RM-041).

- **Lead researcher:** the owner.
  - The system records this participation with every ResearchWork, and migration `20260930_0009` backfilled it for existing works.
  - It can't be ended or changed through the endpoints (`409 lead_researcher_fixed`).
- **Who changes the team:** only the Department Coordinator of the work's department, while the work is active.
- **Co-researchers:**
  - They must hold the Researcher role in the department.
  - They can view the work and have no workflow authority in V1.
- **Supervisors and examiners:**
  - Both hold the Supervisor role in the department: supervisors also examine (RM-100).
  - Each work has at most one active supervisor and one active examiner. The same person may hold both positions; each stage is decided by whoever holds the position it needs.
- **Conflicts:**
  - The owner and active co-researchers are never assigned.
  - Nobody holds the same position twice (`409 assignment_conflict`).
  - An assignee is never added as a co-researcher.
- **Eligibility:**
  - An assignment gives authority only while its holder has the matching role in the department now.
  - When that role is revoked, access ends at once. The assignment stays recorded but shows `eligible: false` to coordinators and Deans, counts as missing, and can be replaced.
- **History:**
  - Nothing is deleted or overwritten. Ending records when, by whom and why (a trimmed reason of 10 to 2,000 characters), once.
  - Replacing ends the old assignment and creates the new one in one transaction. A failed replacement leaves the original intact.
  - PostgreSQL triggers and partial unique indexes enforce these rules.
- **Reasons:** only the department's coordinators and the faculty's administrators read why something ended. Others see that it ended and when.
- **Commands:** every command carries an `Idempotency-Key` header and the `team_revision` it was based on.
  - An exact retry returns the original result.
  - A changed payload under the same key returns `409 idempotency_key_reused`.
  - A stale revision returns `409 team_revision_changed`.
  - The work row is locked for the whole command.

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/research-works/{id}/team` | Participants and assignments, current and past, with `team_revision` and whether the caller may change the team |
| `GET /api/v1/research-works/{id}/participants` | Participations, oldest first, including ended ones |
| `POST /api/v1/research-works/{id}/participants` | Add a co-researcher: `{"user_id", "team_revision"}`. Returns `201`, or `200` for a retry. |
| `POST /api/v1/research-works/{id}/participants/{participant_id}/end` | End a co-researcher's participation: `{"reason", "team_revision"}` |
| `GET /api/v1/research-works/{id}/assignments` | Supervisor and examiner assignments, oldest first, including ended ones |
| `POST /api/v1/research-works/{id}/assignments` | Assign: `{"role", "user_id", "team_revision"}`. To replace, add `"replaces_id"` and `"reason"`. Returns `201` with the new assignment and the replaced one, or `200` for a retry. |
| `POST /api/v1/research-works/{id}/assignments/{assignment_id}/end` | End an assignment: `{"reason", "team_revision"}` |
| `GET /api/v1/research-works/{id}/candidates?for=supervisor\|examiner\|co_researcher&q=&page=&page_size=` | Coordinator-only. People who may take that position, searchable by name and paginated. Each has only an ID and a display name. The owner, active co-researchers and active assignees are left out. |

| Response | When |
| --- | --- |
| `404 not_found` | The caller may not see the work, or the participation or assignment is not on it |
| `403 team_change_not_permitted` | The caller can see the work but is not its department's coordinator |
| `422 team_change_invalid` | The person lacks the needed role in the department, or the reason breaks the rules. `details.field_errors` names the field. |
| `409 research_work_closed` | The work is completed or archived |
| `409 assignment_conflict`, `409 participant_conflict` | One of the conflict rules above |
| `409 assignment_role_filled` | The role already has an active assignee; replace them instead |
| `409 assignment_not_active`, `409 participant_not_active` | The record being ended or replaced has already ended |

- **Audit:** `research_work.assignment_started`, `research_work.assignment_ended`, `research_work.participant_added` and `research_work.participant_ended`. Each records the actor and role, the department and faculty, and the previous and new team revision. Records of an ending note that a reason was recorded.
- **Events:** `SUPERVISOR_ASSIGNED`, `EXAMINER_ASSIGNED`, `ASSIGNMENT_ENDED`, `PARTICIPANT_ADDED` and `PARTICIPANT_ENDED`, as listed in `docs/architecture/event-model.md`. Payloads carry no reasons.

## Portfolios and counts (RM-025)

Each view is one query with authorization in its `WHERE` clause. A view's list and its count run that same query, so a count always equals its list's total. "Waiting for you" holds exactly the works where the caller has an available action now.

| Active role | Views |
| --- | --- |
| Researcher | `mine` (owned, or an active co-researcher); `waiting` |
| Supervisor | `assigned` (an active supervisor or examiner assignment); `waiting` (stages that need a position the caller holds) |
| Department Coordinator | `department`; `waiting`; `unassigned` (active works whose template has a supervisor or examiner stage and no eligible assignee for it) |
| Faculty Administrator / Dean | `faculty`; `waiting` |
| Research Administrator | `ready_to_archive`; `archival` (completed and archived works) |

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/research-works/summary?research_type=&semester=` | The caller's views with their labels and counts, narrowed like the lists. Each view also gives `by_research_type`, its count for each research type in the chosen semester, for the staff dashboard. Roles without research works get none. |
| `GET /api/v1/research-works?view=&page=&page_size=&research_type=&semester=` | One view, most recently moved first, in the standard list envelope. Each item gives the work, its owner, the current stage, who it is waiting on, the supervisor and examiner, and its `semester` (or `null`). Coordinators and Deans also see each assignee's eligibility. A view the role doesn't have returns `422 view_unavailable`. |

**Filters (RM-105).** `research_type` is `BSC_PROJECT`, `MASTERS_THESIS` or `FACULTY_RESEARCH`. `semester` is a semester id, or `none` for works without one (imported works and works approved before semesters); anything else is `422 validation_failed`. The same two filters narrow the proposal review queue (`GET /proposals`), research reviews (`GET /submission-reviews`) and publication requests (`GET /publication-requests`). Coverage takes `semester` and has a `semester` dimension. A filter applies after visibility, so it never reveals a hidden record. A work's detail and its review cases carry its semester.

Hidden records are never counted, and an empty view reads the same whether nothing exists or nothing is visible.

## Browser client, teams and portfolios

- **ResearchWork page:** a People panel shows the current team and earlier members with their periods. For the department coordinator it offers assign, replace and end controls for the supervisor and the examiner, and add and end controls for co-researchers.
- **Research portfolio `/research`:** the active role's views as tabs with counts, then a row list. The view is in the URL.
  - Researchers reach it as "Research".
  - Coordinators, Deans and Research Administrators reach it as "Research portfolio".
  - Supervisors and examiners reach it through their Supervision and Reviews items.
- **Dashboard:** a "Research works" panel shows each count as a summary pill that opens its list. Staff roles also get "By research type": one card per type for the chosen semester (the current one by default), each count opening the filtered portfolio (RM-105).
- **Filters:** staff lists have a Research type and Semester filter bar. The choice is in the URL (`type`, `semester`), so links and reloads keep it.
