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
