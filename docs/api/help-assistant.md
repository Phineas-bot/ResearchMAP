# User guide and help assistant (RM-118)

The user guide is one Markdown file, `backend/app/system/guide/user-guide.md`. The public `/docs` page shows it, and the help assistant answers questions from it ([ADR-020](../adr/020-answers-grounded-in-passages.md)).

## Endpoints

| Method and path | Who | Purpose |
| --- | --- | --- |
| `GET /api/v1/guide` | Anyone | The guide: `version` (a digest of its content), `title`, `lead`, and `sections` of `{id, title, markdown}`. Publicly cacheable for 5 minutes. Agents read it with the `get_user_guide` tool. |
| `POST /api/v1/guide/questions` | Signed-in people | `{"question": "…"}` (3 to 500 characters). Returns an answer from the guide. Needs `X-CSRF-Token`. Not available to agents. |

### An answer

```jsonc
{
  "kind": "answer",            // "answer", "not_covered" or "about_account"
  "answer": "Open **Supervision**, then choose **Request corrections** with a rationale.",
  "sections": [{ "id": "supervisors", "title": "Supervise and examine" }],
  "guide_version": "6f0c…",    // the guide the answer came from
  "cached": false              // true when an earlier identical question was reused
}
```

- **`answer`:** the guide answers the question, and `sections` lists the sections it used. An answer that cites nothing in the guide is reported as `not_covered` instead.
- **`not_covered`:** the guide doesn't say. `sections` is empty.
- **`about_account`:** the question is about the person's own records, which the assistant can't see. The answer says where in ResearchMAP to look.

### Failures

| Response | When |
| --- | --- |
| `401` | Not signed in |
| `422 validation_failed` or `help_question_empty` | The question is missing, blank or too long; `details.field_errors` names `question` |
| `429 help_limited` | 20 questions in the last hour; `details.retry_after_minutes` says when to try again |
| `503 help_unavailable` | AI is off (`details.reason` is `disabled`) or the provider failed. Nothing is cached, and the guide still works |

## What is sent, stored and limited

- **Sent:** the guide's sections and the question go to the AI Gateway as task `answer_guide_question`. The question is sent as personal data, so the gateway's redaction applies. In cloud mode that means Gemini, under the demonstration approval (policy §4.2). Nothing about the person's account is sent.
- **Stored:**
  - the answer, in `help_answers`, keyed by a digest of the normalised question, the guide version and the prompt digest;
  - who asked when, in `help_questions`, for the hourly limit, kept for a day.

  The question's text is never stored. Answers about an earlier guide or prompt are deleted, never reused.
- **Limited:** 20 questions per person per hour, cached answers included. Each question takes its place in the hour before the AI is asked, and one person's questions are counted one at a time, so simultaneous questions can't pass the limit together. A question whose AI call fails still counts.
