# P04 scenario lab verification

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: **complete locally**, 2026-10-14. P00–P03 were complete before P04. P05 remains unstarted.

## Implemented scope under verification

- Immutable coherent baseline capture with full concept/estimate/schedule/library/graph/calendar/context/settings evidence.
- Typed, bounded original-unit dimension changes, exact price overrides and integer activity duration overrides; deterministic readonly recomputation and exact/null-aware signed comparisons.
- Immutable scenario persistence, project authorization/CSRF, transactional audit and migration guards.
- Role-aware scenario lab with evidence/history and authorized self-contained escaped HTML/full JSON review exports.
- No source mutation, approval/apply behavior, cloud integration, new service, dependency or later-phase IFC/assistant behavior.

## Implemented files

- `apps/api/app/scenarios/{models,schemas,calculator,service,router}.py`: baseline capture, typed supported changes, deterministic comparison, immutable persistence and scoped API.
- `apps/api/app/reports/{renderer,router}.py`: pinned escaped HTML/JSON stored-evidence downloads.
- Alembic revision `94d875ec2c14` after `27246522f33f`, main version0.5.0 and generated OpenAPI: two immutable roots and source/project guards.
- Scenario web page/components/types and project overview link; synthetic API/component/browser tests and architecture/domain/API/calculation/UX/quality/data/security/operations documentation with ADR-035–039.

## Executed verification

From repository root:

```sh
./scripts/check.sh
```

Final `./scripts/check.sh` exited **0** (`/tmp/construction-p04-full-check.log`):

| Check | Observed result |
|---|---|
| Backend pytest / real PostgreSQL + Redis | 186 passed (62.56s), including 28 P04 and all P00–P03 cases |
| Alembic upgrade/downgrade/upgrade and drift | Passed; head `94d875ec2c14`; no new upgrade operations |
| Ruff lint / format | Passed; 73 Python files formatted |
| Next production Docker build | Passed |
| ESLint / TypeScript | Passed |
| Vitest | 25 passed across 6 files, including 8 P04 cases |
| Chromium production E2E | 12 passed (45.1s), including exact width/cost/productivity comparison, frozen readback, HTML/JSON downloads, missingness, role/tenant/mobile and previous phase regression |
| IfcOpenShell / Celery | Native 0.9.0 import passed; one worker responded pong |

Additional executed checks:

- Focused P04 API rerun: 28 passed (45.46s), `/tmp/construction-p04-api-2.log`. Includes rate/duration/combined/no-change arithmetic, precision beyond 28 digits, feet/storey correspondence, zero/missing percentages, engine/hash conflicts, historical rules, strict unsupported/reference validation, audit, concurrent ordinals, database immutability/cascade and current permissions/revocation.
- Deployed `/openapi.json` matched sorted `contracts/openapi.json` byte-for-byte. All 35 prior paths and prior schema definitions are unchanged; P04 adds five path forms and seven operations.
- Independent backend/migration/security/numerical review completed with no unresolved defect. Nested change/result serialization smoke verified stable hashes, explicit-null rejection and preserved missing values. No dependencies, lockfiles, environment variables, new services or cloud integrations were added.
- Production Playwright screenshots inspected at desktop1440px and mobile390px. The synthetic width12 comparison retains baseline11/proposed12 workdays, delta1 and9.0909%; browser tests verify cost delta220800.00 and GFA192. No page errors or page overflow. Wide evidence tables scroll within their container on mobile. Artifacts: `/tmp/construction-p04-visual/`.
- SHA256 snapshots of every sorted row in all concept/quantity/rate/estimate/schedule/baseline/scenario tables and every private media file matched after `docker compose down` **without `-v`**, followed by `docker compose up -d --wait`. Preserved 2 baselines, 2 scenarios, 34 model versions/snapshots, 171 elements, 136 quantities, 14 rate libraries, 28 rates, 14 estimates, 56 estimate lines, 13 activity graphs, 52 activities/dependencies, 10 calendars, 13 schedule runs, 52 schedule lines and 9 private files. Evidence: `/tmp/construction-p04-{before,after}.json`.
- Runtime services healthy after restart; API readiness verifies PostgreSQL/Redis/media. Existing local ports are web3001/API8001; fresh defaults remain3000/8000. `git diff --check` passed. Hosted CI has not been executed in this local session.

## Corrections during verification

- The first focused run exposed absent dimension patch fields serialized as explicit nulls, causing strict validation to reject saved results. A patch-specific serializer now omits only absent patch values; semantic unavailable quantities/costs/dates retain null. Flushed saved results validate before audit/commit, so a response-shape error cannot commit an invalid run. Explicit-null input regression cases still return422.
- Concurrent test requests now all settle before assertions, preventing a failed request from surviving into the next test's database cleanup. The corrected focused and full suites passed.
- Numerical review removed ambient Decimal precision from absolute-delta contributor ranking. The precision regression uses more than28 significant digits and independently checks exact subtraction.
- Browser report assertions were aligned with the documented full JSON envelope; downloads preserve complete scenario evidence and hashes.

## Workflow and limits

Open Project overview → **Open scenarios**. Save the prerequisite coherent concept, estimate and schedule first, then capture a baseline. Select it, enter supported changes with reasons, confirm conceptual scope and save the comparison. Inspect quantity/cost/schedule deltas and frozen evidence; download HTML or JSON. Empty changes explicitly benchmark the unchanged baseline. Missing coverage remains unavailable/needs-review; zero baseline percentages are not applicable.

Only original-unit rectangular concept dimensions, frozen-library prices and frozen-graph integer durations are supported. Maximum20 unique targets, one combined concept patch; no slab introduction/removal, plot/template/unit change, material substitution, dependency/calendar/productivity edits, IFC geometry, resource levelling, AI explanations or approvals. Duration overrides supersede mapped productivity for that activity with evidence. Fixed schedules remain fixed after dimension changes unless overridden. Engine/hash drift or missing pinned report renderer fails409. Every saved baseline/run remains immutable and source IDs in cost/schedule results identify baseline correspondence; proposed geometry/quantity IDs are null.

All runtime remains local Docker Compose with persistent PostgreSQL/media named volumes; no cloud storage or external publishing. Human review is required. Hosted CI results must be reported separately from local execution.
