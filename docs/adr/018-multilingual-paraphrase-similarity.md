# ADR-018: Multilingual embeddings and confirmed paraphrase similarity

- Status: Accepted
- Date: 2026-10-11
- Owners: ResearchMAP project owner
- Related issue: RM-106 (#111)

## Context

Every semantic feature embedded text with `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions, English): Discover search, related-work checks, proposal overlap and submission similarity. Submission similarity compared 1,200-character chunks, scored every target-source pair in Python and showed the 20 highest scores.

That found shared topics and copied text, but:

- it missed most paraphrase (the RM-090 suite records this as the expected failure `similarity-paraphrase-gap`);
- it handled French poorly, although the institution works in English and French;
- reviewers saw a score, not the kind of similarity.

The owner decided, on 2026-10-08 and 2026-10-10–11 (#111):

- **Embeddings:** BGE-M3 multilingual embeddings on sentence-sized pieces, with headings, templates and references filtered.
- **Confirmation:** a local cross-encoder confirms paraphrase, and matches are labelled Verbatim, Paraphrase or Related topic.
- **Report shape:** one entry per source project, with document coverage and highlighted pairs.
- **Explanations:** cloud LLM explanations of the strongest matches, advisory only.
- **Worker:** 2 to 3 replicas, with faster execution (ONNX, int8, batching, shortlist then confirm).
- **Thresholds:** tuned on known examples and approved by the owner.
- **Model scope:** BGE-M3 replaces all-MiniLM everywhere.
- **Gate 2:** a third model checks that a paraphrase says what its source says (option 2b).

## Decision

1. **One multilingual embedding model.** [`BAAI/bge-m3`](https://huggingface.co/BAAI/bge-m3) (MIT licence) replaces all-MiniLM for every embedding.
   - Dense vectors only: 1024 dimensions, unit length.
   - It is pinned by revision and by the SHA-256 of every source file.
   - The official ONNX export is quantized to int8 at image build, and the output's SHA-256 is pinned too.
2. **Confirmation.** [`BAAI/bge-reranker-v2-m3`](https://huggingface.co/BAAI/bge-reranker-v2-m3) (Apache-2.0) scores shortlisted pairs.
   - It is exported to ONNX and quantized to int8 at build, with the output pinned.
   - It is a relevance model, so it cannot tell "same words, different claim" from a paraphrase on its own.
3. **Entailment.** [`MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7`](https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7) (MIT) checks every confirmed pair.
   - A pair is a Paraphrase only when **the source passage entails the submission's passage**.
   - The owner approved the check as "each passage implies the other". Measurement showed that two-way entailment rejects most genuine paraphrases, because a paraphrase usually condenses its source and loses detail. One direction keeps them, and still rejects "same words, different claim".
   - This model runs as its **fp32** ONNX export. Dynamic int8 quantization changed its answers: a paraphrase dropped from 0.67 to 0.09 and a contradiction rose from 0.02 to 0.78. Per-channel and MatMul-only variants were no better.
4. **Runtime without PyTorch.**
   - The api, worker and similarity worker run the models with `onnxruntime` and `tokenizers`, on CPU and offline, from files built into the images.
   - PyTorch, Transformers and Optimum are installed only in the image's model-build stage.
   - Tests use deterministic stand-ins.
5. **Similarity v2 (`submission-paraphrase-v2`).**
   - **Pieces:** sentence-sized pieces of the main text, with exact positions. Headings, captions, short pieces, approved templates and faculty-wide boilerplate are left out.
   - **Embedding:** each processing run is embedded once and stored as one float32 matrix.
   - **Shortlist:** the 5 nearest corpus pieces for each piece of the report's frozen corpus, found by exact search.
   - **Confirmation:** the reranker scores up to 400 shortlisted pairs, and entailment checks the confirmed ones.
   - **Labels:**
     - *Verbatim*: word overlap ≥ 0.70.
     - *Paraphrase*: confirmation ≥ 0.50 and entailment ≥ 0.50.
     - *Related topic*: meaning ≥ 0.50.
     - Translations count as Paraphrase, noting both languages.
   - **Aggregation:** one group per source project, showing up to 5 pairs. Coverage is the share of main text inside Verbatim or Paraphrase pairs, computed from what the viewer may see.
   - **Explanations:** a follow-up job explains the strongest pair of the top 3 sources through the AI Gateway (task `explain_similarity_match`). ADR-017's demonstration approval covers every task, so it applies in cloud mode.
6. **A dedicated similarity worker.**
   - The `similarity-worker` service claims only similarity jobs (claims are filtered by job kind, and `SKIP LOCKED` keeps replicas apart).
   - It runs `SIMILARITY_WORKER_REPLICAS` replicas: 2 by default, 3 at most.
   - The general worker runs every other job.
7. **Thresholds are versioned configuration.** They are recorded in each report's configuration digest, and changing them is a configuration release with a new evaluation run.

## Measurements

Measured on 2026-10-11 on the reference machine (16 CPUs), with the pinned int8 BGE-M3 and reranker and the fp32 entailment model.

**Quality.** On `similarity-paraphrase-v1` (24 English and French topics, 153 labelled pairs), held-out test split, approved thresholds:

| Label | Precision | Recall |
| --- | --- | --- |
| Verbatim | 1.00 | 1.00 |
| Paraphrase (including translation) | 1.00 | 0.94 |
| Related topic | 0.86 | 0.55 |

- Macro-F1 is 0.85, against 0.84 without the entailment check.
- Hard negatives (same words, different claim) labelled Paraphrase: 1 of 8, against 6 of 8 without it.
- The document case gets 7 of 8 passages right.

**Related-work ranking** is unchanged: recall@5 = 1.0 and MRR = 1.0 on `overlap-fixture-v1`, as with all-MiniLM.

**Speed.** One report (800-sentence thesis against a 16,000-piece corpus, 4 threads):

| Stage | Time |
| --- | --- |
| Embedding the thesis (done once per document) | 23 s (35 pieces/s) |
| Shortlist | 1.5 s |
| Confirming 400 pairs | 24 s (17 pairs/s) |
| Entailment | 14 pairs/s, only for confirmed pairs |
| Whole report | about 48 s, plus up to about 30 s of entailment |

**Replicas** (4 threads each): 1 → 3.3 jobs/min, 2 → 4.0, 3 → 4.3. Gains flatten as the models compete for memory bandwidth.

**Memory:**

| Model or worker | Memory |
| --- | --- |
| BGE-M3 int8 | 0.86 GB |
| Reranker int8 | 0.82 GB |
| Entailment fp32 | 1.47 GB |
| Similarity worker | about 3.2 GB (limit 4 GB) |
| api and general worker | about 0.9 GB each for BGE-M3 |

**Reproducible builds.** Two builds of each model produced byte-identical files.

## Consequences

- **Benefit:** paraphrase and translation are found and labelled, and different claims in shared words are kept apart. Reports say what kind of similarity they found.
- **Benefit:** one multilingual model serves search, related-work checks and proposal overlap in English and French.
- **Benefit:** the images lose PyTorch at runtime.
- **Cost:**
  - each similarity worker needs about 3.2 GB;
  - a build downloads about 5.2 GB and exports two models;
  - the api loads BGE-M3 to embed search queries.
- **Data migration:** the three vector columns go from 384 to 1024 dimensions.
  - The migration deletes the stored vectors, which are rebuildable projections. The texts they come from are untouched.
  - Recovery: run `search_cli rebuild`. Chunk and proposal vectors are recomputed on demand.
  - Stored reports keep the model and index version they recorded.
- **Limits:**
  - Related topic is cautious (recall 0.55).
  - The dataset is synthetic, from one author, with one labelling pass.
  - Languages other than English and French are untested.
- **Explanations:** in cloud mode, explanations send two excerpts to the provider under ADR-017 only. With the gateway disabled, a report is complete without them.
- **Advisory only:** labels and coverage inform review and never decide it (ADR-009).

## Alternatives considered

- **Keep all-MiniLM and add a reranker:** still English-only, and its shortlist misses paraphrase.
- **BGE-M3 for similarity only:** two models to operate. The owner chose one.
- **`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` for confirmation:** faster but weaker. It remains a configuration-level fallback.
- **Two-way entailment:** rejects condensed paraphrases (paraphrase recall 0.50 on the test split).
- **int8 entailment:** changes the model's answers (measured above).
- **Replicating the whole worker:** loads the models in every replica.
- **A hosted embedding API:** contrary to ADR-006.

## Rollout and rollback

- **Rollout:**
  1. Build the images.
  2. Run the migration, which resets the vectors.
  3. Start the similarity workers.
  4. Run `search_cli rebuild --confirm-derived-rebuild`.

  New reports use v2, and Rerun gives a v2 report for an earlier version.
- **Observability:** each report records its models, thresholds and stage timings. Failures use the safe failure codes, including `corpus_not_ready`.
- **Rollback:** downgrade the migration and deploy the previous images.
  - The downgrade is refused in production, and wherever v2 reports exist, so evidence is never deleted.
  - In development it resets the vectors to 384 dimensions.

## Approval record

- **2026-10-10:** plan approved by the ResearchMAP project owner, with "replace all-MiniLM everywhere" (#111).
- **2026-10-11:** "approved all, 2b" covered the measured results, thresholds, replicas, this ADR, the report design and the entailment check (#111, issue comment of gate 2).
- The one-direction entailment rule above is a measured refinement of that approval, reported to the owner with the pull request.
