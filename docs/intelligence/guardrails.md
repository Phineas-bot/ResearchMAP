# Intelligence guardrails

ResearchMap uses intelligence to improve discovery and provide evidence, not to automate academic authority.

## Required properties

- Results identify the model and data version used.
- Similarity responses expose comparable evidence such as matched concepts, metadata overlap, and source excerpts where permitted.
- Scores are calibrated and evaluated on a documented institutional test set before thresholds become workflow signals.
- Low confidence, extraction failure, unavailable models, and missing data are represented explicitly.
- Metadata extraction remains a draft until a permitted human validates it.
- Lecturer relevance is advisory and explains contributing supervision/research evidence.
- Search and graph results respect the same visibility rules as direct project access.

## Forbidden conclusions

No model output may by itself label work plagiarized, duplicate, novel, high quality, approved, rejected, recognized, or assigned to a supervisor.

## Reproducibility

Record datasets, labels, splits, preprocessing, model revisions, parameters, metrics, evaluation date, and known limitations. Compare a new model against the accepted baseline before replacing it, and preserve rollback to the previous version.
