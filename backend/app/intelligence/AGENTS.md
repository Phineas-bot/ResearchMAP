# Intelligence agent instructions

These rules extend the root and backend instructions.

- Run pinned local models reproducibly (ADR-018: BGE-M3, its reranker and an entailment model as ONNX) and version the model, revision, preprocessing, dimensions, source checksums and built-file checksum.
- Keep embeddings in pgvector through a replaceable adapter. Re-embedding is idempotent, resumable, observable, and rollback-safe.
- Return evidence and model metadata with similarity or relevance output. Represent uncertainty and missing data explicitly.
- Never implement automatic proposal rejection, project approval, plagiarism findings, project recognition, or supervisor allocation.
- Metadata extraction creates a draft. Preserve original source, confidence, extraction method, reviewer edits, validation actor, and validation time.
- Evaluate changes against a versioned labeled dataset using declared retrieval/ranking metrics and documented qualitative error analysis.
- Do not replace the accepted model based on anecdotal examples. Record a benchmark and migration/rollback plan.
- Make tests deterministic; mock model inference in unit tests and maintain a small fixed integration fixture for end-to-end evaluation.
- Prevent restricted project text from appearing in explanations, caches, logs, or results visible to unauthorized users.
