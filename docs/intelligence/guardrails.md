# Intelligence guardrails

ResearchMAP uses intelligence to improve discovery, extraction, compliance support and review evidence, not to automate academic authority.

## Required properties

- Results identify the model and data version used.
- Similarity responses expose comparable evidence such as matched concepts, metadata overlap, and source excerpts where permitted.
- Scores are calibrated and evaluated on a documented institutional test set before thresholds become workflow signals.
- Low confidence, extraction failure, unavailable models, and missing data are represented explicitly.
- Metadata extraction remains a draft until a permitted human validates it.
- Related-work and supervisor relevance are advisory and explain contributing evidence.
- Compliance, similarity and AI-authorship risk remain separate reports.
- Search and graph results respect the same visibility rules as direct ResearchWork access.
- AI requests pass through the provider-independent AI Gateway and retain provider/model/policy provenance.

## Forbidden conclusions

No model output may by itself label work plagiarized, AI-authored, duplicate, novel, high quality, approved, rejected, recognized, publishable or assigned to a supervisor.

## Reproducibility

Record datasets, labels, splits, preprocessing, model revisions, parameters, metrics, evaluation date, and known limitations. Compare a new model against the accepted baseline before replacing it, and preserve rollback to the previous version.
