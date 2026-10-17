# Operating ResearchMAP V1

This guide is for the person who installs and runs ResearchMAP: setting it up on a clean machine, choosing its optional providers, loading demonstration data, keeping it backed up, fixing common failures and shutting it down safely. V1 runs as one Docker Compose deployment on one machine. People using the application have their own guide inside it, at `/docs`.

## What you are running

| Service | What it does | Notes |
| --- | --- | --- |
| `frontend` | The web application and public portal, behind nginx | Port 3000 by default (`FRONTEND_PORT`) |
| `api` | The FastAPI application, including query embeddings for search | Port 8000 by default (`API_PORT`) |
| `worker` | Background jobs: document processing, related-work checks, graph projection, notifications, AI tasks | Loads the pinned embedding model |
| `similarity-worker` | Paraphrase similarity (RM-106) | `SIMILARITY_WORKER_REPLICAS` copies, 2 by default; each loads about 3.2 GB of models |
| `document-parser` | Extracts text from uploaded PDFs in a sandbox | No network access |
| `scanner` | ClamAV virus scanning of every upload | Loads its signatures for a few minutes after starting |
| `postgres` | PostgreSQL 18 with pgvector: the authoritative data | Publishes port 5432 (`POSTGRES_PORT`) for development; close it on a shared host |
| `neo4j` | The knowledge graph, rebuilt from PostgreSQL | Publishes ports 7474 (`NEO4J_HTTP_PORT`, the browser) and 7687 (`NEO4J_BOLT_PORT`) for development; close them on a shared host |
| `mailpit` | Catches outgoing email in development | Inbox at port 8025 |

PostgreSQL and the document-storage volume hold everything that matters. The search index and the Neo4j graph can always be rebuilt from them.

## Requirements

- **Docker with Compose v2.** On Windows, Docker Desktop with WSL 2. Give Docker at least **16 GB of memory**. The seeded stack was measured at about 9 GB at peak with one similarity worker (RM-093 CI). Each extra similarity worker adds up to 4 GB.
- **Disk:** at least 40 GB free for the images, the built models and the data. A full system drive can freeze Docker Desktop, so keep Docker's data on a drive with room.
- **Python** on your machine, standard library only: 3.11 or later for the recovery tool, 3.12 or later for the demonstration seed and journeys.
- **Network access during the first build**, to download the pinned model sources: about 5 GB from Hugging Face, each file checked against a pinned SHA-256. The application then runs them offline. Docker keeps the downloads in its build cache, but Docker Desktop's default cleanup deletes that cache after two days without a build that uses it, so a later fresh build downloads them again. To build without Hugging Face, keep a verified copy of the sources (laid out as `<model>/<path>`) and pass it to the build through a local Compose override:

  ```yaml
  services:
    worker:
      build:
        additional_contexts:
          model-sources: /path/to/verified/models
  ```

  Add the same lines for `api` and `similarity-worker`. The build copies a file from there only when its checksum matches, and downloads anything missing.

## Set up a clean installation

1. Get the code and create your settings file:

   ```bash
   git clone <repository> researchmap && cd researchmap
   cp .env.example .env
   ```

2. Edit `.env`. Change at least `POSTGRES_PASSWORD` and `NEO4J_PASSWORD`. Set `RESEARCHMAP_ENV` to `development`, `test` or `production`. The development defaults are clearly marked local-only, and must never be reused for a real deployment. Never commit `.env`.

   With `RESEARCHMAP_ENV=production` the API refuses to start on these copied defaults:

   - **Development passwords:** it refuses the `local-only` database and Neo4j passwords.
   - **Unencrypted mail:** it refuses `SMTP_SECURITY=none`, which the copied file sets for Mailpit. Choose one of these:
     - **Real mail:** point `SMTP_HOST`, `SMTP_PORT`, `MAIL_FROM` and the credentials at your mail server, with `SMTP_SECURITY=starttls` (usually port 587) or `tls` (usually 465).
     - **No mail:** leave `SMTP_HOST` and `MAIL_FROM` empty, and set `SMTP_SECURITY=starttls`. Sign-in codes, password-reset emails and email notifications are then unavailable; in-app notifications still work.
3. Build and start everything, then apply the database migrations. Migrations never run on their own:

   ```bash
   docker compose up -d --build --wait
   docker compose exec -T api alembic upgrade head
   ```

   The first build downloads and converts the models and takes a long time. Later builds reuse the cache.
4. Create the first system administrator. The password comes from your shell's environment, never from the command line, so it stays out of the command history:

   ```bash
   read -rs RESEARCHMAP_BOOTSTRAP_PASSWORD && export RESEARCHMAP_BOOTSTRAP_PASSWORD
   docker compose exec -T -e RESEARCHMAP_BOOTSTRAP_PASSWORD api \
     python -m app.identity.cli bootstrap-admin --email admin@<your-domain> --display-name "<Name>"
   ```

   It refuses when an administrator already exists. Everything else is done in the application:
   - the administrator creates accounts and roles;
   - a research administrator creates faculties, departments, research areas, technologies, the academic year and its semesters.

   Proposals need a current or upcoming semester, so create those first.
5. Open the application at `http://localhost:3000` and check readiness at `http://localhost:8000/api/v1/system/readiness`. It reports PostgreSQL, Neo4j and document storage.

To demonstrate instead of starting empty, skip step 4 and load the demonstration institution ([demo-data.md](demo-data.md)).

## The V1 release profile and optional providers

V1 is released with every outside service off or local. Each provider is optional, and the core workflows run without any of them. Proposals, submissions, review, publication and search all work with AI and OpenAlex turned off.

| Setting | V1 release default | What it does |
| --- | --- | --- |
| `AI_GATEWAY_MODE` | `disabled` | `local` uses an OpenAI-compatible model server on your own infrastructure (`AI_LOCAL_ENDPOINT`, `AI_LOCAL_MODEL`, `AI_LOCAL_MODEL_REVISION`). `cloud` sends content to Google Gemini (`AI_CLOUD_API_KEY`) under a **demonstration-only** approval (ADR-017): use it with demonstration data only, never with real student work. |
| `SCHOLARLY_PROVIDER` | `disabled` | `openalex` lets a proposal's owner search published literature. Only the title and keywords are sent, on request (ADR-019). `OPENALEX_API_KEY` raises the daily budget; `OPENALEX_MAILTO` is a contact address. |
| `AGENT_ACCESS_ENABLED` | `false` | Lets people connect their own AI agents over MCP at `PUBLIC_BASE_URL/api/mcp` (ADR-016). It needs https outside the local machine. |
| `EMAIL_SIGN_IN_DOMAINS` | Your university's domain | Lets addresses at these domains sign in with an emailed code. Leave it empty to turn this off. |
| `SMTP_*`, `MAIL_FROM`, `PUBLIC_BASE_URL` | Mailpit | Real email for sign-in codes, notifications and "Forgot password?". The password-reset links point to `PUBLIC_BASE_URL`, which must be https outside localhost. |
| `GITHUB_TOKEN` | Empty | Optional. It raises GitHub's rate limit for software-output metadata. |
| `VITE_*` | Unset | Branding and the public homepage: name, logo, photos and footer contacts. They are read when the frontend image is **built**, so rebuild `frontend` after changing them. |

After changing a setting, recreate the affected services, for example `docker compose up -d api worker`. Then restart `frontend` (see the first common failure below).

## Everyday operation

```bash
docker compose ps                      # what is running and healthy
docker compose logs --tail 100 api     # recent logs of one service
docker compose restart worker          # restart one service
```

**Upgrading to a new version:**

1. Take a backup.
2. Update the code.
3. Run `docker compose up -d --build --wait`.
4. Run `docker compose exec -T api alembic upgrade head`.
5. Restart `frontend`.

Projections have their own status and repair commands, which never change authoritative data:

```bash
docker compose exec -T api python -m app.research_knowledge.search_cli status
docker compose exec -T api python -m app.research_knowledge.graph_cli status
```

## Backup and recovery

Follow [the recovery runbook](recovery.md). In short:

- `python tools/recovery.py --project researchmap --env-file .env backup <empty directory>` stops writers, then saves a database dump, the document files and a manifest.
- A restore goes into an empty project, and is verified against that manifest.
- After a restore, the search projection and the graph are rebuilt, and a reconcile checks them against PostgreSQL.

V1 does not schedule, encrypt or copy backups off the machine. Plan that yourself: take a backup before every upgrade, at least daily while the system is in use, and keep copies somewhere other than the server. A backup you have never restored is not proven, so rehearse a restore into a spare project.

## Common failures

| What you see | Why | What to do |
| --- | --- | --- |
| The site shows "unexpected status (502)" after an API change | nginx in `frontend` keeps the API's address from when it started; a recreated `api` gets a new one | `docker compose restart frontend` |
| API errors such as "relation does not exist" after an upgrade | Migrations did not run | `docker compose exec -T api alembic upgrade head` |
| Uploads stay "Scanning" for minutes after a start | ClamAV is still loading its signatures | Wait; `docker compose logs scanner` shows when it is ready. Uploads are scanned once it is. |
| A service exits with code 137, or the machine stalls under load | Out of memory: model-loading services woke at once | Give Docker more memory, or set `SIMILARITY_WORKER_REPLICAS=1`, then `docker compose up -d` |
| The build fails or Docker freezes while building | The disk ran out during the model build | Free space elsewhere, then build again. Avoid `docker builder prune`: it also deletes the downloaded model sources (about 5 GB), so the next build fetches them again |
| "Choose a semester" has nothing to pick when creating a proposal | No current or upcoming semester exists | A research administrator adds the academic year and its semesters |
| Sign-in codes or password-reset emails never arrive | Mail still goes to Mailpit, or SMTP is wrong | Check `SMTP_*` and `MAIL_FROM`; in development, read them at `http://localhost:8025` |
| "Forgot password?" is missing | It needs `PUBLIC_BASE_URL`, `SMTP_HOST` and `MAIL_FROM` | Set all three, then recreate `api` and restart `frontend` |
| AI features say "turned off" or "couldn't run" | `AI_GATEWAY_MODE` is `disabled`, the key or endpoint is wrong, or the provider failed repeatedly | Check the settings. After `AI_CIRCUIT_FAILURE_THRESHOLD` failures the gateway pauses for `AI_CIRCUIT_RESET_SECONDS`, then retries. |
| "OpenAlex's daily limit … is used up" | The free budget is spent | Add `OPENALEX_API_KEY`, or try the next day |
| Search seems to miss new work, or reports a stale index | The search projection lags or diverged | `search_cli status`, then `reconcile`; rebuild as the recovery runbook describes |
| A test or second stack changed or removed the main one | `compose.yaml` names its project `researchmap`, so any `docker compose` command without `-p`, run from any checkout, acts on that stack, `down --volumes` included | Back up first. Run every other stack with its own `-p` name and ports ([demo-data.md](demo-data.md#running-a-second-stack-beside-another)); each project now has its own network |

## Safe shutdown

| Command | Effect |
| --- | --- |
| `docker compose stop` | Stops every service and keeps everything. Use it before shutting the machine down, so PostgreSQL and Neo4j close cleanly. `docker compose start` resumes. |
| `docker compose down` | Removes the containers and keeps the data volumes. `docker compose up -d --wait` brings it back. |
| `docker compose down --volumes` | **Deletes all data**: the database, documents and graph. Only for disposable stacks, and never on real data without a tested backup. |

## Security reminders

- **Database ports:** never expose PostgreSQL or Neo4j to a network. For local development, `compose.yaml` publishes PostgreSQL on 5432 and Neo4j on 7474 (its browser) and 7687 (Bolt), on every interface. On any shared or reachable host, do one of these:
  - bind them to loopback, for example `127.0.0.1:5432:5432`, in a local Compose override;
  - remove the mappings;
  - block them with the host firewall.

  Only the frontend (and the API, if you use it directly) should be reachable.
- **Secrets:** replace every `local-only` password and keep secrets in `.env`, which is never committed.
- **Reachable deployments:** serve the site over https, and set `PUBLIC_BASE_URL` to that address.
- **Cloud AI:** keep `AI_GATEWAY_MODE=cloud` for demonstration data only, until a production decision says otherwise (ADR-017).
