**RESEARCHMAP**

**Engineering Artifact 3 of 5**

**REST API Contract**

Versioned FastAPI interface, resources, schemas, authorization and errors

Engineering baseline v1.1 (revised V1 scope) \| 23 August 2026

# Contents

| **01** | API conventions                        |
|--------|----------------------------------------|
| **02** | Authentication and authorization       |
| **03** | Common schemas                         |
| **04** | Identity/profile endpoints             |
| **05** | Project catalogue endpoints            |
| **06** | Search and graph endpoints             |
| **07** | Proposal intelligence endpoints        |
| **08** | Lecturer and analytics endpoints       |
| **09** | Ingestion/admin endpoints              |
| **10** | Collaboration and repository endpoints |
| **11** | Errors, idempotency and audit          |
| **12** | V1 endpoint baseline                   |

13 Notification endpoints

14 GitHub, recognition, coverage and collaboration endpoints

15 Automatic extraction contract

# 1. API conventions {#api-conventions}

| **Rule** | **Contract** |
|----|----|
| Base path | /api/v1 |
| Format | application/json; UTF-8. File uploads use multipart/form-data. |
| Identifiers | UUID strings. |
| Dates | ISO-8601 UTC timestamps, e.g. 2026-08-23T17:20:00Z. |
| Pagination | cursor preferred for search; page/limit acceptable for admin tables. |
| Sorting | Explicit sort field + order; unsupported sorts return 400. |
| Versioning | Breaking API changes require /api/v2; additive fields are allowed within v1. |
| Authorization | Role + department scope + resource visibility. |
| Correlation | Every response includes/returns X-Request-ID where practical. |

| **Security assumption:** API examples use Authorization: Bearer \<access-token\>. In production the same access token may be delivered through a secure HTTP-only cookie if the deployment architecture prefers same-origin sessions. |
|----|

# 2. Authentication and authorization {#authentication-and-authorization}

| **Method** | **Path** | **Roles** | **Purpose** |
|----|----|----|----|
| POST | /auth/login | Public | Authenticate local account; issue access/refresh credentials. |
| POST | /auth/refresh | Authenticated session | Rotate/refresh access token. |
| POST | /auth/logout | Authenticated | Revoke refresh/session. |
| GET | /me | Authenticated | Current user, roles, department scopes and profile summary. |

POST /api/v1/auth/login\
{ \"email\": \"student@university.edu\", \"password\": \"\...\" }\
\
200\
{ \"access_token\": \"\...\", \"token_type\": \"bearer\", \"expires_in\": 900,\
\"user\": { \"id\": \"uuid\", \"display_name\": \"\...\", \"roles\": \[\"STUDENT\"\] } }

# 3. Common schemas {#common-schemas}

ErrorResponse = {\
\"error\": {\
\"code\": \"PROPOSAL_NOT_FOUND\",\
\"message\": \"Proposal not found or not visible\",\
\"details\": {},\
\"request_id\": \"\...\"\
}\
}\
\
Page\[T\] = { \"items\": \[T\], \"next_cursor\": \"\...\", \"total\": 124 }\
\
Evidence = { \"label\": \"Abstract semantics\", \"score\": 0.84, \"explanation\": \"\...\" }

# 4. Identity and profile endpoints {#identity-and-profile-endpoints}

| **Method / path** | **Role** | **Request / response summary** | **Scope** |
|----|----|----|----|
| GET /users/{id} | Authorized | User public/internal profile according to visibility. | V1 |
| PATCH /me/profile | Authenticated | Editable own profile fields only. | V1 |
| GET /lecturers/{id} | Authorized | Lecturer profile + supervised project summary + research areas. | V1 |
| GET /departments | Authenticated/Public if configured | Department catalogue. | V1 |
| GET /academic-years | Authenticated | Academic year catalogue. | V1 |

# 5. Project catalogue endpoints {#project-catalogue-endpoints}

| **Method / path** | **Role** | **Purpose** | **Scope** |
|----|----|----|----|
| GET /projects | Authorized | Filter projects by department, year, area, technology, status, visibility. | V1 |
| POST /projects | Admin / delegated | Create project draft/manual institutional record. | V1 |
| GET /projects/{project_id} | Authorized | Canonical project detail including members, supervisors, areas, technologies and links. | V1 |
| PATCH /projects/{project_id} | Owner fields / Admin | Update allowed fields using optimistic updated_at/version check. | V1 |
| GET /projects/{project_id}/documents | Authorized | List visible project documents. | V1 |
| POST /projects/{project_id}/documents | Owner/Admin | Upload project report/resource. | V1 |
| GET /projects/{project_id}/relationships | Authorized | Verified + allowed inferred relationships. | V1 |
| POST /projects/{project_id}/relationships | Lecturer/Admin | Create/verify EXTENDS, RELATED_TO, etc. | V1 |
| PATCH /project-relationships/{id} | Lecturer/Admin | Verify/correct relationship evidence. | V1 |
| GET /projects/{project_id}/lineage | Authorized | Normalized ancestor/descendant lineage graph. | V1 |
| POST /projects/{project_id}/repositories | Owner/Admin | Link repository metadata. | V1 |

GET /api/v1/projects/{id}\
200\
{\
\"id\": \"uuid\", \"title\": \"\...\", \"abstract\": \"\...\",\
\"status\": \"completed\", \"visibility\": \"department\",\
\"academic_year\": {\"id\":\"uuid\",\"label\":\"2025/2026\"},\
\"department\": {\"id\":\"uuid\",\"name\":\"Computer Science\"},\
\"members\": \[{\"user_id\":\"uuid\",\"display_name\":\"\...\",\"role\":\"student\"}\],\
\"supervisors\": \[{\"user_id\":\"uuid\",\"display_name\":\"\...\",\"role\":\"primary\"}\],\
\"research_areas\": \[{\"id\":\"uuid\",\"name\":\"Cybersecurity\"}\],\
\"technologies\": \[{\"id\":\"uuid\",\"name\":\"Python\"}\],\
\"continuation_status\": \"open_to_extension\",\
\"future_work\": \"\...\", \"limitations\": \"\...\"\
}

# 6. Search and graph endpoints {#search-and-graph-endpoints}

| **Method / path** | **Role** | **Request / response** | **Scope** |
|----|----|----|----|
| GET /search/projects?q=\... | Authorized | Hybrid keyword + semantic ranked projects; optional filters. | V1 |
| POST /search/similar-projects | Authorized | Ad-hoc text -\> related historical projects, without creating proposal. | V1 |
| GET /graph/project/{id} | Authorized | Neighborhood graph with depth\<=2 by default. | V1 |
| GET /graph/research-area/{id} | Authorized | Projects, lecturers and adjacent areas around research area. | V1 |
| GET /graph/lineage/{project_id} | Authorized | Verified lineage + optional inferred related edges. | V1 |

GET /api/v1/search/projects?q=intrusion+detection+for+iot&department_id=\...&limit=10\
\
200\
{ \"items\": \[ {\
\"project\": {\"id\":\"\...\",\"title\":\"IoT Intrusion Detection\"},\
\"score\": 0.873,\
\"category\": \"strongly_related\",\
\"evidence\": \[\
{\"label\":\"abstract_semantic\",\"score\":0.91},\
{\"label\":\"research_area_overlap\",\"score\":0.80}\
\]\
} \], \"next_cursor\": null }

# 7. Proposal intelligence endpoints {#proposal-intelligence-endpoints}

| **Method / path** | **Role** | **Purpose** | **Scope** |
|----|----|----|----|
| POST /proposals | Student | Create draft proposal. | V1 |
| GET /proposals/{id} | Owner/reviewer | Proposal + revision + review state. | V1 |
| PATCH /proposals/{id} | Owner while editable | Edit title/abstract; content change increments revision. | V1 |
| POST /proposals/{id}/submit | Owner | Freeze current revision for review. | V1 |
| POST /proposals/{id}/analyze | Owner/reviewer | Run/refresh overlap analysis for current revision. | V1 |
| GET /proposals/{id}/matches | Owner/reviewer | Ranked match evidence for current/specified revision. | V1 |
| POST /proposals/{id}/reviews | Lecturer/Coordinator | Record request-revision/approve/reject action and rationale. | V1 |
| GET /proposals/{id}/history | Owner/reviewer | Revision + review audit history. | V1 |
| GET /proposals/{id}/lecturer-relevance | Owner/reviewer | Evidence-based lecturer alignment candidates. | V1 |

POST /api/v1/proposals/{id}/analyze\
{ \"max_results\": 10 }\
\
202\
{ \"analysis_id\": \"uuid\", \"status\": \"queued\", \"proposal_revision\": 3 }\
\
GET /api/v1/proposals/{id}/matches?revision=3\
200\
{ \"proposal_revision\": 3, \"model_id\": \"all-MiniLM-L6-v2\",\
\"items\": \[{\"project_id\":\"\...\",\"score\":0.91,\"category\":\"potential_major_overlap\",\
\"evidence\":{\"title_semantic\":0.88,\"abstract_semantic\":0.94,\"area_overlap\":1.0}}\] }

# 8. Lecturer and analytics endpoints {#lecturer-and-analytics-endpoints}

| **Method / path** | **Role** | **Purpose** | **Scope** |
|----|----|----|----|
| GET /lecturers?research_area_id=\... | Authorized | Find lecturers and basic expertise evidence. | V1 |
| GET /lecturers/{id}/research-profile | Authorized | Supervision clusters, areas, projects, publications if available. | V1 |
| GET /analytics/research-trends | Lecturer/Coordinator | Counts/trends by area, year, technology. | V1 |
| GET /analytics/continuations | Coordinator | Project lineages and continuation rate. | V1 |
| GET /analytics/coverage | Coordinator | Research coverage/underrepresentation, clearly descriptive not normative. | V1 |
| GET /analytics/recognition | Authorized | Official evaluated/recognized projects by period/criteria. | V1 |

# 9. Ingestion and administration endpoints {#ingestion-and-administration-endpoints}

| **Method / path** | **Role** | **Purpose** | **Scope** |
|----|----|----|----|
| POST /admin/ingestion/jobs | Research Admin | Upload source file and create ingestion job. | V1 |
| GET /admin/ingestion/jobs/{id} | Research Admin | Job state, extraction status, errors. | V1 |
| GET /admin/ingestion/jobs/{id}/fields | Research Admin | Suggested field values with provenance/confidence. | V1 |
| POST /admin/ingestion/jobs/{id}/approve | Research Admin | Commit validated project data. | V1 |
| POST /admin/ingestion/jobs/{id}/retry | Research Admin | Retry failed extraction stage. | V1 |
| GET /admin/taxonomy/research-areas | Research Admin | Manage normalized research areas. | V1 |
| POST /admin/taxonomy/research-areas | Research Admin | Create controlled research area. | V1 |
| GET /admin/audit | System/Research Admin | Filter audit events by actor/entity/action/time. | V1 |
| POST /admin/projections/rebuild | System Admin | Rebuild Neo4j/vector derived projections when authorized. | V1 |

# 10. Collaboration and repository endpoints {#collaboration-and-repository-endpoints}

| **Method / path** | **Role** | **Purpose** | **Scope** |
|----|----|----|----|
| GET /projects/{id}/repositories | Authorized | Visible repository links/metadata. | V1 |
| POST /projects/{id}/repositories | Project owner/Admin | Add repository link. | V1 |
| POST /projects/{id}/collaboration-requests | Student | Request to contribute/extend. | V1 |
| GET /collaboration-requests | Owner/Reviewer | List own or project-owned requests. | V1 |
| PATCH /collaboration-requests/{id} | Project owner/Admin | Accept/reject/request discussion. | V1 |

# 11. Errors, idempotency and audit {#errors-idempotency-and-audit}

| **HTTP** | **Typical use** |
|----|----|
| 400 | Validation/filter/query error. |
| 401 | Missing/invalid authentication. |
| 403 | Authenticated but not permitted. |
| 404 | Resource absent OR intentionally concealed due to visibility. |
| 409 | State conflict, duplicate record, stale version, invalid lifecycle transition. |
| 413 | Upload too large. |
| 422 | Structured validation failure. |
| 429 | Rate limit exceeded. |
| 500 | Unexpected internal error; request_id returned. |
| 503 | Derived service/index temporarily unavailable; canonical data may remain available. |

- Use Idempotency-Key for ingestion job creation and other retry-prone POST operations.

- Every approval, review decision, relationship verification and role change must emit an audit event.

- For PATCH on high-value records, include version/updated_at precondition to prevent silent lost updates.

# 12. V1 endpoint baseline {#v1-endpoint-baseline}

| V1 API baseline: all endpoints required by the locked V1 feature set are in scope. Implementation remains risk-first: establish catalogue -\> extraction -\> semantic search -\> proposal analysis -\> Neo4j lineage before layering recognition/coverage, GitHub/collaboration and notifications. |
|----|

# 13. Notification Endpoints (Mandatory V1) {#notification-endpoints-mandatory-v1}

| **Method / path** | **Role** | **Purpose** |
|----|----|----|
| GET /notifications | Authenticated | Paginated notification center; filter unread/type. |
| GET /notifications/unread-count | Authenticated | Fast unread badge count. |
| PATCH /notifications/{id}/read | Recipient | Mark one notification read/unread. |
| POST /notifications/read-all | Authenticated | Mark visible notifications read. |
| GET /notification-preferences | Authenticated | Read per-type channel preferences. |
| PUT /notification-preferences | Authenticated | Update in-app/email preferences. |
| WS /ws/notifications or GET /events/notifications | Authenticated | Real-time notification/unread updates via WebSocket or SSE. |

# 14. GitHub, Recognition, Coverage and Collaboration Endpoints {#github-recognition-coverage-and-collaboration-endpoints}

| **Method / path** | **Role** | **Purpose** |
|----|----|----|
| POST /projects/{id}/repositories/{repo_id}/sync | Owner/Admin/System | Refresh approved GitHub metadata. |
| GET /projects/{id}/repositories/{repo_id}/metadata | Authorized | Return cached provider metadata + sync status. |
| POST /projects/{id}/collaboration-requests | Student | Create collaboration/continuation request. |
| GET /projects/{id}/collaboration-requests | Project owner/Supervisor/Admin | Project request inbox. |
| PATCH /collaboration-requests/{id} | Authorized reviewer/requester | Accept/reject/withdraw according to state machine. |
| GET /analytics/coverage | Lecturer/Coordinator/Admin | Research Coverage Explorer aggregates + drill-down keys. |
| GET /recognitions | Authorized | Filter official recognition records. |
| POST /projects/{id}/recognitions | Coordinator/Authorized | Create evidence-backed recognition. |
| PATCH /recognitions/{id} | Coordinator/Authorized | Correct governed recognition record. |

# 15. Automatic Extraction Contract {#automatic-extraction-contract}

- Ingestion job responses expose stage, OCR requirement, extractor version and validation-required state.

- Extracted-field payloads include suggested value, confidence, source page/span and verification state.

- Approval writes only reviewer-confirmed fields to the project source of truth and then emits projection/notification events.
