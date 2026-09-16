# Semantic search

Hybrid discovery combines PostgreSQL full-text search, pg_trgm fuzzy matching, structured filters, and pgvector similarity. Ranking logic and filter order are versioned and evaluated; keyword-only behavior remains available when the model/index is unavailable.

Queries and results obey visibility before ranking. Responses identify search mode, stable ResearchWork/ResearchOutput metadata, scores where meaningful and explanation evidence permitted to the viewer. Public search uses PublicationRecords only.
