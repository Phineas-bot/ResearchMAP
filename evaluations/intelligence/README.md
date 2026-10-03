# Intelligence evaluation suite

This RM-090 suite measures the implemented extraction, retrieval, proposal-overlap,
submission-similarity, research-area classification and related-work explanation
boundaries on a fixed versioned fixture. It is read-only and runs without network access,
credentials, private research content or a paid provider.

## Data and judgments

`datasets/synthetic-v1.json` is hand-authored synthetic English data under CC0-1.0. Its
manifest records provenance, authorization, split, labeling guidance and limitations.
Each capability includes an expected success and an expected failure or limitation case.
The runner refuses data unless the manifest declares it synthetic or approved-anonymized
and confirms that it contains no private research.

Expected labels are exact for extraction and classification. Retrieval, overlap and
similarity cases identify relevant records and use Precision@K, Recall@K, MRR and nDCG@K.
Explanation usefulness uses the binary `explanation-usefulness-rubric-v1` dimensions:
grounded, relevant, clear and advisory. These judgments had one labeling pass and are not
an institutional validation set.

## Configuration and execution modes

`configurations/baseline-v1.json` identifies the implementation and version exercised by
every capability. Extraction and overlap call production functions. Retrieval and
similarity use ResearchMAP's deterministic `HashingEmbedder`, so the fixture remains
offline and repeatable. Classification and explanation replay recorded outputs against
human judgments because ResearchMAP does not bundle a reproducible local generative
model. The report describes these modes beside their metrics.

Regression floors protect only this fixture from an unnoticed drop. They are never
workflow, authorization, misconduct, publication or academic-decision thresholds.

Run the complete evaluation from the repository root:

```bash
python tools/evaluate_intelligence.py --output output/evaluations/intelligence.json
```

The JSON report records the dataset and configuration IDs, versions and SHA-256 digests;
the Git revision and dirty state; the exact command; aggregate metrics and slice errors;
and the measurement environment. Latency is single-process wall and CPU time for the
evaluation path. Memory is Python allocation measured by `tracemalloc`, not process RSS.
Provider inference, PostgreSQL query time, model-load time and service/network latency are
not measured by this portable suite.

## Verification map

- Evaluation and end-to-end CLI: the command above.
- Contract and metric tests: `python -m unittest discover -s tests/evaluations -p "test_*.py"`.
- Security/privacy: `python -m unittest tests.evaluations.test_intelligence_evaluation.IntelligenceEvaluationContractTests.test_private_or_unapproved_data_is_rejected_before_evaluation`.
- Resilience/regression failure: `python -m unittest tests.evaluations.test_intelligence_evaluation.IntelligenceEvaluationContractTests.test_regression_floor_failure_is_reported_without_becoming_a_workflow_threshold`.
- Recovery: not applicable. The evaluator does not read or mutate authoritative stores,
  projections or model caches; only an explicitly selected report file is written.
- Accessibility: not applicable. This issue adds no UI, interactive control or rendered
  document.

The portable repository check remains:

```bash
python tools/harness.py verify --scope all
```
