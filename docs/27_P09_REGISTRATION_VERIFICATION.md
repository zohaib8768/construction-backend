# P09.2a supplied-camera registration verification

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: **P09.2a complete locally, 2026-10-15.** This is the user-selected supplied-calibration/registration workflow first. Full P09.2 visual detection, pose fitting and real-world evaluation remain pending permissioned labelled pairs.

## Scope

Validate supplied rectified-pinhole camera parameters, resolve reference vertices from real saved IFC models, compute deterministic projections/pixel residuals, freeze source hashes and retain append-only human review. Source photos use existing private previews. No inference, pose fitting, automatic progress, IFC edits or new dependencies/services. Real-world accuracy remains unmeasured without permissioned labelled real pairs.

## Fixture boundary

The original CC0-1.0 `fixtures/site-registrations/analytic-column.json` has SHA256 `203233c704556ec2be6e94a4cec25f2cda6cd9aa36b592b7c9c0965056cb5235`. Its corner coordinates independently use native inch placements/dimensions times 0.0254m/inch; invented camera parameters generate explicit analytic pixel expectations. The existing checkerboard is only a 96×64 pixel canvas and depicts no IFC column/site. The original buildingSMART IFC retains its CC-BY-4.0 attribution. This evidence tests arithmetic, geometry provenance and workflow, not visual correspondence or measured registration accuracy.

## Executed checks

Initial independent projection subset: 36 passed (9.08s), including world/camera axes, proper rotation, strict finite inputs, reprojection RMSE, unsupported depth/frame and viewer-to-world inverse.

Frontend production build passed. Final ESLint/TypeScript plus the full component suite passed: 127 tests across 13 files (103.88s with one Vitest worker). Initial run had 126 passes and one 5000ms timeout in the new 24-row add/remove harness. Reusing the already located add button removed repeated whole-DOM searches; assertions and production behavior did not change. The corrected case passed in 1.86s. The existing P07 comparison-key React warning remains nonfatal and outside this slice.

Backend Ruff lint and format checks passed across 130 Python files. The first registration test attempt stopped at migration setup with a PostgreSQL syntax error: the CASE expression inside a PL/pgSQL IF needed parentheses. That fix landed before application migration. The corrected attempt passed empty up/down/up and drift checks and proceeded into actual native/API acceptance. Final counts follow after completion.

Generated OpenAPI is 0.9.1 with 70 paths/126 schemas. Every prior 65 path and 113 schema compares equal as parsed JSON; five paths/thirteen schemas were added. No dependency or Compose configuration was changed.

Corrected targeted backend acceptance: 64 passed in 209.51s. Includes 37 independent engine/fixture cases and 27 native/API/security/database cases, including the populated rollback. Revision `a10e48b97c22` downgrades to `c19f0e74a2b1` and upgrades cleanly; earlier project/photo/IFC DTOs and underlying source records, retained audit rows and four private-file byte hashes remain identical, while new tables are removed and recreated empty.

Full backend regression: 625 passed in 786.99s, including the 64 new cases and all prior phase coverage. Standalone release/backup/seed scripts: 38 passed in 28.26s, with script Ruff checks also passing. This is local Docker verification; hosted CI and optional live AI were not executed.

Compose release security/configuration gate passed for all 11 services without starting optional profiles. The first core startup encountered an unrelated process listening on port 8001; it was left untouched. Verification used temporary `API_PORT=8011 WEB_PORT=3011`, retaining `.env`. An early runtime gate ran before startup finished and returned a connection error; after all five core services reported healthy, the repeated gate passed all 10 HTTP checks, including exact served OpenAPI, anonymous denial, headers, Origin protection and documented session security.

The retained application database upgraded to `a10e48b97c22 (head)` and live `alembic check` found no new upgrade operations. Native imports reported IfcOpenShell 0.9.0 and Pillow 12.3.0. The actual Celery worker returned pong. Core services used the checked API/web images; the optional provider remained off.

Chromium discovered 20 cases: the standard regression run finished with 16 passed, three failed and one optional live-AI skip in 13.1 minutes. The older concept case did not see its second saved heading within 5000ms despite successful saves; the older estimating case reached its successful foreign-project denial assertion but exhausted its 90000ms total budget during cleanup. Both passed unchanged in a focused rerun (34.1s/20.6s), using a 180000ms total budget without changing their assertions. The new registration case initially reached the correct native `<option disabled>` but Playwright's disabled-state assertion reported it enabled; the harness now checks the actual native `disabled` attribute. Its complete corrected journey passed in 1.2 minutes. The focused invocation passed all 3 cases in 2.6 minutes. Thus 19 unique standard browser cases passed across the regression and focused rerun; this is not one uninterrupted green full-suite run.

New browser acceptance covers a real private photo upload and native Celery IFC import, matching actual saved vertices to independent analytic corners, a deliberate 1px residual and 0.5px RMSE, exact overlay/table/provenance, verification, stale 409 with retained comment/cleared confirmation, refresh/comment, reload/history, behind-camera null results and disabled verification, viewer denial, zero JavaScript page errors, mobile 390×844 overflow and keyboard table scrolling. Desktop 1280×4349 and mobile 390×4977 screenshots were visually inspected. The arbitrary grid still depicts no column/site and supplies no real-world alignment evidence.

## Affected modules

- `apps/api/app/sitetwin/registration_*.py`: isolated projection, guarded persistence, strict DTOs, scoped API and append-only review. Main router and Alembic metadata include the new module; migration `a10e48b97c22` adds two tables and database guards.
- `apps/web/app/(workspace)/projects/[id]/site-registrations/`, registration components and types: explicit source selection, supplied camera/reference form, native vertex catalogue, saved overlay/table/provenance and review/history. Overview, observations, workflow guide and responsive CSS expose the workflow.
- New backend engine/API tests, frontend component/browser tests, analytic fixture, OpenAPI contract, README/backlog, architecture/domain/API/AI/calculation/UX/evaluation/data/security/ADR/operations docs and the registration runbook preserve the scope and evidence.

## Commands and reproduction

The unchanged locked dependencies were reused in the existing API image, copying the current API source once and tagging the identical image for API, worker and migration. The web production build passed in `web-check`; the runtime image copied that exact standalone output into the pinned Node runtime. The standard `e2e` Dockerfile target installed Chromium. Builds and substantial suites ran sequentially; no host dependency install or optional model download was needed.

```sh
# Existing isolated _test database; source mounts include the final test-only edits.
docker compose run --no-deps --rm -T -v "$PWD/apps/api:/app" -v "$PWD/fixtures:/fixtures:ro" api sh -c 'export DATABASE_URL="${DATABASE_URL}_test" REDIS_URL=redis://redis:6379/1; pytest -q'
docker compose run --no-deps --rm -T -v "$PWD/apps/web/tests:/app/tests:ro" -v "$PWD/apps/web/e2e:/app/e2e:ro" web-check sh -c 'npm run lint && npm run typecheck && npm test -- --maxWorkers=1'
docker compose run --no-deps --rm -T -v "$PWD/scripts:/checks:ro" api sh -c 'ruff check /checks/check-release.py /checks/tests && ruff format --check --line-length 88 /checks/check-release.py /checks/tests && pytest -q -p no:cacheprovider /checks/tests'
API_PORT=8011 WEB_PORT=3011 docker compose up --no-build -d --wait
docker compose run --no-deps --rm -T -v "$PWD/scripts:/checks:ro" -v "$PWD/contracts:/contracts:ro" api python /checks/check-release.py runtime
docker compose exec -T api sh -c 'alembic current && alembic check'
docker compose run --no-deps --rm -T -v "$PWD/test-results:/app/test-results" -v "$PWD/apps/web/e2e:/app/e2e:ro" e2e npm run test:e2e -- --output=/app/test-results/p09.2-registration
# Focused rerun after the native-option test correction:
docker compose run --no-deps --rm -T -v "$PWD/test-results:/app/test-results" -v "$PWD/apps/web/e2e:/app/e2e:ro" e2e npm run test:e2e -- concept.spec.ts estimating.spec.ts site-registrations.spec.ts --grep 'canonical preview|user CSV produces|supplied synthetic calibration' --timeout=180000 --output=/app/test-results/p09.2-focused
```

The final new backend subset is `pytest -q tests/test_site_registration_engine.py tests/test_site_registrations.py`. Normal local startup remains `docker compose up --build`; choose available host ports as needed. No Compose or dependency files changed in this slice.

## Restart persistence and limitations

A temporary helper selected the two latest explicitly synthetic registrations from the browser project, resolved their actor and authenticated through the real API. It captured SHA256 of nine HTTP responses: both registration DTOs, supported registration review history, observation/model DTOs, original/preview photo bytes and original IFC/viewer bytes. After stopping web/API/worker/PostgreSQL/Redis together, restarting the same checked images without rebuilding or deleting volumes, and logging in again, all nine response hashes were identical. The credential-free receipt remains under ignored `test-results/p09.2-persistence/`. The initial helper lacked `PYTHONPATH=/app`; correcting that temporary invocation resolved its import error before capture. Final browser-source lint and type-check passed after the option assertion correction.

Hosted CI and optional live AI were not run. No detection model, camera fitting, uncertainty calibration, visibility/occlusion analysis or measured real-world accuracy is implemented or claimed. The existing original-photo metadata and local retention policies still apply. No new dependency, service, external integration or AI output was introduced. The independent arithmetic fixture and native geometry/browser tests establish the documented supplied-camera workflow only.

## Resource cleanup

All project containers and their networks were stopped/removed with `docker compose down`, without deleting volumes. Current API/worker/migration/web images, `.env` and all four PostgreSQL/media/Redis/model-weight volumes remain. Temporary browser/check images and the unused previous API image were removed. Final local evidence is limited to the two registration screenshots under ignored `test-results/p09.2-focused/` and the credential-free persistence receipt; older phase evidence remains. No optional AI image/model was downloaded. Unrelated running applications were left untouched.

Scoped cache cleanup removed 30 of 42 audited task records and preserved all 22 older records. Docker kept 12 records non-reclaimable (about 1.45GB reported); no broad or forced cleanup was used to bypass those references. The six current-task build-history records were removed using their short IDs; the full display references were rejected as missing. Host free space measured 23GiB after cleanup. No project service remains running.
