# Similarity model

The initial baseline embeds authorized proposal, ResearchWork metadata and SubmissionVersion chunks using a small local SentenceTransformers model and compares normalized vectors with pgvector. Structured overlap may supplement, but not disguise, semantic score components.

Store model, preprocessing, chunking, corpus and source versions and explain what contributed to a result. Thresholds are workflow cues only after evaluation; no threshold automatically classifies duplication, plagiarism, authorship, novelty, approval, rejection or misconduct. External provider evidence is mapped into a separate versioned SimilarityReport.

The first baseline, for proposal related-work checks, and how it is evaluated and replaced, are in [proposal-overlap.md](proposal-overlap.md).
