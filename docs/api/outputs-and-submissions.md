# Research outputs and submission requirements (RM-030)

`documents_submissions` owns what a ResearchWork must deliver and what it produces. It reads ResearchWorks and their workflows only through `research_lifecycle.public`, and it uses their visibility rules unchanged ([research-works.md](research-works.md)). The endpoint baseline is `../baseline/03-rest-api-contract.md` §7 and §8. All failures use the error envelope described in `api-contract.md`. The decisions were approved on issue #22.

## Submission requirements

A workflow-template version defines what must be delivered and at which stage. The definitions are immutable (a PostgreSQL trigger), pinned to the template version, and stored apart from the immutable template rows.

| Template | Stage | Requirement | Label | Reopened by corrections from |
| --- | --- | --- | --- | --- |
| BSc project v1 | Draft submission | `DRAFT_REPORT` | Draft report | Supervisor review |
| | Final submission | `FINAL_REPORT` | Final report | Final review |
| Master's thesis v1 | Dissertation submission | `MASTER_THESIS` | Master's thesis | Examiner review, Final approval |
| Faculty research v1 | Output submission | `RESEARCH_OUTPUT` | Research output | Faculty review |

- **Creation:**
  - Each ResearchWork gets one submission per requirement of its pinned template. The worker creates them when it handles `RESEARCH_WORK_CREATED`, and migration `20261001_0010` created them for existing works.
  - A unique constraint on `(research_work_id, requirement_definition_id)` keeps worker retries and races to one row.
  - A failed handler is retried with backoff, and the error type is recorded on the outbox row.
- **States:** derived from the workflow when read, never stored.
  - `UPCOMING`: the workflow has not reached the stage.
  - `MISSING`: the workflow is at the stage.
  - `READY`: a version is uploaded but not submitted. This can't happen until uploads exist (RM-031).
  - `SUBMITTED`: the workflow's submit transition left the stage. Until RM-031 no file is attached (`file_attached: false`), and the interface says so.
  - `CORRECTIONS_REQUESTED`: the step that led to the current stage was a correction request from a review stage mapped to this requirement. It is not simply the latest submission.
- **Next deliverable:** the first requirement that is `MISSING` or `CORRECTIONS_REQUESTED` has `is_next: true`.

## Outputs

| Research type | Allowed output types |
| --- | --- |
| BSc project | `ARTICLE`, `SOFTWARE`, `DATASET`, `POSTER`, `PRESENTATION` |
| Master's thesis | `THESIS`, `ARTICLE`, `SOFTWARE`, `DATASET`, `POSTER`, `PRESENTATION` |
| Faculty research | `ARTICLE`, `DATASET`, `SOFTWARE`, `POSTER`, `PRESENTATION` |

- **Types:** `DISSERTATION` stays in the global list for future institutional variants but no V1 research type enables it. A BSc final report is a submission, not a dissertation output.
- **One thesis:** a Master's ResearchWork has at most one `THESIS`. Later corrections become submission versions. A partial unique index guards against races.
- **Who adds outputs:** the lead researcher and active co-researchers, acting in their researcher role. A staff member can add one only as an active participant acting in that capacity. Everyone else who can see the work reads its outputs.
- **When:** outputs can be added to active and completed work, not archived work.
- **Fields:** a type, a title of 1 to 300 characters after trimming, and an optional description of up to 2,000.
- **Changes:** none in this release. A trigger keeps an output's work, author, time and key, and rejects deletes.
- **Visibility:** outputs are internal, with the work's visibility. They never become public on their own; publication needs the governed publication workflow.
- **Retries:** creation carries an `Idempotency-Key`. An exact retry returns the recorded output with `200`. The same key with different input returns `409 idempotency_key_reused`.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/research-works/{id}/submissions` | `{prepared, items}`. Each item gives the requirement, its stage, its state, `submitted_at`, `corrections_from`, `is_next` and `file_attached`. `prepared` is false until the worker has created the work's submissions. |
| `GET /api/v1/submissions/{id}` | One submission and its state |
| `GET /api/v1/research-works/{id}/outputs` | The work's outputs, newest first, with `allowed_types` and whether the caller can add one (`can_create`) |
| `POST /api/v1/research-works/{id}/outputs` | Add an output: `{"output_type", "title", "description"}`, with `Idempotency-Key` and `X-CSRF-Token`. Returns `201`, or `200` for a retry. |
| `GET /api/v1/research-outputs/{id}` | One output |

| Response | When |
| --- | --- |
| `401 authentication_required` | Not signed in |
| `404 not_found` | The caller can't see the ResearchWork, or the record doesn't exist. System administrators and other departments get this too. |
| `403 output_not_permitted` | The caller can see the work but is not a participant acting as a researcher |
| `422 output_invalid` | The type isn't allowed for this research type, or the title or description breaks the rules. `details.field_errors` names the field. |
| `422 validation_failed` | An unknown output type, or a malformed request |
| `409 research_work_archived` | The work is archived |
| `409 thesis_exists` | The work already has its thesis |
| `409 idempotency_key_reused` | The key was already used for a different request |

**Audit and events:** creating an output writes the audit record `research_output.created` and the event `RESEARCH_OUTPUT_CREATED` ([event model](../architecture/event-model.md)). The event carries no title or description.

## Software repository links

A `SOFTWARE` output may have one optional GitHub repository link. The link is owned by
`collaboration_recognition`, while the external call remains behind the replaceable
`integrations` adapter. The owning ResearchWork's lead researcher must be acting in the
researcher role to link, sync or unlink it. Other people who may view the ResearchWork see
the cached metadata and current health but no mutation controls.

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/research-outputs/{id}/repository-link` | Link, cached allowlisted metadata, health and `can_manage`; `link` is null when none exists |
| `POST /api/v1/research-outputs/{id}/repositories` | Link `{"repository_url"}` with `Idempotency-Key` and `X-CSRF-Token` |
| `POST /api/v1/repository-links/{id}/sync` | Fetch metadata through the configured adapter and return the updated cache/health |
| `GET /api/v1/repository-links/{id}/sync-status` | Read current health, provenance and timestamps |
| `DELETE /api/v1/repository-links/{id}` | Unlink with `X-CSRF-Token`; the ResearchOutput is unchanged |

The cache allowlist is repository ID, canonical URL, owner/name, description, default
branch, primary language, SPDX licence, visibility, archived flag and provider update
time. Activity metrics are not accepted. A provider outage, authentication failure, rate
limit or missing repository returns a safe health state with `200`, retains the previous
cache and never blocks output or ResearchWork endpoints. Failures emit the safe
`collaboration_recognition.repository_sync_failed` event for later notification handling.

Repository links add `repository_link_not_permitted`, `repository_output_ineligible`,
`repository_url_invalid`, `repository_already_linked` and the existing idempotency/not-found
problem codes. No response includes provider error text or credentials.

## Browser client

The ResearchWork page shows two sections:
- **Deliverables:** each requirement with its state, and the next deliverable marked. It says "Requirements are being prepared" until the worker has run, and "Submitted — no file attached" until uploads exist.
- **Outputs:** the work's outputs. Participants get an "Add output" form limited to the allowed types. It notes that outputs are internal and that publishing one needs a separate approval.
- **GitHub repository:** each software output shows a distinct loading, error, unlinked or linked state. Cached metadata remains visible beside degraded health and last-success timing. Only the owning researcher sees link, sync and unlink controls.
