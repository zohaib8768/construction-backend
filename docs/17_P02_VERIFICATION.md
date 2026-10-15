# P02 estimating verification

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: complete locally, 2026-10-14. P00/P01 were complete before starting P02; P03 has not started.

## Implemented workflow and changed files

- `apps/api/app/estimating/{models,schemas,csv_io,calculator,service,router}.py`: immutable project-owned user catalogs, bounded atomic imports, explicit cost-code mappings/reasons, Decimal calculations and separate additions, coverage, provenance, history and authorized CSV export/source download.
- `apps/api/app/core/currencies.{py,json}`, project schemas: locally pinned ISO currency validation/minor units; legacy projects remain readable for explicit correction.
- `apps/api/migrations/env.py`, `versions/5eeb2b393e86_p02_estimating.py`, `app/main.py`, `contracts/openapi.json`: four tables, immutable transaction guards/scope constraints, typed routes and current OpenAPI.
- Web estimating page, `components/{rate-import,estimate-form,estimate-results}.tsx`, `lib/estimating-types.ts`, overview link and CSS: real import -> explicit mapping -> saved BOQ/export/history, role-aware forms, incomplete/synthetic warnings and mobile table scrolling.
- `apps/api/tests/test_estimating.py`, web estimating component/browser tests, foundation browser-role regression and `fixtures/estimate-baseline.json`: shared synthetic arithmetic fixture and acceptance/security/regression checks.
- README, backlog, architecture/domain/API/cost/UX/data/security/operations docs and ADR-025–029 describe actual P02 scope. Dependencies and lockfiles are unchanged.

## Verification commands

Run from repository root:

```sh
./scripts/check.sh
```

This boots/builds the actual production Compose services; creates/uses a separate `_test` PostgreSQL database; exercises Alembic upgrade/downgrade/upgrade/drift; runs backend tests and Ruff/format; builds Next and runs ESLint/TypeScript/Vitest; runs Chromium against production web/API; imports the native IfcOpenShell dependency and checks Celery ping. Tests use the single read-only mounted repository fixtures. Browser tests create clearly labeled synthetic E2E users/projects in the application database; no fixture rates are seeded at startup.

Final `./scripts/check.sh` exited **0** (`/tmp/construction-p02-full-check-3.log`):

| Check | Observed result |
|---|---|
| Backend pytest / real PostgreSQL + Redis | 116 passed (74.35s); includes P00/P01 and 47 P02 cases |
| Alembic upgrade/downgrade/upgrade and schema drift | Passed; deployed head `5eeb2b393e86`; no new upgrade operations |
| Ruff lint / format | Passed; 53 Python files formatted |
| Next production build | Passed in Docker |
| Frontend ESLint / TypeScript | Passed |
| Vitest | 12 passed across 4 files |
| Chromium production E2E | 7 passed (1.2m), including actual CSV bytes, golden amounts/export, reimport/historical immutability, missing quote/thickness, mobile overflow and role/tenant regression |
| IfcOpenShell native import | 0.9.0 imported successfully |
| Celery worker | One node responded pong |

Additional executed checks:

- Generated sorted OpenAPI with `APP_SECRET_KEY=local-schema-generation-only-32-characters apps/api/.venv/bin/python` importing `app.main`; compared `contracts/openapi.json` with the deployed HTTP `/openapi.json`: identical. Eight paths/nine operations added, no previous paths removed/changed; only existing `ProjectInput` schema changed to advertise supported currency codes.
- Captured and inspected desktop (1440px) and mobile (390px) BOQ pages via the installed Playwright Chromium. Result: no page errors, no horizontal page overflow, displayed golden subtotal `PKR 1104000.00`. Local artifacts under `/tmp/construction-p02-visual/` are verification evidence, not seeded application data.
- Computed SHA256 over every sorted PostgreSQL row for model/snapshot/element/quantity/rate-library/rate-item/estimate/estimate-line tables and every private media file. Ran `docker compose down` without `-v`, then `docker compose up -d --wait`, and compared before/after snapshots: identical. Preserved 14 model versions, 14 snapshots, 74 elements, 56 quantities, 3 rate libraries, 6 rates, 3 estimates, 12 estimate lines and 6 media files. Evidence `/tmp/construction-p02-{before,after}.json`.
- After restart all five runtime services reported healthy; readiness returned PostgreSQL/Redis/media `ok`. App uses existing local `.env` loopback ports **3001 web / 8001 API** to coexist with unrelated services on default ports. Fresh setup defaults remain 3000/8000.
- `git diff --check` passed; reviewed the migration, module boundaries, contract compatibility and no dependency/cloud additions before commit.

## Corrections during verification

- Reusing a bound Pydantic classmethod as another model's date validator rejected valid CSV dates. A shared plain function fixes the signature; valid imports and malformed ISO dates/control characters are covered by integration tests.
- jsdom's synthetic file list did not satisfy native required-file validity. Component tests submit the form event; real Chromium tests verify actual file-picker bytes and multipart imports.
- The large-Decimal regression initially put a large building on the baseline's small plot. The fixture now declares a matching 1000m plot; product/storage assertions still use independently computed Decimal values.
- Browser waits follow the actual import/save response and returned version IDs so an already-visible old form/result cannot satisfy a new-version assertion.

## Scope and remaining limitations

- Conceptual quantities only; users review overlaps and missing assemblies. One disposition per quantity prevents duplicate mappings but does not prove semantic completeness.
- Rates are user-sourced and not externally validated; demo fixtures are invented arithmetic data. Explicit SI rate units only; no automatic rate matching, unit conversions, assembly factors, market-rate feed or FX.
- Five percentage additions independently use priced direct subtotal. No fixed allowances, compounding or jurisdiction-specific tax rules. No priced lines means unavailable subtotal; unresolved rows are never silently zero.
- ISO monetary reference is pinned (SIX List One 2026-09-17); no runtime updates. Existing rate versions retain currency rules, even if the reference changes. Unknown legacy P00 codes require explicit correction before new import.
- Sources are bounded CSV text in PostgreSQL; all private note files remain on the media volume. No cloud/Django/MinIO integration.
- Immutable estimate history is not baseline approval. No schedule/scenario/IFC import/AI behavior is implemented. No automatic approval, publication, purchasing or engineering certification.
- Hosted CI has not run; no remote is configured. P00's backup/restore procedure remains applicable, but a new P02 restore drill is not claimed here.
