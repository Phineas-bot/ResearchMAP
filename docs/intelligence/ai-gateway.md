# AI Gateway

All generative-AI tasks use a provider-independent gateway. Initial capabilities may include metadata extraction, summarization, research-area classification, section analysis, related-work explanation, version-change summary and faculty insight.

Every result records task, provider, model, prompt/policy version, source references, status and confidence where meaningful. Structured output is validated before storage. AI output is an `AIAnalysisReport` or candidate value; it never silently updates authoritative fields or performs academic transitions.

Sensitive documents are sent to an external provider only when institutional policy permits. Local, cloud and disabled modes must share the same domain interface so provider availability does not disable unrelated core workflows.
