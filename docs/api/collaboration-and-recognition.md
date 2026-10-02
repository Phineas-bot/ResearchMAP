# Collaboration requests and recognition API (RM-061)

These endpoints implement two governed workflows owned by `collaboration_recognition`:
bounded collaboration or continuation requests between researchers, and verified
recognition of research achievement. The rules below are the approved decisions D1–D4
recorded on [issue #33](https://github.com/Phineas-bot/ResearchMAP/issues/33).

Neither workflow is a chat, a social feed or an allocation mechanism. Accepting a request
records a decision only; a coordinator still adds co-researchers through the team workflow.
Recognition is never a grade, score, rank, star count or repository-activity measure, and
no automated process creates one.

## Collaboration requests

### Who may ask about which work (D1)

A person acting in the researcher role may send a request about a ResearchWork in their
own department that they neither lead nor take part in as an active co-researcher. The
work's status decides the kind of request:

| Work status | Request kind |
| --- | --- |
| `active` | `CONTRIBUTION` |
| `completed`, `archived` | `CONTINUATION` |

The lead researcher must currently hold an effective researcher grant in that department,
or the work is not offered. Search, Discover, graph, coverage and the ResearchWork page
keep their existing visibility; this rule lives in `research_lifecycle.public`.

```text
GET /api/v1/collaboration/eligible-works?kind=CONTINUATION&q=sensor&limit=20&cursor=...
```

Each item is a minimal card: work ID, title, research type, status, request kind,
registered year, the lead researcher's display name, and the type and title of recorded
outputs. It never includes the abstract, team, submissions, files, reviews or evidence.
Items are newest first; `next_cursor` continues the list.

### Requests

```text
POST /api/v1/research-works/{id}/collaboration-requests      Idempotency-Key required
GET  /api/v1/collaboration-requests?box=all|received|sent    the caller's inbox
GET  /api/v1/research-works/{id}/collaboration-requests      the caller's requests about one work
GET  /api/v1/collaboration-requests/{id}                     one request with its full history
POST /api/v1/collaboration-requests/{id}/decision            Idempotency-Key required
POST /api/v1/collaboration-requests/{id}/withdraw            Idempotency-Key required
POST /api/v1/collaboration-requests/{id}/revisions           Idempotency-Key required
```

A new request has a `kind`, an optional `research_output_id` of the same work, and three
bounded fields: `summary` (10–200 characters), `plan` (10–1,000) and `asks_for` (3–500).
The recipient is the work's lead researcher, fixed when the request is created.

**Visibility.** Only the requester and the recipient can read a request, and only while
acting as researchers in the work's department. Everyone else, coordinators and the
recipient acting in another role included, receives `404 not_found`, identical to a missing
request. Responses state `"visibility": "PARTIES_ONLY"`.

**States.**

| From | Action | By | To |
| --- | --- | --- | --- |
| — | send | requester | `PENDING` |
| `PENDING` | `ACCEPT`, `DECLINE` | recipient | `ACCEPTED`, `DECLINED` |
| `PENDING` | `REQUEST_CLARIFICATION` | recipient | `CLARIFICATION_REQUESTED` |
| `CLARIFICATION_REQUESTED` | revise | requester | `PENDING`, as the next revision |
| `PENDING`, `CLARIFICATION_REQUESTED` | withdraw | requester | `WITHDRAWN` |

**Clarification (D4)** is a structured loop, not a conversation. The recipient asks one
question (`note`, 1–500 characters, required). The requester answers by submitting all
three fields again as an immutable revision. After two clarification rounds only accept
and decline remain. Accepting or declining may carry an optional `note`. Notes are shown
only to the two parties.

A decision names the exact `revision_number` the recipient read. A requester may hold
one open request per work.

**Idempotency.** Every write takes an `Idempotency-Key` header (8–100 visible ASCII
characters). A retry with the same key returns the stored result (`200`) and records no
new revision, transition, audit record or event. Reusing a key for different content or a
different action returns `409 idempotency_key_reused`.

| Code | Status | Meaning |
| --- | --- | --- |
| `collaboration_researcher_role_required` | 403 | The caller is not acting as a researcher |
| `collaboration_target_ineligible` | 409 | The caller takes part in the work |
| `collaboration_kind_ineligible` | 409 | The kind does not match the work's status |
| `collaboration_recipient_unavailable` | 409 | The lead researcher cannot receive requests |
| `collaboration_output_invalid` | 422 | The output is not one of the work's outputs |
| `collaboration_request_open` | 409 | The caller already has an open request about the work |
| `collaboration_decision_not_permitted` | 403 | Only the recipient decides |
| `collaboration_withdraw_not_permitted` | 403 | Only the requester withdraws |
| `collaboration_revision_not_permitted` | 403 | Only the requester revises |
| `collaboration_revision_not_requested` | 409 | No clarification question is waiting |
| `collaboration_awaiting_clarification` | 409 | The requester has not answered yet |
| `collaboration_request_changed` | 409 | A newer revision exists (`details.current_revision`) |
| `collaboration_clarification_limit` | 409 | Two clarification rounds were used |
| `collaboration_question_required` | 422 | A clarification needs a question |
| `collaboration_request_closed` | 409 | The request was already decided or withdrawn |

## Recognition

```text
GET  /api/v1/research-works/{id}/recognitions
POST /api/v1/research-works/{id}/recognitions                Idempotency-Key required
POST /api/v1/recognitions/{id}/revoke                        Idempotency-Key required
```

**Authority (D2).** A Department Coordinator of the work's department or a Faculty
Administrator / Dean of its faculty, acting in that role, records and revokes
recognition. Researchers, supervisors, examiners, Research Administrators and system
administrators cannot (`403 recognition_not_permitted`), and nobody can recognize a
work they lead or co-research (`403 recognition_conflict_of_interest`).

**Visibility.** Recognition is visible to exactly the people who can already see the
work, and the response states `"visibility": "WORK_AUDIENCE"`. Everyone else receives
`404 not_found`, identical to a missing work. Nothing is public until an approved
PublicationRecord exists (RM-070, RM-071).

**Basis (D3).** A recognition records:

- `category`: `AWARD`, `SHOWCASE_SELECTION`, `EXTERNAL_ADOPTION` or `OTHER`;
- `title` (3–200) and `awarding_body` (2–200);
- `achieved_on`, which may not be in the future (`422 recognition_date_invalid`);
- `evidence_summary` (10–2,000, required) and an optional `evidence_reference` (1–500), a
  URL or identifier rather than an uploaded file;
- an optional `research_output_id` of the same work (`422 recognition_output_invalid`);
- the verifier, the verifier's role and `recorded_at`.

Records are never edited or deleted. A mistaken recognition is revoked once with a
`reason` (10–1,000) and stays in the list with `status: "REVOKED"`. Only verifying
audiences read the revocation reason. A second revocation returns
`409 recognition_already_revoked`; a retry with the same key returns the stored result.

## Audit, events and notifications

Every request transition, grant and revocation writes one audit record and one outbox
event in the same transaction. Audit details and event payloads carry identifiers, kinds,
states, categories and times only: never request fields, notes, evidence or reasons. The
event types are listed in the [event catalogue](../architecture/event-model.md#event-catalogue).

Events name the people they concern in `notify_user_ids`: the other party of a request,
or a recognized work's lead researcher. RM-072 turns them into notifications and checks
current access again before showing anything. Until then no notification is delivered.

## Records and recovery

Migration `20261013_0022` adds `collaboration_requests`,
`collaboration_request_revisions`, `collaboration_request_transitions` and
`recognitions`. PostgreSQL triggers keep revisions and transitions append-only, allow a
request's state columns to change but nothing else, and let a recognition change only to
record its single revocation. The downgrade refuses in production and whenever any of
these tables holds a row. Recognition is not yet projected into the knowledge graph as
`RECEIVED`.
