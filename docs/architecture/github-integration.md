# GitHub integration

The server-side adapter receives a repository reference associated with a `SOFTWARE` ResearchOutput, validates host/owner/name, resolves permitted credentials, and retrieves the minimum approved metadata. PostgreSQL stores the link, refresh state, timestamps and selected attributed enrichment.

The adapter handles public/private visibility, revoked or missing credentials, rate limits, unavailable/deleted repositories, renamed repositories, stale data and timeouts. Tokens never reach the browser, logs, events or documents. Linking a repository is optional per ResearchWork, does not transfer institutional ownership to GitHub and cannot make repository activity an academic-quality measure.
