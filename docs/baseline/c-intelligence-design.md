# ResearchMAP — Intelligence Design

**Document:** Workstream C
**Scope:** Revised V1 architecture baseline

## 1. Intelligence goals and boundaries

ResearchMAP intelligence helps users discover, understand and review institutional research. It does not grade research, approve proposals, declare plagiarism or make misconduct decisions.

### Core V1 intelligence

- automatic metadata extraction;
- hybrid semantic research discovery;
- proposal overlap evidence;
- submission-level and chunk-level internal similarity;
- research classification and related-work explanation;
- knowledge-graph lineage and relationship evidence;
- Research Coverage Explorer;
- recognition and GitHub enrichment; and
- provider-independent AI assistance.

## 2. Intelligence architecture

```mermaid
flowchart TB
    D[Authorized research data] --> X[Extraction and normalization]
    X --> E[Embedding and semantic index]
    X --> G[Graph projection]
    X --> C[Compliance checks]
    E --> S[Search and similarity]
    G --> S
    C --> R[Evidence reports]
    S --> R
    A[AI Gateway] --> R
    R --> H[Human interpretation and decision]
```

PostgreSQL and stored documents remain authoritative. Embeddings, graph edges, classifications, summaries and model outputs are derived and rebuildable.

## 3. Document processing pipeline

```mermaid
flowchart TB
    A[Upload] --> B[Validate and store]
    B --> C[Extract and normalize]
    C --> D[Metadata candidates]
    C --> E[Structure and format checks]
    C --> F[Chunk and embed]
    F --> G[Internal similarity]
    C --> H[Optional AI analysis]
    D --> I[Reports and candidates]
    E --> I
    G --> I
    H --> I
```

Every processor records status, version, timestamps and failure details. A provider failure must not corrupt the original version or invalidate unrelated reports.

## 4. Automatic metadata extraction

### Candidate fields

- title, abstract and keywords;
- authors and supervisors;
- research type, department and academic period;
- research areas, technologies and methodology;
- references, section boundaries and output type.

Extracted fields remain `UNVERIFIED` until accepted by an authorized user. Each candidate includes source span, extractor version and optional confidence.

### Extraction evaluation

Use labelled documents and report precision, recall and F1 for categorical fields; exact or normalized match rates for identifiers and titles; and manual error categories for ambiguous content.

## 5. Semantic indexing

### Unit of indexing

- research metadata record;
- abstract;
- approved or authorized document chunk; and
- selected output metadata.

Each vector record stores:

- source entity and version;
- text hash and chunk location;
- embedding model and dimensions;
- chunking-policy version;
- organizational and visibility metadata; and
- creation timestamp.

Changing the model or chunking policy creates a new index version rather than silently mixing incompatible vectors.

## 6. Hybrid research discovery

```mermaid
flowchart TB
    Q[Query and filters] --> A[Authorization scope]
    A --> M[Metadata retrieval]
    A --> V[Vector retrieval]
    A --> G[Graph evidence]
    M --> R[Hybrid ranking]
    V --> R
    G --> R
```

A reference ranking formulation is:

`score = w_semantic * semantic + w_metadata * metadata + w_graph * graph + w_recency * recency`

Weights are configurable and evaluated; they are not presented as objective academic quality.

Results explain why they matched, for example shared research area, semantic similarity, common technology or verified lineage.

## 7. Proposal overlap analysis

Proposal analysis retrieves related ResearchWorks and classifies evidence such as:

- topic overlap;
- methodology overlap;
- technology overlap;
- population or context overlap; and
- potential continuation or differentiation.

The report contains matched works, relevant excerpts, similarity measures and an explanation. It never outputs an automatic approval decision.

## 8. Submission similarity and integrity evidence

### 8.1 Internal similarity

- compare authorized chunks with the institutional corpus;
- retain matched spans and source identifiers;
- exclude the same version and configurable legitimate templates;
- aggregate matches without hiding chunk-level evidence; and
- preserve processor and corpus version.

### 8.2 External providers

Optional Turnitin/Copyleaks-style services are accessed through a `SimilarityProvider`. Raw provider conclusions are mapped to ResearchMAP evidence with provenance. Policy determines whether documents may leave institutional infrastructure.

### 8.3 AI-authorship risk

If demonstrated, AI-authorship risk is experimental and stored in a separate `AIAnalysisReport`. It is not merged with similarity and is never treated as proof.

## 9. AI Gateway

```mermaid
flowchart TB
    M[ResearchMAP modules] --> G[AI Gateway]
    G --> L[Local LLM provider]
    G --> C[Cloud LLM provider]
    G --> F[Future provider]
```

### Supported tasks

- `extract_semantic_metadata`
- `summarize_document`
- `classify_research_area`
- `analyse_section`
- `explain_related_work`
- `summarize_version_changes`
- `generate_faculty_insight`

### Gateway rules

- common request/response schema across providers;
- timeouts, retries and provider health isolation;
- prompt/policy version and model provenance;
- redaction or local-only mode for sensitive content;
- structured output validation; and
- no automatic write to authoritative fields.

## 10. Graph inference and lineage

Only verified relationships become authoritative graph edges. Candidate edges may be proposed from:

- semantic similarity;
- explicit citations;
- shared datasets or repositories;
- author/supervisor evidence; and
- user-submitted continuation claims.

Each relationship retains type, source, confidence, validation state and validator. `RELATED_TO` is not automatically equivalent to `EXTENDS` or `INSPIRED_BY`.

## 11. Coverage Explorer

Coverage analytics use verified dimensions:

- research type and workflow stage;
- faculty and department;
- academic year;
- research area and technology;
- output and publication type; and
- recognition and continuation status.

The system presents counts, trends and drill-down evidence. Sparse areas are not automatically labelled research gaps.

## 12. Recognition, collaboration and GitHub enrichment

- Recognition uses verified evidence and an authorized verifier.
- Collaboration recommendations expose the supporting related-work evidence.
- GitHub metadata is enrichment for a `SOFTWARE` output, not an academic quality measure.
- Stars, commits or repository activity cannot determine grades or recognition automatically.

## 13. External scholarly discovery

Crossref is the recommended V1 scholarly provider. External results remain visually distinct from institutional ResearchMAP records and retain DOI/provider identifiers. External retrieval enriches related literature; it does not silently create authoritative ResearchWorks.

## 14. Evaluation plan

| Capability | Evaluation |
|---|---|
| Semantic search | Precision@k, Recall@k, nDCG and reviewer relevance judgments |
| Proposal overlap | Reviewer agreement, useful-match rate and false-positive analysis |
| Internal similarity | Known-match recall, false positives and span accuracy |
| Metadata extraction | Field-level precision, recall, F1 and correction effort |
| Classification | Macro/micro F1 and confusion matrix |
| AI summaries | Factuality checklist, source coverage and human usefulness rating |
| Coverage analytics | Reconciliation against authoritative SQL counts |

Evaluation datasets must be anonymized or authorized and separated from demonstration examples.

## 15. Failure modes and safeguards

| Risk | Safeguard |
|---|---|
| Private data leaks through search | Apply authorization before retrieval and ranking |
| Hallucinated AI claims | Require provenance, structured validation and human confirmation |
| Similarity treated as misconduct | Separate evidence from academic decision |
| Model change makes scores incomparable | Version models, prompts, corpus and indexes |
| Sparse departments appear less valuable | Show counts with context; avoid quality claims |
| Provider outage blocks core workflows | Queue/retry optional work and keep local core operational |
