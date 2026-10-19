# Backend post-split regression

Backend entry point: `./scripts/check.sh`, using the temporary Compose override described below. Frontend checks ran independently in its own repository.

## Executed checks and limits

Local verification on 2026-10-15 used temporary PostgreSQL, Redis and media volumes. The private environments and all pre-existing data volumes were preserved. AI was disabled for runtime tests; no provider call, model download or browser download occurred. Suites ran sequentially, browser/component tests used one worker, and temporary API/frontend processes were each limited to one CPU and 768 MiB.

| Check | Result |
| --- | --- |
| Full backend suite | 796 passed in 202.61s |
| Standalone backend tooling | 124 passed in 17.12s |
| Backend Ruff and formatting | Passed; 138 application/migration/test/seed files and nine tooling files |
| Alembic | Test database upgrade → base → head and schema drift passed; runtime drift passed |
| Native IFC and worker | IfcOpenShell 0.9.0 loaded; Celery ping passed |
| Frontend ESLint and TypeScript | Passed |
| Frontend component tests | 161 passed across 13 files in 19.04s |
| Frontend production Docker build | Passed |
| Browser acceptance | 20 passed, one optional live-AI case skipped, 2.2 minutes |
| Compose release gate | Eight-service configuration passed, including dormant AI/test profiles |
| Runtime release gates | Backend six requests; frontend/backend ten requests, zero gate mutations |
| API compatibility | Both local OpenAPI copies byte-identical; served contract gate passed |
| Frozen backend environment | Offline audit of 62 packages; no changes required |

The browser run exercised accounts, project CRUD, organization isolation, viewer write denial, concept history, BOQ imports/exports, schedule calculations, scenarios/reports, actual Celery IFC import and Fragments selection, revision review, private photo evidence, supplied-camera registration, pose preview and corner suggestions. It used the unmodified repository E2E files/fixtures copied into a temporary directory with the pinned Playwright 1.64.0 runner. An external temporary config selected existing host Chromium 153.0.8010.12 and kept the repository's assertions, timeouts, one-worker setting and software WebGL flags. This is genuine local browser execution, but not verification with Playwright's default Chromium revision 1248 or its Linux browser image. No retry or test-threshold adjustment was needed. Existing duplicate React-key warnings in component fixtures remain nonfatal.

The initial canonical backend rebuild stalled during Debian package download and was cancelled. To avoid repeating downloads, a temporary Compose build override derived from the existing backend image and copied the current checkout. Before reuse, all 195 application, migration, test, script, contract and fixture files compared byte-identically with that image; the frozen dependency audit also passed. The complete backend `scripts/check.sh` then passed with this override, temporary volume names and AI disabled. This verifies current source/tests against the existing locked environment; it does not claim a fresh canonical backend dependency rebuild passed during this run. The canonical frontend Docker build did pass.

GitHub Actions results remain unverified: read-only `gh run list` returned HTTP 404 for both repositories with the existing CLI login. No account was changed and no hosted workflow was triggered. SSH independently confirmed both published `main` heads: backend `988443fd4971cdf823b6be0e076a167dc53bd47c`, frontend `129c24b12727cd8576a98b3d269dfee57ad87673`. Publication does not establish CI success.

Full P09.2 automatic visual correspondence and independent real-site registration evaluation remain incomplete. Synthetic photo/IFC workflows establish supported behavior, not real-site accuracy. P09.3 predictive research and P09.4 advanced IFC editing remain unstarted. Optional genuine-provider evaluations retain their earlier documented results and were not rerun.

## Cleanup

All Construction verification containers and networks were stopped/removed. The three temporary data volumes, two temporary test/check images and 20 new build-cache records were removed. All 56 pre-existing cache records were retained; three new records shared with retained runtime images remain. Verified runtime images remain available. Existing PostgreSQL/media/Redis/Ollama volumes, private configuration, legacy history, installed host browsers and unrelated containers were preserved. Temporary browser source copies, runner packages, reports and helper logs were removed after recording these results.
