# Internal similarity reports

RM-042 exposes advisory, exact-version evidence. It never exposes a misconduct
classification, a combined integrity score or a workflow decision. Since RM-106
(ADR-018), reports label each pair Verbatim, Paraphrase or Related topic from evaluated
thresholds; see [Paraphrase similarity v2](#paraphrase-similarity-v2-rm-106).

## Endpoints

| Endpoint | Contract |
| --- | --- |
| `GET /api/v1/submission-versions/{id}/similarity-reports` | Immutable runs newest first, with corpus/configuration provenance and only matches whose exact target and source versions the caller may currently open |
| `POST /api/v1/submission-versions/{id}/similarity-runs` | Queues an append-only rerun for an active lead/co-researcher, current assigned reviewer/examiner, or Faculty Administrator; requires `Idempotency-Key` |

The initial run is queued automatically once the exact version is workflow-submitted
and has an active `COMPLETE` extraction. Delivery of either prerequisite event may be
duplicated or reordered; the initial report remains unique for that version.

## Provenance and exclusions

Every report identifies the target `SubmissionVersion`, processing run, immutable
corpus version, local model index version, algorithm version, configuration and input
digests, timestamps, and rerun predecessor. The corpus contains only other bound,
active-`COMPLETE` versions in the target faculty at queue time. It explicitly excludes:

- the target version;
- every version of the same `Submission` (the V1 same-document identity); and
- chunks matching the versioned approved-template hash set.

PDF match coordinates are page number plus offsets in that processing run's normalized
page text. DOCX coordinates are Unicode character offsets in the immutable normalized
document text. Excerpts are returned only after rechecking the caller's access to the
exact source version; hidden sources contribute no returned IDs, excerpts, or counts.

## Lifecycle and failures

Runs progress `QUEUED → PROCESSING → COMPLETE | FAILED`. A rerun creates a new row linked
by `rerun_of_report_id`; terminal reports, corpus snapshots and matches are immutable.
The worker rechecks the target checksum, extraction and every frozen corpus member before
comparison. Failures expose only allowlisted reason codes and safe explanations—never
parser traces, filesystem paths, or extracted text.

Production rollback disables writers/workers/UI while preserving reports and provenance.
Schema removal is limited to an empty development or test database.

## Paraphrase similarity v2 (RM-106)

New reports use `algorithm_version` `submission-paraphrase-v2` (ADR-018). Earlier
reports keep `submission-chunk-cosine-v1` and their `matches`; a rerun gives a v2 report.

### How a report is made

1. **Pieces.** Each compared processing run is split once into sentence-sized pieces of
   its main text, from the introduction or first chapter (English or French) to the
   references. Headings, captions and pieces under 6 words are left out. A job
   (`prepare_similarity_pieces`) stores the pieces and one BGE-M3 vector matrix per run;
   queuing a report queues it for any run that has none.
2. **Waiting.** A report job waits, without using its attempts, until every run in its
   frozen corpus has vectors. After 6 hours it fails with `corpus_not_ready`, which is
   retryable.
3. **Comparison.**
   - Wordings shared by at least 3 corpus documents and 20 % of them (declarations,
     templates) are excluded.
   - Each target piece keeps its 5 nearest corpus pieces with cosine ≥ 0.45.
   - The reranker confirms up to 400 of those pairs, highest cosine first, and an
     entailment model checks whether the source passage entails the submission's.
4. **Labels:**

   | Label | Rule |
   | --- | --- |
   | `verbatim` | Word overlap ≥ 0.70 |
   | `paraphrase` | Confirmation ≥ 0.50 and entailment ≥ 0.50 |
   | `related_topic` | Meaning (cosine) ≥ 0.50 |

   Anything else is dropped. Each target piece keeps its strongest pair per source
   project. The thresholds are recorded in `configuration` and its digest.
5. **Explanations.** When the gateway is enabled, a follow-up job explains the strongest
   pair of the top 3 source projects (gateway task `explain_similarity_match`).

### Response fields (v2)

| Field | Meaning |
| --- | --- |
| `coverage` | Share of `compared_characters` inside Verbatim or Paraphrase pairs whose source the caller may open |
| `coverage_by_label` | `verbatim` and `paraphrase` parts of that coverage |
| `compared_characters` | Characters of the target's compared pieces |
| `sources[]` | One per visible source project, strongest label first: `title`, `research_type`, `same_research_work`, `strongest_label`, `coverage`, `pair_count` and `pairs` (at most 5) |
| `sources[].pairs[]` | `label`, `word_overlap`, `cosine`, `confirmation_score`, `entailment_score`, both languages, both texts and page locations, file URLs, and `explanation` |
| `explanation` | `COMPLETE` with `text`, `citations` (exactly the two passages) and provider, model, policy version and egress; or `UNAVAILABLE` with a reason. A reply that doesn't cite exactly both passages is not kept: it is `UNAVAILABLE` with `invalid_output`. `null` while none exists or when AI is off |
| `stage_timings` | Milliseconds per stage and piece, candidate and confirmation counts |

Hidden sources contribute nothing: no group, pair, explanation or coverage. `matches` is
empty for v2 reports.
