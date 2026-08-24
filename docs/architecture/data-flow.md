# Data flow

## Authoritative write

Client request -> FastAPI validation -> authorization/domain policy -> PostgreSQL transaction -> persisted domain event -> response.

## Derived processing

Committed event -> background worker -> document extraction, embedding, Neo4j projection, notification, or external metadata refresh -> versioned status/result in PostgreSQL. Retries use stable idempotency keys.

## Read

Client query -> authorization/visibility filter -> PostgreSQL/full-text/pgvector or graph adapter -> permitted result shaping -> response. Neo4j and semantic results are rechecked against authoritative visibility before return.
