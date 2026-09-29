# Metadata extraction

Extraction proposes structured fields from permitted SubmissionVersions and retains source evidence, method/tool/model version, confidence, warnings and document checksum. It must distinguish “not found,” “uncertain,” and extraction failure.

Suggested metadata remains a draft until an authorized human accepts or edits it. Preserve the original suggestion and reviewer change for provenance; never silently overwrite validated institutional data after reprocessing.

## V1 implementation (RM-033)

Approved on issue #25. `documents_submissions` owns the candidates, the decisions and the validated metadata; `research_knowledge` holds none of it. Later search and graph slices choose explicitly which submission metadata they project.

### Candidates

- **Source:** only `COMPLETE` RM-032 processing runs. When a run completes, the same transaction appends an ID-only `DOCUMENT_PROCESSING_COMPLETED` event, and its handler extracts the candidates.
- **Extractor:** `heuristic-metadata` version `1`. It is deterministic and uses no AI or external provider.
- **Fields:** title, abstract and keywords.

  | Field | Rule | Confidence |
  | --- | --- | --- |
  | Title | A `Title:` line; otherwise the first substantial line of the first page or of the document | `LABELED`, or `POSITIONAL` when inferred from its place |
  | Abstract | The text under an `Abstract` heading or after `Abstract:`, up to the next section heading or keywords line, within one page and at most 5,000 characters | `LABELED` |
  | Keywords | A `Keywords`, `Key words` or `Index terms` line | `LABELED` |

- **Outcomes:** one result per processing run and field, which the database enforces. `FOUND` carries the extracted text exactly as found, its page (for a PDF) and character offsets, in RM-032's span convention. `NOT_FOUND` carries no value or span, and its confidence is `NOT_APPLICABLE`. A processing failure produces no candidates at all.
- **Confidence:** a label, never a number. No score is shown until an evaluated test set exists (see the guardrails).
- **Keywords:** the original line is kept, alongside a normalized list: whitespace collapsed, trimmed, and case-insensitive repeats removed, keeping the first spelling.

### Validation

- **Who:**
  - active lead researchers and co-researchers of the work, acting as researchers;
  - department coordinators within their department, and faculty administrators within their faculty;
  - research administrators, for completed or archived work they can see.

  Staff who take part in the work validate only in their researcher role. Supervisors and examiners read the candidates of versions assigned to them but don't validate. System administrators have no validation authority.
- **What:** only candidates from a submitted version. A draft version's candidates are visible to the work's participants only, and read access always follows the exact source version's visibility.
- **Decisions:** one per candidate, and immutable.
  - `ACCEPT`: rationale optional; impossible for `NOT_FOUND`.
  - `CORRECT`: requires a corrected value; rationale optional.
  - `REJECT`: requires a trimmed rationale of 10–2,000 characters.
- **Validated metadata:** `ValidatedSubmissionMetadata` is append-only, per submission and field. Accepting or correcting adds a revision, and the latest is current. The decision, the revision, the audit record and a value-free `SUBMISSION_METADATA_DECIDED` event commit together.
- **Registered title:** validated document metadata never renames the ResearchWork or its proposal. The API returns `registered_title` apart from `validated_document_title`.

### Supersession

- A retried run of the same version supersedes that version's earlier pending candidates.
- A newer version that isn't submitted supersedes nothing that was submitted.
- Once a newer version is submitted and processed, in whichever order, its candidates supersede older pending candidates from submitted versions of the same submission.
- Decided candidates are never superseded, and validated values change only when another candidate is accepted or corrected. Superseded and rejected candidates remain readable as provenance.
