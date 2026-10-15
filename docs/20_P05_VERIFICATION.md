# P05 IFC model-first verification

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: **complete locally**, 2026-10-14. P00–P04 regressions passed. P06 remains unstarted. No hosted CI result is claimed.

## Implemented workflow

Project overview → **Open IFC models** accepts a permitted plain IFC4 file with explicit name, source and classification. Private, hashed sources enter durable queued/running/completed/failed Celery jobs. Completed jobs atomically publish immutable model versions, snapshots, elements, quantities and viewer artifacts. Current write permission is checked at claim and publication; reads/downloads require current project membership. Idempotent replays return the existing job, failures expose curated diagnostics, retries allow three total attempts and interrupted leases require explicit retry.

The real local Fragments viewer converts saved native triangles to Fragments, verifies the asset hash and maps raycast EXPRESS IDs to stored element UUIDs. Element properties, original units, placement, authored quantities, missingness and geometry evidence remain inspectable through an accessible list. Every imported quantity receives an explicit rate, unpriced or excluded disposition before saving a model-assisted estimate against a user-supplied immutable rate library. Gross/net/geometry scopes are separate and may overlap. Source demonstration classification propagates to estimates without mislabeling user rates.

## Modules and artifacts

- `apps/api/app/models/ifc_{models,schemas,storage,service,router,tasks,parser,sandbox}.py`: private imports, durable jobs, isolated extraction, typed reads and authorized artifacts. Existing design, quantities and estimating modules retain their calculation/persistence boundaries.
- Alembic revision `617d83b253a9`, following `94d875ec2c14`: job lifecycle, immutable source/model scope, external GUID and SI-unit extensions. Populated downgrade removes IFC roots/dependent estimates while preserving concepts, rates, audit and private source files.
- IFC project page, upload/job/viewer/evidence/estimate components and Fragments adapter. Pinned `@thatopen/fragments` 3.4.8, peer `web-ifc` 0.0.77 and Three.js 0.186.1; matching worker and third-party notices are copied locally during build. No CDN or browser IFC parsing.
- `fixtures/ifc/`: two unmodified buildingSMART IFC4 files with CC BY 4.0 license, attribution, pinned commit and hashes. Architecture/domain/API/calculation/UX/quality/data/security/operations docs and ADR-040–046 document the actual implementation.

## Executed verification

| Check | Result |
| --- | --- |
| Backend integration/reference/security tests | **236 passed**, including 50 IFC/sandbox cases and P00–P04 regressions |
| Frontend component/adapter tests | **34 passed**, including genuine Fragments binary roundtrip and upload recovery |
| Chromium production workflows | **14 passed**, including both real IFC fixtures |
| Ruff check / format | Passed; 84 Python files formatted |
| ESLint / TypeScript / Next.js production builds | Passed in Docker; final host lint/types also passed |
| Alembic upgrade/downgrade/up/check | Passed, including populated IFC rollback; no schema drift |
| Production OpenAPI | Exact match to the stored 49-path contract |
| Native dependency / Celery | IfcOpenShell 0.9.0; worker ping and periodic durable scanner passed |
| API/web readiness | PostgreSQL, Redis, media and web passed |
| Desktop/mobile inspection | Actual mesh, selection highlight and quantity evidence; no page errors or horizontal overflow |
| Normal Compose restart | Hashes of 18 persisted table groups and 15 private files unchanged; all services healthy |

The inch-unit column verifies SI placement and separately labeled approximate geometry volume `0.125852652 m3`; authored net volume stays unavailable. Architecture imports 13 physical elements, 11 meshes, two explicit geometry failures and 91 quantity slots (37 available, 54 unavailable). Browser tests verify genuine Celery processing, actual Fragments raycasting, original-source byte hashes, missing-geometry selection, authored-QTO estimating/BOQ export, unchanged model evidence and foreign-project denial. Backend cases cover concurrent capacity enforcement, replay/retry, crash leases, permission revocation, tamper/symlink checks, database immutability/scope/cascade and sandbox filesystem/network/process denials. Project deletion retains private files under the existing retention policy while scoped downloads become unavailable.

Commands executed from repository root:

```sh
./scripts/check.sh
docker compose run --build --rm web-check
docker compose run --build --rm e2e
docker compose exec -T api python -c 'import ifcopenshell; print(ifcopenshell.version)'
docker compose exec -T worker celery -A app.worker.celery_app inspect ping --timeout 5
docker compose down
docker compose up -d --wait
```

The first focused runs found doubled Alembic constraint names and bundled trigger SQL incompatible with asyncpg; both were corrected. The next run passed 47 checks and exposed two test assumptions: private-file retention and warning capitalization. Those assertions were corrected, and the complete backend suite passed. Parallel Docker build/test activity initially caused frontend worker startup timeouts; bounding Vitest to two workers resolved them. The first full run stopped at two browser failures because Docker's internal HTTP hostname lacked Web Crypto and upload UUID preparation was outside error recovery. The upload now has cryptographic UUID fallback and full error recovery. Chromium uses trusted `http://localhost:3000` with a verified Docker hostname mapping. Final frontend and all browser checks passed after these changes; the unchanged backend suite was not redundantly repeated. Host production build was restricted by the environment's local-port policy; Docker production builds passed.

Local verification artifacts are under `/tmp/construction-p05-*`: backend/full-run logs, final frontend/browser logs, deployed OpenAPI, desktop/mobile screenshots and before/after persistence hashes. These are local diagnostics, not committed commercial data or hosted CI evidence.

## Supported bounds and limitations

Only plain IFC4 STEP is supported, within the smaller of configured upload size and 10 MiB. ZIP/XML, IFC2x3/IFC4x3, remote resources and geometry editing are unsupported. At most 20 queued/running imports exist per project; serialized upload/retry capacity checks return 429 while identical idempotent replays return existing work. Parser bounds are 50,000 entities, 200 physical elements/1,400 quantity slots, 250,000 vertices/500,000 triangles and 32 MiB output.

Seven slots per element distinguish authored net/gross volume/area/length, observed count and qualified geometry-derived volume. Missing, conflicting and ambiguous measurements stay null. Approximate volume is limited to closed oriented wall/slab/column/beam meshes and is never treated as authored net/gross quantity or engineering certification. Source IFC coordinates and units remain evidence; viewer geometry uses a common-origin SI Y-up transform.

Parsing fails closed unless Linux x86_64/aarch64 supports Landlock ABI ≥3 and libseccomp2. The restricted child enforces CPU 90 s/wall 120 s, 2 GiB address space, 32 MiB output/file, 64 file descriptors and no core dumps; the worker container is bounded to 1 GiB. Antivirus is unavailable and explicitly `scan_status:not_scanned`. Sources and viewer files remain private on the persistent local media volume. No cloud storage, IFC editing, IFC scheduling/scenario baselines, AI, automatic approval or professional certification is implemented. P06 requires a subsequent instruction.
