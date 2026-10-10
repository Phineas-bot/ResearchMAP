# Roles and permissions

This is a navigation summary; the baseline remains authoritative.

Since RM-100 (owner decision, 2026-10-08) there is no separate Reviewer / Examiner role: supervisors also examine. See [V1 implementation policies §1.4](v1-implementation-policies.md#14-supervisors-also-examine).

| Role | Typical capabilities | Prohibited or human-gated actions |
| --- | --- | --- |
| Researcher | Discover research, prepare proposals, participate in ResearchWorks, upload versions and manage own outputs/requests | Cannot self-approve proposals, reviews, recognition or publication |
| Supervisor | Guide and review assigned ResearchWorks as their supervisor or examiner (both on one work is allowed), review exact authorized submission versions and evidence, request corrections | Cannot access unassigned restricted work, bypass workflow gates, hide decision rationale or turn scores into academic decisions |
| Department Coordinator | Review proposals, assign staff and oversee department workflows | Limited to authorized organizational scope |
| Faculty Administrator / Dean | Govern standards, escalations, final approvals and publication policy | Must preserve audit, evidence separation and least privilege |
| Research Administrator | Import historical work, validate metadata and curate taxonomies | Cannot make academic decisions unless separately authorized |
| System administrator | Configure users, roles and providers | Technical administration does not automatically grant academic authority |
| System worker | Extract text, check compliance, generate embeddings, synchronize graph and dispatch notifications | Cannot acquire broader access or publish/approve authoritative state |
| Public user | Search approved public research | Cannot traverse internal ResearchWorks, submissions or reviews |

Every endpoint and background operation must check authorization and resource visibility server-side. Graph, search, analytics, and notification outputs must be filtered to the current viewer.

The exact V1 transition and publication authorities are approved in
[V1 implementation policies](v1-implementation-policies.md). This summary must
not be interpreted to grant broader academic or publication capability.
