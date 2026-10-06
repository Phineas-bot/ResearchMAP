# Research classification (RM-096)

A ResearchWork is classified by research areas and technologies from the curated lists (see [reference data](reference-data.md)):

- its researchers propose terms;
- scoped staff verify or reject each one;
- only verified entries count anywhere else.

The approved plan, with decisions D1–D4, is recorded in the RM-096 pull request description.

## Who may do what

| Who | Read | Propose or withdraw | Verify or reject |
| --- | --- | --- | --- |
| Lead or co-researcher, acting as a researcher | ✓ | ✓ | `403 classification_decision_not_permitted` |
| Department Coordinator, Faculty Administrator (Dean), Research Administrator, for work they can see | ✓ | `403 classification_proposal_not_permitted` | ✓, except on work they take part in (`403 classification_self_decision_forbidden`) |
| Supervisor or examiner assigned to the work | ✓ | 403 | 403 |
| Anyone who can't see the work (another department, an unassigned role, the system administrator) | `404` | `404` | `404` |
| Signed out | `401` | `401` | `401` |

Research Administrators see completed and archived work only, as elsewhere. These rows are the RM-092 matrix actions `classification.propose` and `classification.decide`.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/research-works/{id}/classifications` | Every entry, decided or not, with `can_propose`, `can_decide`, and the active terms the caller may propose (`options`, empty for staff) |
| `POST /api/v1/research-works/{id}/classifications` | Propose `{kind, term_id}`; returns `201` and the `UNVERIFIED` entry |
| `DELETE /api/v1/research-works/{id}/classifications/{kind}/{entry_id}` | Withdraw an undecided proposal; returns `204` |
| `POST /api/v1/research-works/{id}/classifications/{kind}/{entry_id}/decision` | `{decision: VERIFY or REJECT, note?}` (note: at most 500 characters); returns `200` and the decided entry |

**Values:**

- `kind` is `research-areas` or `technologies`;
- `state` is `UNVERIFIED`, `VERIFIED` or `REJECTED`;
- `source_type` is `RESEARCHER_PROPOSAL`, or `HISTORICAL_IMPORT` for imported areas.

**Entry fields:** each entry carries its proposer and proposal time. A decided entry also carries its decider, decision time and note.

## Rules

- **Proposals:** only active terms can be proposed (`422 invalid_term`).
- **One entry per term:** a term already proposed or verified gives `409 classification_exists`.
- **Rejected terms (D1):** a rejected term can't be proposed again (`409 classification_rejected`). Staff can reconsider it, so decided entries stay as history.
- **Withdrawing:** only undecided proposals can be withdrawn (`409 classification_decided`).
- **Verifying (D2):** verifying needs an active term (`422 term_inactive`); rejecting is always allowed.
- **Reversing:** staff may reverse a decision, for example verify a rejected entry or reject a verified one. Repeating the current decision gives `409 classification_already_decided`.
- **AI suggestions:** a current, cited "Suggest research areas" report (RM-081) can fill in the proposal form. A person still proposes and staff still decide; AI output is never written as a classification.

## Audit

Every change is written to `audit_records` in the same transaction:

- **actions:** `classification.proposed`, `classification.withdrawn`, `classification.verified` and `classification.rejected`;
- **resource types:** `research_work_area` and `research_work_technology`;
- **details:** the work, kind, term, the state before and after, and the note.

## Downstream effects

Only `VERIFIED` entries reach:

- coverage, under the area and technology dimensions;
- the graph projection, as `BELONGS_TO` and `USES`; see the [ontology](../data/knowledge-graph-ontology.md);
- area exploration;
- publication research-area options.

A decision that changes what is verified queues the work's graph re-projection. Rebuild and reconcile read the same verified facts.

## Data

The entries live in `research_work_areas` and `research_work_technologies`.

**Migration `20261021_0030`:**

- adds `proposed_by` and `decision_note`;
- changes the evidence check so that an entry is undecided exactly when it has no decider and no decision time.

**Downgrade:** refused while researcher proposals or recorded rejections exist.
