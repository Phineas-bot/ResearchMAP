# Demonstration deployment on Azure (RM-117)

ResearchMAP 1.x runs on one Microsoft Azure for Students virtual machine, as a public demonstration with the fictional ICT University from the [demonstration seed](demo-data.md). It is a demonstration, not production: there is no pilot data, mail is off, and the AI features use Gemini under the demonstration approval ([ADR-017](../adr/017-temporary-cloud-ai-for-demonstrations.md)).

| Item | Choice |
| --- | --- |
| Machine | Ubuntu 24.04 LTS, x86, 16 GB of memory (for example `Standard_E2as_v5` or `Standard_B4ms`), 64 GB Standard SSD |
| Address | The free Azure DNS name of the public IP: `https://<name>.<region>.cloudapp.azure.com` |
| HTTPS | Caddy, with a Let's Encrypt certificate it obtains and renews itself |
| Open ports | 80 and 443 to everyone; 22 only from the operator's address |
| Stack | `compose.yaml` plus [`infrastructure/azure/compose.server.yaml`](../../infrastructure/azure/compose.server.yaml): no published database, Neo4j or frontend port, the API on the machine's loopback only, one similarity worker, no mail catcher |
| Environment | `RESEARCHMAP_ENV=production`; only the one-off seed runs as `development` |

## Cost and stopping

The machine is billed per minute while it runs; a stopped and deallocated machine costs only its disk and public IP. Deallocate it whenever the demonstration is not needed:

```bash
az vm deallocate -g researchmap-demo -n researchmap-demo
az vm start -g researchmap-demo -n researchmap-demo
```

The DNS name, the disk and the data survive deallocation. Caddy renews the certificate after a start if it is close to expiry. Deleting the resource group (`az group delete -n researchmap-demo`) removes everything, including the data.

## 1. Create the machine

From the operator's computer, after `az login` (Azure CLI 2.x):

```bash
az group create -n researchmap-demo -l <region>
az vm create -g researchmap-demo -n researchmap-demo \
  --image Ubuntu2404 --size <size> --os-disk-size-gb 64 --storage-sku StandardSSD_LRS \
  --admin-username researchmap --generate-ssh-keys \
  --public-ip-sku Standard --public-ip-address-dns-name <name> \
  --nsg-rule NONE
az network nsg rule create -g researchmap-demo --nsg-name researchmap-demoNSG -n ssh-operator \
  --priority 100 --access Allow --protocol Tcp --destination-port-ranges 22 \
  --source-address-prefixes <operator public IP>/32
az network nsg rule create -g researchmap-demo --nsg-name researchmap-demoNSG -n web \
  --priority 110 --access Allow --protocol Tcp --destination-port-ranges 80 443
```

Student subscriptions only allow some regions and sizes; `az vm list-skus -l <region> --size Standard_E2as --output table` shows what a region offers.

## 2. Install Docker

```bash
ssh researchmap@<name>.<region>.cloudapp.azure.com
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker researchmap && exit
```

## 3. Copy the release

The server needs no access to the private repository. From a checkout of the release tag on the operator's computer:

```bash
# Unix line endings, even when the archive is made on Windows.
git -c core.autocrlf=false archive --format=tar.gz -o researchmap-<version>.tar.gz v<version>
scp researchmap-<version>.tar.gz researchmap@<host>:
ssh researchmap@<host> 'mkdir -p researchmap && tar -xzf researchmap-<version>.tar.gz -C researchmap'
```

## 4. Configure

On the server, copy [`infrastructure/azure/server.env.example`](../../infrastructure/azure/server.env.example) to `infrastructure/azure/server.env` (ignored by Git) and fill it in. Generate the database and Neo4j passwords there:

```bash
cd researchmap
cp infrastructure/azure/server.env.example infrastructure/azure/server.env
chmod 600 infrastructure/azure/server.env
openssl rand -hex 24   # once for POSTGRES_PASSWORD, once for NEO4J_PASSWORD
nano infrastructure/azure/server.env
```

The Gemini key goes into `AI_CLOUD_API_KEY` in that file only. It never goes into a command line, a log or the repository.

All commands below use this alias:

```bash
alias rmap='docker compose -p researchmap --env-file infrastructure/azure/server.env -f compose.yaml -f infrastructure/azure/compose.server.yaml'
```

## 5. Seed the demonstration

The seed refuses `production` and refuses a stack that already has an administrator, so it runs once, on the fresh stack, with the environment set to `development` for that step only:

The schema is created before any application service starts, so nothing runs against an empty database:

```bash
rmap build                                                 # first build downloads about 5 GB of models
rmap up -d --wait postgres
rmap run --rm --no-deps api alembic upgrade head
RESEARCHMAP_ENV=development rmap up -d --wait              # Caddy is healthy once HTTPS answers end to end
RESEARCHMAP_DEMO_PASSWORD='<a password of 12 or more characters>' RESEARCHMAP_ENV=development \
  python3 -m tests.e2e.seed_institution --api http://127.0.0.1:8000 \
  --compose "docker compose -p researchmap --env-file infrastructure/azure/server.env -f compose.yaml -f infrastructure/azure/compose.server.yaml" \
  --report seed.json
```

Then back the seeded stack up ([recovery runbook](recovery.md)) and restart it as production:

```bash
python3 tools/recovery.py --project researchmap --env-file infrastructure/azure/server.env \
  --compose-file compose.yaml --compose-file infrastructure/azure/compose.server.yaml \
  backup ~/backups/seeded
rmap up -d --wait        # RESEARCHMAP_ENV=production from server.env
```

## 6. Check

| Check | How |
| --- | --- |
| HTTPS homepage with the published works | Open `https://<host>/`; the key figures show 12 published works |
| Sign-in | Sign in as `dean.ict@ictuniversity.test` with the seed password |
| AI features | Ask a question on `/docs`; ask a starter question on a review case as `se.supervisor1@ictuniversity.test` |
| No database port | From another machine: `nc -vz <host> 5432`, `7474` and `7687` time out; `8000` too |
| Readiness | `curl -s https://<host>/api/v1/system/readiness` |

## Updating

Copy and extract the new release archive beside the old one and keep `infrastructure/azure/server.env`. New code never runs against the old schema: the site goes offline, the migration runs from the new image, and only then do the new services start.

```bash
python3 tools/recovery.py --project researchmap --env-file infrastructure/azure/server.env \
  --compose-file compose.yaml --compose-file infrastructure/azure/compose.server.yaml \
  backup ~/backups/before-update               # 1. back up
rmap build                                     # 2. build the new images; the old release keeps serving
rmap stop caddy frontend api worker similarity-worker   # 3. take the site offline
rmap run --rm --no-deps api alembic upgrade head        # 4. migrate with the new image
rmap up -d --wait                              # 5. start the new release; waits for HTTPS end to end
```

If step 4 fails, nothing new has started: restore the backup and start the old release from its own directory with `rmap up -d --wait`.

## Limits

- **Not production.** There is no monitoring, no scheduled or off-site backup and no managed secret store; production hosting is a separate decision.
- **Shared AI quota and latency.** Gemini's free tier allows about 20 requests a day, shared by every visitor and by any recording made on the same day, and an answer often takes about a minute (measured on 20 October 2026). The server makes one attempt with a 150-second timeout, and the frontend waits up to 300 seconds for a help answer; thesis questions run in the background.
- **Upload rate limit.** Behind Caddy, the frontend's per-address upload limit sees every visitor as one address.
