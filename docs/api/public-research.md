# Public research (RM-071)

Anonymous visitors can find and read research only through approved `PublicationRecord` projections (ADR-012). The public endpoints read the publication tables and nothing else: no ResearchWork, submission, review, integrity, workflow or identity record is queried, and no session, CSRF token or role is read. The executable guard is `test_public_read_path_uses_only_the_publication_projection`.

## When a record is public

A record is public while:

- it has no withdrawal; and
- its embargo scope is `NONE` or `FULL_TEXT`, or its `ALL_CONTENT` embargo has a recorded release.

Its file is public when full text was approved, the record is public, and its embargo is `NONE` or has a recorded release.

Unknown, unapproved, rejected, embargoed and withdrawn records all return the same `404 not_found`, and they never appear in search results, totals or area counts. Every response carries `Cache-Control: no-store`, so a withdrawal applies to the next request.

## Endpoints

All are `GET` under `/api/v1/public` and need no authentication.

| Path | Returns |
| --- | --- |
| `/research?q=&author=&area=&faculty=&department=&without_faculty=&page=&page_size=` | Public records, newest publication first, with `items`, `total`, `page` and `page_size` (20 by default, at most 50). `q` (at most 200 characters) matches the title, public summary, faculty, department, author names and research areas, case-insensitively, as literal text. `author`, `area`, `faculty` and `department` each match one exact approved value. `without_faculty=true` keeps only records published without a faculty. |
| `/research/{identifier}` | One public record by its `RM-` identifier. |
| `/research/{identifier}/full-text` | The approved file. |
| `/research-areas` | Each approved area name with the number of public records that carry it. |
| `/faculties` | Public records by approved faculty and department names, for the homepage (RM-097): `faculties`, each with `name`, `count` and its `departments` (`name`, `count`), and `other_departments` for records published with a department but no faculty. Largest first. |

A record has:

- `identifier`;
- the approved `title`, `public_summary`, `research_type`, `output_type`, `faculty` and `department`, each `null` when it was not selected for publication;
- `authors` and `research_areas`, as approved display values in order;
- `published_on`, a UTC date: the approval date, or the release date for an `ALL_CONTENT` embargo; and
- `full_text`, with `available`, `media_type` when available, and `available_from` (the UTC release time) while an approved file is still embargoed.

The record never includes internal identifiers, rights evidence, rationales, file names, checksums or reviewer details.

## File delivery

The file is the exact clean `SubmissionVersion` bound by the request. On every request it is rechecked against the SHA-256 recorded at approval, through `documents_submissions.public.verified_clean_file`. If the file is missing or changed, the response is `500 stored_file_integrity_failed` and nothing is served. The response:

- uses the stored media type;
- names the file `<identifier>.pdf` or `<identifier>.docx`, never the private original file name; and
- carries `X-Content-Type-Options: nosniff`, a sandbox `Content-Security-Policy`, `Cache-Control: no-store` and `Repr-Digest`.

Public downloads are not audited, because they are anonymous reads, not changes to the projection.

## Embargo release

Policy §3.3: embargo release is audited and rechecks the current approval and withdrawal state. The worker calls `release_due_embargoes` every cycle. For each due, unreleased, unwithdrawn record it opens one transaction that:

- locks the record, so a concurrent withdrawal is seen;
- appends one `publication_embargo_releases` row, which the database keeps unique per record and requires to be at or after the embargo time;
- records the audit action `publication.embargo_released`, with no actor user and the role `system`; and
- emits the identifier-only event `PUBLICATION_EMBARGO_RELEASED`.

Public reads lift an embargo only once its release is recorded, so a stopped worker delays release; it never releases early. A withdrawn record is never released. At most 100 releases happen per sweep, oldest first.

## Withdrawal

See [controlled publication](controlled-publication.md#withdrawal-rm-071). Withdrawal is an appended fact: the record, its request and decision stay unchanged, and public access stops immediately.

## Authors and research areas

Approved public authors and research areas are part of the publication request (see [controlled publication](controlled-publication.md#authors-and-research-areas-rm-071)). The public projection stores only their display values, so no user or area identifier can be reached publicly. Records approved before RM-071 have no authors or areas.

## The public homepage (RM-097)

The homepage at `/` reads only these endpoints:

- the six newest records, from `/research?page_size=6`;
- area counts, from `/research-areas`;
- faculty and department counts, from `/faculties`.

**Key figures:** published works, research areas and faculties represented appear once there are at least 10 public records.

**Links:**
- an area, faculty or department opens `/research` with that exact `area`, `faculty` or `department`;
- a department under a faculty also passes the faculty;
- an "Other departments" row also passes `without_faculty=true`, so its results match its count.

**What it never shows:** like every endpoint here, these read only the publication projection. Unapproved, `ALL_CONTENT`-embargoed and withdrawn records never count. A name the publication left out (`null`) is never inferred.
