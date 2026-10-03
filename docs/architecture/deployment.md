# Deployment baseline

Local development uses Compose for PostgreSQL/pgvector and Neo4j; application containers join as Sprint 0 scaffolds become executable. Production topology requires a separately reviewed configuration with HTTPS termination, private data services, managed secrets, non-root application containers, durable storage, backups, health probes, logs/metrics, and documented restore tests.

Environment configuration is validated at startup. Production must not use example credentials or publish database/Neo4j ports. Deployment automation may not run from an implementation task without explicit target-environment authorization.

## Backup, restore and projection rebuild

PostgreSQL and the document-storage volume are the authoritative state; pgvector rows and the Neo4j graph are projections rebuilt from them. `tools/recovery.py` backs up both authoritative stores with a verifiable manifest, restores them into an empty Compose project, rebuilds the projections without changing authoritative rows, and reconciles. The procedure, its guards, interrupted-recovery handling and the recorded drill are in [the recovery runbook](../development/recovery.md). It is proven on the V1 Compose environment only: a production topology needs its own reviewed procedure built on the same checks, plus scheduled, off-site and encrypted backups that V1 does not provide.
