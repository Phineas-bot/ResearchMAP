# AI assistance

Evidence-linked, advisory AI assistance (RM-081, issue #39) built on the [AI Gateway](ai-gateway.md). It follows the [intelligence guardrails](guardrails.md) and [ADR-009](../adr/009-human-validation-of-ai-output.md): output is a suggestion for a person, never a decision or an authoritative value.

## What it offers

| Task | Asked from | What the model reads | Visible to |
| --- | --- | --- | --- |
| Summary | A processed version | That version's passages | Everyone who may currently read the exact version |
| Metadata suggestions (title, abstract, keywords) | A processed version | That version's passages | Same |
| Research-area suggestions | A processed version | That version's passages and the active research-area names | Same |
| Summary of changes | A processed version, against an earlier processed version of the same submission | The passages outside the runs both versions share in order, so moved and removed passages count | Everyone who may currently read both versions |
| Related-work explanation | Discover, for a related work | The latest indexed (RM-050) version of each work | Only the person who asked, while both works stay visible to them |

Section analysis and faculty insight are not offered. Assistance never runs automatically; a person asks for it.

## Who may ask

Anyone who may read the exact version may ask for assistance on it and see the result, including supervisors, reviewers and coordinators on submitted versions. An unsubmitted draft stays with its researchers, so its assistance does too. Visibility is checked again on every read, so a person who loses access to a version loses its assistance. A summary of changes quotes both versions, so it is listed only for people who may read both: a coordinator who may read a submitted version does not see its comparison with an unsubmitted draft. A related-work explanation needs both works in the person's RM-050 visible-work set. Hidden versions, works and reports answer `404`.

## Evidence

The model receives passages by reference only (`passage:<n>`, `earlier:<n>`, `work:<n>`, `related:<n>`): the RM-032 chunks of the version's active, complete processing run. Each report reads at most 40 passages (20 per side for a comparison) and records how many it read out of how many there were.

The server, not the model, turns every citation back into evidence: version, page, character offsets in the RM-032 span convention, and an excerpt. A statement that cites no document passage is kept and marked **Unsupported**:

- `NO_DOCUMENT_EVIDENCE`: it cites nothing, or only the research-area list.
- `VALUE_NOT_IN_CITED_PASSAGE`: a metadata value (or one of its keywords) does not appear in the passage it cites, ignoring case and spacing. When it does appear, the evidence is narrowed to that exact span.
- `NOT_FOUND_IN_DOCUMENT`: the model reports that the field isn't stated.

Research-area labels are matched to active areas by name, ignoring case; an unmatched label is shown as not in the taxonomy. Confidence is the gateway's label (`explicit`, `inferred`, `uncertain`), never a score.

## Human validation

Assistance writes only its own reports. It never changes metadata candidates, validated submission metadata, research-work areas, workflow state or publication. In the metadata section, a person validating a pending RM-033 suggestion may press **Use AI suggestion** to copy a cited, current AI suggestion into the Correct form. They review it and save the decision themselves, recorded under their name; the default note names the assistance report. Unsupported and out-of-date suggestions are never offered for copying. Suggested research areas have no action.

## States

| State | Meaning |
| --- | --- |
| Disabled | `AI_GATEWAY_MODE=disabled`. Requests answer `409 ai_assistance_disabled` and store nothing; screens say assistance is off and that manual validation still works. |
| Queued | Recorded, with a durable job; screens refresh until it completes. |
| Ready (`COMPLETE`) | Validated, evidence-linked suggestions with provenance and limitations. |
| Couldn't run (`UNAVAILABLE`) | `timeout`, `provider_unavailable`, `circuit_open`, `invalid_output`, `egress_denied`, `disabled` (switched off after the request) or `source_unavailable` (the text changed before it ran). No suggestions; the gateway's call provenance is kept when the model was contacted. Never shown as an empty result. |
| No changes | Both versions' processed text is identical, so no model was called. Reordered passages or a removed duplicate are changes. |

A report is **out of date** when a newer version of its submission has been processed, either work of a related-work pair has a newer indexed version, the provider or model revision has changed, the prompt template has changed, or (for research areas) the taxonomy has changed.

## API

| Method and path | Purpose | Responses |
| --- | --- | --- |
| `GET /api/v1/ai-assistance/status` | `disabled`, `available` or `unavailable`, with provider and model. Jobs run in the worker, so `unavailable` comes from the outcomes it recorded: the newest outcome involving the provider was a timeout, outage or open circuit within `AI_CIRCUIT_RESET_SECONDS`. | 200 |
| `POST /api/v1/submission-versions/{id}/ai-assistance` | `{task, compared_version_id}` with `SUMMARY`, `METADATA`, `RESEARCH_AREAS` or `VERSION_CHANGES` | 202 queued; 200 for a retry with the same `Idempotency-Key` or while the same request is still queued; 404; 409 `ai_assistance_disabled`, `ai_assistance_source_not_ready` or `idempotency_key_reused`; 422 `ai_assistance_invalid` |
| `GET /api/v1/submission-versions/{id}/ai-assistance` | `{state, items}`, newest first | 200; 404 |
| `POST /api/v1/research-works/{id}/ai-assistance/related-work` | `{related_work_id}` | 202; 200; 404 when either work is hidden; 409; 422 for the same work |
| `GET /api/v1/research-works/{id}/ai-assistance/related-work` | The caller's own explanations | 200; 404 |

Each report carries its task, status and reason, version numbers, the requester, times, claims with `support`, `unsupported_reason` and `evidence`, provenance (provider, locality, model and revision, prompt template and version, policy version, output schema and version, attempts), passages read, `stale` with `stale_reasons`, and recorded limitations. Requests are audited as `ai_assistance.requested` with identifiers only. A request that races another with the same key waits on the unique index and returns the first one's report.

## Storage and operation

`research_knowledge` owns the `ai_assistance_reports` table. A report is completed once by the worker and not changed afterwards; asking again creates a new report. Stored provenance additionally keeps the prompt-template and configuration digests and the SHA-256 of every input actually sent, for reproducibility. Logs carry codes and identifiers, never document text or model output.

The worker builds its own gateway from the same `AI_*` settings as the API; Compose passes them to both. The migration refuses to remove a non-empty table and refuses production downgrades.

## Limitations

- Suggestions come from a language model and can be wrong or incomplete; "Cited" means the cited passage exists and, for metadata, contains the value, not that the statement is correct.
- Long documents are read only in part (40 passages); the report says so.
- The worker holds the report's row lock while the model answers, up to the gateway timeout.
- No evaluation of usefulness exists yet (RM-090), so no threshold or score is shown.
