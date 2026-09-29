# GitHub integration

The server-side adapter receives a repository reference associated with a `SOFTWARE` ResearchOutput, validates host/owner/name, resolves permitted credentials, and retrieves the minimum approved metadata. PostgreSQL stores the link, refresh state, timestamps and selected attributed enrichment.

The adapter handles public/private visibility, revoked or missing credentials, rate limits, unavailable/deleted repositories, renamed repositories, stale data and timeouts. Tokens never reach the browser, logs, events or documents. Linking a repository is optional per ResearchWork, does not transfer institutional ownership to GitHub and cannot make repository activity an academic-quality measure.

## V1 ownership and authorization

`collaboration_recognition` owns `RepositoryLink` and its cached metadata. It reads a
ResearchOutput only through `documents_submissions.public`; `integrations` owns the
provider-neutral contract and GitHub adapter. This follows the accepted module boundary
rather than placing a provider link inside the ResearchWork aggregate.

Only the ResearchWork's lead owner, acting in the researcher role, may link, synchronize
or unlink its `SOFTWARE` output. Co-researchers, coordinators and administrators do not
mutate the link. Anyone already authorized to view the ResearchWork may read the link,
cache and health state; hidden outputs remain `404`.

## Metadata and failure contract

The V1 allowlist is the provider repository identifier, canonical URL, owner/name,
description, default branch, primary language, SPDX licence identifier, public/private
visibility, archived flag and provider update time. Stars, forks, watchers, commits,
contributors, push frequency and other activity metrics are neither stored nor scored.

Each cache records provider, adapter version, last attempt, last success, safe status and
an optional rate-limit retry time. `unavailable`, `authentication_failed`, `rate_limited`
and `not_found` update health without clearing the last successful metadata. Provider
response bodies and exception messages are discarded; API responses, logs, audit records
and failure events contain stable internal codes only.
