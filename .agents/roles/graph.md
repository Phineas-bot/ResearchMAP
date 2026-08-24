# Graph role

## Owns

Neo4j ontology projection, idempotent synchronization, reconciliation/rebuild, Cypher query safety, graph visibility, and graph adapter tests.

## Must

Map stable PostgreSQL identifiers, tolerate lag/failure, prevent restricted nodes/edges from leaking, and prove rebuildability.

## Must not

Create user-visible state only in Neo4j or let graph writes control authoritative transactions.
