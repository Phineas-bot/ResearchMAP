# Related-work checks (RM-022)

A related-work check compares one exact proposal revision with the proposals its reader can already open, and reports the closest ones with the evidence for each. It is advisory: it never changes a proposal, never records a decision, and never labels anything as duplicated, plagiarised or novel. How the ranking works, and its limits, is in [`docs/intelligence/proposal-overlap.md`](../intelligence/proposal-overlap.md).

## Scopes

Every check belongs to the scope that ran it. The scope fixes both what it compares and who can read it.

| Scope | Who runs it | What it compares | Who reads it |
| --- | --- | --- | --- |
| `owner` | The owner, on any saved revision of their own proposal | The current revision of each of the owner's other proposals in the same department | The owner only |
| `department` | Submitting a proposal queues one automatically. An active Department Coordinator can also run one on the submitted revision. | The submitted revision of each other submitted proposal in the same department | Active Department Coordinators of that department |

- The owner never sees a department check, because it names other researchers' proposals.
- Drafts never enter a department check.
- Other departments never enter either scope.
- The comparison set is fixed before any vector is compared, so nothing outside it can influence a score, a result, a count or an excerpt.
- Reading a report checks every match against the reader's access again. A match the reader can no longer open is dropped and the rest are renumbered.

### Caller outcomes

| Caller | Outcome |
| --- | --- |
| Not signed in | `401 authentication_required` |
| Active role with neither `workspace.research` nor `workspace.department` | `403 forbidden` |
| Anyone who may not open the revision, including coordinators on a draft or another department's proposal | `404 not_found`, identical to a missing revision |

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `POST /api/v1/proposal-versions/{id}/analyses` | Queue a check of this revision in the caller's scope. Returns `202` with the queued check, or `200` with the check that is still queued or running, so a retry never queues a second one. |
| `GET /api/v1/proposal-versions/{id}/analysis` | The latest check of this revision in the caller's scope: its state, provenance, matches and earlier runs. `404 analysis_not_run` when none exists. |
| `GET /api/v1/proposal-analyses?proposal_id=…` | The latest check of each listed proposal in the caller's scope, for any revision. It takes 1 to 50 IDs, and proposals the caller may not open are left out. Used for the panel beside a proposal and the review queue column. |

`POST` needs the `X-CSRF-Token` header and returns `422 analysis_needs_content` when the revision has no title or abstract.

### A check

```jsonc
{
  "id": "…",
  "proposal_id": "…",
  "version_id": "…",               // the exact revision checked
  "version_number": 2,
  "scope": "owner",                // or "department"
  "origin": "request",             // or "submission"
  "state": "completed",            // "queued", "running", "completed" or "failed"
  "out_of_date": false,            // a newer revision exists, or the model has changed since
  "reference_version_number": 2,   // the reader's current revision (owner) or submitted revision (coordinator)
  "requested_at": "…",
  "requested_by": { "id": "…", "display_name": "…" },  // null for automatic checks
  "completed_at": "…",
  "failure_reference": null,       // 8 characters for support when the check failed
  "provenance": {                  // null until the check completes
    "model": { "name": "sentence-transformers/all-MiniLM-L6-v2", "revision": "1110a24…", "weights_sha256": "53aa5117…", "dimensions": 384 },
    "preprocessing_version": "proposal-text-v1",
    "ranking_version": "overlap-ranking-v1",
    "corpus": { "definition": "owner-proposals-v1", "size": 2, "digest": "…", "department_name": null },
    "started_at": "…"
  }
}
```

The report adds `matches`, closest first, at most five, and `earlier_runs`, the other checks of the same revision in the same scope, newest first. Each match has:

- **Source reference:** `proposal_id`, `version_id`, `version_number`, `title`, `status`, `submitted_at` and `saved_at`. `researcher_name` is filled in for coordinators and is `null` for the reader's own proposals.
- **Topic:** `topic.similarity` from 0 to 1 and `topic.shared_terms`, comparing titles and abstracts.
- **Method:** `method.similarity` and `method.shared_terms`, comparing methodology summaries. `similarity` is `null` when either text is missing.
- **Technology:** `shared_keywords`, the normalized keywords both proposals use.
- **Context:** `research_type` and `same_research_type`.
- **Excerpt:** the start of the matched abstract, to about 240 characters.
- **Order:** `ordinal` and `score`. The score is only used for ordering and is not a measure of overlap.

## Runs and provenance

Checks run as durable background jobs. Every run is kept with the exact revisions it compared and their text hashes, the model and its revision, the preprocessing and ranking versions, and its times. Running a check again adds a new run and never changes an earlier one.

- **Failure:** if the model cannot be loaded, the job fails without retrying and the check's state is `failed`. Any other error is retried with the durable-work backoff.
- **Proposals are unaffected:** a failed check changes nothing about the proposal, and every proposal workflow keeps working.

## Browser client

- **Proposal page (researcher):** the "Related-work check" panel sits beside the revision trail. It offers "Run on rN", shows the running state, summarizes a finished check, flags it as out of date after a newer revision, and offers "Try again" after a failure. The Evidence tab shows the full report.
- **Review page (coordinator):** the same panel and Evidence tab, for the submitted revision.
- **Review queue:** the Related work column shows each proposal's latest check as Not run, Running, Ready, Out of date or Couldn't run. It shows no count of related records, because there is no evaluated threshold yet.
