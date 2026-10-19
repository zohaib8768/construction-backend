# Local implementation closure — 2026-10-19

Status: bounded implementation complete and final local verification passed. Owned QA services are stopped and temporary data/images/files are removed.

## Delivered workflows and ownership

- P09.2 first-photo candidate appearance review: `app/sitetwin/{candidate_schemas,visibility_engine,vision_provider,candidate_service}.py` and the registration router; independent frontend `components/site-candidate-review.tsx` and scoped types. Explicit thumbnail-transfer consent, native visibility/ambiguity gates, actual OpenAI transport provenance and transient appearance-only responses. No automatic fitting, identity assignment, registration or approval. See doc 38.
- P09.3 predictive research: backend `app/predictions/`, independently supplied fixtures, frontend `components/predictive-research.tsx`, types and project page. Baseline-only supplied records, project/chronological partition checks, local log-OLS evaluation against a planned-value baseline, calibration envelopes and gated non-extrapolating forecasts. No provider call or authoritative estimate/schedule write. See doc 39.
- P09.4 bounded IFC editing/handoff: `app/models/{edit_schemas,edit_service,edit_router,ifc_editor}.py`, existing native sandbox/import pipeline, `app/projects/publication.py`, migration `e34c19b70ad1`; independent frontend edit/handoff UI, IFC/revision pages and exact-route proxy timeouts. Only one isolated IFC4 column world-SI translation is supported. Native invariants and explicit human confirmation create an immutable child import; IFC/JSON handoff and retained proof flow into existing comparison/review. Other authoring and structural analysis remain unsupported. See doc 40.

Both repositories own their own docs, Compose, Dockerfile, contracts, fixtures and checks. OpenAPI copies are identical, version 0.9.4 with 77 paths. No shared parent repository/runtime source dependency was introduced.

## Executed verification

| Gate | Final local result |
|---|---|
| Backend aggregate | All 920 passed in 859.58 seconds (14m19s); Ruff lint/format passed for all 163 backend/migration/test/seed files. |
| Focused backend slices | Candidate visibility/API: 30 passed; prediction engine/API: 27 passed; IFC native/API: 25 passed in 101.35 seconds. Included in aggregate, not additional unique test counts. |
| Standalone backend tooling | 206 passed in 71.45 seconds; Ruff lint/format passed for all 13 tooling files. |
| Frontend | Lint/typecheck passed; all 200 component/proxy tests passed, 16 files in 173.07 seconds. Existing revision fixtures emitted duplicate-key warnings without failures. |
| Production frontend | Bounded production Next build and standalone runtime image passed; actual runtime used in browser acceptance. |
| Affected real browser workflows | Nine passed together in 2.8 minutes: genuine IFC imports/viewer/estimate, new native edit/handoff/proof/comparison review, P07 revision review/export, four registration/candidate workflows, and research import/report/stale state. One worker and existing Chromium; AI disabled. This is the affected subset, not the whole browser suite. |
| Mobile review | IFC edit/proof and research result screenshots inspected at 390px; contained tables/proof wrap without page overflow. |
| Migration/schema | Empty upgrade → base → head/drift covered by backend fixture. Populated disposable QA rollback/re-upgrade of the new migration retained 17 table fingerprints (new job fields excluded), 13 IFC file hashes, two native snapshot proofs and two immutable IFC model parents; Alembic check passed. Removing the new job metadata columns on downgrade is documented; re-upgrade does not restore them. |
| Runtime/native/worker | Release HTTP/security checks passed: ten HTTP checks, zero mutations; Alembic reported no drift; IfcOpenShell 0.9.0 loaded; Celery returned pong from one worker. |
| Compose/contracts | Canonical backend structure validated with a synthetic env-file path, eight configured services; independent frontend config passed using `.env.example`. Both OpenAPI copies match. |

The older populated registration downgrade test originally invoked today's IFC ORM/API reader while its required new columns were removed; this failed after 877 passing backend tests. The test now fingerprints the seven common evidence tables and private files directly under the older schema, checks that the new columns are absent, then checks normal API evidence again after re-upgrade. Its focused rerun passed in 48.17 seconds, and the corrected final full suite passed all 920 tests. The earlier 31%-stopped backend run and the failed aggregate are not passing completion results.

## Reproduction and resource bounds

The backend entry point remains `./scripts/check.sh` and frontend checks remain independent. This resource-limited acceptance executed its applicable component gates against a separate temporary Compose project instead of starting/rebuilding the normal data-bearing stack. Representative commands were:

```sh
# Backend, in a disposable test environment with a *_test database:
ruff check app migrations tests scripts/seed_demo.py
ruff format --check app migrations tests scripts/seed_demo.py
pytest -q --maxfail=1 --tb=short -p no:cacheprovider
pytest -q -p no:cacheprovider /checks/tests
alembic check
python /checks/check-release.py runtime
# Frontend, independently:
npm run lint
npm run typecheck
npm test -- --run
npm run build
playwright test e2e/ifc.spec.ts e2e/revisions.spec.ts e2e/site-registrations.spec.ts e2e/predictive-research.spec.ts --workers=1
```

The tooling directory was mounted read-only as `/checks`. Backend acceptance used current source copied onto the previously installed pinned dependency image; a clean canonical backend OS/dependency rebuild was not performed. Frontend checks reused cached pinned npm dependencies. The production Next build ran in a network-disabled one-CPU/1-GiB container with an explicit 640-MiB Node heap; its standalone output was packaged into the pinned Node runtime and used for genuine browser acceptance. Earlier uncapped builds were interrupted/resource constrained; they are not passing results. API/test/native work was limited to one CPU/768 MiB, PostgreSQL to 256 MiB, Redis to 64 MiB, worker concurrency to one, and browser workers to one. No package, model or browser download was required.

Temporary PostgreSQL, Redis and media volumes contained only synthetic QA records and a dummy application key. The private normal `.env` and normal persistent PostgreSQL/media/Redis/Ollama data were not used or changed. Genuine provider transport tests use explicit mocks; no optional live-model rerun or genuine hosted image inference was performed. Historical genuine-provider results remain separate evidence. Hosted GitHub CI was not run. Verification itself made no Git commit or push. The user subsequently authorized focused commits and publication to both existing `zohaib8768` repositories; this does not change the recorded test scope.

## Cleanup and remaining limits

Removed the owned temporary Compose project, its PostgreSQL/Redis/media volumes and networks, stopped app/build containers, all four temporary image tags, three verified overwritten frontend build images, 24 owned completed/failed build-history records, and the `/private/tmp` validation/browser/build files. Cache cleanup used exact, positively identified new record IDs; all 80 baseline cache records remain. Docker retained 13 shared or non-reclaimable new cache records (about 21 MB) after targeted pruning; no global prune or Docker restart was used to force their removal. No owned QA container, tagged image or volume remains.

The normal `construction-ai_postgres_data`, `construction-ai_media_data`, `construction-ai_redis_data`, `construction-ai_ollama_data`, original runtime images and private `.env` remain. Final Docker inspection showed only the unrelated `haktiv-local-celery`, `backend-postgres-1` and `haktiv-onlyoffice` services running; they were not stopped or changed.

The bounded implementations do not establish independent real-site photo/IFC identity/accuracy, representative historical forecast accuracy, general IFC authoring, construction feasibility, engineering certification or structural solver integration. Those require independent permissioned data and professional validation. No synthetic or generated fixture is presented as real-project evidence. LLM output never authorizes geometry, financial arithmetic, scheduling or approvals.

To start the normal application later, run `docker compose up --build -d --wait` from `construction-backend` first, then the same command from `construction-frontend`. The frontend joins the backend-created `construction-ai-local` network. Keep private provider settings in the backend `.env`; OpenAI is the configured default provider and model selection remains environment configurable.
