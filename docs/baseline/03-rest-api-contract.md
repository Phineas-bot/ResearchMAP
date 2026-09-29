# ResearchMAP — REST API Contract

**Scope:** Resource-level V1 contract for the revised ResearchWork architecture

## 1. API conventions

- Base path: `/api/v1`
- JSON uses `snake_case`; timestamps use UTC ISO 8601.
- IDs are opaque UUID strings.
- List endpoints support `page`, `page_size`, documented filters and stable sorting.
- Creation commands return `201`; asynchronous analysis may return `202` with a job resource.
- `Idempotency-Key` is supported for retriable creates/uploads/transitions where duplication is harmful.
- ETags or version fields protect conflicting updates where appropriate.
- Public APIs use a distinct `/public` namespace and never reuse unrestricted internal serializers.

## 2. Authentication and authorization

Authentication identifies the user. Application services then enforce:

- role capability;
- faculty/department scope;
- ResearchWork participation or assignment;
- resource visibility;
- workflow stage and state; and
- publication status for public requests.

System-administrator status does not automatically grant academic approval authority.

## 3. Common schemas

### Success envelope for lists

```json
{
  "items": [],
  "page": 1,
  "page_size": 20,
  "total": 0
}
```

### Error response

```json
{
  "error": {
    "code": "workflow_transition_not_allowed",
    "message": "The requested transition is not allowed.",
    "details": {},
    "request_id": "uuid"
  }
}
```

Expected status codes include `400`, `401`, `403`, `404`, `409`, `413`, `415`, `422`, `429` and `503`.

## 4. Identity and organization

| Method and path | Purpose |
|---|---|
| `GET /me` | Current user, roles, scopes and preferences |
| `GET /users/{id}` | Authorized profile view |
| `GET /faculties` | Visible faculties |
| `GET /departments` | Visible departments and filters |
| `GET /researchers/{id}` | Authorized researcher profile and public-safe output summary |

Administrative identity mutation is kept behind explicit privileged endpoints and institutional policy.

## 5. Proposals

| Method and path | Purpose |
|---|---|
| `POST /proposals` | Create proposal draft |
| `GET /proposals` | List proposals visible to actor |
| `GET /proposals/{id}` | Proposal, current version and permitted history |
| `POST /proposals/{id}/versions` | Create immutable proposal revision |
| `POST /proposals/{id}/submit` | Submit current version |
| `POST /proposal-versions/{id}/analyses` | Start/restart overlap analysis |
| `GET /proposal-versions/{id}/analysis` | Explainable overlap evidence |
| `POST /proposal-versions/{id}/reviews` | Approve, reject or request revision |

Proposal approval creates or links a ResearchWork within the same authoritative transaction or a safely idempotent command.

## 6. ResearchWorks and workflows

| Method and path | Purpose |
|---|---|
| `POST /research-works` | Privileged creation/import when not proposal-derived |
| `GET /research-works` | Authorized catalogue with filters |
| `GET /research-works/{id}` | ResearchWork detail |
| `PATCH /research-works/{id}` | Update permitted metadata, not immutable evidence |
| `GET /research-works/{id}/participants` | Participants and contribution roles |
| `POST /research-works/{id}/participants` | Add authorized participant |
| `GET /research-works/{id}/assignments` | Supervision/review assignments |
| `POST /research-works/{id}/assignments` | Assign supervisor/reviewer/examiner |
| `GET /research-works/{id}/workflow` | Current stage and transition history |
| `POST /research-works/{id}/transitions` | Execute authorized workflow transition |
| `GET /workflow-templates` | Available versioned templates |

`POST /projects` is not the revised primary contract. A temporary compatibility alias may map legacy BSc project requests to `/research-works` during migration and must be marked deprecated.

## 7. Research outputs and repositories

| Method and path | Purpose |
|---|---|
| `POST /research-works/{id}/outputs` | Create output metadata |
| `GET /research-works/{id}/outputs` | List outputs |
| `GET /research-outputs/{id}` | Output detail |
| `PATCH /research-outputs/{id}` | Update permitted metadata |
| `GET /research-outputs/{id}/repository-link` | Repository link, cached metadata and caller capability |
| `POST /research-outputs/{id}/repositories` | Link repository, normally for `SOFTWARE` |
| `POST /repository-links/{id}/sync` | Refresh cached provider metadata |
| `GET /repository-links/{id}/sync-status` | Last/active synchronization status |
| `DELETE /repository-links/{id}` | Unlink a repository without deleting the ResearchOutput |

Only the owning ResearchWork's lead researcher, acting in the researcher role, links,
synchronizes or unlinks a repository. Other authorized viewers read its status. Repository
metadata is enrichment and remains available from cache during GitHub outages.

## 8. Submissions and versions

| Method and path | Purpose |
|---|---|
| `POST /research-works/{id}/submissions` | Create governed submission requirement where authorized |
| `GET /research-works/{id}/submissions` | List submission requirements and states |
| `GET /submissions/{id}` | Submission detail and versions |
| `POST /submissions/{id}/versions` | Upload a new immutable version |
| `GET /submission-versions/{id}` | Version metadata and processing summary |
| `GET /submission-versions/{id}/file` | Authorized original-file download |
| `GET /submission-versions/{id}/processing` | Job/report readiness |

Uploads use multipart form data or an approved signed-upload sequence. The server validates type, size and checksum before final acceptance.

## 9. Compliance, integrity and academic review

| Method and path | Purpose |
|---|---|
| `POST /submission-versions/{id}/compliance-runs` | Start compliance run |
| `GET /submission-versions/{id}/compliance-reports` | Versioned compliance reports |
| `POST /submission-versions/{id}/similarity-runs` | Start internal/authorized provider analysis |
| `GET /submission-versions/{id}/similarity-reports` | Similarity reports and permitted match evidence |
| `POST /submission-versions/{id}/ai-analyses` | Request permitted AI task |
| `GET /submission-versions/{id}/ai-analyses` | AI results with provenance |
| `POST /submission-versions/{id}/reviews` | Record academic review decision |
| `GET /submission-versions/{id}/reviews` | Authorized review history |

The API never exposes one combined integrity score. Evidence responses include status, processor/provider version, created time and provenance.

## 10. Standards

| Method and path | Purpose |
|---|---|
| `GET /standard-profiles` | Visible standards and versions |
| `POST /standard-profiles` | Create draft profile |
| `POST /standard-profiles/{id}/versions` | Create new version |
| `POST /standard-profile-versions/{id}/activate` | Activate under authorized scope |
| `GET /standard-profile-versions/{id}/rules` | Inspect deterministic rules |

Used versions are immutable; activation creates effective-date state rather than rewriting historical reports.

## 11. Search, graph and analytics

| Method and path | Purpose |
|---|---|
| `GET /search/research` | Authorized hybrid research search |
| `GET /research-works/{id}/related` | Explainable related-work results |
| `GET /research-works/{id}/lineage` | Authorized lineage subgraph |
| `GET /graph/research-areas/{id}` | Area-centred authorized graph |
| `GET /analytics/coverage` | Coverage counts/trends for authorized scope |
| `GET /analytics/coverage/drill-down` | Evidence behind selected cell/segment |
| `GET /analytics/workflow` | Stage, queue and deadline aggregates |

Authorization is part of the query plan. The API must not retrieve unrestricted candidates and filter them only after ranking.

## 12. Collaboration, recognition and notifications

| Method and path | Purpose |
|---|---|
| `POST /research-works/{id}/collaboration-requests` | Propose contribution/continuation |
| `GET /research-works/{id}/collaboration-requests` | Authorized request inbox |
| `POST /collaboration-requests/{id}/decision` | Accept, reject or request clarification |
| `POST /research-works/{id}/recognitions` | Grant verified recognition |
| `GET /research-works/{id}/recognitions` | View permitted recognitions |
| `GET /notifications` | Paginated notification centre |
| `POST /notifications/{id}/read` | Mark one notification read |
| `POST /notifications/read-all` | Mark authorized visible notifications read |
| `GET /notification-preferences` | Current preferences |
| `PATCH /notification-preferences` | Change optional channel preferences |

Preferences do not suppress creation of mandatory academic domain events.

## 13. Publication and public APIs

### Internal publication governance

| Method and path | Purpose |
|---|---|
| `POST /research-outputs/{id}/publication-requests` | Request controlled release |
| `GET /publication-requests` | Governance review queue |
| `GET /publication-requests/{id}` | Request, rights and evidence summary |
| `POST /publication-requests/{id}/decision` | Approve or reject with rationale |
| `POST /publication-records/{id}/withdraw` | Audited withdrawal |

### Public projection

| Method and path | Purpose |
|---|---|
| `GET /public/research` | Search/list approved publication records |
| `GET /public/research/{id}` | Public detail |
| `GET /public/research/{id}/file` | Approved non-embargoed full text |
| `GET /public/authors/{id}` | Public-safe author profile |
| `GET /public/areas/{id}` | Public research by area |

The public contract contains no internal SubmissionVersion, review, integrity or private-participant fields.

## 14. Administration and ingestion

| Method and path | Purpose |
|---|---|
| `POST /imports` | Create controlled historical import |
| `POST /imports/{id}/files` | Stage files/manifest |
| `GET /imports/{id}` | Status, warnings and progress |
| `GET /imports/{id}/candidates` | Candidate records requiring validation |
| `POST /imports/{id}/validate` | Accept/reject/reconcile candidates |
| `POST /imports/{id}/commit` | Commit validated authoritative records |
| `POST /projections/neo4j/rebuild` | Privileged rebuild command |
| `POST /projections/vectors/rebuild` | Privileged, versioned re-index command |
| `GET /jobs/{id}` | Background job status |

## 15. Audit, idempotency and concurrency

- Material commands record actor, resource, action, outcome and request ID.
- Academic decisions and publication decisions require rationale where configured.
- Retried idempotent requests return the original resource/result.
- Stale transition and metadata updates return `409`.
- Sensitive payloads and document contents are excluded from routine logs.
- Provider responses are stored only as policy permits and always attributed.
