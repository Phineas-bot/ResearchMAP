# Infrastructure

The Compose environment starts the browser client, FastAPI service, worker, PostgreSQL with pgvector, Neo4j Community, a ClamAV malware scanner, a Mailpit mail catcher for development, and a shared local document-storage volume.

## Start services

1. Copy `.env.example` to `.env` and keep it untracked.
2. Run `docker compose up -d --build --wait`.
3. Run `docker compose exec -T api alembic upgrade head` to apply the locked migration chain.
4. Open `http://localhost:3000` and confirm every dependency is ready.
5. Optionally run `docker compose exec -T api python -m app.system.devtools seed`, then `... status <correlation_id>` to watch the worker verify a stored diagnostic document. `... reset --confirm` clears development work state and refuses to run in production.
6. Run `docker compose ps` to inspect container health. Process health and dependency readiness are intentionally separate so the browser can explain degraded startup.
7. Run `docker compose down` to stop services without deleting data.

Neo4j and the pgvector rows are rebuildable projections; [the recovery runbook](../docs/development/recovery.md) covers backing up, restoring and rebuilding them with `tools/recovery.py`. Use `python -m app.research_knowledge.graph_cli status` or `reconcile` inside the API container to inspect lag and drift. A full development rebuild requires `rebuild --confirm-derived-rebuild`; see [the graph operations contract](../docs/data/knowledge-graph-ontology.md#operations-and-recovery) before running it.

The API is available at `http://localhost:8000`; its OpenAPI documentation is at `/api/docs` and dependency readiness is at `/api/v1/system/readiness`. Override host ports with `FRONTEND_PORT`, `API_PORT`, `POSTGRES_PORT`, `NEO4J_HTTP_PORT`, or `NEO4J_BOLT_PORT` in the untracked `.env` file.

## Demonstration server

[`azure/`](azure/) holds the public demonstration's Compose override, Caddy configuration and settings template (RM-117). Only Caddy publishes ports; PostgreSQL, Neo4j and the frontend publish none. The procedure is in [the demonstration deployment guide](../docs/development/demo-deployment.md).

## University-email sign-in and outgoing mail

People with an address at a domain in `EMAIL_SIGN_IN_DOMAINS` (for example `ictuniversity.edu.cm`) sign in with a personal code that ResearchMAP emails them (RM-094, ADR-015). Rules and endpoints are in [identity and authorization](../docs/api/identity-and-authorization.md#university-email-sign-in-rm-094).

- **Development:** `.env.example` turns it on and sends all mail to Mailpit. Open `http://localhost:8025` (`MAILPIT_UI_PORT`) to read the codes; nothing is delivered.
- **Pilot:** set `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY=starttls`, `SMTP_USERNAME`, `SMTP_PASSWORD` and `MAIL_FROM` in the untracked `.env`. A Gmail or Outlook account needs an app password. Set `PUBLIC_BASE_URL` so the email links to the sign-in page.
- **Startup checks:** the API refuses to start with a domain configured but no `SMTP_HOST` and `MAIL_FROM`, and refuses unencrypted SMTP in production.
- **When email fails:** if the mail server is unreachable, people asking for a code see "We couldn't send the email right now" and nothing is saved. Existing codes keep working.

## Submitted files and malware scanning

Researchers upload submission versions (RM-031). Each accepted file is stored under a random identifier in the document-storage volume, in `submissions/quarantine/`, until the worker has scanned it with the `scanner` service. Only a clean file moves to `submissions/clean/` and can be downloaded, submitted or processed; an infected one stays in quarantine. See [outputs-and-submissions.md](../docs/api/outputs-and-submissions.md).

- **Scanner:** the pinned `clamav/clamav` image (`CLAMAV_IMAGE`), configured by [`clamav/clamd.conf`](clamav/clamd.conf) and reachable only on the internal network. It needs about 1.5 GB of memory and a minute or two to load its signatures; `freshclam` updates them while it runs when the network allows. Until it is ready, uploads wait as "Scanning" and are retried, never passed.
- **Limits:** `SUBMISSION_MAX_BYTES` (50 MiB by default, at most 200 MiB), `SUBMISSION_UPLOADS_PER_HOUR`, `SUBMISSION_WORK_QUOTA_BYTES` and `SUBMISSION_ALLOWED_TYPES` in `.env`. Keep `SUBMISSION_PROXY_MAX_BODY`, the proxy's body limit, about 1 MB above `SUBMISSION_MAX_BYTES`. The proxy applies it and a per-address request limit only to the upload path; every other request keeps nginx's 1 MB limit.
- **Reconciliation:** `docker compose exec -T api python -m app.documents_submissions.reconcile` reports files without a record older than `SUBMISSION_ORPHAN_RETENTION_HOURS` (24 by default), and pending scans whose retries ran out; add `--apply` to remove those files and queue the scans again. It never removes a file a version references. Run it daily in any long-lived environment.
- **Backup and recovery:** submitted versions are evidence. Back up the document-storage volume together with PostgreSQL, and restore them together: a version's record and its file must both come back. `python tools/recovery.py` does both and verifies every file's checksum; see [the recovery runbook](../docs/development/recovery.md). Each download also re-checks the file against its recorded checksum.
- **Rollback:** migration `20261003_0012` refuses to downgrade while any version exists. Rolling the application back means keeping the schema and redeploying; the extra tables are ignored by the previous release, but that release lets submission steps through without a file.

## Smoke test

From the repository root, run:

```bash
bash tests/smoke/walking_skeleton.sh
```

The script builds the complete stack and round-trips migrations. It runs the PostgreSQL-backed backend tests against a disposable `researchmap_test` database. It then queues diagnostic work while the worker is stopped and confirms the job completes after the restart with one correlation path in status and logs. It uploads a PDF through the proxy, waits for ClamAV to clear it, downloads the identical bytes and submits it, and confirms that an EICAR test file is quarantined and unavailable. It also checks that development reset is refused in production. Finally it verifies the browser shell and ready API response, then stops Neo4j and verifies the API reports a degraded state. It removes only the Compose resources it created.

Named volumes preserve local data. Removing volumes is destructive and requires an explicit, verified target and user approval.

The credentials in `.env.example` are development-only. Deployment must use managed secrets, private service networking, backups, and a separately reviewed production configuration.
