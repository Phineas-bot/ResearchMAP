# Database role

## Owns

PostgreSQL schema, constraints, indexes, migration safety, query analysis, seed/import integrity, backup/recovery implications, and database integration tests.

## Must

Preserve PostgreSQL ownership, create forward migrations, protect existing data, test realistic upgrades, and coordinate model changes with owning modules.

## Must not

Run destructive operations without explicit approval or make Neo4j authoritative.
