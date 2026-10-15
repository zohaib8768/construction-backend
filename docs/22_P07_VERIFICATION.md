# P07 IFC revision comparison and review verification

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: **complete locally**, 2026-10-15. P00–P06 regression remains verified; P08 remains unstarted. Final scope and quantity-display changes passed their applicable reruns. No hosted CI result is claimed.

## Implemented scope

- Explicit ordered comparison of two immutable IFC versions in the current project.
- Exact valid unique GUID correspondence, with original collisions, missing or invalid identities and unmatched cases preserved.
- Retained occurrence attributes, scalar properties and normalized quantity differences with exact values, missingness and source provenance.
- Candidate downstream impacts requiring explicit recalculation and review, without automatic price or schedule calculations.
- Append-only human review, restricted review roles, explicit approval blockers, optimistic concurrency and neutral comments that preserve the prior decision.
- Reproducible comparison-only or selected-review-chain HTML/JSON attachments rendered from stored evidence.

## Implemented files and bounds

- `apps/api/app/models/revision_{schemas,models,diff,service,router}.py` provides frozen comparison contracts, pure supported-field matching and scoped persistence.
- `apps/api/app/reports/revision_{schemas,models,service,router,renderer,export}.py` provides append-only review, verified chains and stable report attachments.
- Alembic `258470ad9b63`, after `76ac6215b094`, adds `ifc_comparisons` and `ifc_comparison_reviews`, actor/source/chain guards, immutability and project cascade.
- Comparison engine `ifc-revision-diff/1.0.0` and report renderer `ifc-revision-report/1.0.0` pin stored interpretation. Each source supports at most 200 elements, 100 scalar properties per element and 1400 quantity slots. Results support at most 400 entries, 2000 field changes per entry and 16 MiB of canonical frozen JSON; oversized saves return 422 atomically.
- Reviews allow 500 appends per comparison and comments of at most 2000 characters. Stale expected-latest pointers or unresolved approval return 409; exhausted append capacity returns 429. Only reviewer, manager and admin roles may append.
- Approval blockers are exactly ambiguous or unmatched entries, including duplicate GUID, property or quantity identities, and unnamed scalar properties. Missing quantities and retained unsupported/truncated scope remain visible. Approval applies only to retained supported evidence.
- Report JSON `report_hash` covers canonical JSON excluding itself. `X-Report-SHA256` covers actual attachment bytes. Omitted review selection excludes the latest pointer and all reviews; an explicit review freezes the chain through that record.

## Executed local checks — 2026-10-15

| Check | Executed outcome |
|---|---|
| Full Docker backend suite | **484 passed** in 119.74 seconds, including prior-phase regression and test-database migrations up/down/up plus schema drift check |
| Final Docker frontend components | **73 passed** in 7.87 seconds, including 16 revision component cases |
| Frontend ESLint and TypeScript | Passed |
| Next.js production build | Passed |
| Host Ruff lint and format | Passed for 109 Python files |
| Generated OpenAPI compatibility | All 54 prior paths and all prior schemas unchanged; 59 paths total |
| Final P07 backend subset | **68 passed** in 43.49 seconds after the retained-scope wording adjustment |
| Deployed API Ruff and Alembic | Lint/format passed for 109 files; no schema drift |
| Native IFC and worker | IfcOpenShell 0.9.0 import verified; Celery returned pong; core services healthy |
| Deployed OpenAPI | Exactly matched the committed 59-path contract |
| Standard Chromium suite | **16 passed**, one optional P06 live-AI case skipped, in 1.6 minutes |
| Final P07 Chromium rerun | **1 passed** in 14.3 seconds, 20.9 seconds overall; reruns an existing standard-suite case rather than increasing unique count |
| Local restart persistence | Eight authorized GET responses and all 34 private media files present at check time retained exact byte hashes; two reviews and selected report cutoffs unchanged |

Checks ran as sequential stages to limit local Docker resource contention, rather than one monolithic `scripts/check.sh` invocation. Executed commands from the repository root:

```sh
COMPOSE_PARALLEL_LIMIT=1 docker compose build api worker migrate test
./scripts/init-test-db.sh
docker compose run --no-deps --rm -T test
docker compose run --no-deps --rm -T test pytest -q tests/test_revision_diff.py tests/test_revisions.py
COMPOSE_PARALLEL_LIMIT=1 docker compose build web web-check
docker compose run --no-deps --rm -T web-check
docker compose run --no-deps --rm -T e2e
docker compose run --no-deps --rm -T e2e npm run test:e2e -- revisions.spec.ts
apps/api/.venv/bin/ruff check apps/api
apps/api/.venv/bin/ruff format --check apps/api
```

The first targeted P07 database run had 50 passes and two test-hook failures: review tests still patched the earlier authorization entry point after reviews moved to the shared authorization helper. The hooks were corrected, and the full backend suite then passed. The first Node base-image metadata pull timed out at Docker Hub; retrying unchanged succeeded. These resolved attempts are recorded separately from the successful final runs.

The final scope wording excludes only short element display names. Retained original names and scalar-property literals can still be truncated or normalized by import; they remain compared with source warnings. The targeted P07 rerun after this adjustment passed. The final UI change shows quantity kind, unit, status, method and source UUID beside retained values, with an explicit unsupported-property-unit caption. The final Docker frontend build, lint, typecheck and all 73 component tests passed; the P07 browser rerun verified these fields after the change.

## Browser and restart evidence

The real P07 browser workflow imported two IFC sources, created a comparison, approved it and appended a later neutral comment. Comparison-only and selected-review HTML/JSON reports reproduced the same bytes; source versions remained immutable. Foreign-tenant access was denied. Desktop/mobile screenshots were inspected. The final expanded field table had no horizontal document overflow or page errors. Explicit browser assertions verified available net volume in `m3` and unavailable net area in `m2`, with adjacent context. The standard suite retained the optional live-AI skip; P07 introduced no new genuine inference run, and prior P06 live-model evidence remains in its own verification report.

A complete Compose shutdown with the `ai` profile omitted `-v`, followed by startup and health checks. Eight authorized GET responses and SHA256 for all 34 private media files present at check time matched before/after restart. This snapshot preceded the last display-only UI change and the additional data created by its browser rerun. The two stored reviews, current decision, selected cutoff and report bytes remained unchanged. PostgreSQL, media and model-weight volumes survived. `ollama ps` showed no loaded model, preserving CPU capacity for deterministic verification.

## Verification coverage

The executed backend, component and browser suites covered source immutability and deterministic comparison identity; added, removed, changed, unchanged, unmatched and ambiguous occurrences; invalid/missing GUIDs and original collisions; duplicate or unnamed property identities; absent versus null values; unavailable quantities; unit/method changes and retained truncation warnings. Quantity comparison preserves exact saved decimal strings; candidate impacts remain recalculation notices.

Project isolation, CSRF/Origin, review-role restrictions, explicit approval blockers, stale expected-latest pointers, neutral-comment decision preservation, immutable database guards, audit and authorized project cascade were tested. Migration upgrade/downgrade/upgrade and drift checks passed. Report checks proved byte-stable comparison-only and selected-chain output after later appends, escaped untrusted text, scoped source/review references and pinned renderer behavior. Exporting performs no recalculation or apply operation.

## Workflow

Choose **Open IFC revisions** from the project overview or **Compare IFC revisions** from an IFC version to preselect only the before source. Explicitly select two distinct imports, enter a comparison name and save. Inspect frozen source hashes, full import warnings, server category counts, presence-aware field changes, quantity evidence, source pointers and per-element IFC links. Quantity rows show kind, unit, status, method and source UUID beside values; scalar-property units remain explicitly unsupported. Source selectors have no implicit default.

All project roles can read and download; editors can create comparisons, while reviewers, managers and admins can append reviews. Approval stays disabled for ambiguous/unmatched entries and until explicit confirmation. A stale review pointer requires **Refresh review chain**, preserves comment text, clears approval confirmation and performs no automatic retry. History pages are chronological and preserve selection. Comparison-only downloads omit review selection; selected-review downloads freeze the chain through that exact record.

## Limits

Pairing does not guess semantic or geometric correspondence. The property diff covers retained supported occurrence data; it cannot prove equality of original IFC files, full meshes, placements, relationships or unsupported attributes. Missing or truncated evidence remains visible. Retained original names and scalar-property literals are compared even when import truncated or normalized them; only their unretained source portions are outside scope. Geometry-derived quantity differences retain their approximation warning. A false `recalculation_required` flag means only that no supported retained-field differences were detected. It does not rule out geometry, placement or material changes outside scope or authorize reuse of estimates or schedules. Comparison and review do not change source models or produce new estimates, schedules, scenarios or engineering certification. P08 and cloud integrations remain outside this phase.
