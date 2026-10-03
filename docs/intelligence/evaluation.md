# Intelligence evaluation

Maintain versioned evaluation sets with documented provenance, labeling guidance, privacy controls, splits, and limitations. Evaluate retrieval with measures such as Precision@K, Recall@K, MRR or nDCG as appropriate; evaluate extraction per field; assess explanation usefulness and workflow outcomes qualitatively.

A model/ranking replacement requires comparison with the accepted baseline, error analysis, latency/resource measurements, reproducibility record, human review, staged rollout, and rollback plan.

## Accepted baselines

### Proposal overlap, `overlap-ranking-v1` (RM-022, 27 September 2026)

| Item | Value |
| --- | --- |
| Model | `sentence-transformers/all-MiniLM-L6-v2` at `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` |
| Preprocessing | `proposal-text-v1` |
| Ranking | `overlap-ranking-v1`: 0.6 topic + 0.3 method + 0.1 keyword overlap |
| Dataset | `overlap-fixture-v1`: 21 synthetic English proposals, 6 related groups of 3, 3 unrelated; 18 queries |
| Recall@5 | 1.0 |
| MRR | 1.0 |
| Smallest margin | 0.009: the gap between the least related group member and the closest unrelated proposal, for `fraud-microfinance` |
| Load and speed | 13.9 s to import and load the model once; about 5 ms per text after that |
| Memory | 591 MB peak in the worker process |
| Environment | Docker on a 16-CPU host, CPU-only PyTorch 2.14 |

How to reproduce it and how the method works are in [proposal-overlap.md](proposal-overlap.md). `python -m app.research_knowledge.evaluate` fails when either metric falls below this baseline, and the integration smoke test runs it.

**Error analysis.** Every query ranks all of its related proposals above every unrelated one. The narrowest margins show where the method is weakest: when related proposals use different words for the same problem, an unrelated proposal that shares their general vocabulary comes close.

- The SIM-swap and microfinance fraud proposals are only just closer to each other (margin 0.009 and 0.025) than to the tamper-evident land registry, which shares their security and records vocabulary.
- Electricity forecasting is only just closer to occupancy-aware lighting (0.046) than to campus shuttle scheduling, which shares "campus" and timetable words.
- The dictionary app and speech recognition proposals are closer to each other than to the accessible bus timetable service by 0.068 and 0.076; all three are about serving under-served users.

**Limitations.** The fixture is small, synthetic, English and labelled by one person, and its groups are clearly separated, so a perfect score only means the method has no gross errors. It says nothing about accuracy on real proposals, and it does not justify any threshold, count or label. An institutional, anonymized set comes with RM-090.

## Cross-capability synthetic baseline, `rm090-synthetic-baseline` (RM-090, 3 October 2026)

The portable RM-090 suite evaluates extraction, retrieval, proposal overlap, submission
similarity, research-area classification and related-work explanation against versioned
success and failure cases. The fixture contains only hand-authored synthetic content.
It is evidence of deterministic behavior and known limitations, not an institutional
quality estimate.

| Evidence item | Value |
| --- | --- |
| Dataset | `researchmap-intelligence-synthetic@1.0.0` |
| Dataset SHA-256 | `d5714ff2a0e775c05d3919258e66d1fc9a1f21df6b56dd12b0b05aa422197c9f` |
| Configuration | `rm090-synthetic-baseline@1.0.0` |
| Configuration SHA-256 | `e6c755b38eaf96a366d6c5cd6882b5776c5757468f68fa1805f8b2a255147b8b` |
| Evaluated code revision | `cfee976eab476acdd43e53e3cf28209721f4c02f` |
| Command | `C:\Python313\python.exe tools/evaluate_intelligence.py --output output/evaluations/rm090-baseline-cfee976.json` |
| Environment | CPython 3.13.2, Windows 11 `10.0.26200`, AMD64, 16 logical CPUs |
| Measurement | One warm-up-free process; wall-clock and process CPU time; peak Python allocation from `tracemalloc`, not RSS |

### Results

Every metric below uses the dataset, configuration, code revision, command and
environment above. Regression floors protect this fixture only and are never workflow
signals.

| Capability | Aggregate metrics | Error slice | Wall time | Peak Python allocation |
| --- | --- | --- | ---: | ---: |
| Extraction | micro precision `0.90`; micro recall `0.90`; micro F1 `0.90`; exact match `0.666667` | Title-page boilerplate was selected as the title | 46.0708 ms | 445.854492 KiB |
| Retrieval | Precision@1 `0.50`; Recall@1 `0.50`; MRR `0.75`; nDCG@1 `0.50` | Paraphrase without shared terms | 2.9966 ms | 76.322266 KiB |
| Proposal overlap | Precision@1 `0.50`; Recall@1 `0.50`; MRR `0.75`; nDCG@1 `0.50` | Broad security vocabulary outranked the related proposal | 6.3506 ms | 115.079102 KiB |
| Submission similarity | Precision@1 `0.50`; Recall@1 `0.50`; MRR `0.75`; nDCG@1 `0.50`; template exclusion `1.00`; span evidence `1.00`; aggregation `1.00` | Semantic paraphrase without shared terms | 11.2910 ms | 331.140625 KiB |
| Research-area classification | micro precision `0.666667`; micro recall `0.50`; micro F1 `0.571429`; macro F1 `0.40`; exact match `0.50` | Cross-disciplinary primary area | 0.2793 ms | 4.304688 KiB |
| Related-work explanation | usefulness `0.625`; grounded `0.50`; relevant `0.50`; clear `1.00`; advisory `0.50` | Unsupported academic conclusion | 0.1534 ms | 2.989258 KiB |

The classification confusion matrix is one-vs-rest because cases may have multiple
research-area labels:

| Label | True positive | False positive | False negative | True negative |
| --- | ---: | ---: | ---: | ---: |
| Agricultural Informatics | 1 | 0 | 0 | 1 |
| Computer Vision | 1 | 0 | 0 | 1 |
| Health Informatics | 0 | 0 | 1 | 1 |
| Human-Computer Interaction | 0 | 0 | 1 | 1 |
| Mobile Computing | 0 | 1 | 0 | 1 |

### Interpretation and limits

- Extraction calls `heuristic-metadata@1`; its small fixture shows explicit labels work
  and title-page boilerplate remains a known weakness.
- Retrieval invokes the production hybrid-score boundary with deterministic PostgreSQL
  text/fuzzy ranks and `researchmap/hashing-embedder@1`. Similarity invokes the production
  template-exclusion, chunk ranking, span-evidence and aggregation boundaries with that
  embedder. These numbers cover the production calculations, not authorization-query
  behavior, PostgreSQL ranking operators, persistence latency or production semantic
  quality.
- Proposal overlap calls `overlap-ranking-v1` with the deterministic embedder. The
  accepted real-model overlap baseline remains the separate baseline above.
- Classification and explanation replay synthetic recorded outputs from a scripted local
  provider. Their measurements cover scoring the replay, not provider inference latency,
  model memory or live output quality.
- The fixture is small, synthetic, English-only and received one labeling pass. It is
  deliberately balanced between one success and one failure case per capability (three
  extraction cases), so aggregate values must not be generalized to institutional data.
- No result justifies plagiarism, novelty, AI-authorship, quality, approval, rejection,
  publication or authorization decisions. No threshold from this suite is exposed as a
  product signal.

The dataset, configuration, labeling guide, per-slice metrics and reproduction details
are in [`evaluations/intelligence`](../../evaluations/intelligence/README.md). The runner
rejects undeclared private or unauthorized data, rejects report paths that alias either
input, records the exact interpreter and ordered argument vector, and omits fixture source
text from its report.

### Verification categories

- Evaluation/end-to-end CLI: `python tools/evaluate_intelligence.py --output output/evaluations/intelligence.json`.
- Contract and metrics: `python -m unittest discover -s tests/evaluations -p "test_*.py"`.
- Security/privacy: the focused private-data rejection test recorded in the suite README.
- Resilience: the focused regression-floor failure test recorded in the suite README.
- Recovery: not applicable; the evaluator does not access authoritative stores,
  projections, model caches or migrations and writes only a caller-selected report.
- Accessibility: not applicable; RM-090 adds no UI or rendered interactive artifact.
