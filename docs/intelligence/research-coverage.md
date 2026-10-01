# Research coverage (RM-060)

Research coverage is a descriptive, authorization-first view of recorded
`ResearchWork` data. It is available only to active Department Coordinators,
Faculty Administrators/Deans and Research Administrators. The active role's existing
PostgreSQL `ResearchWork` visibility predicate runs before totals, filter options,
buckets or drill-down records are calculated. Neither pgvector, Neo4j nor the client is
trusted to enforce this boundary.

## Metric and dimensions

`research_work_count_v1` counts distinct visible `ResearchWork` records. The response
names PostgreSQL as the source and includes an `as_of` UTC timestamp. A work can appear
in more than one verified area or technology bucket, so those bucket counts are not
additive; each individual bucket still counts a work once.

V1 dimensions are recorded UTC year (`ResearchWork.created_at`), department, research
type, workflow status, verified research area, verified technology and publication
status. Until RM-070 implements governed publication, every work has the explicit
publication status `INTERNAL_ONLY`. Area and technology relationships count only when
their validation state is `VERIFIED`; otherwise a work appears as `Unclassified`.

## Suppression

`coverage-suppression-v1` has a minimum group size of five. A non-zero bucket of one to
four works is primary-suppressed. If any bucket is primary-suppressed, the smallest
remaining non-zero bucket is secondary-suppressed so the hidden count cannot be derived
by subtraction. Suppressed buckets return `count: null`, never offer drill-down and cause
the exact population total to be omitted. Safe filter options include only unsuppressed
values. The same policy is recomputed over the exact filtered, authorized population for
every response.

## Interpretation and rollback

Coverage describes recorded institutional data. It does not identify research gaps,
quality, compliance, misconduct or staff performance. Technology taxonomy records and
their provenance-bearing links are authoritative metadata, not rebuildable analytics.
Production rollback disables the route and UI while retaining them. Schema removal is
permitted only from an empty development or test database; destructive production
removal requires separate Critical-risk approval and a recovery plan.
