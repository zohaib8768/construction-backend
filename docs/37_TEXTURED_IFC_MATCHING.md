# Textured native IFC views and bounded matcher v2

This 2026-10-19 follow-up implements generated development data and a bounded runtime matching extension. Full P09.2 remains partial. Synthetic material/views do not establish independent real-site accuracy or first-photo semantic IFC recognition.

## Concrete change

The user authorized web sourcing or image generation. The [retained fixture README](../fixtures/site-registrations/textured-column/README.md) records the exact built-in image-generation prompt, material checksum, native IFC attribution, regeneration/upload commands, virtual cameras and measured failures. Only an invented concrete texture was generated; exact geometry, native indices, camera transforms and labels are computed separately from the existing licensed IFC sample. No private project, source photo or application API key was sent to image generation. Four 512 × 384 views share one development group, including a declared synthetic occluder; none is a real photograph or independent evaluation project.

Matcher `sitetwin-patch-match/2.0.0` now evaluates nine fixed local reference-sampling transforms: scales 0.8/1/1.25 crossed with angles −15°/0°/15°. Sampling maps target patch offsets into reference coordinates, so these diagnostics are neither a fitted camera nor physical object scale/rotation. Best scores compete across spatial positions after maximizing across transforms; different transforms of one position do not create spurious alternative-location ambiguity. All bank samples need full source-border support, low-texture templates are excluded, and the existing correlation/gap/search-boundary/conflict rules remain unchanged. Parameter lists are copied per response to prevent mutation of global support rules.

The response/API contract and frontend expose the winning sampling scale/angle, including null when unavailable. Existing manual preview → inspect → explicitly use one pixel → reconfirm → save → separate human review remains intact. Neither original source, saved registration, review, camera, geometry, schedule nor estimate is implicitly changed. No dependency, provider configuration or database schema/migration was added.

## Data research

No external real-site archive was imported. [ConSLAM](https://github.com/mac137/ConSLAM) describes sensor data/BIM work but the repository restricts software to academic use, and a calibrated IFC/label adapter and suitable data permission were not established here. The [buildingSMART S1 sample](https://github.com/buildingsmart-community/Community-Sample-Test-Files/blob/main/IFC%202.3.0.1%20(IFC%202x3)/SDK%20-%20S1/README.md) declares CC BY 4.0 and links IFC/site imagery/control points, but its IFC2x3 source and camera/label conversion are not supported by the current IFC4 pipeline. These are candidates for separate adaptation, not a claim that no suitable public dataset exists. User-authorized generation supplies reproducible development coverage without inventing a physical camera calibration.

## Recorded synthetic results

The independent Pillow affine-warp tests cover every fixed sampling combination. The textured native IFC views instead include real raster boundaries/interpolation and deliberately retain imperfect matches: of 21 target references, six are proposed, 15 abstain, four proposals are within the predeclared 2px scoring tolerance and two exceed it (about 2.092px). There are no proposals for declared unmatchable labels. Exact regeneration, source/texture tampering, destination no-overwrite, native-source/projected-label agreement and actual matching are tested. Target truth labels enter scoring only, not matching or camera fitting. All related views are development data; there is no independent real evaluation split.

The API integration case uses actual authenticated photo uploads, isolated native IFC import, server element UUIDs/vertices, source registration save and explicit human verification before matching the zoom/roll view. It checks engine/parameter/source hashes, two proposals, `persisted:false`, `needs_review` and unchanged one-record registration history. No invented saved review or bypass of business endpoints is used in this case.

## Verification

- Offline matcher plus complete standalone tooling: **235 passed in 28.27s** (29 matcher tests plus 206 standalone tooling tests), with one CPU, 512MiB, no network or services. The 206 comprise the preceding 201 plus five generated-view checks. Native parsing uses the existing sandbox. The documented offline evaluator CLI completed for engine v2, retaining three correct synthetic proposals/one rejection and false real-world accuracy checks; report hash `70a8d995c94dcac6771fec0a0a826ae335f465777325468cf9f8903a15b6e6d3`.
- Backend Ruff lint and formatting: passed for all 143 application/migration/test/seed files and all 13 release-tooling Python files.
- Frontend ESLint, TypeScript and all **172 component/reference tests across 13 files**: passed (81.00s for Vitest, one CPU). Existing unrelated duplicate-key warnings in revision component fixtures remain nonfatal.
- Canonical frontend production Docker build: passed with cached pinned dependencies. An initial offline-network check-stage build changed the npm cache key and failed to fetch uncached dependencies; retrying with the normal network setting reused the existing dependency layer, with no package/browser/model download. No code/assertion was changed for that harness correction.
- Real API/frontend HTTP release gate: **10 requests passed, zero mutations**, including live/ready health, anonymous-access denial, CSRF/security headers and pinned OpenAPI. Real Celery inspect returned pong.

The full backend suite passed **838 tests in 1041.63s (17min21s)**, including the test-database upgrade → base → head and drift check, PostgreSQL/Redis, security/isolation, native IFC and matching integration. Current source-generated OpenAPI and both pinned copies agree byte-for-byte; runtime `alembic check` reported no upgrade operations, and IfcOpenShell reported 0.9.0. Focused browser details and cleanup are recorded below. Tests use a separate temporary Compose project, PostgreSQL/media volumes and Redis databases; no private `.env` or normal project volumes are mounted. API/worker/test services have CPU/memory/process bounds; one browser worker reuses the existing host Chromium and pinned Playwright. Live AI stays disabled as requested. No hosted CI or canonical backend dependency rebuild is established by these checks.

## Remaining scope and startup

This finishes the generated-data/bounded-transform slice, not all advanced vision work. Independent permissioned real-site calibration and withheld labels, representative multi-project holdouts, semantic first-photo correspondence, robust visibility/occlusion inference, large viewpoint/perspective changes and measured acceptance criteria remain. These cannot be substantiated by generated images, exact synthetic cameras or a passing workflow test. P09.3 predictive research and P09.4 advanced IFC editing remain unstarted.

Application startup, when wanted: `docker compose up --build -d --wait` in this backend repository, then the same command in the independent frontend repository. No startup seeding or import is automatic; use the fixture README to upload the synthetic data explicitly.


## Browser execution details

All three unique registration Chromium cases passed across the focused run and an unchanged single-case rerun: supplied-camera/review/role boundaries, pose/corner previews, and reference-photo matching. The new matching case also passed again for mobile visual inspection, including all seven known displacements, engine-v2 grid/selected-transform diagnostics, zero implicit persistence/use, explicit one-row use and renewed confirmation. At 390px the document had no horizontal overflow; the actual matching screenshot was inspected.

The initial temporary QA bridge was internal-only, which Docker Desktop did not forward to the host; those browser attempts failed before reaching registration. Adding a separate frontend-only edge bridge fixed loopback access while keeping the database/Redis/API/worker private. The first warmup run then passed pose/matching but hit the existing 5-second navigation assertion after a successful registration POST taking about 4.17s; the unchanged supplied-camera case passed separately in 1.6min. The new matching visual rerun passed in 52.0s. No test assertion, timeout, application permission or registration rule was relaxed. A grep selecting no tests was corrected; it is not counted as a pass. This records focused coverage, not a fresh full-app browser suite or genuine-provider rerun.


## Commands and changed boundaries

Backend verification ran the `scripts/check.sh` component commands against a temporary Compose project using the existing frozen runtime and current read-only `app/`, migrations, tests, scripts, fixtures and contract mounts. This does not claim a fresh canonical backend image/dependency rebuild or literal unmodified `scripts/check.sh` startup. The commands include `pytest -q -p no:cacheprovider`, the offline `pytest --noconftest -q -p no:cacheprovider tests/test_site_match_engine.py /checks/tests`, `ruff check`, `ruff format --check`, migration round-trip/`alembic check`, native version, Celery ping and `check-release.py compose/runtime`. Frontend ran `npm run lint && npm run typecheck && npm test -- --maxWorkers=1` in its checks stage, `docker build --target runtime`, and the real repository `e2e/site-registrations.spec.ts` via its pinned Playwright runner and temporary host-browser config.

Changed backend boundaries: the pure `app/sitetwin/match_engine.py`, response schema, generated-view builder/tests/fixture provenance, generated-view API integration test, pinned contract, release lint coverage and documentation. Changed frontend boundaries: response types/contract, matching diagnostics component, component/browser assertions and documentation. No migration, dependency, account/remote, private environment, provider default or deterministic domain calculation changed in this follow-up. The preceding uncommitted reference-matching/evaluation work is preserved.


## Final integration refinement

After the full 838-test run, the generated-view API test was strengthened to use explicit virtual-photo metadata and the shared fixture-root convention, check native world/projection/source/demo provenance, and retain exactly one proposal above 2px in the zoom/roll target. That final test passed independently: **1 passed in 41.73s**, including another test-database migration round-trip/drift check. Ruff lint/format passed for the refined file. Production code did not change after the complete suite. Contract parity, shell syntax and whitespace checks passed; the duplicate historical matching ADR number was disambiguated from the repository-split ADR.


## Completed cleanup

All temporary Construction verification containers, both QA networks and their project data volumes were stopped/removed. The two task-created frontend check/runtime images and five exact new build-cache records (201.4MB) were removed. Temporary Playwright source/runner copies, screenshots, traces, CLI reports and helper files were deleted after recording the results. No Construction service is left running. The three pre-existing unrelated services, original runtime images, private environments and normal PostgreSQL/media/Redis/Ollama volumes were preserved. The requested texture/calibrated-view fixture (about 4.4MiB), source attribution and reproducible generator remain intentionally. The built-in image generator's original output remains in its managed output directory. Changes remain local and uncommitted; no remote or account was modified and no hosted CI/push was run.
