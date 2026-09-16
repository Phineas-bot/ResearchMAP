# Infrastructure agent instructions

Read the root `AGENTS.md`, deployment baseline, security policy, and relevant ADRs before editing this subtree.

- Docker Compose is the local development contract. Services use explicit names, isolated networks, health checks, persistent named volumes, and environment-driven configuration.
- Keep development defaults separate from production configuration. Local convenience credentials must be clearly non-production and never reused in deployment examples.
- Pin image families deliberately and document upgrades. Do not use floating `latest` tags.
- Secrets belong in an approved secret store or untracked environment file, never an image, Compose file, CI log, or committed configuration.
- Expose only ports needed for local development. Production databases and Neo4j must not be public.
- Application services wait on health, tolerate dependency restarts, and run as non-root where practical.
- Infrastructure changes include validation, backup/recovery impact, rollback, and setup-document updates.
