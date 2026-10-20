# Backup, restore and projection rebuild (RM-091)

PostgreSQL and document storage hold ResearchMAP's authoritative state. The pgvector rows and the Neo4j graph are projections of it: recovery restores the first two and rebuilds the projections, never the other way round. This runbook covers the Compose deployment that V1 is tested on. It does not claim production disaster recovery beyond that environment.

## What is backed up

| Store | Kind | Recovery |
| --- | --- | --- |
| PostgreSQL (all tables) | Authoritative, except the projections below | Logical dump, restored and verified |
| Document storage (`submissions/`, `import-staging/`) | Authoritative files | Archive, restored and verified file by file |
| `research_search_documents`, `research_search_states` | Search projection | Cleared and recomputed |
| `document_chunk_embeddings`, `proposal_text_embeddings` | Embedding caches | Cleared; each check recomputes what it lacks with the same pinned model |
| `graph_projection_states` and Neo4j | Graph projection | Rebuilt with the RM-051 graph rebuild |

The dump includes the projection tables, so a restore is exact. The rebuild then shows that they can be thrown away. Extracted texts and chunks (RM-032) are authoritative processing evidence: they are restored, not regenerated. Knowledge index versions stay, because analyses cite them.

## Prerequisites

- Docker with Compose v2, and Python 3.11 or later on the operator's machine. The tool uses only the standard library.
- The project's env file. The tool reads `RESEARCHMAP_ENV`, `POSTGRES_USER` and `POSTGRES_DB` from it, or from the shell, which takes precedence as in Compose.
- Images built for the target project. The rebuild runs in the `worker` image, which holds the pinned embedding model.
- Free disk space for the backup set: roughly the database size plus the document volume.
- A maintenance window. Backup, restore and rebuild stop `frontend`, `api`, `worker` and every `similarity-worker` replica so nothing writes while they run. Similarity jobs write reports, matches, their queue and audit records; a commit between the table digests and the dump would make a backup disagree with its own manifest. Backup and rebuild start them again afterwards; restore leaves them stopped for you to start after the rebuild.

## Commands

Every command names one Compose project. Add `--evidence <file>.jsonl` to append a record of the command: its arguments, environment, step timings and result. A stack started with overrides needs the same files, in the same order: repeat `--compose-file`, for example `--compose-file compose.yaml --compose-file infrastructure/azure/compose.server.yaml` on the [demonstration server](demo-deployment.md).

```bash
# Back up: a custom-format pg_dump, a tar of document storage, and manifest.json.
python tools/recovery.py --project researchmap --env-file .env backup backups/2026-10-03

# Restore into an empty project and verify it against the manifest.
python tools/recovery.py --project researchmap-recovery --env-file recovery.env \
  restore backups/2026-10-03

# Clear and rebuild the pgvector rows and the graph; authoritative data must not change.
python tools/recovery.py --project researchmap-recovery --env-file recovery.env rebuild-projections

# Compare search, graph and storage with PostgreSQL. Read-only; exits 1 on divergence.
python tools/recovery.py --project researchmap-recovery --env-file recovery.env reconcile

# Render an evidence file as Markdown.
python tools/recovery.py report evidence.jsonl recovery-evidence.md
```

Then start the restored stack with `docker compose -p <project> --env-file <file> up -d --wait`.

### What each command checks

- **Backup** records the migration head and, for every table, its row count and a content digest. It also records the SHA-256 of the dump, of the archive and of every stored file. It checks that each `SubmissionVersion`'s file is present, clean or quarantined, with its recorded checksum. If that check fails, the command fails with `source_inconsistent`. The set is kept for diagnosis, but its manifest is marked unverified, so restore refuses it.
- **Restore** first checks the backup set, before it starts or stops anything in the target. The manifest must be marked verified and complete: both artifacts, the migration head, every table's count and digest, and every stored file's size and checksum. Each artifact must also match its recorded size and SHA-256. Restore then requires an empty target: no tables, and no stored files. This guard runs before any writer is stopped, so a refusal leaves a running application online. It runs again once the writers are stopped; if it refuses then, the writers are started again. `pg_restore` runs in a single transaction. Afterwards the restore compares the migration head, every table's count and digest, every stored file, and every version's checksum with the manifest.
- **Rebuild projections** digests every table before and after. Only the projection tables, and the rebuild's own audit records (`research_search.projections_cleared`, `research_search.projection_rebuilt`, `knowledge_graph.projection_rebuilt`), may change. Any other difference fails the command. It then reconciles.
- **Reconcile** runs three checks:
  - **Search:** every submitted, processed version has a `READY`, embedded search document with its current source digest; nothing extra; no chunk embedding whose text no longer matches its chunk; and every document embedded under one model and preprocessing version. Documents under several index versions mean the model changed part-way, which degrades search.
  - **Graph:** the RM-051 graph reconciliation.
  - **Storage:** the storage reconciliation report finds no unreferenced files.

The backend commands are also usable on their own. Status and reconcile work in the `api` container, but rebuild needs the model in the `worker` image:

```bash
docker compose exec -T api python -m app.research_knowledge.search_cli status
docker compose exec -T api python -m app.research_knowledge.search_cli reconcile
docker compose run --rm -T worker python -m app.research_knowledge.search_cli rebuild \
  --confirm-derived-rebuild [--resume]
```

## Guards

- **Non-empty target:** restore refuses a target that holds data. `--replace --confirm <project>` discards it: the database is dropped and recreated, and the document volume is emptied. The confirmation must name the target project exactly. Check the target before using it, because this cannot be undone.
- **Backups are never overwritten:** backup refuses a target directory that is not empty.
- **Production tokens:** when `RESEARCHMAP_ENV=production`, a restore needs `--production-authorization RM-091-PRODUCTION-RESTORE`. A rebuild needs `--production-authorization RM-051-PRODUCTION-DERIVED-REBUILD`, the same token as the graph rebuild. Both are refused under CI (`CI` set) even with a token. Use them only with explicit authorization for that environment.
- **Read-only commands:** backup and reconcile are never gated.

## Failure handling and interrupted recovery

| Interrupted step | State left behind | Safe restart |
| --- | --- | --- |
| Backup | A partial backup directory; the source unchanged. Writers may stay stopped. | Delete the partial directory, start the writers (`up -d --wait`), and run the backup again into a new directory. |
| Verifying a backup set | Nothing changed. | Use another backup set. A set that fails verification must not be restored. |
| `pg_restore` | One transaction: the database is either empty or fully restored. | Run restore again. If the tables were restored but storage was not, the target is no longer empty: use `--replace --confirm <project>`. |
| Storage extraction or verification | The database restored; storage partial or unverified. | `restore --replace --confirm <project>` from the same set. The set is read-only, so retrying is safe. |
| Search rebuild | Each version commits on its own; earlier versions are current. | `rebuild-projections --resume` keeps versions already projected from their current source by the worker's current model, and re-embeds the rest, including any left by an earlier model. A plain rerun clears and starts again. Both are safe. |
| Graph rebuild | The managed graph namespace is replaced atomically ([RM-051](../data/knowledge-graph-ontology.md#operations-and-recovery)). | Run the rebuild again. |
| Reconcile reports divergence | Nothing changed. | Read the report. Rebuild the projections; if divergence remains, the authoritative data or the backup is at fault: stop and investigate. |

- **Rollback:** restore the previous backup set with `restore --replace --confirm <project>`. Backups are point-in-time snapshots; changes made after a snapshot are not in it.
- **Failure codes:** each failure prints a JSON result with a stable `code`, for example `backup_corrupt`, `backup_unusable`, `source_inconsistent`, `target_not_empty`, `confirmation_mismatch`, `restore_unverified`, `authoritative_changed`, `diverged` or `production_authorization_required`. The evidence file records the same code.
- **Missing model:** if the embedding model cannot load, the search rebuild stops with `model_unavailable` rather than recording versions it could not embed. Fix the worker image and resume.

## Recovery drill

`tests/recovery/recovery_drill.py` runs the whole cycle on two disposable Compose projects, `researchmap-recovery` and `researchmap-recovery-restore`. It refuses any other project name and removes both projects when it ends. Give it an env file whose host ports do not collide with a development stack:

```bash
python tests/recovery/recovery_drill.py --env-file recovery.env --workdir /tmp/rm091-drill \
  --report docs/development/recovery-evidence/<date>-drill.md
```

The drill:

1. Builds and migrates the source stack, then seeds it through the API: an approved proposal with its related-work check, a PDF scanned clean, processed and submitted, and a committed historical import batch.
2. Waits for current projections, then reconciles, backs up and stops the source.
3. Restores into the empty target and verifies it. It shows that a second restore into the now non-empty target is refused.
4. Rebuilds the projections there. The target's Neo4j starts empty, and the pgvector rows are cleared. It then resumes the rebuild to show that it is idempotent.
5. Starts the restored stack and requires the same search answer and the same downloaded bytes over HTTP as the source gave before the backup, then reconciles.

The authoritative digest must be identical at every step until the restored stack goes live: the source reconcile, the backup, the restore, and both sides of the rebuild and of the resumed rebuild. Once the stack serves requests, legitimate use changes it; a sign-in writes a session, for example.

The report lists the exact commands, environment, step durations and results. Reports are committed under [`recovery-evidence/`](recovery-evidence/). Backup sets are never committed.

## Limitations

- **Snapshots only:** backups are logical snapshots taken while writers are stopped. Point-in-time recovery, scheduled backups, off-site copies and backup encryption are outside V1 and must be provided by the production platform.
- **Projection backups:** projection backups are not a recovery source. Neo4j is always rebuilt.
- **Embedding caches:** chunk and proposal embeddings are recomputed on demand by the next check, not eagerly.
- **Search mode:** the drill of 3 October 2026 ran before RM-096, when the Compose `api` image had no embedding model, so search answered in `KEYWORD_ONLY` mode before and after recovery alike. Since RM-096 the `api` embeds queries with the same pinned model as the worker, and search answers in `HYBRID` mode once the index is ready. The drill compares the restored answer with the source's rather than requiring a mode.
- **One Compose deployment:** the tool targets one Compose deployment. A production topology with managed databases needs its own reviewed procedure built on the same checks.
