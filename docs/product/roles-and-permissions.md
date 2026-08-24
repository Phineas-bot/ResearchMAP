# Roles and permissions

This is a navigation summary; the baseline remains authoritative.

| Role | Typical capabilities | Prohibited or human-gated actions |
| --- | --- | --- |
| Student | Discover projects, prepare proposals, view permitted documents, manage own collaboration requests | Cannot approve proposals, assign supervisors, or bypass visibility |
| Lecturer | Discover projects, review permitted proposals, explore expertise evidence, supervise within granted scope | Recommendations do not create assignments or academic decisions |
| Administrator | Manage institutional metadata, imports, role grants, workflow configuration, recognition records | Must not bypass audit, least privilege, or required academic approval |
| System worker | Extract text, generate embeddings, synchronize graph, dispatch notifications | Cannot acquire broader access than the initiating event or publish unvalidated academic metadata |

Every endpoint and background operation must check authorization and resource visibility server-side. Graph, search, analytics, and notification outputs must be filtered to the current viewer.
