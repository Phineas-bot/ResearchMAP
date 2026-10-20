# ADR-020: Answers grounded in passages

- Status: Accepted
- Date: 2026-10-17
- Owners: ResearchMAP project owner
- Related issues: RM-118 (#137), RM-119 (#138)

## Context

People want to ask ResearchMAP questions in their own words:

- anyone signed in: how to do something in the application;
- examiners: what a thesis says about its data, method or limitations.

The AI Gateway (RM-080) already runs advisory tasks that cite the inputs they used (RM-081). Its existing tasks read a document in order, though, and none takes a question. A free-form question invites answers from outside the material, which a person would take for fact.

## Decision

One pattern for both: **find the passages, then answer from those passages only.**

- **Grounding.** The model receives the question and the selected passages. It must cite each passage it relies on. The gateway rejects citations of anything it was not given, and the caller drops an answer that cites none of the source material. When nothing fits, the answer says "not covered" (the guide) or "not found" (a thesis), never a guess.
- **Retrieval by corpus size:**
  - **The user guide** is small, so every section is sent with the question.
  - **A thesis version** is searched for the question: keywords plus the pinned BGE-M3 vectors find candidate chunks, the pinned reranker orders them, and the best few are sent. The server maps every citation back to its stored chunk and page.
- **Text is data.** The guide, the thesis and the question are all inputs, never instructions. Nothing acts for the person, reads their account, or grades, approves or rejects.
- **Egress.** In cloud mode (ADR-017) the question goes to Gemini with the guide sections, or with the thesis passages. Policy §4.2's demonstration approval already covers every task and data class in cloud mode, so it needs no amendment. The question is sent as personal data, so redaction applies. With AI off, both features say so and nothing is sent.
- **Help assistant (RM-118):**
  - for signed-in people only;
  - 20 questions per person per hour;
  - answers cached by a digest of the normalised question, the guide version and the prompt;
  - the question's text is never stored.
- **Ask this thesis (RM-119):**
  - only the examiner who asked sees the question and its answer;
  - questions that ask for a grade or verdict are declined, by a deterministic rule before any model call, and an answer that judges the work is declined whatever the model returns;
  - an answer about an older version is marked out of date.

## Consequences

- **Benefit:** people get short answers with sources they can check. The same safeguards cover both features.
- **Cost:** each question is one model call, limited by the hourly cap and the cache. Thesis questions also run retrieval over that version's chunks.
- **Limits:** answers are only as good as the guide and the extracted text. A guide gap or a badly extracted PDF gives "not covered" or "not found", not a better answer.

## Alternatives considered

- **Embedding the guide too.** Unnecessary at its size: sending it whole is simpler and loses nothing.
- **Letting the model answer from general knowledge with a warning.** Rejected: it would describe screens and rules ResearchMAP doesn't have.
- **Storing questions for analytics.** Rejected for privacy: the cache keeps a digest, never the text.

## Rollout and rollback

- **Rollout:** the help assistant ships with RM-118, and thesis questions with RM-119. Both follow the gateway's mode.
- **Rollback:** set `AI_GATEWAY_MODE=disabled`. The migrations' downgrades drop the help cache and the stored thesis questions.

## Approval record

- **2026-10-15:** the owner chose these features: help from the guide for signed-in users, and thesis questions visible only to the asking examiner (#137, #138).
- **2026-10-17:** the owner approved this ADR, both designs and the plan (#137 and #138, issuecomment-6240950121 and issuecomment-6240950834).
