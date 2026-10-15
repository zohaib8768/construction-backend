# P09.1 SiteTwin photo observations verification

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: **P09.1 complete locally**, 2026-10-15. P00–P08 were complete before this slice. P09.2–P09.4 remain unstarted.

## Scope

Private JPEG/PNG photographs, sanitized browser previews, explicit capture metadata, immutable manual observations and append-only human review. All routes require current project access; writes and review decisions retain their separate roles. PostgreSQL and media use the existing persistent Docker volumes. No cloud storage, AI image analysis, registration, automatic progress, predictive ML, IFC edits or domain recalculation is added.

## Acceptance approach

Docker builds and check stages ran sequentially. Only core services needed for integration/browser checks started; the optional AI profile stayed off. No host Python/Node dependency environment was installed. Backend fixtures use the isolated `_test` database and real native decoders. Browser tests use the real local API, UI, persistent media and worker.

## Synthetic fixture

`fixtures/site-observations/synthetic-grid.png` is an original generated 96×64 checkerboard, not a site photograph or vision ground truth. The manifest pins source SHA256 `1b78d919d89ed076bd02634f0c88ce342f4cace60b9fc5a08ba2046c0a39f451` and 270 bytes; the PNG comment explicitly marks it synthetic. Tests must declare demo classification and must not claim real progress, model registration, detection quality or engineering validity.

## Executed checks

- New backend subset: `docker compose run --no-deps --rm -T test pytest -q tests/test_site_observations.py` — **48 passed**, including real isolated PNG/JPEG decoding, EXIF rotation, alpha, metadata stripping, malformed/animated/oversize inputs, current-access revocation during decode, stale/concurrent reviews, cancellation during commit, failed publication cleanup and immutable PostgreSQL guards. The session fixture upgraded to head, downgraded to base, upgraded again and checked schema drift on the isolated `_test` database.
- Generated FastAPI OpenAPI: **65 paths / 113 schemas**, API `0.9.0`. All **59 prior paths and 106 prior schemas remain exactly equal as parsed JSON**.
- Initial frontend production build, ESLint/typecheck and **104 component tests passed**. The new tests exposed a React sibling-key warning in the SiteTwin page; distinct record/review-form key prefixes correct its cause while retaining comment state on review refresh. The final rebuilt checks passed, as recorded below. An existing P07 comparison-page sibling-key warning is outside this slice.
- Initial Python lint found FastAPI upload defaults and unformatted new tests. Upload inputs now use `Annotated`; formatting and full Ruff lint/format checks passed (**122 files**).
- Optional AI/model rerun remains skipped as requested. No inference or vision quality is claimed.

- Full backend regression: `docker compose run --no-deps --rm -T test` — **561 passed** in 195.13 seconds, including all prior domain/native/security regressions and all 48 SiteTwin cases.
- Populated migration smoke: a separate short-lived test container created a synthetic project/photo/verification in the isolated `_test` database, downgraded to `258470ad9b63` and upgraded to `c19f0e74a2b1`. Prior project and audit records survived; both SiteTwin tables were removed/recreated empty; source/preview bytes and hashes were retained. `alembic check` reported no drift. No application database rollback was performed.
- Final frontend production build plus ESLint/typecheck and **104 component tests passed** after the sibling-key correction. New SiteTwin tests no longer emit duplicate-key warnings. The pre-existing P07 comparison sibling-key warning remains; it does not fail tests.

## Changed module boundaries

- `apps/api/app/sitetwin/`: typed photo/observation/review contracts, project publication checks, private storage, isolated Pillow CLI, immutable readback and scoped routes. Existing IFC isolation/storage helpers are reused without behavior changes.
- `apps/api/migrations/versions/c19f0e74a2b1_p09_site_observations.py`, migration metadata imports and `app/main.py`: two guarded tables, explicit reversible schema and router/API version.
- `apps/api/pyproject.toml`, `uv.lock`, `tests/test_site_observations.py`: pinned Pillow12.3.0 and real native/API/database regressions. No unrelated dependency upgrades.
- `apps/web/app/(workspace)/projects/[id]/site-observations/`, `components/site-observation-*.tsx`, `components/site-photo-preview.tsx`, `lib/site-observation-types.ts`: authenticated upload/history/preview/review UI; overview/guide navigation and responsive CSS.
- `apps/web/tests/site-observations.test.tsx`, `apps/web/e2e/site-observations.spec.ts`: component cases and real browser evidence.
- `contracts/openapi.json`, `fixtures/site-observations/`, README, backlog and architecture/domain/API/AI/UX/data/security/operations/ADR docs: exact contract, clearly synthetic fixture, boundaries, operating instructions and verification.

- Chromium standard regression invocation discovered **19 cases**: **17 previous cases passed**, one optional P06 live-AI case was skipped, and the new SiteTwin case initially stopped on a broad label selector. Targeted reruns corrected three test-harness assumptions: an exact textarea label, authenticated image requests through Chromium's Compose hostname mapping (rather than Node's separate HTTP resolver), and a form-scoped error alert excluding Next.js's route announcer. No production change followed these harness findings. The entire corrected SiteTwin journey then **passed in 12.3 seconds**. Thus **18 unique standard browser cases passed across the regression run and final targeted rerun**; this is not represented as one uninterrupted final full-suite run. Final browser source also passed ESLint/typecheck through a read-only source mount.
- SiteTwin browser acceptance covers real source download equality, preview PNG hash/metadata/pixel dimensions, escaped manual text, explicit classification/capture timezone, verify → concurrent stale409 → refresh/reject → neutral comment, immutable selected history, no JavaScript page errors, viewer write rejection, foreign-project photo denial and anonymous401. Desktop 1280×4318 and mobile 390×6804 evidence was visually inspected; the mobile 390×844 viewport has no horizontal overflow and keyboard skip navigation works. Final screenshots remain locally under ignored `test-results/p09.1-site-final/`; earlier P08 evidence is retained separately.
- Release gates: Compose security/config **11 services checked**, runtime **10 public HTTP checks passed**, exact served OpenAPI and session protection on every project operation. Standalone scripts: **38 passed** in 17.95 seconds; script Ruff/format passed. Backend Ruff/format **122 files passed**, runtime `alembic check` found no drift, IfcOpenShell 0.9.0 / Pillow 12.3.0 imported successfully and the real Celery worker returned pong.
- Hosted CI was not executed. No live vision/registration/progress inference or new predictive model is implemented or claimed. Original photo metadata remains private but retained, antivirus is unavailable, review append pins provenance rather than rescanning disk, and project deletion retains private bytes under the existing policy. Detailed upload/decoder/history limits and rollback instructions are in the [runbook](26_SITE_OBSERVATIONS_RUNBOOK.md).

- Restart persistence passed through public HTTP: prepared one clearly synthetic observation and two reviews, stopped the complete core stack without deleting volumes, restarted the same images, logged in again and verified exact observation/review JSON plus source/preview bytes, SHA256 headers and readiness. Retained `.env`, PostgreSQL, media, Redis and existing model-weight volumes remain intact. Temporary credentials were kept only in a private 0600 file and removed after verification.

## Commands and reproducibility

Build with `COMPOSE_PARALLEL_LIMIT=1 COMPOSE_BAKE=false docker compose build api`, reuse the same API image for `worker`, `migrate` and `test`, and build `web-check`, `web` and `e2e` sequentially. Initialize `_test` with `./scripts/init-test-db.sh`; run `docker compose run --no-deps --rm -T test` for 561 backend cases and `docker compose run --no-deps --rm -T web-check` for lint/types/104 components. New backend subset: `pytest -q tests/test_site_observations.py` inside the test service.

Standard browser invocation: `docker compose run --no-deps --rm -T -v "$PWD/test-results:/app/test-results" e2e npm run test:e2e -- --output=test-results/p09.1`. The final targeted run additionally mounted `"$PWD/apps/web/e2e:/app/e2e:ro"` into the same locked dependency image and selected `site-observations.spec.ts --output=test-results/p09.1-site-final`. Final test-source lint/types used the same read-only E2E mount in `web-check`; no host dependency install or redundant image rebuild was needed.

All remaining `scripts/check.sh` stages ran individually and sequentially: Compose/runtime `check-release.py`, script pytest/Ruff, backend Ruff/format, runtime Alembic drift, native imports and worker ping. Temporary standalone populated-migration and public-HTTP persistence smokes ran in short-lived containers; they are supporting evidence rather than committed test-suite counts. Start the application with `docker compose up --build`.

## Resource cleanup

All project containers were stopped and removed without deleting volumes. Temporary `e2e`, `web-check` and `test` image tags and the superseded project API image were removed; verified API/worker/migration/web runtime images remain. Scoped cleanup removed **36 session build-cache records (4.275GB reported)** and preserved all **22 older unrelated records**. All four project volumes remain. Retained evidence is limited to the prior P08 artifacts, final SiteTwin screenshots and a credential-free current benchmark; failed traces and duplicate screenshots were removed. Host free space measured32GiB after cleanup. No optional AI image/model was downloaded.
