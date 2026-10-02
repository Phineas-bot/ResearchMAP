# Event model

Domain events record completed business facts such as proposal decided, ResearchWork created, workflow transitioned, submission uploaded, compliance/similarity report ready, corrections requested, publication approved, collaboration requested or embargo expired.

Each persisted event carries a stable identifier, event type/version, aggregate identifier/version, actor and authorization context, occurrence time, correlation/causation identifiers, and minimal payload. Consumers are idempotent and record processing status. Sensitive document bodies and credentials never enter event payloads.

Events coordinate derived work; they are not a substitute for authorization or an excuse for hidden cross-module writes.

## Event catalogue

Implemented events, by canonical name. The event type stored in the outbox is `module.snake_case`, and every event starts at version 1. Payloads carry identifiers, codes and times only: no comments, reasons, rationale or research text.

| Canonical name | Event type | Emitted when | Payload |
| --- | --- | --- | --- |
| `PROPOSAL_SUBMITTED` | `research_lifecycle.proposal_submitted` | A researcher submits an exact proposal revision | Proposal, revision and number, department, research type, owner, time |
| `PROPOSAL_DECIDED` | `review_supervision.proposal_decided` | A coordinator approves, rejects or requests revision of a revision | Decision, proposal, revision, outcome, next status, department, owner, ResearchWork |
| `RESEARCH_WORK_CREATED` | `research_lifecycle.research_work_created` | Approval creates a ResearchWork | ResearchWork, proposal, revision, decision, department, research type, owner, time |
| `WORKFLOW_TRANSITIONED` | `research_lifecycle.workflow_transitioned` | An authorized person moves a ResearchWork's workflow | ResearchWork, workflow, template and version, action, stages, revision, department, owner, time |
| `SUPERVISOR_ASSIGNED` | `research_lifecycle.supervisor_assigned` | A coordinator assigns or replaces a work's supervisor | ResearchWork, assignment, role, assignee, department, owner, the assignment it replaces, time |
| `EXAMINER_ASSIGNED` | `research_lifecycle.examiner_assigned` | A coordinator assigns or replaces a work's examiner | As `SUPERVISOR_ASSIGNED` |
| `ASSIGNMENT_ENDED` | `research_lifecycle.assignment_ended` | A supervisor's or examiner's assignment ends, on its own or by replacement | ResearchWork, assignment, role, former assignee, department, owner, time |
| `PARTICIPANT_ADDED` | `research_lifecycle.participant_added` | A coordinator adds a co-researcher | ResearchWork, participation, contribution role, person, department, owner, time |
| `PARTICIPANT_ENDED` | `research_lifecycle.participant_ended` | A co-researcher's participation ends | As `PARTICIPANT_ADDED` |
| `RESEARCH_OUTPUT_CREATED` | `documents_submissions.research_output_created` | A participant records an output of a ResearchWork | Output, ResearchWork, output type, department, owner, time; no title or description |
| `SUBMISSION_VERSION_UPLOADED` | `documents_submissions.submission_version_uploaded` | A participant's upload is accepted into quarantine as the next version | Version, submission, ResearchWork, version number, time |
| `SUBMISSION_VERSION_CLEARED` | `documents_submissions.submission_version_cleared` | A version's malware scan is clean. Only cleared versions may be processed (RM-032). | Version, submission, ResearchWork, version number, scan time |
| `SUBMISSION_VERSION_QUARANTINED` | `documents_submissions.submission_version_quarantined` | A version's malware scan found a threat; it stays unavailable | As `SUBMISSION_VERSION_CLEARED` |
| `SUBMISSION_VERSION_SUBMITTED` | `documents_submissions.submission_version_submitted` | A submission transition binds this exact version | Version, submission, ResearchWork, version number, action, workflow revision, time |
| `DOCUMENT_PROCESSING_COMPLETED` | `documents_submissions.document_processing_completed` | A processing run reaches `COMPLETE`, in the same transaction; metadata candidates are generated from it, and a submitted version's compliance check is queued (RM-040) | Processing run, version |
| `SUBMISSION_METADATA_DECIDED` | `documents_submissions.submission_metadata_decided` | A person accepts, corrects or rejects a metadata candidate | Candidate, decision, submission, ResearchWork, field, decision kind, validated revision (null for a rejection), time; never values or rationale |
| `COLLABORATION_REQUESTED` | `collaboration_recognition.collaboration_requested` | A researcher sends a collaboration or continuation request (RM-061) | Request, transition and sequence, action, status, kind, ResearchWork, output, department, requester, recipient, revision number, `notify_user_ids` (the recipient), time; never the request text |
| `COLLABORATION_REQUEST_REVISED` | `collaboration_recognition.collaboration_request_revised` | The requester answers a clarification question with a new revision | As `COLLABORATION_REQUESTED`; notifies the recipient |
| `COLLABORATION_DECIDED` | `collaboration_recognition.collaboration_decided` | The recipient accepts, declines or asks for clarification | As `COLLABORATION_REQUESTED`, with the outcome as `action`; notifies the requester; never the note |
| `COLLABORATION_WITHDRAWN` | `collaboration_recognition.collaboration_withdrawn` | The requester withdraws an open request | As `COLLABORATION_REQUESTED`; notifies the recipient |
| `RECOGNITION_GRANTED` | `collaboration_recognition.recognition_granted` | A coordinator or dean records verified recognition | Recognition, ResearchWork, output, category, department, lead researcher, verifier, `notify_user_ids` (the lead researcher), time; never evidence |
| `RECOGNITION_REVOKED` | `collaboration_recognition.recognition_revoked` | A coordinator or dean revokes a recognition | As `RECOGNITION_GRANTED`, with the revoker as verifier; never the reason |

`documents_submissions` also consumes `RESEARCH_WORK_CREATED`: the worker creates the new work's submissions from its pinned template. The handler is idempotent, and a failure is retried with backoff and recorded on the outbox row.

It consumes its own `SUBMISSION_VERSION_UPLOADED` to queue one malware-scan job per version. Version events never carry filenames or file content.

`quality_integrity` consumes `SUBMISSION_VERSION_SUBMITTED` and `DOCUMENT_PROCESSING_COMPLETED`. Whichever arrives second queues one compliance run for the version, once it is both submitted and has a `COMPLETE` extraction.

When several modules consume one event type, the worker delivers each event to every subscriber, in a fixed module order and within one savepoint. A failure retries them all, so every handler is idempotent. A job kind has exactly one handler, and the worker refuses to start with a duplicate.

The reasons for ending an assignment or a participation are kept in the authoritative records and noted in the audit trail, which readers reach only through authorized endpoints.

`collaboration_recognition` writes each RM-061 event only when the transition, grant or revocation it records is new, so a retried command never publishes twice. `transition_id`, or the recognition and its event type, identifies the fact for consumers that remove duplicates. No module consumes these events yet; RM-072 adds notifications.
