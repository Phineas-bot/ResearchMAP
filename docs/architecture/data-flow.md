# Data flow

## Authoritative write

Client request -> FastAPI validation -> resource authorization/domain policy -> PostgreSQL transaction -> persisted domain/outbox event -> response.

## Derived processing

Committed event -> background worker -> document extraction, compliance, embedding, similarity, optional AI enrichment, Neo4j projection, notification, or external metadata refresh -> versioned status/result in PostgreSQL. Retries use stable idempotency keys.

## Read

Internal query -> authorization/visibility scope -> PostgreSQL/full-text/pgvector or graph adapter -> permitted result shaping -> response. Public query -> PublicationRecord projection only -> public-safe response. Neo4j and semantic results are rechecked against authoritative visibility before return.
