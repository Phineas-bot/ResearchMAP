# Published literature (RM-115)

A proposal's owner can ask OpenAlex for published works on a revision's title and keywords. The results help with the literature review. They are advisory: they never change a proposal, never record a decision, and are not ResearchMAP records. The decision to use OpenAlex is [ADR-019](../adr/019-openalex-published-literature.md); what may leave ResearchMAP is policy §4.3 in [`v1-implementation-policies.md`](../product/v1-implementation-policies.md).

## What is sent and kept

- **Sent:** the revision's title and keywords, joined into one search text of at most 500 characters, and nothing else. When they are longer, the text keeps the title and as many whole keywords as fit, and only those keywords are stored as sent. Abstracts, methodology, names, files and identifiers stay in ResearchMAP. The search runs only when the owner asks.
- **Kept:** the search text, the provider and adapter version, the time, and for each of the 10 most relevant works its title, first three authors and author count, year, venue, citation count, DOI, OpenAlex link and open-access link. Abstracts are not requested or stored.
- **Audit:** each request writes `literature.search_requested` with the search text that was sent.

## Who can use it

Only the proposal's owner, with an active role that has `workspace.research`.

| Caller | Outcome |
| --- | --- |
| Not signed in | `401 authentication_required` |
| Active role without `workspace.research` | `403 forbidden` |
| Anyone but the owner, including coordinators and reviewers who can open the proposal | `404 not_found`, identical to a missing proposal |

## Turning it on

It is off unless the deployment sets `SCHOLARLY_PROVIDER=openalex` for the API and the worker. `OPENALEX_API_KEY` (a free key that raises the daily budget) and `OPENALEX_MAILTO` (a contact address) are optional. When it is off, `GET` answers `"enabled": false` and `POST` returns `409 literature_search_disabled`.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `POST /api/v1/proposal-versions/{id}/literature-searches` | Search for this revision's title and keywords. Returns `202` with a queued search. Returns `200` instead with a search for the same text that is still pending, or that completed in the last 7 days, so OpenAlex is not asked again. Needs `X-CSRF-Token`. |
| `GET /api/v1/proposals/{id}/literature` | The owner's latest search of this proposal, on any revision, and whether searching is turned on. |

`POST` returns `422 literature_needs_title` when the revision has no title.

### The response

```jsonc
{
  "enabled": true,
  "reference_version_number": 3,   // the current revision; a search of an older one is out of date
  "search": {                      // null until the owner first searches
    "id": "…",
    "version_id": "…",
    "version_number": 3,
    "status": "completed",         // "queued", "running", "completed" or "failed"
    "failure_kind": null,          // "unavailable", "rate_limited" or "rejected" when failed
    "failure_reference": null,     // 8 characters for support when failed
    "provider": { "id": "openalex", "name": "OpenAlex", "adapter_version": "openalex-works-v1" },
    "query": {                     // exactly what was sent
      "title": "Fraud Detection for Mobile Money",
      "keywords": ["Fraud Detection", "Mobile Money", "Anomaly"],
      "text": "Fraud Detection for Mobile Money Fraud Detection Mobile Money Anomaly"
    },
    "requested_at": "…",
    "completed_at": "…",
    "total_results": 6734,         // how many works OpenAlex found; "works" holds the 10 most relevant
    "works": [
      {
        "rank": 1,
        "title": "Mobile money fraud detection using data analysis and visualization techniques",
        "authors": ["Rizik M. H. Al-Sayyed", "Esraa Alhenawi", "Hadeel Alazzam"],
        "author_count": 5,
        "year": 2023,
        "venue": "Multimedia Tools and Applications",
        "cited_by_count": 63,
        "doi": "https://doi.org/10.1007/s11042-023-16068-4",
        "url": "https://doi.org/10.1007/s11042-023-16068-4",   // the DOI, else the OpenAlex page
        "open_access_url": null
      }
    ]
  }
}
```

## Failures

The search runs in the background with a 10-second timeout and is not retried automatically. A failure is recorded on the search, never on the proposal:

- `unavailable`: OpenAlex could not be reached or answered with an error.
- `rate_limited`: the site's daily OpenAlex budget is used up.
- `rejected`: OpenAlex refused the request.

A failed search is not reused, so asking again sends a new request.

## Browser client

The proposal's Evidence tab shows the panel below the related-work check, and "About this search" beside it. See `features/literature/` and the Published literature row in [`docs/design/ui-system.md`](../design/ui-system.md).
