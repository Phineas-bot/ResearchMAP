# Historical pilot import

How a Research Administrator imports a validated historical batch (RM-082, issue #40). Policy: [V1 implementation policies §6](../product/v1-implementation-policies.md#6-historical-pilot-import). Data model: [ADR-014](../adr/014-imported-research-works.md). The approved implementation plan is recorded on issue #40.

The first import is one department, with synthetic, anonymized or explicitly authorized data. Imported records stay internal; publication needs its own approved request.

## Who does what

| Step | Who | Where |
| --- | --- | --- |
| Stage the manifest, upload files, reconcile, validate, commit | Research Administrator | Historical import |
| Approve or reject the exact validation report | The batch department's Department Coordinator, or its faculty's Faculty Administrator / Dean, but not the person who staged it | Historical import, Approval |
| Supersede a committed batch | Research Administrator | Historical import |

System administrators have no import authority. Everyone else gets `404` for a batch.

## 1. Prepare the spreadsheet (RM-095)

A Research Administrator doesn't need to write JSON. In **Historical import**, **Stage a batch** offers **Spreadsheet** (the default) and **Manifest (JSON)**.

1. Select **Download the spreadsheet template**. It is a CSV file that opens in Excel, with these columns:

   | Column | What to write |
   | --- | --- |
   | `source_id` | The record's ID in the old system: letters, digits and `. _ : / -`, unique in the sheet |
   | `research_type` | `BSc project`, `Master's thesis` or `Faculty research` (or the codes `BSC_PROJECT`, `MASTERS_THESIS`, `FACULTY_RESEARCH`) |
   | `title`, `abstract` | The abstract may be empty |
   | `keywords` | Several, separated by `;` |
   | `academic_year` | Two consecutive years, such as `2019/2020` |
   | `status` | `completed` or `archived` |
   | `lead_name`, `lead_email` | The lead researcher; the email must belong to an existing account |
   | `co_researchers` | Several, separated by `;`, each written `Name <email>` |
   | `supervisor_name`, `supervisor_email` | Both, or neither |
   | `research_areas` | Names of active research areas (see [reference data](../api/reference-data.md)), separated by `;` |
   | `file_name` | The record's PDF file, exactly as named on disk (PDF only since RM-103) |

2. Fill in one row per record. Save it as CSV: Excel's comma- and semicolon-separated (French) CSV formats both work.
3. Choose the department, name the batch, then choose the spreadsheet and all the record files.
4. Select **Stage batch**.
   - **If anything is wrong:** the browser checks every row first and computes each file's SHA-256. Any problem is listed by row ("Row 4: The academic year must name two consecutive years, like 2019/2020."), and nothing is sent.
   - **If every row is valid:** the batch is staged and each record's file uploaded automatically, then the batch page opens.

   The server still validates everything as described below. Its manifest errors are shown with the row they refer to.

## 1b. Or prepare the manifest


One JSON document, `researchmap-import-v1`, with 1 to 500 records:

```json
{
  "schema": "researchmap-import-v1",
  "records": [
    {
      "source_id": "LEGACY-2019-001",
      "research_type": "BSC_PROJECT",
      "title": "Occupancy-aware heating schedules",
      "abstract": "Optional, kept as provenance.",
      "keywords": ["energy demand"],
      "academic_year": "2019/2020",
      "status": "archived",
      "lead": { "name": "Rui Researcher", "email": "rui@example.edu" },
      "co_researchers": [{ "name": "Mia Math", "email": "mia@example.edu" }],
      "supervisor": { "name": "Cora Coordinator", "email": "cora@example.edu" },
      "research_areas": ["Building energy"],
      "document": { "filename": "LEGACY-2019-001.pdf", "sha256": "<64 hex characters>" }
    }
  ]
}
```

- `source_id`: unique in the manifest, up to 120 characters (letters, digits, `.`, `_`, `:`, `/`, `-`). It becomes part of the work's import reference.
- `research_type`: `BSC_PROJECT`, `MASTERS_THESIS` or `FACULTY_RESEARCH`. `status`: `completed` or `archived`.
- People are matched to **existing active accounts** by email. Imports never create accounts. At most 10 co-researchers and one supervisor.
- `research_areas` are matched to active research areas by name, ignoring case.
- `abstract` and `keywords` stay with the import record as provenance. The work's metadata comes from its document through the normal suggestions, which a person validates (RM-033).
- No zip archives: each file is uploaded on its own and must match the declared SHA-256.

A structurally invalid manifest is refused whole, with errors such as `manifest.records.3.title`.

## 2. Stage and upload

Choose the department, name the batch and stage the spreadsheet or manifest. With a spreadsheet, the files are uploaded for you; with a manifest, upload each record's PDF file on the batch page. Word files are refused (`415 pdf_required`). Uploads use the normal type, size and malware checks. A batch's department must be active.

Staged files sit in `<DOCUMENT_STORAGE_PATH>/import-staging`, outside every authoritative table and outside the submission store, so storage reconciliation never removes them.

## 3. Validate and reconcile

Validation checks every record against current data and gives a deterministic report: the same manifest, files, decisions and existing records always give the same digest. A record is **Valid**, **Blocked** or **Excluded**. Anything blocking prevents approval:

| Issue | Resolve by |
| --- | --- |
| `FILE_MISSING`, `FILE_PENDING_SCAN`, `FILE_INFECTED`, `FILE_CHECKSUM_MISMATCH` | Uploading the correct, clean file |
| `PERSON_UNRESOLVED` (no active account has the email) | Mapping the person to an existing active account |
| `PERSON_CONFLICT` (one account in two roles) | Mapping each person to a different account |
| `AREA_UNRESOLVED` | Mapping the label to an active research area |
| `EXISTING_DOCUMENT` (the same file is already a version in ResearchMAP) | Confirming it is not a duplicate, with a reason, or excluding the record |
| `EXISTING_TITLE` (the department already has this normalized title) | The same |
| `DUPLICATE_DOCUMENT_IN_BATCH`, `DUPLICATE_TITLE_IN_BATCH` (same file, or same title and year, twice in the batch) | The same |

Excluding a record needs a reason. Excluded records are never committed but stay in the report. Every decision is kept, with its author and time, and the newest decision for a subject is the one in force.

Any upload or decision returns the batch to **Staged**, so it must be validated again.

## 4. Approve

The approver reviews the dry-run summary (works, documents, co-researchers, supervisors and area links to be created, and what is excluded or blocked) and approves or rejects it with a rationale.

An approval names the exact validation digest, and is refused while any record is blocked or not yet validated.

## 5. Commit

Only an approved batch can be committed, and only while a fresh evaluation still gives the approved digest. If anything changed since, such as an account deactivated or a new duplicate, commit is refused and the batch must be validated and approved again.

Commit is **one transaction**: every valid record becomes:

- a ResearchWork with origin `IMPORT`, its lead as owner, co-researchers as participants and the supervisor as an assignment;
- a workflow on the historical-import template at Completed or Archived;
- the original file as its one immutable SubmissionVersion, with its original checksum and filename and the staging scan's provenance, bound at workflow revision 0;
- its research areas, verified by the approver.

The import record keeps the work and version it became. A failure leaves nothing behind. Retrying is safe, because works are unique by `<batch>:<source_id>` and a committed batch answers a repeated commit with its result.

## 6. After commit

The usual events run text processing, metadata suggestions (drafts until someone with validation rights decides), search indexing and graph projection. Compliance records "no standard applies", and the document joins the faculty's similarity corpus like any submitted version. No review case is opened, and no proposal or academic decision is created.

The batch page shows, per record, processing, search and graph progress and a link to the imported work.

## Compensation and rollback

- **Production:** nothing is deleted. Mark the batch **superseded** with a reason, keep its records, and correct them through the normal workflows (metadata validation, team changes, archiving). Record the institutional decision behind the supersession in the reason.
- **Development and test only:** `python -m app.imports.rollback <batch-id> --confirm` removes a committed batch's works and everything derived from them in one transaction, and returns the batch to Staged with its files and decisions kept. It refuses:
  - in production;
  - for a superseded batch;
  - once any person has acted on an imported work or version since commit, or a workflow step happened.

  It needs a superuser database connection. Afterwards, rebuild the graph projection (`python -m app.research_knowledge.graph_cli rebuild`) to drop the removed works' nodes.

The migration (`20261018_0027`) refuses to downgrade in production, or while any import batch or imported work exists.

## API

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/import-batches` | Batches the active role administers or may approve |
| `POST /api/v1/import-batches` | Stage `{department_id, label, manifest}` (requires `Idempotency-Key`) |
| `GET /api/v1/import-batches/{id}` | Report, dry run, approval, permissions, and per-record people, areas, file, decisions and post-commit status |
| `POST /api/v1/import-records/{id}/file` | Upload a record's file (multipart `file`) |
| `POST /api/v1/import-records/{id}/reconciliations` | `{kind, subject, decision, target_id, rationale}`, where `kind` is `PERSON`, `RESEARCH_AREA`, `DUPLICATE` or `RECORD` |
| `POST /api/v1/import-batches/{id}/validation` | Record the current evaluation as the report |
| `POST /api/v1/import-batches/{id}/decisions` | `{outcome, rationale}` from an approver (requires `Idempotency-Key`) |
| `POST /api/v1/import-batches/{id}/commit` | Commit atomically. `201`, or `200` once already committed |
| `POST /api/v1/import-batches/{id}/supersession` | `{rationale}` |
| `GET /api/v1/import-batches/{id}/people?q=` | Active accounts to map to (research administrators only) |
| `GET /api/v1/import-batches/{id}/research-areas` | Active research areas |

Problem codes:

- **403:** `import_not_permitted`, `import_approval_not_permitted`.
- **409:** `import_batch_closed`, `import_batch_not_validated`, `import_batch_blocked`, `import_batch_not_approved`, `import_batch_changed`, `import_batch_not_committed`, `idempotency_key_reused`.
- **422:** `import_manifest_invalid`, `import_request_invalid`, `checksum_mismatch`, plus the upload codes for type and size.
