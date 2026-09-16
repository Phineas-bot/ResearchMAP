# Deployment baseline

Local development uses Compose for PostgreSQL/pgvector and Neo4j; application containers join as Sprint 0 scaffolds become executable. Production topology requires a separately reviewed configuration with HTTPS termination, private data services, managed secrets, non-root application containers, durable storage, backups, health probes, logs/metrics, and documented restore tests.

Environment configuration is validated at startup. Production must not use example credentials or publish database/Neo4j ports. Deployment automation may not run from an implementation task without explicit target-environment authorization.
