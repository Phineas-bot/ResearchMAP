# AI Gateway

All generative-AI tasks use a provider-independent gateway. Initial capabilities may include metadata extraction, summarization, research-area classification, section analysis, related-work explanation, version-change summary and faculty insight.

Every result records task, provider, model, prompt/policy version, source references, status and confidence where meaningful. Structured output is validated before storage. AI output is an `AIAnalysisReport` or candidate value; it never silently updates authoritative fields or performs academic transitions.

Sensitive documents are sent to an external provider only when institutional policy permits. Local, cloud and disabled modes must share the same domain interface so provider availability does not disable unrelated core workflows.

## V1 implementation (RM-080)

The gateway lives in the `integrations` module, which owns LLM adapters under the accepted module boundaries. Domain modules use it only through `app.integrations.public`. It has no database access: it returns advisory output with provenance, and the calling module decides what to store as an `AIAnalysisReport` or candidate, and who must validate it. [AI assistance](ai-assistance.md) (RM-081) is the first caller: it stores advisory reports in `research_knowledge`.

### Contract

- **Request:** `AIRequest` names one of the seven supported tasks, a purpose, and one to 50 `AIInput`s. Each input has a unique source reference (such as `submission_version:<id>/chunk:3`), a data class (`public_record`, `internal_metadata`, `research_content` or `personal_data`) and its text.
- **Result:** `AIGateway.run` never raises a provider failure. It returns `AISucceeded`, with output validated against the task's schema and full provenance, or `AIUnavailable`, with a stable reason (`disabled`, `egress_denied`, `circuit_open`, `timeout`, `provider_unavailable` or `invalid_output`) and, when the provider was contacted, the call's provenance. A caller treats any `AIUnavailable` as "no AI assistance" and continues its own workflow. Nothing is ever a fabricated empty or zero result.
- **Output schemas:** each task has a strict, versioned schema. Unknown fields are rejected, so a model cannot add a decision such as `approved` or `plagiarised`. Every finding cites the input references it relies on, and a citation of anything the gateway did not supply is rejected. Confidence is a label (`explicit`, `inferred` or `uncertain`), never a score. Metadata candidates cover title, abstract and keywords, with `found` or `not_found`.
- **Invalid output:** a non-JSON, oversized, schema-invalid or wrongly cited reply becomes `invalid_output`. It is discarded, not logged or returned.

### Provenance

Every call that reaches a provider is recorded as a `CallProvenance`, whether it succeeds or not, as policy §4 requires for every permitted call. It records:

- the task and purpose;
- the provider, its locality and adapter version;
- the model and model revision;
- the prompt template id, version and SHA-256;
- the generation configuration and its SHA-256;
- the policy version and egress basis;
- for each input, its reference, data class, the SHA-256 of the text actually sent, and the redactions applied;
- the requested output schema name and version;
- the number of attempts; and
- the request and completion times.

The result is the enclosing outcome. `AISucceeded.provenance` is an `AIProvenance`, which adds the SHA-256 of the canonical output. `AIUnavailable.provenance` carries the `CallProvenance` for `timeout`, `provider_unavailable` and `invalid_output`. When no reply arrived, the model fields are the ones the provider is configured to serve. For `disabled`, `egress_denied` and `circuit_open` no call is made and `provenance` is `None`. Rejected output is never kept, not even as a digest.

Input text, prompts and output are not logged. Logs carry the task, provider, outcome code, attempts and input references only. The returned provenance is the record a caller persists.

### Providers and isolation

- **Disabled** is the default (`AI_GATEWAY_MODE=disabled`). Every task returns `disabled` without contacting anything.
- **Local** (`AI_GATEWAY_MODE=local`) calls an OpenAI-compatible chat-completions server, such as llama.cpp server, vLLM or Ollama, that the operator runs on institutional infrastructure. It needs `AI_LOCAL_ENDPOINT` (http(s), with no credentials, query or fragment), `AI_LOCAL_MODEL` and a pinned `AI_LOCAL_MODEL_REVISION`. It sends no credentials and records the model name the server reports.
- **Isolation:** each call runs on a gateway worker thread and is abandoned at `AI_TIMEOUT_SECONDS`. Timeouts and provider errors are retried up to `AI_MAX_ATTEMPTS` with a short backoff. Invalid output is not retried. After `AI_CIRCUIT_FAILURE_THRESHOLD` consecutive failed calls the circuit opens and calls return `circuit_open` without contacting the provider. After `AI_CIRCUIT_RESET_SECONDS` one call may try again: success closes the circuit, failure reopens it. Invalid output is recorded in health but does not open the circuit. Provider error text is discarded. `AIGateway.health()` reports the provider, state, consecutive failures and last success and failure.
- **Startup:** the application builds the gateway at startup, which validates its configuration, but contacts the provider only when a task runs. An absent model server therefore never blocks startup, health or readiness.

### Cloud mode (RM-099, demonstrations)

`AI_GATEWAY_MODE=cloud` uses **Google Gemini** through its OpenAI-compatible endpoint, with
the same protocol, schemas, citations and provenance as local mode.

| Setting | Meaning |
| --- | --- |
| `AI_CLOUD_API_KEY` | Required. Your Gemini API key (Google AI Studio). Keep it in `.env`; it is never logged, stored or returned. |
| `AI_CLOUD_MODEL` | Optional; defaults to `gemini-3.8-flash`. |
| `AI_CLOUD_ENDPOINT` | Optional https base URL; defaults to `https://generativelanguage.googleapis.com/v1beta/openai`. |
| `AI_CLOUD_REASONING_EFFORT` | Optional: `minimal`, `low` (default), `medium` or `high`. Gemini 3 models always reason before answering; higher effort is slower and uses more of the output budget. Recorded in provenance as part of the model revision. |
| `AI_TIMEOUT_SECONDS` | Defaults to 60 in cloud mode (30 otherwise). |

- **Egress approval.** Cloud mode is the only mode that carries the temporary
  demonstration approval (policy §4.2, ADR-017). Calls record `approved_external` egress
  and the demonstration policy version, and personal identifiers are redacted first.
- **Free-tier limits.** Quota errors become `provider_unavailable`, and repeated failures
  open the circuit, so features show "AI assistance unavailable".
- **Larger documents.** Consider raising `AI_MAX_OUTPUT_TOKENS` (for example to 2048).
- **Diagnosing failures.** Each failed call logs `ai_failure_cause` (`http_status`,
  `malformed_reply`, `empty_reply` or `oversized_reply`) and `ai_failure_http_status`,
  never provider text. A 404 usually means the model is retired or unavailable to the
  key, so set `AI_CLOUD_MODEL`; 429 means the free-tier quota is used up; and an
  `empty_reply` means reasoning used the output budget, so lower the effort or raise
  `AI_MAX_OUTPUT_TOKENS`.

To enable it:

1. Add these lines to `.env`:
   ```
   AI_GATEWAY_MODE=cloud
   AI_CLOUD_API_KEY=<your key>
   ```
2. Restart the API and the worker:
   ```
   docker compose up -d api worker
   ```

### Egress policy

This implements [V1 implementation policies §4](../product/v1-implementation-policies.md#4-external-provider-egress).

- A local provider keeps content on institutional infrastructure, so its calls are recorded as `institutional` egress.
- An external provider may receive a request only when every input's (provider, task, data class) combination is approved in `EgressPolicy`. The V1 policy, version `v1-implementation-policies-2026-09-21`, approves none, so every external call is `egress_denied` before the provider is contacted.
- Approvals are a reviewed code change, not configuration. No external adapter exists yet. Adding one requires the conditional provider issue and a policy revision.
- Text in a permitted external call is redacted first. Email addresses, ORCID iDs and telephone-like numbers (nine or more digits) are replaced with `[redacted:<kind>]`, and the counts are recorded in provenance. Redaction deliberately errs towards removing too much.
