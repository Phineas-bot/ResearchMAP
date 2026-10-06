# Reference data (RM-095)

The Research Administrator maintains the organization (faculties, departments, academic periods) and the two taxonomies (research areas, technologies). Every endpoint here requires `workspace.research_administration` on the active role. Other roles, including the system administrator, get `403 forbidden` before any record is read. The approved plan is recorded on issue #95.

Nothing is ever deleted. Deactivating an entry stops new use but leaves it on the records that already reference it. Every change is written to `audit_records` in the same transaction, with the actor, the actor's role, and the values before and after.

## Organization

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/faculties`, `/departments`, `/academic-periods` | Read the organization (any signed-in user) |
| `POST /api/v1/admin/faculties` | Create `{code, name}` (`409 code_in_use`) |
| `POST /api/v1/admin/departments` | Create `{code, name, faculty_id}` in an active faculty (`422 invalid_faculty`) |
| `POST /api/v1/admin/academic-periods` | Create `{code, name, starts_on, ends_on}` |
| `PATCH /api/v1/admin/faculties/{id}` | Rename or (de)activate: `{name?, status?}` |
| `PATCH /api/v1/admin/departments/{id}` | Rename or (de)activate |
| `PATCH /api/v1/admin/academic-periods/{id}` | Rename or (de)activate |

**Codes:** a code identifies a unit and never changes; only the name and status can.

**Status rules** (the faculty is locked while a department is created or reactivated, so the rules hold under concurrent edits):
- `409 faculty_has_active_departments`: a faculty can be deactivated only once its departments are.
- `409 faculty_inactive`: a department can be reactivated only in an active faculty.

**A deactivated department receives:**
- no new role assignments (`422 invalid_role_scope`);
- no new university-email sign-ups (it isn't offered);
- no new import batches (`422`).

Its existing works, people and history are unchanged.

**Audit actions:** `organization.{faculty|department|academic_period}_{created|updated}`.

## Research areas and technologies

`{kind}` is `research-areas` or `technologies`.

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/admin/taxonomy/{kind}` | Every term: `id`, `code`, `name`, `active`, `created_at` and `verified_works` (the number of works verified with it) |
| `POST /api/v1/admin/taxonomy/{kind}` | Create `{name}`; returns `201` |
| `PATCH /api/v1/admin/taxonomy/{kind}/{id}` | Rename or (de)activate: `{name?, active?}` |

**Names:** names are 2 to 160 characters, with spaces collapsed. They are unique within each list under the key historical import matches labels by: spaces collapsed and case folded, so `Straße lighting` and `STRASSE  lighting` clash (`409 term_name_in_use`). The check runs with the list locked against concurrent edits, and a `lower(name)` index backs it (migration `20261020_0029`, which refuses to upgrade while two existing names share a key).

**Codes:** made from the first name and never changed. For example "Building energy" becomes `BUILDING-ENERGY`; accents fold to plain letters, and a clash gets a suffix (`-2`).

**Deactivation (decision D1):** a deactivated term can't be newly chosen:
- historical-import area reconciliation lists active areas only;
- publication requests offer only active, verified areas.

It stays on the works already verified with it, in coverage, the graph projection and area exploration.

**Renames:** renaming an area or a technology queues a graph re-projection for every work verified with it (technologies since RM-096). Published records keep the names copied when they were approved.

**Audit actions:** `taxonomy.term_created` and `taxonomy.term_updated`, on resource type `research_area` or `technology`.

## Workspace screen

**Reference data** (`/research-administration`) has three tabs:
- **Organization:** faculties with their departments, and academic periods;
- **Research areas;**
- **Technologies.**

Each entry has an inline **Rename** form and a **Deactivate** or **Reactivate** button. The term tabs show each term's code and how many works use it.
