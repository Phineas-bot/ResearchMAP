# V1 implementation policies

**Status:** Approved  
**Decision owner:** ResearchMAP project owner  
**Approval date:** 2026-09-21  
**Decision record:** [RM-001](https://github.com/Phineas-bot/ResearchMAP/issues/11)

This document resolves the institutional and engineering policy decisions that
block ResearchMAP V1 implementation. It refines the approved product baseline;
it does not expand V1 scope or replace the architecture decision records.

## 1. Workflow stages and authority

### 1.1 Common lifecycle

The common lifecycle is proposal draft, proposal review/revision, authorized
proposal decision, active ResearchWork, governed submission and academic review,
corrections through a new immutable SubmissionVersion, final approval,
institutional archive and optional separately governed publication.

Proposal terminal states are `APPROVED` and `REJECTED`; revision is not
terminal. ResearchWork completion and archive are explicit states. Publication
is never a ResearchWork state or an automatic consequence of completion.

### 1.2 V1 workflow templates

| Research type | Ordered V1 stages |
| --- | --- |
| BSc project | Active research → draft submission → supervisor review → corrections when required → final submission → final review → completed → archived |
| Master's thesis | Active research → progress review → dissertation submission → examiner review → corrections when required → final approval → completed → archived |
| Faculty research | Active research → output submission → faculty review → corrections when required → completed → archived |

Each workflow instance retains its template version. A later template revision
does not rewrite an active or completed instance.

### 1.3 Transition authority

| Actor | V1 authority |
| --- | --- |
| Researcher | Draft, submit and revise owned proposals; upload new governed versions; respond to corrections. Cannot approve own work. |
| Supervisor | As a work's assigned supervisor or examiner: review the exact assigned version, request corrections, recommend progression or approval, or escalate with rationale. Cannot exercise final or publication approval solely by being a supervisor. |
| Department Coordinator | Approve or reject proposals, manage authorized assignments and govern department-level workflow transitions. |
| Faculty Administrator / Dean | Decide escalations, final academic approval and publication approval or withdrawal within the authorized faculty scope. |
| Research Administrator | Stage imports, validate metadata, curate taxonomies and execute approved archival/removal operations. Has no default academic or publication decision authority. |
| System administrator | Configure identities, roles and providers. Technical administration grants no academic or publication authority. |

Every transition is server-authorized and records actor, role/capability,
previous and next state, rationale/comments, policy/template version and time.

### 1.4 Supervisors also examine

*Amendment approved by the project owner on 2026-10-08 (RM-100).*

- The Supervisor role holds every former Reviewer / Examiner ability. The Reviewer /
  Examiner role is retired and can no longer be granted.
- A ResearchWork still has two assigned positions, **supervisor** and **examiner**. Both
  are filled by people holding the Supervisor role in the work's department, and **the
  same person may hold both** on one work. Each stage is decided only by whoever holds
  the position that stage needs.
- The owner and the work's co-researchers can never be assigned to either position.
- Existing Reviewer / Examiner grants became Supervisor grants (a grant duplicating an
  existing Supervisor grant was revoked instead), so everyone kept the review cases they
  could act on. Each change is audited as `identity.role_migrated`; earlier audit
  records still name the old role.

### 1.5 Who decides research classification

*Amendment approved by the project owner on 2026-10-08 (RM-101).*

- A **technology** proposed by a work's researcher is verified at once. There is no
  approval step, and nobody rejects or removes it afterwards.
- A **research area** is verified or rejected only by the work's assigned supervisor.
  Department Coordinators, Faculty Administrators and Research Administrators no longer
  decide research classification.
- While a work has no assigned supervisor, its research-area proposals wait, and the
  work says so.

## 2. V1 demonstration and pilot success

The V1 demonstration is a controlled one-department deployment using synthetic,
anonymized or explicitly authorized records. It demonstrates BSc project fitness,
not university-wide production readiness.

V1 demonstration succeeds only when:

- the documented Compose stack starts from a clean environment;
- deterministic seed data includes the required actor roles and examples of BSc, Master's and faculty research;
- automated journeys pass for proposal-to-ResearchWork, submission correction/review, authorized discovery/coverage and governed publication;
- negative tests prove restricted records do not leak through APIs, files, search, graph, counts, notifications or public endpoints;
- immutable versions, audit history and provider/model/projection provenance remain inspectable;
- PostgreSQL and documents can be restored and pgvector/Neo4j projections can be rebuilt and reconciled;
- core workflows pass with optional providers disabled and degrade safely during provider failure;
- required CI passes, no Critical security or visibility finding remains open, and accepted non-critical limitations are recorded; and
- setup, operator, recovery, user and limitation guidance is reproducible.

A pilot requires a named institutional owner, authorized participants, a defined
dataset, an exit/rollback plan and a recorded review before wider rollout.

## 3. Publication governance

### 3.1 Authority and eligibility

Publication begins with an authorized request against an eligible ResearchOutput.
A Faculty Administrator / Dean approves, rejects or withdraws publication. A
Research Administrator may curate and execute the approved projection but cannot
supply approval. System administration grants no publication authority.

The decision records rights evidence, selected fields, full-text permission,
embargo terms, actor, rationale, source versions and time. Completion, archive or
public source-code hosting does not imply ResearchMAP publication permission.

### 3.2 Public-field allowlist

A PublicationRecord may expose only explicitly approved values from this list:

- stable public record identifier;
- title and approved abstract/public summary;
- research and output type;
- approved author display names, excluding internal identifiers/contact details;
- faculty and department display names;
- research areas, technologies and approved keywords;
- academic year and approved publication date;
- approved DOI, Crossref or public repository link; and
- an approved full-text file only when full-text permission is recorded.

Proposal drafts, internal identifiers, private participant data, submissions,
unapproved files, supervision history, reviews/comments, compliance, similarity
or AI reports, audit events and internal workflow evidence are never public.

### 3.3 Embargo, withdrawal and correction

- An embargo with approved metadata releases that metadata while withholding full text until the recorded UTC release time. If metadata must remain private, publication stays internal until expiry.
- Embargo release is audited and rechecks current approval/withdrawal state.
- Withdrawal immediately removes public discovery and file access while preserving internal reason, actor and history.
- Correction creates a newly approved PublicationRecord snapshot/revision; public fields and files are never silently replaced from internal records.

## 4. External-provider egress

Research document content is denied external egress by default. Local and
disabled provider modes are V1 defaults. An external call is allowed only when
the provider, task and data class are explicitly approved.

Every permitted call must:

- send only minimum necessary fields and redact unrelated personal/restricted content;
- keep credentials server-side and out of logs, events, documents and browser responses;
- enforce timeouts, failure isolation and a non-provider fallback;
- record provider, model/service version, policy version, source references, purpose, time and result;
- validate structured responses and keep them non-authoritative until required human validation; and
- comply with approved terms for retention, model training, residency and deletion.

No optional provider may be required for an unrelated core workflow. Outage or
denied egress produces an unavailable/degraded state, not an academic failure or
fabricated zero score.

### 4.1 User-directed agent access

*Amendment approved by the project owner on 2026-10-05 and 2026-10-06 (RM-098,
[ADR-016](../adr/016-user-directed-agent-access.md)).*

This is a separate category from the provider calls above: ResearchMAP makes no
call. A signed-in person connects an AI agent of their own choice. The agent
reads and works in ResearchMAP as that person, in one of their roles, through
the MCP server.

- **Owner acceptance.** The owner accepts that whatever the person's agent
  reads leaves ResearchMAP for the provider the person chose. That includes
  other people's work the role can see. The institution sets no provider, data
  class, retention or residency terms for it.
- **The person is responsible.** They are responsible for what their agent
  reads and does. The consent screen states this in the owner's approved words
  before anything is allowed, and the Connected agents screen repeats them:
  "Your agent can do anything your role can do. Decisions it prepares
  (approvals, rejections, reviews, publication, validations, assignments, and
  account and role changes) run only after you confirm each one here. What your
  agent reads leaves ResearchMAP and goes to the provider you chose, including
  other people's work your role can see. You are responsible for what your agent
  reads and does."
- **The same rules as the UI.** An agent reads only what the person's role sees
  in the UI. It can do the role's non-decision work directly.
- **Decisions stay human.** Every academic, publication and authorization
  decision is only prepared by the agent. It runs when the person confirms that
  exact action in ResearchMAP.
- **Off by default.** The deployment turns the feature on. The person can revoke
  a connection at any time, and deactivation or an administrator password reset
  revokes it too. Every agent action is audited "via agent".

### 4.2 Temporary demonstration egress for cloud AI

*Amendment approved by the project owner on 2026-10-08 (RM-099,
[ADR-017](../adr/017-temporary-cloud-ai-for-demonstrations.md)).*

To demonstrate ResearchMAP, Google Gemini is approved to receive every AI task and every
data class, **only** when a deployment explicitly sets `AI_GATEWAY_MODE=cloud`.

- It is intended for demonstration data, not real student work.
- Personal identifiers are still redacted before sending.
- Every call records the policy version
  `v1-implementation-policies-2026-10-08-demonstration`.
- All other modes keep the no-egress default above.
- Using cloud AI with real institutional data needs a new owner decision and a revision
  of this section.

### 4.3 Published literature from OpenAlex

*Amendment approved by the project owner on 2026-10-15 (RM-115,
[ADR-019](../adr/019-openalex-published-literature.md)).*

OpenAlex is approved to receive one task and one data class:

- **Task:** finding published literature related to a proposal.
- **Data:** the title and keywords of one proposal revision, nothing else. The abstract,
  methodology, files, names and identifiers are never sent.
- **When:** only when the proposal's owner asks ("Find published literature"), and only
  when a deployment sets `SCHOLARLY_PROVIDER=openalex`.

Every call records the provider, adapter version, the exact query sent, the requester and
the time. Results are external, attributed and advisory; they never become ResearchMAP
records. All other tasks and data classes keep the no-egress default above.

## 5. Retention, deletion and archival

V1 performs no automatic destructive deletion of authoritative research,
submitted evidence, academic decisions, audit history or provenance. Records are
archived under the institution's retention schedule; duration is configurable
and not hard-coded by the application.

Exceptional removal requires documented institutional/legal authority and:

1. Faculty Administrator / Dean approval;
2. execution by an authorized Research Administrator;
3. immutable audit evidence of scope, reason, authority, actor and time;
4. removal/tombstoning across files and rebuildable projections without rewriting unrelated history;
5. verification that public access and derived indexes no longer expose the material; and
6. documented backup treatment according to approved expiry.

Public withdrawal is not deletion. Personal-data correction/pseudonymization
preserves the minimum attribution and audit evidence required for the research
record. Development resets remain separately guarded from production-like use.

## 6. Historical pilot import

The first historical import is limited to one department and uses synthetic,
anonymized or explicitly authorized verified data. Imported records remain
internal unless they later pass the normal publication workflow.

The Research Administrator stages the manifest/files, validates checksums,
required metadata and duplicates, reconciles people/taxonomies, and presents a
dry-run report. The owning Department Coordinator or Faculty Administrator
approves the reconciled batch before authoritative commit.

Commit is atomic or resumable by stable batch/source identifiers. It retains
original identifiers, files, checksums, source provenance, reconciliation
decisions and importer identity. Failed/rejected rows remain reportable and do
not become authoritative. Projections start only after PostgreSQL commit and
expose reconciliation status. A tested batch rollback or compensating plan is
required before execution.

## 7. Decision effects

- RM-001 dependants may become readiness candidates only when their own dependencies and human gates are satisfied.
- Optional integrations remain disabled until their conditional issue is activated.
- Policy changes require a reviewed revision; implementation must not silently reinterpret this document.
- Accepted ADRs for immutable versions, human validation, controlled publication and provider gateways remain in force.
