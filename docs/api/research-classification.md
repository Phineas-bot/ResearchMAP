# Research classification (RM-096, RM-101)

A ResearchWork is classified by research areas and technologies from the curated lists (see [reference data](reference-data.md)):

- its researchers propose terms;
- a **technology** is verified as soon as it is proposed, and nobody reviews or removes it;
- a **research area** is verified or rejected only by the work's **assigned supervisor**;
- only verified entries count anywhere else.

The approved plan, with decisions D1–D4, is recorded in the RM-096 pull request description. RM-101 changed who decides, by owner decision on 2026-10-08 ([V1 implementation policies §1.5](../product/v1-implementation-policies.md#15-who-decides-research-classification)).

## Who may do what

| Who | Read | Propose or withdraw | Verify or reject a research area |
| --- | --- | --- | --- |
| Lead or co-researcher, acting as a researcher | ✓ | ✓ | `403 classification_decision_not_permitted` |
| The work's assigned supervisor, acting in the Supervisor role | ✓ | `403 classification_proposal_not_permitted` | ✓ |
| The work's examiner (when not also its supervisor), Department Coordinator, Faculty Administrator (Dean), Research Administrator, for work they can see | ✓ | `403 classification_proposal_not_permitted` | `403 classification_decision_not_permitted` |
| Anyone who can't see the work (another department, an unassigned supervisor, the system administrator) | `404` | `404` | `404` |
| Signed out | `401` | `401` | `401` |

A supervisor's assignment counts only while they still hold the Supervisor role in the work's department. Nobody verifies or rejects a technology (`409 technology_not_reviewed`).

Research Administrators see completed and archived work only, as elsewhere. These rows are the RM-092 matrix actions `classification.propose` and `classification.decide`.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/research-works/{id}/classifications` | Every entry, decided or not, with `can_propose`, `can_decide` (research areas), `awaiting_supervisor`, and the active terms the caller may propose (`options`, empty for staff) |
| `POST /api/v1/research-works/{id}/classifications` | Propose `{kind, term_id}`; returns `201` and the entry: `VERIFIED` for a technology, `UNVERIFIED` for a research area |
| `DELETE /api/v1/research-works/{id}/classifications/{kind}/{entry_id}` | Withdraw an undecided research area; returns `204` |
| `POST /api/v1/research-works/{id}/classifications/{kind}/{entry_id}/decision` | Research areas only: `{decision: VERIFY or REJECT, note?}` (note: at most 500 characters); returns `200` and the decided entry |

**Values:**

- `kind` is `research-areas` or `technologies`;
- `state` is `UNVERIFIED`, `VERIFIED` or `REJECTED`;
- `source_type` is `RESEARCHER_PROPOSAL`, or `HISTORICAL_IMPORT` for imported areas.

**Entry fields:** each entry carries its proposer and proposal time. A decided entry also carries its decider, decision time and note. A technology's decider is its proposer.

**`awaiting_supervisor`:** `true` while the work has no supervisor who still holds the Supervisor role. Research-area proposals then wait, and the work page says why.

## Rules

- **Proposals:** only active terms can be proposed (`422 invalid_term`).
- **One entry per term:** a term already proposed or verified gives `409 classification_exists`.
- **Technologies:** verified on proposal, with the proposer as decider. They can't be withdrawn, rejected or reversed (`409 technology_not_reviewed`). A technology already on the work but not verified (rejected or left waiting before RM-101, or recorded by another source) is verified when a researcher proposes it; its source stays as recorded.
- **Rejected research areas (D1):** a rejected research area can't be proposed again (`409 classification_rejected`). Its supervisor can reconsider it, so decided entries stay as history.
- **Withdrawing:** only undecided research areas can be withdrawn (`409 classification_decided`).
- **Verifying (D2):** verifying needs an active term (`422 term_inactive`); rejecting is always allowed.
- **Reversing:** the supervisor may reverse a decision, for example verify a rejected research area or reject a verified one. Repeating the current decision gives `409 classification_already_decided`.
- **No supervisor:** without an eligible assigned supervisor, research-area proposals stay `UNVERIFIED`; deciding gives `403 classification_decision_not_permitted`, saying none is assigned yet.
- **AI suggestions:** a current, cited "Suggest research areas" report (RM-081) can fill in the proposal form. A person still proposes and the supervisor still decides; AI output is never written as a classification.

## Audit

Every change is written to `audit_records` in the same transaction:

- **actions:** `classification.proposed`, `classification.withdrawn`, `classification.verified` and `classification.rejected`;
- **resource types:** `research_work_area` and `research_work_technology`;
- **details:** the work, kind, term, the state before and after, and the note. A proposal records its resulting `state`.

## Downstream effects

Only `VERIFIED` entries reach:

- coverage, under the area and technology dimensions;
- the graph projection, as `BELONGS_TO` and `USES`; see the [ontology](../data/knowledge-graph-ontology.md);
- area exploration;
- publication research-area options.

A proposed technology, or a decision that changes what is verified, queues the work's graph re-projection. Rebuild and reconcile read the same verified facts.

## Data

The entries live in `research_work_areas` and `research_work_technologies`.

**Migration `20261021_0030`:**

- adds `proposed_by` and `decision_note`;
- changes the evidence check so that an entry is undecided exactly when it has no decider and no decision time.

**Downgrade:** refused while researcher proposals or recorded rejections exist.

**Migration `20261025_0034` (RM-101):**

- verifies every technology still `UNVERIFIED` that a researcher proposed (`RESEARCHER_PROPOSAL` with a recorded proposer), with that proposer as decider;
- writes one `classification.verified` audit record per entry, naming `RM-101`;
- queues the graph catch-up job once, so those technologies reach the graph.

Unverified entries from any other source stay `UNVERIFIED`, so they stay out of coverage and the graph, until a researcher proposes that technology. Rejected technologies stay as history. The downgrade returns exactly those entries to `UNVERIFIED`, unless something decided them since, and removes the catch-up job if it hasn't run.
