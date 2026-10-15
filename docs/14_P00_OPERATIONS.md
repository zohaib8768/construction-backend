# Backend local operations

## Configuration and startup

Current standalone paths/network/ownership are in [repository layout](33_REPOSITORY_LAYOUT.md). Historical phase-specific execution notes retain their original environment and are not fresh verification of this split. Backend Compose creates `construction-ai-local` (API DNS `api`); frontend Compose joins it externally with `API_INTERNAL_URL=http://api:8000`. Retain backend project name `construction-ai` and all named volumes.

From this backend repository, retain the existing private `.env` after the split. Only for a fresh installation, copy `.env.example` once and generate a random `APP_SECRET_KEY` (32+ characters). Run `docker compose up --build -d --wait` here, then start the independently configured frontend Compose from its own repository. The generated `.env` is gitignored; retain it across restarts. Keep `DATABASE_URL` credentials/database synchronized with `POSTGRES_*`. URL-encode special characters in passwords. Changing `POSTGRES_*` does not modify an already initialized PostgreSQL volume: change credentials with SQL or start a deliberately separate Compose project/volume.

Use `http://localhost:3000` (not 127.0.0.1) for browser flows so Origin checks match. `ALLOWED_ORIGINS` is an exact comma-separated allowlist. Compose Chromium tests use `E2E_BASE_URL=http://localhost:3000` and `E2E_CHROMIUM_HOST_RULES=MAP localhost web`; the browser resolves the trusted localhost origin to the Docker web service with `--host-resolver-rules` and `--no-proxy-server`. Cookies are SameSite=Lax, host-only, and HTTP-only for sessions. `COOKIE_SECURE=false` supports local HTTP; enable only when supplying HTTPS. The independently started frontend uses `API_INTERNAL_URL=http://api:8000` on external network `construction-ai-local` and proxies cookies/CSRF headers; no external service or API key is required. CORS uses the same exact origins and credential policy.

Configuration includes `SESSION_HOURS` (default 24), `MAX_UPLOAD_BYTES` (10 MiB), and `MEDIA_ROOT=/app/data/media`. P00 UI displays the default upload limit; update its copy if customizing this limit. PostgreSQL/Redis use an internal Compose network. The worker is attached only to that internal network, with 1 GiB memory, one CPU and a process-count limit; it has no external network route. API/web bind host loopback. API/worker/web run without root and have no-new-privileges enabled.

The backend API port is configured with `API_PORT`; the separate frontend environment owns `WEB_PORT`. If defaults are occupied, set free ports and add their `http://localhost:PORT` origins to `ALLOWED_ORIGINS`. The historical combined workspace used API 8001 / web 3001 when other applications occupied the defaults; that is prior-layout evidence, not a fresh split check. The committed example retains the conventional defaults.

## Accounts and permissions

Register an email/password (12–128 characters) and organization name. Each registration creates an isolated organization and its admin. There is no public joining of an existing organization. An admin provisions local member credentials on **Organization members** and assigns roles in **Project settings**. P00 has no email invitations, password recovery, MFA or password-change UI; credentials must be shared directly. Admin provisioning is for this local foundation only. One organization per account is a DB invariant until explicit switching is implemented.

| Role | Read projects/files/concepts | Edit context/upload notes/preview/save concepts | Delete project/manage roles | Create project/provision accounts |
|---|---|---|---|---|
| Organization admin | All own-org projects | Yes | Yes | Yes |
| Project manager | Assigned project | Yes | Yes | No |
| Project editor | Assigned project | Yes | No | No |
| Project viewer/reviewer | Assigned project | No | No | No |
| Unassigned member | No | No | No | No |

Managers can change/remove existing project members in the UI; admins assign new organization members. The API also permits managers to assign an existing own-org user by UUID. Review approvals are deferred. Role checks use current DB memberships on every request, so revocation is immediate. Foreign/unassigned projects return 404 without revealing existence. Role failures within an accessible project return 403.

Sessions are random 256-bit opaque tokens; PostgreSQL stores only HMAC-SHA256 session/CSRF digests, keyed by `APP_SECRET_KEY`. Passwords are Argon2id via pwdlib. Successful login rotates the browser's prior session; logout deletes the active DB session. Expired sessions cannot authenticate. Changing the secret revokes all sessions. Browser mutations require a trusted Origin and `X-CSRF-Token` matching the session's CSRF digest. Registration/login require trusted Origin and JSON credentials. Redis bounds authentication attempts to 100 per local client address per 15 minutes; the same-origin proxy shares a local address and does not trust forwarded client IP headers. Redis failure denies new logins with 503.

## Files, jobs and audit

P00 accepts only bounded, nonempty UTF-8 `text/plain` notes. UTF-8 and NUL validation are not an antivirus scan; `scan_status=validated_text` states exactly what happened. IFC/document parsing and antivirus integration are deferred to P05. Multipart bodies are bounded before parsing, and file content is bounded while streaming. Files use UUID-only disk keys, sanitized ASCII download names, SHA256 checksums, private permissions, temporary writes and atomic rename. Downloads enforce project scope and use a single `O_NOFOLLOW` open. Never mount media into a web static directory.

Deleting a project removes its memberships/assets metadata and immutable concept versions/snapshots/elements/quantities, and revokes download access. Audit records and now-unreferenced private media remain for an explicit future retention policy; there is no automatic destructive garbage collection. API changes and membership changes are audited in the same transaction. No audit editing endpoint exists. Operational logs include request IDs, status and timing, with no bodies/passwords. Standard API errors contain `code`, `message`, `details`, `request_id`; validation errors omit submitted values.

Through P04 Celery/Redis provided only an operational ping task. P05 adds the durable IFC import lifecycle described below. Future workers must authorize the persisted requesting user/project before processing; a UUID alone will not authorize a job.

## Health and migrations

```sh
docker compose ps
curl -f http://localhost:8000/health/live
curl -f http://localhost:8000/health/ready
# Only after separately starting frontend Compose:
curl -f http://localhost:3000/health
docker compose exec api alembic current
docker compose exec api alembic check
docker compose exec worker celery -A app.worker.celery_app inspect ping --timeout 5
```

Readiness checks PostgreSQL migration-table availability, Redis and a writable media directory; returns 503 when a dependency fails. Worker health pings its exact Celery hostname. Web health belongs to the frontend repository. There is no cross-project startup ordering: start backend first, then frontend. Migration startup happens only in `migrate`, never independently in API or worker. The initial revision is `480315243b35`; P01 head is `0ad8595b4fb1`.

Schema edits require new reviewed revisions. Generate with `docker compose run --rm --no-deps --user 0 -v "$PWD/migrations:/app/migrations" api alembic revision --autogenerate -m description`, inspect it, then rebuild/apply. **Rollback of the initial revision deletes the P00 tables and their data:** back up first, stop writers, run `docker compose run --rm --no-deps api alembic downgrade base`. Reapply with `docker compose run --rm --no-deps api alembic upgrade head`, then restart services.

## Verification

```sh
./scripts/check.sh
# Individual backend checks (start postgres/redis first):
./scripts/init-test-db.sh
docker compose run --build --rm test
docker compose exec api ruff check app migrations tests scripts/seed_demo.py
docker compose exec api ruff format --check app migrations tests scripts/seed_demo.py
```

All API integration tests use real PostgreSQL/Redis and the same Alembic migrations. The separate `_test` DB is truncated between tests; migrations exercise upgrade/downgrade/upgrade and drift. Tests consume repository-local fixtures/scripts through read-only mounts. This repository's `./scripts/check.sh` and CI require no frontend checkout. Frontend ESLint/TypeScript/component/build/browser checks run independently in the frontend repository; browser tests need both services running and create E2E data in the application database. Their localhost-origin Chromium mapping remains a frontend test configuration, not a backend service. No hosted CI execution or new split test count is claimed; see [current split verification](33_REPOSITORY_LAYOUT.md).

## Consistent backup and restore

```sh
./scripts/backup.sh
# Or choose the destination:
./scripts/backup.sh backups/manual
```

The script accepts a new or empty destination, rejects symlinks/nonempty backups and stages capture privately beside it. It pauses only backend API/worker services that were already running, captures a custom-format PostgreSQL dump and compressed media archive, validates the dump listing and SQL generation with `pg_restore --exit-on-error --file=/dev/null` without connecting to or executing against a database, checks complete gzip/tar contents and safe members, writes and verifies `SHA256SUMS`, then atomically publishes the complete directory with mode 0700 and files mode 0600. Previously running writers are recovered on success, failure or supported signals; previously stopped services stay stopped. Python 3 and Docker Compose are required on the host. No automatic data restore occurs. Backups contain confidential project data and credentials (password hashes/session digests); keep them private and retain the matching `.env` separately. Redis contains broker/rate-limit state and is not the source of truth.

Restore only into the intended local environment after making a fresh backup. This replaces existing tables with backup data. Use a trusted complete pair produced by the backup script. Verify its manifest first, from the repository root; on macOS use `shasum`, or use `sha256sum -c SHA256SUMS` inside the backup directory on Linux:

```sh
(cd backups/manual && shasum -a 256 -c SHA256SUMS)
```

Only continue after both checks pass. Stop the frontend from its own repository before this coordinated restore; backend commands do not control it. A checksum proves byte integrity, not the trustworthiness of an archive or its author. Stop all writers and restore the pair together. The subshell stops on any failure; investigate before restarting services if restore fails:

```sh
(
  set -eu
  docker compose stop api worker
  docker compose exec -T postgres sh -c 'pg_restore --exit-on-error --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < backups/manual/database.dump
  docker compose run --rm -T --no-deps api tar -xzf - --no-same-owner -C /app/data < backups/manual/media.tar.gz
  docker compose run --rm --no-deps api alembic upgrade head
  docker compose start api worker
)
```

Restore does not delete extra unreferenced media. If the secret changes, sign in again. `docker compose down` followed by `docker compose up` preserves named volumes. Never use `down -v` for normal restarts.

## Concept operation and rollback

Choose **Open concept design** on a project. Editors/managers/admins can preview and save; viewers/reviewers can inspect existing versions and provenance. Four quantity categories use SI regardless of input units. Save creates a new version; the previous version remains unchanged. Changing a unit selector reinterprets the entered numbers and requires a new preview/save.

Rolling P01 back to `480315243b35` drops all concept tables and their data while retaining P00 accounts/projects/files. Back up first and stop writers; use the matching P00 application revision while running that schema. Full `downgrade base` also drops P00 data. Migration rollback tests run only in the isolated test database. Normal container restarts preserve all snapshots in the PostgreSQL named volume.

## P02 estimating operations
Use the existing `docker compose up --build` / `./scripts/check.sh` commands. Migration head is `5eeb2b393e86`; PostgreSQL retains rate source text, immutable catalogs and BOQs along with concept snapshots. Named media/PostgreSQL volumes and backups remain local; no new service or cloud dependency is needed. Backend tests include synthetic import/money/version/permissions/export fixtures; browser tests exercise real multipart files, save/reimport/history and missing data.

P02 imports/estimate creation require admin, manager or editor; viewers/reviewers read catalogs, source text, saved BOQs and exports. Downloads always reevaluate current project membership.

To roll back P02, stop the frontend separately and stop backend API/worker writers, make and verify a database/media backup, then run Alembic downgrade to `0ad8595b4fb1` and deploy the P01 app revision. This drops all P02 rate/estimate tables and their triggers; it preserves P01 design tables and named volumes. Do not downgrade merely to undo an imported library: create a corrected new version instead. Unknown legacy P00 currency codes can be read and corrected in project settings before importing a supported ISO currency. No automatic currency remapping occurs.

## P03 scheduling operations
Activity/dependency CSVs, calendars and run evidence live in PostgreSQL, so include them in the existing DB backup/restore procedure. Media storage remains the persistent local named volume. No new service, cloud integration, runtime dependency or environment variable. Admin/manager/editor import and calculate; all project roles read historical data/source text. Project settings changes do not rewrite saved calendars or runs.

For an intentional P03 rollback, stop the frontend separately and stop backend API/worker writers, verify database/media backup, downgrade Alembic to `5eeb2b393e86`, then deploy the P02 app revision. This drops all six scheduling tables/results/guards and preserves prior modules and named volumes. To correct a plan, import/create a new version instead of migration rollback. `./scripts/check.sh` includes full P00–P03 tests and reversible migrations in the isolated `_test` DB.

## P04 scenario and report operations
Use the same `docker compose up --build` and `./scripts/check.sh`; P04 migration head is `94d875ec2c14`. No new environment variable, service or dependency. Baselines/runs and full HTML/JSON report evidence reside in PostgreSQL and are included in existing database backups. Report downloads are generated from stored immutable evidence, with no media artifact or external service. PostgreSQL/media named volumes remain persistent across `down` without `-v`.

Before baseline capture, save a concept, compatible estimate and schedule. Quantity-mapped schedules must use the same concept; fixed-only schedules may omit a model. Capture does not approve inputs. Admin/manager/editor create; all current project roles read/export. To correct a baseline/change, save a new baseline/scenario rather than editing history. Engine/hash reproduction conflicts require a compatible reviewed source version; do not bypass409 or mutate stored evidence.

An intentional P04 rollback requires stopping writers, verifying the paired DB/media backup, downgrading Alembic to P03 head `27246522f33f`, and deploying the matching P03 application revision. This drops baseline/scenario tables and guards while preserving P00–P03 and existing volumes. Never rollback merely to remove a comparison. Full migration rollback checks run only against the isolated `_test` database.

## P05 IFC import operations
Use the existing local `docker compose up --build` and `./scripts/check.sh`. API/worker share private persistent media; PostgreSQL retains jobs/immutable snapshots/evidence. Back up database and media together because source/viewer hashes reference private files. Migration head is `617d83b253a9`. No cloud integration/new runtime service. Existing worker runs the durable dispatcher and native import task; do not run untrusted IFC parsing in the web/API request process.

Upload plain `.ifc` IFC4 only, with explicit source/classification, within the smaller of configured `MAX_UPLOAD_BYTES` and10 MiB (default10 MiB). Watch queued/running/completed/failed. No antivirus engine is configured; not-scanned is visible. A safe parse failure can be retried explicitly within three total attempts, preserving source evidence. The15s durable scanner redispatches eligible queued jobs after30s; the running lease defaults240s (`IFC_JOB_LEASE_SECONDS`, bounds180–600), after which an interrupted job requires explicit retry. Revoked requester write access blocks claim/publication. No source/model overwrite is available; corrections use a new import. Failed source downloads and published mesh/source downloads all reevaluate current read access.

The worker parser requires Linux x86_64/aarch64, Landlock ABI>=3 and libseccomp2 (included in the API/worker image); failure to establish restrictions fails the job. Do not weaken restrictions to make a model pass. Parser bounds:10MiB source,50000 entities,200 physical elements/1400 quantity slots,250000 total vertices/500000 triangles and32MiB output. CPU90s/wall120s/2GiB address-space/64FD limits supplement the worker container1GiB cap; property/name limits retain diagnostics. These resource limits reject oversized models rather than silently truncate geometry. Fragments package/worker versions are locked together and copied at build; runtime viewing needs no CDN or API key. WebGL failure keeps the text evidence available.

For intentional P05 rollback, stop the frontend separately and stop backend API/worker writers and scheduled dispatch, verify paired database/media backup, downgrade Alembic to P04 head `94d875ec2c14`, then deploy the P04 application revision. The populated rollback deliberately deletes IFC jobs, published IFC model/snapshot/element/quantity rows and their dependent IFC estimates before restoring concept-only constraints. Existing concept versions/estimates, rates and audit remain. This loses IFC business data, so the backup is required; private source/viewer files remain under the explicit retention policy. Do not rollback to correct one import. Run reversible migration checks only on `_test`; restart normally without `down -v` to preserve volumes.

## Assistant provider operations

Current default template: `AI_ENABLED=false`, `AI_PROVIDER=openai`, `AI_MODEL=gpt-5.4-mini`, blank `OPENAI_API_KEY`. Set the private key and enable AI in the retained gitignored `.env`, then recreate the API with `docker compose up -d --build api`. The key is API-only; never put it in a browser variable or command/log artifact. No Ollama profile or model download is needed for OpenAI. Ready is a configuration check, not a network/access test. The user-authorized hosted inference exception sends bounded selected evidence or a brief to OpenAI Responses with `store:false`, while database/private files remain local. See [provider configuration](29_AI_PROVIDER_CONFIGURATION.md) for status semantics, explicit local selection, provenance and pending live verification.

### Historical P06 and explicit Ollama operation

The default core app remains runnable with AI disabled. Evidence/history/core calculations do not require a provider. Optional genuine inference uses the `ai` Compose profile, internal Ollama with no host port/cloud capability, and a persistent named model-weight volume. A separate bootstrap downloads the pinned model before inference; it transfers no project data. Migration head is `76ac6215b094`. Ollama image is `ollama/ollama:0.40.4@sha256:926d40fd6eeeebd346b5c358a63de2a10ec995371cd93dd22f1843200694b1a6`; model `qwen3:1.7b` requires digest `8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7`.

```sh
./scripts/pull-ai-model.sh
# Set AI_PROVIDER=ollama, AI_MODEL=qwen3:1.7b and AI_ENABLED=true in the retained .env.
docker compose --profile ai up --build -d --wait
```

`AI_ENABLED` defaults to `false`. For explicit Ollama selection, set `AI_PROVIDER=ollama` and `AI_MODEL=qwen3:1.7b`, retaining the approved local endpoint/digest from `.env.example`. Bootstrap uses profile `ai-setup` and service `ai-pull`, with a 60-second startup limit and an 1800-second download limit. It verifies the authoritative original manifest blob and name mapping; Ollama 0.40.4's legacy wrapper has a different file hash. Runtime `/api/tags` and server checks independently enforce identity. The inference service is internal-only, has no host port, and is limited to 3 GiB RAM, two CPUs and 256 PIDs. It uses persistent `ollama_data`, `OLLAMA_NO_CLOUD=1`, one parallel request, one loaded model and a queue of four. Flash attention is disabled and `keep_alive: 0` unloads the model after each call. `ai-pull` runs on the separate `ai-download` network, outside application networks, and receives no project content. Do not use remote endpoints or request-time model pulls as a fallback.

Inspect assistant status before asking or extracting. Disabled or unavailable inference yields curated errors; exact evidence remains usable. Validated answers and drafts become immutable project history and audit records. Ollama provider metadata retains actual model digest, server and prompt versions, options, usage and latency; OpenAI instead retains its returned model and response ID, with digest/server version null. Status checks are bounded to 3 seconds, connections to 5 seconds and total inference to 120 seconds. Answer projection is limited to 6 KiB, with visible omissions and a retained budget in provenance. The overall provider system instructions, context and schema are limited to 8 KiB; responses to 64 KiB. Options permit 4096 context tokens, 1024 output tokens and two model threads, with `temperature: 0`, `think: false`, `stream: false` and `keep_alive: 0`. The separate evidence limit is 64 facts and 32 KiB. Redis permits one active inference globally and per project, 150-second leases and six attempts per project per minute. A 429 means retry later; 503 indicates disabled, unavailable or mismatched providers, or unavailable limits. Only canonical answer and brief POST proxy paths allow 130 seconds; other routes retain 30 seconds. No source or domain record changes. Brief selection uses 12 nullable eligible clause indexes, from at most 64 clauses of up to 256 characters each. Trusted code extracts literals and quotes. Human review and normal concept write permissions apply before preview/save.

Back up PostgreSQL/media through existing procedures; interactions/evidence/traces live in PostgreSQL. Model weights are replaceable pinned bootstrap assets on their separate persistent volume. Normal restarts retain named volumes; do not use `down -v`.

The backend test container is limited to two CPUs and 2 GiB RAM. Frontend build/test resource settings are owned by the frontend repository.

With the explicit Ollama configuration above, `scripts/check-local-ai.py` performs genuine public-HTTP evaluation against clearly synthetic fixtures, without database access or a substituted provider. Run it in the API Python environment with read-only fixtures and an `--output` path under `/tmp`; default `--mode all` makes six inference calls. Optional `setup`, `answers`, `briefs` and `malicious` stages use `--reuse` of the credential-free summary; staged authentication takes `--email` and a password through `--password-env`, never the artifact/command-line value. There are no automatic retries. Record completed calls, retained source/citation agreement and safe failures independently of standard fixture tests. Run full checks and separate genuine local model smokes sequentially before marking P06 complete.

Run the evaluation in Docker and copy its credential-free artifact before removing the stopped check container:

```sh
docker compose run --no-deps --name construction-ai-evaluation \
  -e PYTHONPATH=/app -v "$PWD/scripts:/checks:ro" -v "$PWD/fixtures:/fixtures:ro" \
  api python /checks/check-local-ai.py --output /tmp/local-ai-evaluation.json
docker cp construction-ai-evaluation:/tmp/local-ai-evaluation.json /tmp/local-ai-evaluation.json
docker rm construction-ai-evaluation
```

This creates a fresh, explicitly synthetic workspace and source versions through authenticated public APIs. The six cases verify quantities, estimate scope, saved schedule dates, scenario contributors, and metric/imperial briefs. A supported general overview is accepted only when all requested values and units are present and each claim/citation matches the saved DTO exactly. Authentication credentials are generated for this test workspace and excluded from the artifact.

Rollback requires a verified backup and stopped writers. Downgrade to P05 head `617d83b253a9` and deploy the matching P05 revision; this drops all AIInteraction history/guards while preserving source domain records/media. Model weights remain on their separate volume. Disable `AI_ENABLED` when returning to normal core-only operation.


## P09.1 private site observation operations

Current schema head is `c19f0e74a2b1`, following P07 `258470ad9b63`; P08 added no schema. SiteTwin uses the existing PostgreSQL/media volumes and requires no extra service or model download. Keep paired backups: source/preview bytes are private files and observations/reviews/audit are database records. Normal shutdown preserves all named volumes. Photo metadata and review history stay immutable; corrections create new evidence. Current permission and stored byte hashes protect photo downloads.

Only the supported Linux Docker sandbox can decode uploads. One photo upload is admitted per API process; source/pixel/output/time/address-space caps are documented in the [SiteTwin runbook](26_SITE_OBSERVATIONS_RUNBOOK.md). A failed decoder never falls back to decoding inside the API process. Original photos can retain sensitive metadata and are not antivirus-scanned; browser previews discard source metadata. Review append pins the saved provenance and does not run an additional disk scan.

For intentional P09.1 rollback, back up database/media, stop the frontend separately and stop backend API/worker writers and use the retained image to downgrade to `258470ad9b63`, then deploy the matching older application. This removes all SiteTwin observation/review metadata and guards; prior domain data/audit and private file bytes remain. Restore a paired backup if that evidence is needed. Do not rollback to correct a manual statement. See [executed verification](25_P09_SITE_OBSERVATIONS_VERIFICATION.md) for actual checks and limitations.

## P09.2a supplied-camera registration operations

The new migration `a10e48b97c22` follows `c19f0e74a2b1` and adds immutable `site_registrations` and `site_registration_reviews`, without new services or dependencies. Use **Open site registrations** for externally supplied rectified-preview calibration, native IFC reference vertices, point projection and explicit human review. Back up PostgreSQL/media together; stop writers before intentional downgrade to `c19f0e74a2b1`, which removes registration/review metadata but retains earlier photo/IFC records, private file bytes and audit. Upgrade current migrations before restarting writers. This workflow needs no optional AI runtime. See [limits and interpretation](28_SITE_REGISTRATION_RUNBOOK.md) and [executed evidence](27_P09_REGISTRATION_VERIFICATION.md).
