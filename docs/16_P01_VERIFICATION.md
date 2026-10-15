# P01 — rectangular concept workflow

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: complete locally, 2026-10-14. P02 remains unstarted.

## Implemented slice

- Required plot/building dimensions in metres or feet, strict 1–8 storeys and an optional explicitly entered slab thickness.
- Server-generated canonical SI elements: plot, building aggregate, per-storey massing and optional slabs. Three.js consumes those element dimensions and centers; it does not calculate quantities.
- Exact footprint, gross floor area, gross envelope wall area and conditional slab volume. Every result carries units, availability, formula, inputs, warnings and element/quantity references.
- Immutable PostgreSQL model versions, design snapshots, elements and quantities with parent lineage, original units, semantic hash, engine version and transactional audit.
- Project-scoped preview, creation, paginated history and version detail endpoints with current memberships, CSRF/Origin enforcement and role-specific UI.
- Accessible dimensions/provenance remain available when WebGL2 fails. Orbit/zoom/pan, fit/reset, responsive layout and GPU resource cleanup are included.

## Acceptance examples

The single repository reference is `fixtures/concept-baseline.json`, mounted read-only into test containers. No fixture is seeded into production APIs.

| Metric | W=10 m, D=8 m, N=2, H=3 m, T=0.2 m | W=12 m, other inputs unchanged |
|---|---|---|
| Footprint | 80 m² | 96 m² |
| Gross floor area | 160 m² | 192 m² |
| Gross envelope wall area | 216 m² | 240 m² |
| Slab volume | 32 m³ | 38.4 m³ |

Missing thickness produces a null/unavailable slab volume and no slab elements. Equivalent normalized metres/feet inputs produce identical semantic content hashes while preserving the original units in saved input. Hash verification reconstructs canonical JSON from persisted rows, excluding database IDs.

## Verification commands and results

The main command is `./scripts/check.sh`, which builds production images, boots healthy services, tests the isolated PostgreSQL database, checks Ruff/schema drift, runs frontend lint/typecheck/component tests and Chromium browser workflows, then imports IfcOpenShell and pings Celery.

`./scripts/check.sh` completed with exit code 0 on the final sources. Executed checks:

- `docker compose run --rm test`: 69 backend tests passed (P00 27, P01 42), including reference fixtures, unit invariance, exact large-decimal persistence, invalid inputs, optional thickness, audit, cross-tenant/project IDs, all four project roles, immutability triggers, whole-project deletion and concurrent ordinal allocation.
- Test migrations upgraded to head, downgraded to base, upgraded again and passed Alembic drift detection in the isolated `_test` database.
- `npm run lint && npm run typecheck && npm test`: ESLint, TypeScript and 8 component/API/Three geometry tests passed.
- `docker compose up --build -d --wait`: optimized Next production build and PostgreSQL/API/web/Redis/worker health passed; P01 revision `0ad8595b4fb1` is applied.
- `docker compose exec -T api alembic check`: no new upgrade operations detected.
- Production `/health/ready`: PostgreSQL, Redis and media all `ok`.
- Chromium: 5 browser workflows passed (12.7 s), covering actual canvas/hash/element identity, preview/save/revision/parent lineage, historical quantities, reload, missing thickness, invalid dimensions, viewer writes and cross-organization routes. Mobile resize at 390 px has no horizontal overflow.
- Ruff passed; all 43 Python files formatted. Frontend ESLint/TypeScript/component checks passed in Docker. Production Next build passed.
- Native IfcOpenShell import: 0.9.0. Celery worker returned `pong`.
- Desktop/mobile screenshot inspection: one real rendered canvas, no page errors, no horizontal overflow after the correction. The conceptual notice, dimensions and quantities remain readable.
- `docker compose down` (without `-v`) followed by `docker compose up -d --wait`: all services healthy. Counts and full row hashes matched before/after for 9 model versions, 9 snapshots, 48 elements, 36 quantities; all 5 private media files also matched. These records are from explicitly named browser-test accounts; no production fixture seed exists.
- Sorted `contracts/openapi.json` exactly matches the restarted API's OpenAPI output. Existing P00 endpoint contracts are unchanged; four P01 paths were added.
- `git diff --check` passed.

## Resolved issues

Reviewed Alembic's generated migration and replaced duplicate auto-generated names for the two project-based unique constraints with explicit distinct names before application. Added reversible immutability triggers to the same revision.

The first frontend test run failed to load the shared fixture because Vitest/jsdom rewrites `import.meta.url` to a browser URL. Use a filesystem path resolved from the test working directory; host and Docker tests now consume the same authoritative fixture and pass. No business calculation fallback was introduced.

Desktop/mobile visual inspection found horizontal overflow after resizing the canvas: its previous intrinsic width prevented a single-column grid track from shrinking. Set a zero-minimum grid track/panel width and add a real mobile resize regression assertion. Also replace the stale P00 phase label in the app header with the product-facing local workspace status.

The first Chromium run passed the canonical canvas/revision flow and all foundation workflows, but its invalid-input assertion matched both the application error and Next's route announcer. Scope that assertion to the concept form's alert. The response correctly rejected the invalid geometry; the corrected assertion passes in final verification. Separate Docker dependency/browser layers now cache browser installation across source changes.

## Changed files

- API: `app/design/{schemas,generator,models,service,router}.py`, `app/quantities/{schemas,calculator,models}.py`, module initializers, `app/models/models.py`, `app/main.py`, Alembic metadata imports and `0ad8595b4fb1_p01_concept_design.py`.
- Web: project concept page, overview entry and workspace header, concept form/viewer/workspace, canonical geometry adapter/types, CSS, pinned Three type definitions and lockfile.
- Tests: API concept suite, frontend concept suite, Chromium concept workflows and expanded viewer/tenant isolation coverage in foundation E2E.
- Infrastructure/contracts/docs: test-service fixture mounts in Compose, cached dependency/browser stages in the web Dockerfile, regenerated `contracts/openapi.json`, README, architecture/API/ADR/operations documentation, backlog status and this record.

## Limits

Rectangular conceptual massing only. No engineering adequacy, code assessment, openings/net wall areas, roof quantities, structural members, reinforcement, foundations, partitions, MEP, costs, schedules, scenario approvals, AI, IFC import/export or cloud integration. Project deletion still deletes concept rows; immutability protects individual versions within a retained project. Each save creates a new version, including repeated identical inputs; request idempotency is not implemented. WebGL2 availability depends on the browser; numerical/provenance views remain usable without it.

Hosted CI is unverified until pushed to a remote repository; the same pipeline runs locally in Docker. Browser tests create clearly named E2E data in the local app database; backend tests are isolated. Current local ports are web 3001/API 8001 because unrelated apps occupy the default ports.
