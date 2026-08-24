**RESEARCHMAP**

**Engineering Artifact 2 of 5**

**ERD & Database Schema**

Relational source of truth, keys, constraints, indexes and graph/vector projections

Engineering baseline v1.1 (revised V1 scope) \| 23 August 2026

# Contents

| **01** | Data architecture principles        |
|--------|-------------------------------------|
| **02** | Core ERD                            |
| **03** | Core PostgreSQL tables              |
| **04** | Supporting/derived tables           |
| **05** | Key constraints and lifecycle rules |
| **06** | Indexes and search structures       |
| **07** | Neo4j graph projection              |
| **08** | pgvector semantic projection        |
| **09** | Migration and data quality          |
| **10** | Mermaid ERD source                  |

11 Additional mandatory V1 tables

12 Additional V1 indexes and constraints

13 Revised V1 data rule

# 1. Data architecture principles {#data-architecture-principles}

- PostgreSQL is the authoritative system of record for institutional data.

- pgvector stores/retrieves semantic vectors derived from approved project/proposal content.

- Neo4j is a rebuildable graph projection used for lineage and relationship traversal; it is not the master database.

- Documents are stored outside relational rows (local filesystem in development, object storage abstraction later); PostgreSQL stores metadata, checksum and access policy.

- Machine-inferred facts must preserve origin, confidence and verification state.

- Visibility rules apply at project/document level so publication scope can differ across resources.

| **Source-of-truth rule:** If PostgreSQL, pgvector and Neo4j disagree, PostgreSQL wins. Derived indexes are rebuilt from authoritative rows. |
|----|

# 2. Core ERD {#core-erd}

![](media/image2.png){width="6.5in" height="4.317141294838145in"}

*Figure 1. Core logical ERD. Join tables for areas/technologies are described below.*

# 3. Core PostgreSQL tables {#core-postgresql-tables}

## departments

| **Column** | **Type**     | **Constraint / meaning** |
|------------|--------------|--------------------------|
| id         | uuid         | PK                       |
| code       | varchar(32)  | UNIQUE, NOT NULL         |
| name       | varchar(160) | NOT NULL                 |
| is_active  | boolean      | default true             |

## users

| **Column**    | **Type**     | **Constraint / meaning** |
|---------------|--------------|--------------------------|
| id            | uuid         | PK                       |
| email         | citext       | UNIQUE, NOT NULL         |
| password_hash | text         | NOT NULL for local auth  |
| display_name  | varchar(160) | NOT NULL                 |
| status        | varchar(20)  | active/inactive/locked   |
| created_at    | timestamptz  | NOT NULL                 |

## user_roles

| **Column** | **Type** | **Constraint / meaning** |
|----|----|----|
| user_id | uuid | FK users |
| role | varchar(32) | STUDENT/LECTURER/COORDINATOR/RESEARCH_ADMIN/SYSTEM_ADMIN |
| scope_department_id | uuid | nullable FK departments |
| PRIMARY KEY | (user_id, role, scope_department_id) |  |

## student_profiles

| **Column**    | **Type**    | **Constraint / meaning** |
|---------------|-------------|--------------------------|
| user_id       | uuid        | PK/FK users              |
| student_no    | varchar(64) | UNIQUE                   |
| department_id | uuid        | FK departments           |
| cohort_year   | smallint    | nullable                 |

## lecturer_profiles

| **Column**    | **Type**    | **Constraint / meaning** |
|---------------|-------------|--------------------------|
| user_id       | uuid        | PK/FK users              |
| staff_no      | varchar(64) | UNIQUE nullable          |
| department_id | uuid        | FK departments           |
| bio           | text        | nullable                 |

## academic_years

| **Column** | **Type**    | **Constraint / meaning** |
|------------|-------------|--------------------------|
| id         | uuid        | PK                       |
| label      | varchar(16) | e.g. 2025/2026           |
| starts_on  | date        | nullable                 |
| ends_on    | date        | nullable                 |

## projects

| **Column** | **Type** | **Constraint / meaning** |
|----|----|----|
| id | uuid | PK |
| department_id | uuid | FK |
| academic_year_id | uuid | FK |
| title | text | NOT NULL |
| abstract | text | NOT NULL for indexed records |
| status | varchar(24) | draft/active/completed/archived |
| visibility | varchar(24) | public/university/department/restricted |
| continuation_status | varchar(24) | closed/open_to_extension/open_to_collaboration |
| problem_statement | text | nullable |
| methodology | text | nullable |
| limitations | text | nullable |
| future_work | text | nullable |
| created_at | timestamptz | NOT NULL |
| updated_at | timestamptz | NOT NULL |

## project_members

| **Column**  | **Type**             | **Constraint / meaning** |
|-------------|----------------------|--------------------------|
| project_id  | uuid                 | FK projects              |
| user_id     | uuid                 | FK users                 |
| member_role | varchar(24)          | student/contributor      |
| PRIMARY KEY | (project_id,user_id) |                          |

## supervisions

| **Column**  | **Type**                 | **Constraint / meaning** |
|-------------|--------------------------|--------------------------|
| project_id  | uuid                     | FK projects              |
| lecturer_id | uuid                     | FK lecturer_profiles     |
| role        | varchar(24)              | primary/co-supervisor    |
| PRIMARY KEY | (project_id,lecturer_id) |                          |

## project_documents

| **Column**    | **Type**     | **Constraint / meaning**           |
|---------------|--------------|------------------------------------|
| id            | uuid         | PK                                 |
| project_id    | uuid         | FK projects                        |
| kind          | varchar(24)  | report/appendix/presentation/other |
| storage_uri   | text         | NOT NULL                           |
| original_name | text         | NOT NULL                           |
| mime_type     | varchar(128) | NOT NULL                           |
| sha256        | char(64)     | NOT NULL                           |
| visibility    | varchar(24)  | inherits/explicit                  |
| uploaded_by   | uuid         | FK users                           |
| created_at    | timestamptz  | NOT NULL                           |

## repository_links

| **Column** | **Type**    | **Constraint / meaning**  |
|------------|-------------|---------------------------|
| id         | uuid        | PK                        |
| project_id | uuid        | FK projects               |
| provider   | varchar(24) | github/gitlab/other       |
| url        | text        | NOT NULL                  |
| visibility | varchar(24) | public/private/restricted |
| is_primary | boolean     | default false             |

## research_areas

| **Column**  | **Type** | **Constraint / meaning** |
|-------------|----------|--------------------------|
| id          | uuid     | PK                       |
| name        | citext   | UNIQUE, NOT NULL         |
| parent_id   | uuid     | self FK nullable         |
| description | text     | nullable                 |

## technologies

| **Column** | **Type**    | **Constraint / meaning** |
|------------|-------------|--------------------------|
| id         | uuid        | PK                       |
| name       | citext      | UNIQUE, NOT NULL         |
| category   | varchar(64) | nullable                 |

## project_research_areas

| **Column**       | **Type**                      | **Constraint / meaning** |
|------------------|-------------------------------|--------------------------|
| project_id       | uuid                          | FK                       |
| research_area_id | uuid                          | FK                       |
| source           | varchar(16)                   | manual/inferred          |
| confidence       | numeric(4,3)                  | nullable                 |
| verified         | boolean                       | default false            |
| PRIMARY KEY      | (project_id,research_area_id) |                          |

## project_technologies

| **Column**    | **Type**                   | **Constraint / meaning** |
|---------------|----------------------------|--------------------------|
| project_id    | uuid                       | FK                       |
| technology_id | uuid                       | FK                       |
| source        | varchar(16)                | manual/inferred          |
| confidence    | numeric(4,3)               | nullable                 |
| verified      | boolean                    | default false            |
| PRIMARY KEY   | (project_id,technology_id) |                          |

## project_relationships

| **Column** | **Type** | **Constraint / meaning** |
|----|----|----|
| id | uuid | PK |
| source_project_id | uuid | FK projects |
| target_project_id | uuid | FK projects |
| relationship_type | varchar(32) | RELATED_TO/EXTENDS/INSPIRED_BY/COLLABORATES_WITH |
| origin | varchar(16) | manual/inferred/imported |
| confidence | numeric(4,3) | nullable |
| verified | boolean | NOT NULL default false |
| verified_by | uuid | FK users nullable |
| created_at | timestamptz | NOT NULL |

## proposals

| **Column** | **Type** | **Constraint / meaning** |
|----|----|----|
| id | uuid | PK |
| student_id | uuid | FK student_profiles |
| department_id | uuid | FK departments |
| title | text | NOT NULL |
| abstract | text | NOT NULL |
| status | varchar(24) | draft/submitted/revision_requested/approved/rejected |
| revision_no | integer | default 1 |
| created_at | timestamptz | NOT NULL |
| updated_at | timestamptz | NOT NULL |

## proposal_matches

| **Column** | **Type** | **Constraint / meaning** |
|----|----|----|
| proposal_id | uuid | FK proposals |
| proposal_revision_no | integer | NOT NULL |
| project_id | uuid | FK projects |
| score | numeric(5,4) | 0..1 |
| category | varchar(32) | related/strong/potential_overlap/near_duplicate |
| evidence | jsonb | component scores/explanations |
| created_at | timestamptz | NOT NULL |
| PRIMARY KEY | (proposal_id,proposal_revision_no,project_id) |  |

# 4. Supporting and derived tables {#supporting-and-derived-tables}

| **Table** | **Purpose** | V1? |
|----|----|----|
| project_embeddings | Stores vector for canonical project search document; project_id PK/FK, model_id, embedding vector(n), content_hash, generated_at. | Yes |
| proposal_embeddings | Vector per proposal revision for overlap analysis. | Yes |
| ingestion_jobs | Tracks file processing state, errors, OCR requirement and job timestamps. | Yes |
| extracted_fields | Field-level extraction provenance: job_id, field_name, suggested_value JSONB, confidence, source_page, source_span, verified_by. | Yes |
| proposal_reviews | Human review decisions, rationale, reviewer, timestamp and prior state. | Yes |
| project_evaluations | Official evaluation evidence; score + structured criteria JSONB. | Yes |
| recognitions | Awards/publications/competition/deployment recognition with evidence URI. | Yes |
| collaboration_requests | Student request to collaborate/extend a project with status and owner response. | Yes |
| audit_events | Append-oriented trail for high-trust administrative actions. | Yes |
| outbox_events | Reliable projection events to rebuild/update Neo4j and other derived views. | Yes |
| **repository_metadata** | Cached GitHub provider metadata: languages, contributors, activity/status, fetched_at and sync state. | Yes |
| **notification_events** | Immutable domain event facts used to derive notifications and side effects. | Yes |
| **notifications** | Per-recipient notification with type, deep link, read state and timestamps. | Yes |
| **notification_preferences** | Per-user/per-type in-app/email preferences. | Yes |
| **notification_deliveries** | Tracks channel delivery attempts/status for email and future channels. | Yes |

# 5. Key constraints and lifecycle rules {#key-constraints-and-lifecycle-rules}

- A project relationship cannot point a project to itself.

- EXTENDS and INSPIRED_BY are human-verifiable semantic claims; an inferred edge begins verified=false.

- A completed/archived project must retain at least title, abstract, department and academic year; deleting such records should normally be soft/archive, not physical deletion.

- A proposal overlap result is tied to a specific proposal revision. Editing title/abstract increments revision_no and invalidates current match cache.

- A project document checksum prevents accidental duplicate upload and supports integrity verification.

- Visibility of a document may be stricter than the project visibility; authorization uses the stricter effective policy.

- Only validated/approved research records are projected into institution-wide search by default.

# 6. Indexes and search structures {#indexes-and-search-structures}

| **Object** | **Recommended index** | **Reason** |
|----|----|----|
| projects | BTREE(department_id, academic_year_id, status) | Common filtering and analytics. |
| projects | GIN(to_tsvector(\'english\', title \|\| \' \' \|\| abstract)) | Keyword baseline and hybrid retrieval. |
| project_embeddings | HNSW or IVFFlat on embedding with cosine distance | Semantic nearest-neighbor retrieval. |
| project_relationships | BTREE(source_project_id), BTREE(target_project_id), BTREE(relationship_type) | Graph projection and lineage traversal. |
| proposal_matches | BTREE(proposal_id, proposal_revision_no, score DESC) | Fast similarity report. |
| project_documents | UNIQUE(project_id, sha256) | Duplicate prevention within project. |
| research_areas / technologies | UNIQUE lower(name) via CITEXT | Taxonomy normalization. |
| audit_events | BTREE(entity_type, entity_id, occurred_at DESC) | Record history and investigation. |

# 7. Neo4j graph projection {#neo4j-graph-projection}

Nodes: Project, Student, Lecturer, Department, ResearchArea, Technology, AcademicYear\
Edges: CREATED, SUPERVISED, BELONGS_TO, USES, RELATED_TO, EXTENDS, INSPIRED_BY, PRODUCED_IN\
\
Projection rule:\
PostgreSQL authoritative row/event -\> projection worker -\> upsert Neo4j node/edge keyed by canonical UUID\
\
Recovery:\
TRUNCATE/replace graph projection -\> rebuild all nodes/edges from PostgreSQL

| **Graph consistency:** Graph queries may be eventually consistent by a short interval. Project detail pages should read canonical fields from PostgreSQL, not Neo4j. |
|----|

# 8. pgvector semantic projection {#pgvector-semantic-projection}

- Canonical project search text should be deterministic: title + abstract + normalized research areas + keywords + optional problem statement.

- Store model_id and content_hash alongside embedding so vectors can be safely regenerated when content or model changes.

- Do not embed restricted content into a shared index unless query-time authorization guarantees it cannot leak through retrieval. For V1, index only records visible to the relevant institutional scope.

# 9. Migration and data quality {#migration-and-data-quality}

1\. Seed departments, academic years, roles and taxonomy.

2\. Import historical project metadata in a staging table.

3\. Attach source documents and compute checksums.

4\. Run extraction and semantic classification.

5\. Human-validate uncertain fields and merge duplicate entities.

6\. Commit canonical project records.

7\. Generate embeddings.

8\. Project approved nodes/edges to Neo4j.

9\. Run reconciliation report: source count, approved count, failed/needs-review count.

# 10. Mermaid ERD source {#mermaid-erd-source}

erDiagram\
DEPARTMENT \|\|\--o{ PROJECT : contains\
DEPARTMENT \|\|\--o{ STUDENT_PROFILE : has\
DEPARTMENT \|\|\--o{ LECTURER_PROFILE : has\
USER \|\|\--o\| STUDENT_PROFILE : is\
USER \|\|\--o\| LECTURER_PROFILE : is\
PROJECT \|\|\--o{ PROJECT_MEMBER : has\
USER \|\|\--o{ PROJECT_MEMBER : participates\
PROJECT \|\|\--o{ SUPERVISION : supervised_by\
LECTURER_PROFILE \|\|\--o{ SUPERVISION : supervises\
PROJECT \|\|\--o{ PROJECT_DOCUMENT : contains\
PROJECT \|\|\--o{ REPOSITORY_LINK : links\
PROJECT \|\|\--o{ PROJECT_RELATIONSHIP : source\
PROJECT \|\|\--o{ PROJECT_RELATIONSHIP : target\
STUDENT_PROFILE \|\|\--o{ PROPOSAL : submits\
PROPOSAL \|\|\--o{ PROPOSAL_MATCH : produces\
PROJECT \|\|\--o{ PROPOSAL_MATCH : matched_to\
PROJECT }o\--o{ RESEARCH_AREA : classified_as\
PROJECT }o\--o{ TECHNOLOGY : uses

# 11. Additional Mandatory V1 Tables {#additional-mandatory-v1-tables}

## repository_metadata

| **Column**         | **Type**     | **Constraint / meaning**          |
|--------------------|--------------|-----------------------------------|
| id                 | uuid         | PK                                |
| repository_link_id | uuid         | FK repository_links UNIQUE        |
| provider_repo_id   | varchar(128) | Provider identifier               |
| description        | text         | nullable                          |
| default_branch     | varchar(128) | nullable                          |
| languages_json     | jsonb        | normalized language bytes/percent |
| contributors_count | integer      | \>=0                              |
| stars              | integer      | \>=0; contextual only             |
| forks              | integer      | \>=0                              |
| open_issues        | integer      | \>=0                              |
| archived           | boolean      | NOT NULL default false            |
| last_push_at       | timestamptz  | nullable                          |
| fetched_at         | timestamptz  | NOT NULL                          |
| sync_status        | varchar(24)  | OK/STALE/FAILED                   |

## collaboration_requests

| **Column**            | **Type**    | **Constraint / meaning**            |
|-----------------------|-------------|-------------------------------------|
| id                    | uuid        | PK                                  |
| project_id            | uuid        | FK projects                         |
| requester_id          | uuid        | FK users                            |
| proposed_contribution | text        | NOT NULL                            |
| skills_text           | text        | nullable                            |
| message               | text        | nullable                            |
| status                | varchar(24) | PENDING/ACCEPTED/REJECTED/WITHDRAWN |
| reviewed_by           | uuid        | FK users nullable                   |
| reviewed_at           | timestamptz | nullable                            |
| created_at            | timestamptz | NOT NULL                            |

## notifications

| **Column**        | **Type**     | **Constraint / meaning** |
|-------------------|--------------|--------------------------|
| id                | uuid         | PK                       |
| user_id           | uuid         | FK users                 |
| event_id          | uuid         | FK notification_events   |
| notification_type | varchar(64)  | indexed                  |
| title             | varchar(200) | NOT NULL                 |
| message           | text         | NOT NULL                 |
| action_url        | text         | deep link                |
| is_read           | boolean      | default false            |
| created_at        | timestamptz  | NOT NULL                 |
| read_at           | timestamptz  | nullable                 |

## notification_preferences

| **Column**        | **Type**    | **Constraint / meaning** |
|-------------------|-------------|--------------------------|
| user_id           | uuid        | FK users                 |
| notification_type | varchar(64) | composite PK             |
| in_app_enabled    | boolean     | default true             |
| email_enabled     | boolean     | default false            |
| updated_at        | timestamptz | NOT NULL                 |

## notification_deliveries

| **Column**      | **Type**    | **Constraint / meaning** |
|-----------------|-------------|--------------------------|
| id              | uuid        | PK                       |
| notification_id | uuid        | FK notifications         |
| channel         | varchar(20) | IN_APP/EMAIL             |
| status          | varchar(20) | PENDING/SENT/FAILED      |
| attempted_at    | timestamptz | nullable                 |
| delivered_at    | timestamptz | nullable                 |
| error           | text        | nullable                 |

# 12. Additional V1 Indexes and Constraints {#additional-v1-indexes-and-constraints}

| **Object** | **Index / constraint** | **Reason** |
|----|----|----|
| repository_metadata | UNIQUE(repository_link_id); BTREE(sync_status,fetched_at) | One cache record per link; find stale/failed syncs. |
| collaboration_requests | BTREE(project_id,status); BTREE(requester_id,created_at DESC) | Project inbox and requester history. |
| notifications | BTREE(user_id,is_read,created_at DESC) | Fast notification center/unread counter. |
| notification_preferences | PRIMARY KEY(user_id,notification_type) | One preference row per type. |
| outbox_events | BTREE(processed_at,created_at) | Reliable dispatch for Neo4j/notifications/integrations. |

# 13. Revised V1 Data Rule {#revised-v1-data-rule}

Neo4j, GitHub metadata caches and notification deliveries are derived/operational data. PostgreSQL remains the source of truth for institutional project state, collaboration state, recognition evidence and notification records. Docker volumes must persist PostgreSQL and Neo4j data during local development.
