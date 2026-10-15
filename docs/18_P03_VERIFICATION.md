# P03 scheduling verification

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: complete locally, 2026-10-14. P00–P02 were complete before P03. P04 has not started.

## Implemented workflow and changed files

- `apps/api/app/scheduling/{models,schemas,csv_io,calculator,service,router}.py`: atomic activity/dependency CSV imports, immutable calendars, FS0 CPM, explicit quantity/productivity duration mapping, local working dates, null missingness, source/history and typed project-scoped API.
- `apps/api/migrations/versions/27246522f33f_p03_scheduling.py`, migration environment, main and `contracts/openapi.json`: six tables, immutable creation-transaction guards, same-project/graph/snapshot constraints and current contract. Ten paths / eleven operations added; previous paths and schema definitions unchanged.
- Web schedule page, `components/{schedule-import,calendar-form,schedule-form,schedule-results}.tsx`, `lib/scheduling-types.ts`, overview link and CSS: import -> reviewed calendar -> explicit mapping/start -> saved CPM table/Gantt/evidence/history, role-aware forms, pagination and missing/synthetic warnings.
- API scheduling tests, web scheduling component/browser tests, foundation browser-role regression and `fixtures/schedule-baseline.json`: shared synthetic benchmarks and security/immutability/regression gates.
- README/backlog and architecture/domain/API/calculation/UX/quality/data/security/operations docs; ADR-030–034. No dependencies, lockfiles, cloud services or new environment variables.

## Verification commands

From repository root:

```sh
./scripts/check.sh
```

The script builds/boots the production Docker Compose app, runs reversible Alembic migrations/schema drift and API tests against a separate `_test` PostgreSQL database/Redis, Ruff, Next production build, ESLint/TypeScript/Vitest, real Chromium against web/API and native IfcOpenShell/Celery checks. Browser tests create clearly named synthetic accounts/projects; fixtures never seed startup business data.

Final `./scripts/check.sh` exited **0** (`/tmp/construction-p03-full-check-2.log`):

| Check | Observed result |
|---|---|
| Backend pytest / real PostgreSQL + Redis | 158 passed (65.12s); includes 42 P03 and all P00–P02 cases |
| Alembic upgrade/downgrade/upgrade and drift | Passed; head `27246522f33f`; no new upgrade operations |
| Ruff lint / format | Passed; 62 Python files formatted |
| Next production build | Passed in Docker |
| ESLint / TypeScript | Passed |
| Vitest | 17 passed across 5 files |
| Chromium production E2E | 10 passed (36.8s), including actual CSVs, 10d/11d Gantt/history, cycle/missingness, concept/productivity mapping and role/mobile/tenant regression |
| IfcOpenShell / Celery | Native 0.9.0 import passed; one worker responded pong |

Additional executed checks:

- Final deployed `/openapi.json` compared byte-for-byte with sorted `contracts/openapi.json`; identical. Previous operation paths and schema definitions are unchanged. Migration head `27246522f33f`.
- Playwright screenshots inspected at desktop1440px and mobile390px using a synthetic quantity/productivity-mapped run: duration10 working days, critical A-B-D, finish2026-10-29; no page errors or horizontal page overflow. Artifacts `/tmp/construction-p03-visual/`.
- Computed SHA256 over every sorted row in concept, quantity, rate, estimate and all six scheduling tables, plus every private media file. `docker compose down` (without `-v`) then `docker compose up -d --wait`; before/after snapshots compare identical. Preserved 7 activity versions, 28 activities, 28 dependencies, 5 calendars, 7 schedule runs, 28 schedule lines, 26 model versions/snapshots, 132 elements, 104 quantities, 9 rate libraries, 18 rates, 9 estimates, 36 estimate lines and 8 private files. Evidence `/tmp/construction-p03-{before,after}.json`.
- All five runtime services healthy after restart. Readiness reports PostgreSQL/Redis/media `ok`. Existing local `.env` uses **web3001 / API8001**, leaving unrelated default-port services intact; fresh setup defaults remain3000/8000.
- `git diff --check` passed. Source review confirms scheduling reads design/quantities without importing estimating or changing earlier records; no dependency or cloud integration additions.

## Corrections during verification

- An immutability test accessed an ORM attribute after transaction rollback, which expires it. Capture its UUID before rollback; database protections remain tested.
- One component fixture omitted its required calendar snapshot. Supply the actual response shape; the product continues to require frozen calendar evidence.
- Review found that zero-duration dependencies could make readback line order differ from the calculation hash order. Canonical activity-key ordering now applies at both points; a regression independently recomputes the stored result hash for a reverse-key zero-duration graph.
- A Chromium cycle assertion matched both the form error and Next route announcer. Scope the alert to its import form; the API correctly rejected the cycle.
- Distinct `ScheduleLineRead` schema preserves the previous estimating schema names/references.

## Workflow and limits

Open **Project overview → Open schedule**. Download both blank templates, supply activities and FS0 dependencies with explicit source/classification, import, then review/save the project workweek/hours/timezone and holiday list as a calendar version. Choose graph/calendar/optional saved concept. Enter a start date and explicitly map each needed missing duration to a selected quantity with daily productivity and scope reason, or leave it unavailable. Confirm review and save a run. Inspect duration/date/float/dependency table, Gantt, duration evidence and provenance; select earlier history to verify immutability. Reimport/create versions to correct inputs.

- FS zero lag, integer workdays, one working-week calendar; no resources, crew scaling, non-FS links, lags, subday work, lead-time inference or P04 overrides/scenarios.
- Bounded 1 MiB per CSV / 500 activities / 2000 edges; start1900–2100 and horizon10000 working days; max366 explicit holidays. These are resource limits, not planning advice. Synchronous201, no scheduling Celery job.
- Fixed durations are explicit CSV integers; blank is unavailable,0 a milestone. Quantity durations require identical SI units and positive exact decimal daily productivity; no implicit rate/conversion. Reused quantities warn for overlap review.
- Any missing duration suppresses the whole graph's dates/CPM float/critical flags; resolved duration evidence remains visible. No fabricated project finish.
- Positive tasks display their last occupied workday; milestones occur at their working-day offset and may put a terminal milestone on the following workday. Hours/timezone are retained but do not rescale daily durations or perform hourly/DST calculations.
- Multiple critical branches are represented by activities and actual critical links. Gantt uses earliest-start working-day offsets. No schedule CSV/report export; original sources download as exact text.
- Local Docker only, PostgreSQL and media named volumes retained; no cloud/Django/MinIO. Human review required; no certification, resource feasibility or completion guarantee. Hosted CI has not been run from this local session.
