# Authorized research search (RM-050)

Research search is an authenticated institutional workspace capability. It combines
full-text metadata and permitted extracted text with local vector ranking. It is not a
public catalogue and does not publish a `ResearchWork`.

## Authorization boundary

`GET /api/v1/research-search` applies the caller's active-role `ResearchWork`
visibility predicate inside the database candidate query. Authorization therefore runs
before ranking, totals, facets, cursor snapshots and snippets are produced. A hidden
record cannot change any of those observables. Each returned result links to the normal
research-work route, where access is checked again.

The index contains only workflow-submitted versions with an active `COMPLETE`
extraction. Each projected row is tied to the exact submission version, processing run,
source and extracted-text hashes, validated metadata provenance, model index version,
configuration version and source digest. The newest eligible version of an authorized
work is the only version eligible for a result.

## Endpoint

```text
GET /api/v1/research-search?q=energy&research_type=BSC_PROJECT&department_id=<uuid>&limit=20&cursor=<opaque>
```

- `q` is required and contains 2 to 200 characters after normalization.
- `research_type` and `department_id` are repeatable allowlisted filters.
- `limit` is 1 to 50 and defaults to 20.
- `cursor` is opaque and bound to the normalized query, filters, configuration and the
  caller's authorized result snapshot. A changed query returns
  `422 search_cursor_mismatch`; a changed visible snapshot returns
  `409 search_snapshot_changed` so the client restarts at page one.

The response identifies `HYBRID` or `KEYWORD_ONLY` mode and a `READY`, `STALE` or
`UNAVAILABLE` index state. Results contain the exact source-version ID, authorized
metadata, a bounded snippet, component scores and matched fields. Counts and facets are
calculated from the same authorized candidate set as the results.

## Projection lifecycle and degraded operation

Submission, successful extraction and accepted metadata events idempotently queue the
same source-digest projection. The worker re-reads the exact source and digest before it
writes. Duplicate deliveries do not create duplicate projections. Projection failures
expose only safe reason codes (`model_unavailable` or `index_unavailable`) and never
include document content, filesystem paths or exception traces in API responses or audit
details.

Hybrid mode is enabled only when every visible candidate has a ready projection whose
embedding uses the currently configured model identity. If the model or visible index is
unavailable or stale, the endpoint remains available through PostgreSQL full-text and
trigram ranking and labels the response `KEYWORD_ONLY`. A hidden stale projection cannot
degrade another caller's response.

### The query model in the API (RM-096)

The API image (`runtime` stage) carries the same pinned, checksum-verified
`all-MiniLM-L6-v2` model as the worker, offline and read-only, so it can embed queries.

**Loading:**

- the API loads the model once at startup, before it serves (decision D3);
- a load failure is logged, not fatal: search keeps working with words only;
- the Compose health check allows 60 seconds for startup.

**Measured locally:**

- the model loads in about 13 s, read-only and without network;
- one query embedding takes about 8 ms.

**How readiness is judged:** the index is compared with the pinned model even when the
model can't load. A ready index therefore reports its real state, and the response names
the model as the reason.

| `degraded_reason` | `index_state` | Meaning | Discover notice |
| --- | --- | --- | --- |
| `null` (mode `HYBRID`) | `READY` | Search by words and meaning | none |
| `model_unavailable` | any | The API couldn't load the search model | "Search by meaning is unavailable" |
| `visible_index_incomplete` | `STALE` or `UNAVAILABLE` | Some visible research isn't indexed for meaning yet | "Search by meaning is limited for now" |
| `no_authorized_index` | `UNAVAILABLE` | Nothing the caller can see is indexed for meaning | "Search by meaning isn't available yet" |

## Retention and rollback

Search tables are rebuildable projections. Production rollback disables the search
route, event writers and worker before code rollback; it preserves source versions,
extraction evidence and upload audit history. Schema removal is permitted only for an
empty development or test database.
