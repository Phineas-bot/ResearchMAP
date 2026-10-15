# ADR-019: OpenAlex for published literature on proposals

- Status: Accepted
- Date: 2026-10-15
- Owners: ResearchMAP project owner
- Related issue: RM-115 (#128)

## Context

The baseline asks ResearchMAP to retrieve external, attributed literature for related-work exploration (backlog US-111). It names Crossref as the recommended V1 scholarly provider (c-intelligence-design §13, b-domain-and-data-design §11.2), and the provider must sit behind a replaceable interface (ADR-013). Nothing has been built yet.

Researchers drafting a proposal want to see what has already been published on their topic, to strengthen the literature review. Inside ResearchMAP, related-work checks only compare the institution's own proposals.

OpenAlex is a free, open index of scholarly works. It was checked on 2026-10-15:
- Basic queries need no key; a free key raises the daily budget tenfold, and paid plans are only for heavy use.
- It covers Crossref's DOIs and adds authors with ORCID links, venues, citation counts and open-access locations in one response.

Policy §4 denies external egress by default. Searching OpenAlex sends text about a proposal outside the institution.

## Decision

1. **Provider.** ResearchMAP finds published literature through OpenAlex, behind a `ScholarlyLiteratureProvider` contract in the integration layer. The adapter accepts an explicit allowlist of fields:
   - the OpenAlex ID and DOI;
   - title, authors, year and venue;
   - citation count;
   - an open-access URL.

   Abstracts are not taken (owner decision, 2026-10-15). A Crossref adapter can implement the same contract later without domain changes.
2. **What leaves, and when.** Only the title and keywords of one proposal revision are sent, and only when the proposal's owner asks with "Find published literature". The abstract, methodology, files, names and identifiers are never sent. This is the egress approval recorded in policy §4.3.
3. **Who.** The proposal owner searches, on any saved revision of their own proposal, and only the owner reads the results. This matches the owner scope of related-work checks.
4. **Evidence, not records.** Each search is stored with:
   - the provider, adapter version and exact query sent;
   - the requester and timestamps;
   - its status and results.

   Results are labelled "External, from OpenAlex" and are advisory. They never create or change ResearchWorks, proposals or decisions. A search is out of date once a newer revision exists.
5. **Failure isolation.** Searches run as background jobs with a 10-second timeout. Failures are classified (unavailable, rate limited, rejected) and change nothing else. The same query on the same revision within 7 days reuses the stored result.
6. **Off by default.** `SCHOLARLY_PROVIDER=openalex` turns it on. `OPENALEX_API_KEY` and `OPENALEX_MAILTO` are optional. With it off, the panel says so and every other workflow is unchanged.

## Consequences

- Researchers get attributed, external literature beside their proposal, with no paid service.
- Proposal titles and keywords reach OpenAlex when an owner asks. The policy amendment records that the owner accepts this; drafts are not otherwise exposed.
- One more outbound dependency, isolated by the job, its timeout and the disabled state. Tests use recorded replies and never call the network.
- New tables for searches and results, rebuildable and never authoritative for research records.
- The baseline's Crossref recommendation stays open as a second adapter.

## Alternatives considered

- **Crossref first, as the baseline recommends.** Crossref often lacks abstracts and open-access locations, and its search ranks less usefully for short topic queries. OpenAlex already includes Crossref's DOIs.
- **Semantic Scholar.** Good relevance, but its API terms and key requirements fit an institutional deployment less well.
- **Sending the abstract for better matching.** Rejected for privacy: titles and keywords say what a proposal is about without its argument.
- **Calling OpenAlex synchronously from the request.** Simpler, but a slow provider would hold up the page. A job isolates it, as related-work checks do.

## Rollout and rollback

- Ships off. Turning it on is one setting; turning it off hides the panel's action and leaves stored searches readable to their owners.
- Rollback removes the setting. The migration's downgrade drops the two tables after the stored searches are discarded.

## Approval record

- **2026-10-15:** the owner approved the scope, chose idea 1 only, and allowed a proposal's title and keywords to be sent to OpenAlex on click (#128).
- **2026-10-15:** the owner approved the plan, this ADR and the §4.3 policy amendment, choosing owner-only searches and metadata without abstracts (#128, issuecomment-6195692282).
