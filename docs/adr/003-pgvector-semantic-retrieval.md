# ADR-003: pgvector semantic retrieval

- Status: Accepted
- Date: 2026-08-23
- Basis: Approved V1 intelligence architecture

## Decision

Store versioned embeddings with PostgreSQL references and use pgvector for semantic nearest-neighbor retrieval, alongside PostgreSQL full-text and fuzzy search.

## Consequences

Semantic and institutional filters can be combined. Model/preprocessing metadata, dimensions, indexes, re-embedding, evaluation, and rollback become explicit operational responsibilities.
