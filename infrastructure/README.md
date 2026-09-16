# Infrastructure

The current Compose environment provides PostgreSQL with pgvector and Neo4j Community for local development. Application services are added during Sprint 0 after their executable scaffolds exist.

## Start services

1. Copy `.env.example` to `.env` and keep it untracked.
2. Run `docker compose up -d --wait`.
3. Run `docker compose ps` to inspect health.
4. Run `docker compose down` to stop services without deleting data.

Named volumes preserve local data. Removing volumes is destructive and requires an explicit, verified target and user approval.

The credentials in `.env.example` are development-only. Deployment must use managed secrets, private service networking, backups, and a separately reviewed production configuration.
