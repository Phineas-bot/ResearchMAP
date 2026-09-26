# Durable asynchronous work

PostgreSQL is the only authoritative state for background work. There is no in-memory queue: a worker that stops loses nothing, and any worker can resume eligible work.

The primitives live in the shared runtime package `backend/app/system`, beside configuration, error handling and readiness. That package is not a bounded domain module, so every domain module can use it without crossing the import boundaries in `module-boundaries.md`. Domain modules own their event types, handlers and terminal effects.

## Transactional outbox

A use case writes its domain state and calls `append_outbox_event` in the same transaction, so the state and its event commit or roll back together. Events follow `event-model.md`: stable identifier, type/version, aggregate, actor, correlation/causation identifiers and a minimal payload without document content or credentials.

The worker relays committed events one transaction at a time (`SELECT … FOR UPDATE SKIP LOCKED`). A handler runs inside a savepoint; the event is marked published only if it succeeds. A failed delivery records the error type and is retried with exponential backoff.

## Jobs

`enqueue_job` inserts at most one job per idempotency key, so redelivering an event cannot queue duplicate work. Workers lease jobs with an expiring lease token:

| State | Meaning |
| --- | --- |
| `queued` | Eligible once `available_at` has passed |
| `running` | Leased to one worker until `lease_expires_at`; an expired lease is eligible again, so a crashed or restarted worker's job resumes |
| `succeeded` | Handler effects and completion committed together |
| `failed` | Non-retryable error or `max_attempts` exhausted |

A handler's effects and the job's completion commit in one transaction that first re-locks the job and checks the lease token. If another worker has taken over the job, the stale attempt is discarded (`lease_lost`), so terminal effects are never duplicated. Transient failures return to `queued` with exponential backoff (5 s doubling, capped at 5 minutes). Persisted errors contain only the exception type, or a message the code marks as safe.

## Stored content

`LocalObjectStorage` generates keys of the form `objects/<2 hex>/<32 hex>` from random identifiers; user-supplied names never become paths, and any other key is rejected. Content is written to a temporary file, flushed and atomically renamed. The SHA-256 checksum and size are recorded in `stored_objects` and can be re-verified from storage at any time.

## Correlation and logs

The API stores the `X-Request-ID` (or a generated identifier) for each request as its correlation identifier. The worker and developer commands emit one JSON log object per line. Records emitted inside `correlation_scope` carry `correlation_id`. Outbox events and jobs persist the same identifier, so one correlation path can be followed from the originating command through relay, job claim and completion. Logs never include document bodies, credentials or tracebacks; exceptions are reduced to their type.

## Reference operation and developer commands

The storage diagnostic exercises the full path: store a document with checksum evidence and outbox event → relay queues one verification job → worker verifies the checksum and records `verified` or `mismatch` exactly once, emitting a follow-up event.

```bash
python -m app.system.devtools seed                  # store a diagnostic document
python -m app.system.devtools status <correlation>  # stored object, events and jobs
python -m app.system.devtools reset --confirm       # delete work state and objects
```

`seed` and `reset` refuse to run unless `RESEARCHMAP_ENV` is explicitly `development` or `test`; an unset variable counts as unsafe. `reset` also requires `--confirm`.
