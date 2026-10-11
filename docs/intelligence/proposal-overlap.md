# Proposal overlap: the related-work check baseline (RM-022)

This is the model card and method record for related-work checks on proposals. The API is described in [`docs/api/related-work.md`](../api/related-work.md). The rules it follows are in [guardrails](guardrails.md) and [similarity model](similarity-model.md).

## What it does and does not do

A check ranks the proposals its reader can already open by how close they are to one exact revision. For each of the closest five it shows:

- similarity of topic and of method;
- the terms and keywords both proposals use;
- the research type;
- an excerpt of the abstract.

It informs review. It does not:

- apply a threshold or a pass mark;
- count "related" records;
- label anything high, low, duplicated, plagiarised or novel;
- change a proposal or record a decision.

A count or workflow cue needs an evaluated, institutional threshold first (RM-090).

## Pipeline

1. **Corpus.** Fixed by the check's scope before anything is compared:
   - `owner-proposals-v1`: the current revision of each of the owner's other proposals in the department;
   - `department-submitted-v1`: the submitted revision of each other submitted proposal in the department.
2. **Text, `proposal-text-v1`.** Each text is NFC-normalized and its whitespace collapsed. Empty texts are not embedded, and a missing text is shown as missing rather than scored.
   - Topic: title and abstract, joined as `Title. Abstract`.
   - Method: the methodology summary.
3. **Embedding.** Each text is embedded once per index version and kept in pgvector (`proposal_text_embeddings`, `vector(1024)` since RM-106). Revisions never change, so later checks reuse the vectors.
4. **Similarity.** PostgreSQL computes cosine distance (`<=>`) only between the checked revision and the corpus revisions. Similarity is `max(0, 1 − distance)`, from 0 to 1. The search is exact, with no approximate index: corpora are department-sized. An HNSW index can be measured and added when they grow.
5. **Ranking, `overlap-ranking-v1`.**
   - The score is 0.6 × topic + 0.3 × method + 0.1 × keyword overlap (Jaccard over normalized keywords).
   - A missing text counts as 0.
   - Ties go to the newer revision, then the lower identifier.
   - The five highest are stored. The score only orders matches and is never shown as a measure.
6. **Explanations**, also part of `overlap-ranking-v1`.
   - Shared terms come from the checked text: two-word terms first, then single words that no two-word term already covers, at most four.
   - Function words and words every proposal uses ("project", "study", "research") are left out.
   - Simple plurals match their singular.

Every run stores:
- the index version (model name, revision, weights checksum, dimensions, preprocessing version);
- the ranking version;
- the compared revisions with their text hashes and a digest.

## Model

Since RM-106 the model is BGE-M3, as everywhere (ADR-018); all-MiniLM-L6-v2 was the first baseline.

| Property | Value |
| --- | --- |
| Model | `BAAI/bge-m3` |
| Revision | `5617a9f61b028005a4858fdac845db406aefb181` |
| Weights | The official ONNX export quantized to int8 at build; output SHA-256 `830e6134ead4638c9ead5131e8d857790f535830ff04bcde10266a3023ba6748` |
| Output | 1024 dimensions, normalized |
| Input limit | 512 tokens; longer text is truncated |
| Language | Multilingual, including English and French |
| License | MIT |
| Runtime | ONNX Runtime and tokenizers on CPU, in the api and worker images |

The images download the pinned sources and build the runtime file when they are built (`app.intelligence.fetch_model`, then `app.intelligence.build_models`). The build fails if a source or the result doesn't match its checksum. At run time the model loads offline on first use and verifies the checksum again. If it can't load, checks fail visibly and can be retried, while proposal workflows carry on.

## Dependency review

This review follows `docs/development/dependency-policy.md`.

- **Gap:** semantic similarity needs a sentence-embedding model. ADR-006 requires a local, open-source one, and the intelligence rules start from a SentenceTransformers baseline.
- **Licences:** the model is Apache-2.0. The added packages are Apache-2.0, BSD, MIT or ISC, except tqdm, which is dual-licensed MPL-2.0 and MIT.
- **Size:** about 285 MB of packages, including PyTorch's 187 MB CPU wheel, plus the 91 MB model, all in the worker image only. The first worker build downloads it all; later builds use Docker's cache. On slow connections, build with `--build-arg UV_HTTP_TIMEOUT=3600`.
- **Security:** the dependencies are locked in `uv.lock`, and the backend dependency audit in CI includes the `intelligence` group.
- **Replaceability:** everything that embeds text goes through the `Embedder` protocol. Tests use a deterministic hashing embedder and never load the model.

## Evaluation

The fixed fixture `backend/app/research_knowledge/fixtures/overlap-fixture-v1.json` holds 21 synthetic proposals: six related groups of three and three unrelated ones. Each grouped proposal is a query, and the other two members of its group are the relevant results. Run it with the real model in the worker image:

```bash
docker compose run --rm --no-deps worker python -m app.research_knowledge.evaluate
```

It prints Recall@5, mean reciprocal rank and every query whose first related proposal was not ranked first. It fails when either metric falls below the accepted baseline recorded in [evaluation](evaluation.md).

## Limitations

- **Synthetic evaluation data:** the fixture is short, English and synthetic, with one labeller. It catches regressions; it does not show accuracy on institutional proposals.
- **English only:** proposals in French or other languages get unreliable similarity.
- **Truncation:** long abstracts are cut at the model's input limit, so only their beginning counts.
- **Crude shared terms:** a shared term shows vocabulary in common, not a shared idea, and a generic phrase can appear.
- **Small researcher corpus:** until approved ResearchWorks and published records exist, a researcher's check only compares their own proposals, so it usually finds little.

## Changing the model or the method

1. Change `BASELINE_MODEL` in `backend/app/intelligence/model.py` (the worker image fetches whatever it pins), or change the preprocessing or the ranking and bump its version.
2. A new model or preprocessing creates a new index version automatically. Old vectors and reports stay as they are, and older reports show as out of date.
3. Run the evaluation, compare it with the accepted baseline, record the result and a qualitative error analysis in [evaluation](evaluation.md), and get it reviewed before it replaces the baseline.
4. To roll back, restore the previous values. The earlier index version and its vectors are still there.
