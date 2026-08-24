# Module boundaries

The modular monolith should converge on these bounded areas. Names may be refined through an ADR, but ownership may not be collapsed into a generic service layer.

| Module | Owns |
| --- | --- |
| Identity and access | Users, roles, sessions/tokens, authorization policy |
| Organization | Departments, academic years, institutional reference data |
| Projects | Projects, participants, technologies, research areas, recognition |
| Proposals | Proposal lifecycle, review evidence, academic decisions |
| Documents | Upload metadata, validation, extraction state, storage references |
| Discovery | Keyword/fuzzy search, semantic retrieval, similarity explanations |
| Graph | Projection mapping, synchronization, traversal read models |
| Supervision | Lecturer expertise evidence and advisory relevance |
| Collaboration | Repository links, continuation state, collaboration requests |
| Notifications | Domain-event subscriptions, recipients, delivery/read state |
| Analytics | Coverage, trends, aggregate read models |
| Audit | Security and workflow audit events |

Modules communicate through explicit service interfaces or domain events. They may not directly mutate another module's persistence objects.
