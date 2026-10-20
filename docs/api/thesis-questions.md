# Ask this thesis (RM-119)

On a review case, the person who may read it asks questions about the exact version under review. The answers are short statements that cite numbered passages of that version, with their PDF pages ([ADR-020](../adr/020-answers-grounded-in-passages.md)). Only the person who asked sees their questions.

## Endpoints

| Method and path | Who | Purpose |
| --- | --- | --- |
| `GET /api/v1/submission-reviews/{case_id}/questions` | The person examining the case: its assigned supervisor or examiner. The faculty administrator, who may read an escalated case, may not ask | `{version_number, items}`: the reader's own questions about this case's submission, newest first (at most 50). Others get `404`. Agents read it with the `list_my_thesis_questions` tool. |
| `POST /api/v1/submission-reviews/{case_id}/questions` | The same examiner | `{"question": "…"}` (3 to 500 characters). Returns `202` with the queued question. A worker answers it in a few seconds; poll the list. Needs `X-CSRF-Token`. Not available to agents. |

### A question

```jsonc
{
  "id": "…",
  "question": "Which data is used?",
  "status": "answered",          // queued, answered, not_found, declined or unavailable
  "asked_at": "2026-10-17T10:00:00Z",
  "completed_at": "2026-10-17T10:00:05Z",
  "version_number": 2,           // the version asked about
  "submission_version_id": "…",
  "out_of_date": false,          // true when asked about another version than this case examines
  "statements": [
    { "statement": "The dataset is 4,812 build logs.", "passages": [1] },
    { "statement": "It names no licence.", "passages": [] }   // unsupported
  ],
  "passages": [
    { "n": 1, "page_number": 4, "excerpt": "The dataset is 4,812 build logs exported from…" }
  ],
  "model": "gemini-…"
}
```

- **`answered`:** the statements say what the version says. Each cites passages by `n`, and `passages` lists only the cited ones, with an excerpt and the PDF page (`null` for a DOCX). A statement without a passage is unsupported and shown as such.
- **`not_found`:** no passage matched closely enough, so no model was asked. Also used when an answer cites none of the passages it was given.
- **`declined`:** the question asks for a grade, a verdict or a judgement of quality. That judgement is the examiner's. Such a question is declined by rule before retrieval, with no model call, and an answer that judges the work is declined whatever the model returned; the model's own refusal is a third layer, not the only one.
- **`unavailable`:** AI is off, the models are missing, the version has no extracted text, or the provider failed (for example a citation of a passage it was not sent). Ask again later.

Asking never changes a review, a decision or a workflow.

### Failures

| Response | When |
| --- | --- |
| `401` | Not signed in |
| `404 not_found` | The case doesn't exist or the person isn't examining it |
| `422 validation_failed` or `thesis_question_invalid` | The question is missing, blank or too long; `details.field_errors` names `question` |
| `429 thesis_question_limited` | 30 questions in the last hour; `details.retry_after_minutes` says when to try again |

## How an answer is made

1. **Retrieval** over the version's stored chunks. Every chunk is scored by `0.75 × BGE-M3 cosine + 0.25 × word overlap` with the question. The best 20 are reranked by the pinned BGE reranker, and their vectors are stored for later questions.
2. **Not found** when the best reranked passage scores below `NOT_FOUND_BELOW` (0.01, measured in [the evaluation](../intelligence/evaluation.md)). No model is called.
3. **Answer** through the AI Gateway (task `answer_thesis_question`) from the best passage and up to five more scoring at least 0.02. They are sent as `passage:1` … `passage:6`, then the question. The gateway rejects citations of anything not sent. The prompt treats both the passages and the question as data, so instructions inside a thesis are not followed.

## What is sent, stored and limited

- **Sent:** the chosen passages as research content and the question as personal data, so the gateway's redaction applies. In cloud mode they go to Gemini, under the demonstration approval (policy §4.2). Nothing else about the case, the student or the reviewer is sent.
- **Stored** in `thesis_questions`, for the asker only: the question, its version, the statements, the cited passages, and provenance (retrieval scores, the provider, the model and the prompt digest). The audit log records that a question was asked, but not its text.
- **Limited:** 30 questions per person per hour. One person's asks are counted one at a time, so a burst can't pass the limit together.
- **Failures:** a question whose last attempt fails is finished as `unavailable`, never left queued.
