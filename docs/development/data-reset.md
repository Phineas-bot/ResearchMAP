# Seed, import, and reset workflow

Sprint 0 must provide explicit, environment-guarded commands for schema migration, deterministic development seed data, historical import, projection rebuild, embedding rebuild, and local reset.

Reset commands must refuse production-like environments, print exact targets, separate data deletion from ordinary startup, and require an explicit confirmation flag. Neo4j and embedding rebuilds derive from PostgreSQL; they do not delete authoritative records. Import commands are resumable, auditable, validate before commit, and report rejected rows without losing source provenance.
