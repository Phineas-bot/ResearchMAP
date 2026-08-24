# Similarity model

The initial baseline embeds approved project/proposal text using a small local SentenceTransformers model and compares normalized vectors with pgvector. Structured overlap may supplement, but not disguise, semantic score components.

Store the model/preprocessing/source versions and explain what contributed to a result. Thresholds are workflow cues only after evaluation; no threshold automatically classifies duplication, plagiarism, novelty, approval, or rejection.
