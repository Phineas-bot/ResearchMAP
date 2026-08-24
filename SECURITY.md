# Security policy

## Reporting

Do not disclose suspected vulnerabilities in a public issue. Report them privately to the repository owner or the university project supervisor with reproduction details, affected versions, impact, and any safe mitigation.

## Security boundaries

ResearchMap handles identities, academic records, uploaded documents, repository links or tokens, collaboration requests, and role-aware notifications. Treat these as sensitive even in development.

- Enforce authorization server-side for every protected resource and action.
- Scope documents, notifications, search results, and graph projections to the viewer's visibility.
- Validate file type, size, filename, and content; store files outside executable paths.
- Never expose access tokens to the browser or persist plaintext secrets.
- Sanitize rendered extracted text and external metadata.
- Log security-relevant actions without logging passwords, tokens, document bodies, or unnecessary personal data.
- Use least-privilege database and integration credentials.
- Keep dependencies pinned and review automated update pull requests.

Security acceptance and threat surfaces are documented in `docs/security/threat-surface.md`.
