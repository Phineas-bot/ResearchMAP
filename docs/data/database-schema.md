# Database schema policy

Use the baseline ERD and schema as the starting relational contract. Every table has an explicit owner module, primary key, required foreign keys, lifecycle/audit timestamps where appropriate, and constraints that enforce durable invariants.

Schema changes require an Alembic migration, realistic upgrade test, index/constraint rationale, data backfill strategy, compatibility analysis, and recovery notes. Avoid polymorphic ownership without database-enforced integrity and avoid soft deletion unless its visibility and uniqueness effects are specified.
