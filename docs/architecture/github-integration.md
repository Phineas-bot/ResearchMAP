# GitHub integration

The server-side adapter receives a repository reference, validates host/owner/name, resolves permitted credentials, and retrieves the minimum approved metadata. PostgreSQL stores the link, refresh state, timestamps, and selected derived metadata.

The adapter handles public/private visibility, revoked or missing credentials, rate limits, unavailable/deleted repositories, renamed repositories, stale data, and timeouts. Tokens never reach the browser, logs, events, or documents. Linking a repository does not transfer ownership of institutional project data to GitHub.
