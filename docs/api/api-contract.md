# API contract

The approved endpoint and payload baseline is preserved at `../baseline/03-rest-api-contract.md`. `api-conventions.md` defines cross-cutting implementation rules.

When code is scaffolded, generated OpenAPI becomes an implementation artifact checked by contract tests. It must remain traceable to the baseline; generated output does not authorize silent breaking changes or requirement changes.
