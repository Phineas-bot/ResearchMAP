# Data ownership

## PostgreSQL

PostgreSQL is authoritative for all institutional and workflow records, including relationships that are later projected to Neo4j. Database migrations are append-only once shared and must include upgrade, validation, and recovery considerations.

## pgvector

Vectors live beside authoritative ResearchWork, proposal and SubmissionVersion references but are derived artifacts. Store model identity, model revision, dimensions, normalization, preprocessing/chunking version, source checksum/version, visibility metadata and generation status. Re-embedding must be resumable and must not erase the previous searchable generation before the replacement is valid.

## Neo4j

Neo4j contains a projection for graph exploration and lineage. Every projected entity references its PostgreSQL identifier. Synchronization is idempotent; failed projection events are retryable; reconciliation can detect and repair drift; a full rebuild is supported.

## Documents and external metadata

The database owns metadata, workflow and access policy. Binary files are stored through a storage adapter; accepted SubmissionVersions are immutable. Extracted text, AI output, provider evidence and GitHub metadata are untrusted, versioned derived data. Automatic extraction creates suggestions requiring the validation rules in the intelligence baseline. Public services read only approved PublicationRecord projections.
