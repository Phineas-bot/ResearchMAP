# Similarity model

Every semantic feature embeds text with BGE-M3 (ADR-018, RM-106): authorized proposals,
ResearchWork metadata and search documents, related-work chunks, and the sentence-sized
pieces that submission similarity compares. Vectors from different models or
preprocessing never mix: each combination has its own index version.

Submission similarity labels pairs Verbatim, Paraphrase or Related topic.

- **Paraphrase** needs both a reranker's confirmation and an entailment model's judgement
  that the source passage entails the submission's.
- **Thresholds** were measured on `similarity-paraphrase-v1` and approved by the owner
  (see [evaluation.md](evaluation.md)). They are evidence for a reviewer, never a
  classification of duplication, plagiarism, authorship, novelty, approval, rejection or
  misconduct.
- **Provenance:** each report stores its model, preprocessing, corpus, thresholds and
  source versions, and explains each pair with both passages. External provider evidence
  would be mapped into a separate versioned SimilarityReport.

How the models are pinned, built and run is in
[ADR-018](../adr/018-multilingual-paraphrase-similarity.md); the report contract is in
[internal-similarity.md](../api/internal-similarity.md).
