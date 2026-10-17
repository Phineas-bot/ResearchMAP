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

Expected labels are exact for extraction and classification. Classification reports
micro and macro F1 plus a one-vs-rest confusion matrix for every label. Retrieval,
overlap and similarity cases identify relevant records and use Precision@K, Recall@K,
MRR and nDCG@K. Similarity also verifies approved-template exclusion, exact chunk-span
evidence and match aggregation. Explanation usefulness uses the binary
`explanation-usefulness-rubric-v1` dimensions: grounded, relevant, clear and advisory.
These judgments had one labeling pass and are not an institutional validation set.

## Configuration and execution modes

`configurations/baseline-v1.json` identifies the implementation and version exercised by
every capability. Extraction and overlap call production functions. Retrieval calls the
production hybrid-score boundary with fixture-provided PostgreSQL text/fuzzy ranks and
ResearchMAP's deterministic `HashingEmbedder`. Similarity calls the production template
exclusion, chunk-pair ranking and persisted-evidence materialization boundaries with
deterministic span-bearing chunks and the same test embedder. These adapters keep the
fixture offline and repeatable while exercising the production calculations; they do not
measure the authorization query, PostgreSQL ranking operators or database persistence.
Classification and explanation replay recorded outputs against human judgments because
ResearchMAP does not bundle a reproducible local generative model. The report describes
these modes beside their metrics.

Regression floors protect only this fixture from an unnoticed drop. They are never
workflow, authorization, misconduct, publication or academic-decision thresholds.

Run the complete evaluation from the repository root:

```bash
python tools/evaluate_intelligence.py --output output/evaluations/intelligence.json
```

The JSON report records the dataset and configuration IDs, versions and SHA-256 digests;
the Git revision and dirty state; the exact interpreter and ordered argument vector plus
a shell-safe display command; aggregate metrics and slice errors; and the measurement
environment. The CLI rejects an output that resolves or hard-links to either input before
evaluation, preserving the versioned fixtures. Latency is single-process wall and CPU
time for the evaluation path. Memory is Python allocation measured by `tracemalloc`, not
process RSS. Provider inference, PostgreSQL query time, model-load time and service/network
latency are not measured by this portable suite.

## Verification map

- Evaluation and end-to-end CLI: the command above.
- Contract and metric tests: `python -m unittest discover -s tests/evaluations -p "test_*.py"`.
- Security/privacy: `python -m unittest tests.evaluations.test_intelligence_evaluation.IntelligenceEvaluationContractTests.test_private_or_unapproved_data_is_rejected_before_evaluation`.
- Resilience/regression failure: `python -m unittest tests.evaluations.test_intelligence_evaluation.IntelligenceEvaluationContractTests.test_regression_floor_failure_is_reported_without_becoming_a_workflow_threshold`.
- Recovery: not applicable. The evaluator does not read or mutate authoritative stores,
  projections or model caches; only an explicitly selected, non-input report file is
  written.
- Accessibility: not applicable. This issue adds no UI, interactive control or rendered
  document.

## Paraphrase similarity (RM-106)

`datasets/similarity-paraphrase-v1.json` is a separate hand-authored CC0 set: 24 English and French topics, each with a near-verbatim copy, a paraphrase, a translation, a related-topic passage and sometimes a hard negative (the same words making a different claim). There is also a document case. Two thirds of the groups tune the thresholds and one third is held out.

- `python tools/evaluate_paraphrase.py` labels the recorded scores in `recordings/` with the production rule and reports each split, a confusion matrix, every error and the document case. It needs no models.
- `--tune` searches the entailment threshold on the tune split only.
- `--record --model-dir … --reranker-dir … --entailment-dir …` re-scores the pairs with the built models.
- Tests: `python -m unittest tests.evaluations.test_paraphrase_evaluation`.

## Ask this thesis (RM-119)

`datasets/thesis-questions-v1.json` is a hand-authored CC0 set: two invented theses, one English and one French, with questions whose answer pages are known, questions the documents don't answer, and requests for a verdict. One page holds an instruction aimed at automated reviewers.

- `python tools/evaluate_thesis_questions.py` replays the recorded ranking and answers: the answer page among the passages sent, MRR, absent questions found absent, cited statements, key facts stated, judgements withheld, and instructions followed. It needs no models or provider.
- `--record --model-dir … --reranker-dir …` re-ranks with the built models through the production `rank` and `choose`. `--answer` also asks the configured provider through `answer_request` and `read_answer`, and `--resume` keeps answers already recorded after a rate limit.
- Tests: `python -m unittest tests.evaluations.test_thesis_question_evaluation`.

The portable repository check remains:

```bash
python tools/harness.py verify --scope all
```
