# Governed research coverage API (RM-060)

Both endpoints require an authenticated active role with `workspace.department`,
`workspace.faculty` or `workspace.research_administration`. Other authenticated roles
receive `403 coverage_role_required`. All observables are derived after the shared
`ResearchWork` visibility predicate is applied.

## Summary

```text
GET /api/v1/analytics/coverage?dimension=recorded_year
```

`dimension` is one of `recorded_year`, `semester`, `department`, `research_type`,
`workflow_status`, `research_area`, `technology` or `publication_status`. Optional
single-value filters are `recorded_year`, `semester`, `department_id`, `research_type`,
`workflow_status`, `research_area`, `technology` and `publication_status`.

The `semester` dimension (RM-105) groups works by the semester they inherited from
their proposal, keyed by semester id and labelled like "Fall 2026"; works without one
form the `none` bucket, labelled "No semester". The `semester` filter takes either.

The response contains:

- metric identity, definition, source and missing-data treatment;
- suppression policy identity and threshold;
- applied filters and safe, authorized filter options;
- an exact distinct-work population total when no suppression is present;
- stable bucket keys and labels, nullable counts and suppression state;
- a UTC `as_of` timestamp and descriptive-use interpretation.

A suppressed bucket has `count: null` and `drill_down_available: false`. When any bucket
is suppressed, `population_total` is also `null`. Area and technology keys are taxonomy
UUIDs; `UNCLASSIFIED` is the stable key for missing verified evidence. Publication status
accepts only `INTERNAL_ONLY` in V1.

## Drill-down

```text
GET /api/v1/analytics/coverage/drill-down?dimension=department&bucket=<uuid>&limit=20&offset=0
```

Pass the same filters used for the summary. The server reconstructs one authorized,
filtered in-memory population, applies suppression, and derives both bucket eligibility
and records from that snapshot. A missing bucket returns `404 coverage_slice_not_found`.
A primary- or secondary-suppressed bucket returns `403 coverage_slice_suppressed` and no
records. `limit` is 1–50; `offset` is 0–10,000.

Returned items contain only routing and descriptive fields already visible through the
active role: work ID, title, research type, workflow status, department, recorded year
and the normal research-work URL. Opening that URL performs the standard resource-level
authorization check again.
