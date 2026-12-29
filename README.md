# Construction AI Assistant — backend
**Current agent slice:** P11 native tool-calling agent (multi-step tool loop, approval pause/resume, live evals); see [agent v2](docs/48_AGENT_V2.md) and the safety gates in [project agent](docs/42_AGENT_WORKFLOWS.md).

**Planning baseline:** 2026-10-14 · **Implementation:** P00–P08 complete locally. P09.1 SiteTwin photo observations, P09.2a supplied-camera registration and bounded P09.2b camera-pose preview are complete locally. Bounded P09.2c local image-corner suggestions and P09.2d reviewed-reference photo patch matching are complete locally. First-photo candidate appearance review, bounded P09.3 local predictive research and P09.4 native placement editing are implemented and verified locally; see the implementation closure for executed checks and limits. Independent real-site accuracy, representative historical validation and general IFC/engineering authoring remain outside these bounded implementations.

An AI-assisted construction preconstruction product: generate a **constrained conceptual** building from a brief **or** import an existing IFC model; derive traceable quantities; estimate costs and schedules; compare options and revisions; simulate the consequences of controlled changes. SiteTwin supports private photographic evidence, manual observations and human review, plus supplied-camera IFC reference-point projection and optional camera-pose preview from manually matched points. Unassisted first-photo IFC recognition and independent real-world registration evaluation remain future scope.

For development and choosing checks, see the [contributor guide](CONTRIBUTING.md).

## How to use

1. This is the standalone `construction-backend` repository. The separate `construction-frontend` repository owns the Next.js application, its Docker setup and its tests. Neither requires a sibling filesystem checkout to build or run its own checks.
2. Read `docs/00_PRODUCT_BRIEF.md`, `docs/01_PRD.md`, `docs/02_ARCHITECTURE.md`, `docs/03_DOMAIN_MODEL.md`, and `docs/06_SIMULATION_SPEC.md`.
3. In Codex, point to this backend repository and paste `codex/START_HERE.md`. Follow this repository’s `AGENTS.md`.
4. Preserve completed slices and continue only authorized backlog work. A new unimplemented repository starts at P00. Test each vertical slice; commit only when authorized.
5. P00 provides accounts, project CRUD, RBAC and private notes. P01 adds rectangular conceptual massing, traceable SI quantities and immutable design versions. P02 adds imported user rate libraries, Decimal costs, explicit scope/coverage, immutable estimates and BOQ CSV export. P03 implements activity CSV import, versioned calendars, explicit quantity/productivity duration mapping, FS0 critical-path calculations and a basic Gantt. P04 adds immutable coherent baselines, supported dimension/price/duration scenarios, exact comparisons and authorized HTML/JSON review reports. P05 implements local IFC4 imports, isolated worker processing, persisted elements/quantities, a mapped Fragments viewer and explicit IFC estimating. P06 adds the optional local grounded assistant and reviewed conceptual brief intake. P07 adds immutable IFC revision comparison, append-only human review and reproducible reports.

## Run locally

`construction-ai` now contains exactly two independent repositories: `construction-backend` and `construction-frontend`. Each owns its application, Dockerfile, Compose configuration, private environment template, tests, contracts, fixtures and documentation. There is no parent Compose/Git checkout requirement, submodule or cross-repository bind mount. The former parent Git history is preserved privately in ignored `.local-history/legacy-workspace.git`. This repository's initial local history is divided into setup, application, tests, operations and documentation commits, published to [zohaib8768/construction-backend](https://github.com/zohaib8768/construction-backend). Current layout and fresh split-verification status are in [repository layout](docs/33_REPOSITORY_LAYOUT.md).

From this repository directory, with Docker Desktop / Docker Engine and Compose v2:

```sh
# Fresh installation only; preserve an existing private .env.
if [ ! -f .env ]; then
  cp .env.example .env
  python3 - <<'PY'
from pathlib import Path
import secrets
path = Path('.env')
path.write_text(path.read_text().replace('replace-with-a-random-secret-at-least-32-characters', secrets.token_hex(32)))
path.chmod(0o600)
PY
fi
docker compose up --build -d --wait
```

If `.env` already exists, retain it; the existing private backend environment was moved intact. Backend startup runs PostgreSQL, Redis, the one-shot migration, API and Celery worker. API docs: http://localhost:8000/docs; only the API binds a loopback host port in this repository. Normal startup creates no preconfigured users or demonstration business data.

For the full UI, next open the separate frontend repository, configure its own environment from its template (`API_INTERNAL_URL=http://api:8000`, default web port 3000), and run `docker compose up --build -d --wait` there. Backend Compose creates the shared `construction-ai-local` network; frontend Compose joins it as an external network and reaches API by DNS name `api`. The frontend has no cross-project `depends_on`: start the backend first. Then open http://localhost:3000, choose **Create a new workspace**, register your organization and create a project. No backend secrets, database or media mounts belong in the frontend repository.

Run `./scripts/status.sh` to see running and stopped containers for this Compose project,
including services from optional profiles.
Use `./scripts/status.sh --running` to show only running containers.

Backend Compose retains project name `construction-ai`, preserving the existing PostgreSQL, media, Redis and optional Ollama named-volume identities. `docker compose down` preserves them; `docker compose down -v` deletes them. See [local operations](docs/14_P00_OPERATIONS.md) for configuration, test commands, backups and migration rollback.

## Case study and onboarding

Choose **Getting started** in the workspace sidebar, or **Follow the project guide** on a project overview. The guide is authenticated and read-only. It links the supported concept → estimate → schedule → scenario → saved evidence/report path and the separate IFC/revision/review workflow. AI is optional.

Use the [case-study runbook](docs/24_CASE_STUDY_RUNBOOK.md) and versioned synthetic inputs in `fixtures/case-study/` for a reproducible local demonstration. The opt-in `./scripts/seed-demo.sh` creates a fresh labelled project through existing authenticated APIs; it requires an explicit local account and never runs at startup. Fixture rates/productivity are invented and remain visibly classified. P08 passed the local release checks; executed results and benchmark limitations are recorded in [verification](docs/23_P08_VERIFICATION.md). The optional live-AI rerun was skipped at the user's request; fixture expectations are separate from measured results.

## Optional AI provider

The core application runs with `AI_ENABLED=false`; saved evidence and deterministic calculations remain usable. The template selects `AI_PROVIDER=openai` and `AI_MODEL=gpt-5.4-mini`. To enable it, set `AI_ENABLED=true` and a private `OPENAI_API_KEY` in the retained gitignored `.env`, then recreate the API with `docker compose up -d --build api`. The key is server-side API configuration, never browser configuration. The API sends the bounded selected evidence/question or brief to OpenAI inference under the user's authorized provider exception; the application, PostgreSQL and private files remain local Docker services/volumes, with no cloud storage integration. **Ready** means enabled with a key configured, not verified connectivity, account access or a successful response. A genuine answer and brief extraction passed on synthetic project data on 2026-10-15; see [provider configuration](docs/29_AI_PROVIDER_CONFIGURATION.md).

For local inference, explicitly set `AI_PROVIDER=ollama`, `AI_MODEL=qwen3:1.7b` and `AI_ENABLED=true`, retain the pinned endpoint/digest, then run:

```sh
./scripts/pull-ai-model.sh
docker compose --profile ai up --build -d --wait
```

Ollama 0.40.4 is pinned by image digest; `qwen3:1.7b` is pinned by its full manifest digest and verified before each inference. Its weight download uses a separate temporary container on an isolated download network, with no project files, database access or application secrets. Runtime local inference has no host port or internet egress and stores weights in `ollama_data`, with at most two CPU cores and 3 GiB RAM. OpenAI uses only the fixed Responses API endpoint with strict structured output and `store: false`; neither provider automatically retries or falls back to the other. Inference is bounded to 120 seconds. Evidence is limited to 64 facts and 32 KiB; answer context to 6 KiB, the P06 answer/brief provider envelope to 8 KiB and responses to 64 KiB. Redis permits one active inference globally and per project, with six attempts per project per minute. Briefs allow at most 64 clauses of up to 256 characters each; missing/conflicting inputs stay explicit. Client requests cannot override provider configuration.

The model selects allowlisted indexes into saved facts; the server maps them to exact values, units, missingness and local citations. Brief selection uses twelve nullable, role-verified clause indexes; trusted code extracts original literals/quotes. Review and manually complete missing inputs before normal deterministic preview/save. No model-produced business values, units, names or quotations are accepted. Provider failures preserve core workflows. To disable AI, set `AI_ENABLED=false`, recreate API/worker with `docker compose up -d api worker`, and stop `ollama`. All named volumes survive normal shutdown.

Actual inference evaluation and browser verification are separate from the standard suite. `scripts/check-local-ai.py` checks six genuine public-HTTP calls over synthetic fixtures; use the API Python environment, read-only fixtures and a credential-free summary under `/tmp` (see [operations](docs/14_P00_OPERATIONS.md)). The curated local-model suite and browser workflow passed; measured CPU latency and practical limits are recorded in [P06 verification](docs/21_P06_VERIFICATION.md). Browser checks belong to the frontend repository; run its documented E2E commands against the running backend. Legacy live-AI flags require explicit Ollama configuration and must not silently invoke hosted inference.

## Verify implemented phases

```sh
./scripts/check.sh
```

This backend entry point builds/starts backend services, runs isolated PostgreSQL/Redis integration and reversible migration tests, standalone script tests, Ruff, schema-drift/OpenAPI/security gates and native IFC/Celery checks. It has no frontend checkout or browser requirement. The API suite refuses a database without the `_test` suffix. Frontend lint/typecheck/component/build/browser checks run independently from the frontend repository; full UI verification needs both running services. Fresh split verification is recorded in [the layout ledger](docs/33_REPOSITORY_LAYOUT.md); earlier phase counts below describe the historical layout. No cloud artifact upload or cloud storage integration is configured.

## Repository implementation

- `app/accounts`: Argon2id passwords, opaque DB sessions, organization membership.
- `app/projects`: project CRUD, project memberships and authorization.
- `app/models`: private notes, immutable model versions, durable IFC import jobs, private source/viewer storage, isolated IfcOpenShell extraction and bounded immutable IFC revision comparisons.
- `app/design`: validated concept parameters, canonical SI geometry, snapshots and scoped API.
- `app/quantities`: exact Decimal takeoff, coverage and provenance; no pricing.
- `app/estimating`: validated user CSV libraries, explicit concept/IFC quantity mappings, exact Decimal calculations, immutable BOQs and authorized exports.
- `app/scheduling`: immutable FS0 activity graphs/calendars, exact productivity-based durations, working-day CPM and stored schedule evidence.
- `app/scenarios`: immutable baselines and supported scenario overlays composing the existing pure calculation engines.
- `app/reports`: append-only IFC comparison review and authenticated, escaped HTML/JSON attachments rendered from frozen scenario or revision evidence.
- `app/sitetwin`: private JPEG/PNG evidence, isolated metadata-free previews, immutable manual observations, supplied-camera IFC vertex projection and append-only human reviews.
- `app/agent`: private conversations, a native function-calling loop over the catalogued API (`model.py`, `planner.py`), current-project dispatch, local attachments and explicit human confirmations; no domain calculation authority.
- `app/audit`: transactional modification history; retained after project deletion.
- `app/core`: configuration, async database sessions, errors, health and request limits.
- `migrations`: explicit schema revisions; no `create_all` at application startup.
- Separate frontend repository: Next.js App Router pages/proxy, canonical Three.js concepts, Fragments viewer, UI tests and browser assets; no source or build context is read from it by this backend.
- `tests/`, `scripts/`, `fixtures/`, `contracts/`: self-contained backend verification and supporting assets.
- `Dockerfile`, `compose.yaml`, `.github/workflows/ci.yml`: backend-only container build, local runtime and independent CI.

`app/assistant` supplies independently scoped saved evidence, validated structured plans, source-quoted partial briefs and immutable interactions; no domain writes or model calculations. P05 uses pinned IfcOpenShell0.9.0 for server extraction and `@thatopen/fragments`3.4.8 with `web-ifc`0.0.77 for the render-only viewer. The matching Fragments worker is copied from the locked package to `/vendor/fragments/worker-3.4.8.mjs` during the build. It converts authenticated canonical native meshes to real Fragments and maps EXPRESS IDs to persisted element UUIDs; no browser IFC parsing, CDN worker or external resource fetch is required.

From a project overview, choose **Open concept design**. Enter plot/building dimensions in metres or feet, 1–8 storeys and optional slab thickness. **Preview concept** calculates without persisting; **Save new version** retains a new snapshot. Select historical versions to inspect or revise them. All results are conceptual; see [P01 workflow and verification](docs/16_P01_VERIFICATION.md). For estimating, choose **Open estimating** from the project overview, download a blank template and import your own rate CSV with source/region/currency/date. Select saved design/rate versions, explicitly map or exclude every quantity, confirm all five additions and save a new estimate. Inspect line evidence, coverage and earlier versions or download a BOQ CSV. Synthetic fixtures are demonstration/test data, never market or production rates; any demo import must be explicit and visibly labelled. See [P02 workflow and verification](docs/17_P02_VERIFICATION.md). For scheduling, choose **Open schedule**, import your activity/dependency CSVs with source/classification, review/save a calendar, select versions and provide a start date. Blank durations require explicit quantity/productivity mappings or remain unavailable. Save and inspect critical dependencies, float, Gantt and source evidence/history. See [P03 workflow and verification](docs/18_P03_VERIFICATION.md). For scenarios, choose **Open scenarios**, select coherent saved design/estimate/schedule versions and freeze a baseline. Enter only supported changes with reasons, confirm review and save a comparison. Inspect exact deltas, missingness and frozen evidence, or download authorized HTML/JSON reports. Sources and baselines remain unchanged. See [P04 workflow and verification](docs/19_P04_VERIFICATION.md). P05 adds **Open IFC models**: upload a plain IFC4 `.ifc` file with name/source and explicit classification, watch the actual queued/running/completed/failed job, then inspect immutable source/version history, element properties, units, quantities and geometry warnings. Pick an element in the Fragments viewer or accessible list to inspect its stored evidence. Download authorized source/mesh files or explicitly map every IFC quantity to a rate, unpriced or excluded scope, confirm additions and save a model-assisted BOQ. Failed jobs expose curated errors and an explicit retry within three total attempts. See [P05 workflow and verification](docs/20_P05_VERIFICATION.md). P06 adds **Open project assistant** for cited saved evidence, local answers, immutable history and source-quoted concept drafts. Review and complete draft inputs, confirm human review, then use normal concept preview/save. See [P06 verification](docs/21_P06_VERIFICATION.md). P00–P08 are complete locally as of 2026-10-15. P08 adds case-study onboarding, explicit demo preparation, accessibility improvements and local release checks; see the [runbook](docs/24_CASE_STUDY_RUNBOOK.md) and [verification ledger](docs/23_P08_VERIFICATION.md).

For IFC revisions, choose **Open IFC revisions**, explicitly select before/after saved imports and save a comparison. Inspect exact GUID correspondence, retained scalar-property and quantity changes, additions/removals and unresolved matches. Quantity changes show units, status, method and source UUIDs beside values; property-unit interpretation is explicitly unsupported. Open either source to inspect its element evidence. Reviewer, manager and admin roles can append an explicit review; approval is blocked by ambiguous or unmatched entries and applies only to retained supported scope. Comments preserve the preceding decision. Download comparison-only HTML/JSON or pin the report to a selected immutable review chain. No model is applied and no cost or schedule is recalculated. See [P07 workflow and verification](docs/22_P07_VERIFICATION.md).

For SiteTwin, choose **Open site observations** from the project overview. Upload an authorized JPEG/PNG with an explicit capture timestamp, location, manual description and demo classification. Inspect the private preview and retained provenance; reviewers can append comments, verification or rejection. Verification requires human confirmation and stale reviews must refresh. Capture declarations remain unverified; the photo-observation slice performs no image analysis. A separate supplied-camera registration workflow is described below. Original downloads can retain sensitive EXIF/GPS metadata. See the [workflow and limits](docs/26_SITE_OBSERVATIONS_RUNBOOK.md) and [verification](docs/25_P09_SITE_OBSERVATIONS_VERIFICATION.md).

For supplied-camera registration, choose **Open site registrations**, explicitly select a saved photo and IFC version, inspect native reference vertices and enter external rectified-preview camera parameters and 4–24 labelled pixel correspondences. Save an immutable projection, inspect the overlay, exact residuals, unsupported states and frozen provenance, then append a human review. The app validates supplied calibration and optionally estimates a camera pose from known intrinsics and 6–24 manually matched non-coplanar points. Preview, use and save are separate human actions; semantic IFC recognition and real-world accuracy/progress remain unverified. See the [pose-preview workflow](docs/31_CAMERA_POSE_PREVIEW.md). Synthetic tests are an arithmetic/workflow check only. See the [registration runbook](docs/28_SITE_REGISTRATION_RUNBOOK.md) and [verification](docs/27_P09_REGISTRATION_VERIFICATION.md).

A small [matching synthetic image/IFC bundle](fixtures/site-registrations/rendered-column/README.md) includes the licensed IFC, rendered pixels, a known virtual camera and seven visible native-vertex labels for local development. It is ready for explicit demo upload; it establishes no real-site accuracy.

P09.2c adds **Suggest image pixels** near supplied-camera projections of selected native IFC references. Inspect the unselected local corner candidates, raw response/distance and shared-pixel ambiguity, then explicitly choose one pixel for one row. The camera is retained for manual review and coordinate confirmation must be renewed; nothing is fitted, saved or approved. Flat/border/transparent previews can be unsupported. This deterministic local image processing uses no AI provider or semantic matching. Executed checks are recorded in the [corner-suggestion workflow and limits](docs/32_SITE_CORNER_SUGGESTIONS.md).

An [offline evaluation tool](docs/30_REGISTRATION_EVALUATION.md) checks exported registrations, declared withheld points and development/evaluation project splits, then reports reproducible pixel diagnostics. It runs without servers or AI calls. Synthetic fixtures verify the evaluator's arithmetic and input boundaries; permissioned real photo/IFC evaluation and visual inference remain pending.

## IFC scope and local limits

P05 accepts plain IFC4 STEP only, within the smaller of configured upload size and 10 MiB. ZIP/XML, IFC2x3/IFC4x3, linked resources and geometry edits are unsupported. At most 20 queued/running imports may exist per project, including retries; capacity rejection returns 429 without retaining a new source. Identical idempotency replay returns existing work. The parser limits input to 50,000 entities, 200 physical elements, 250,000 vertices, 500,000 triangles and 32 MiB of output. Each element has seven separately evidenced quantity slots: authored net/gross volume/area/length, count and approximate geometry volume. Missing/ambiguous values stay null; gross/net/geometry scope can overlap and requires explicit pricing review. Geometry volume is qualified for closed, oriented wall/slab/column/beam meshes; its output precision is not an accuracy guarantee.

Parsing requires the supplied Linux x86_64/aarch64 Docker runtime with Landlock ABI>=3 and libseccomp2. The isolated child enforces filesystem/syscall/time/memory limits and fails closed when restrictions are unavailable. Current write permissions are checked at claim and publication; every download checks current read permission and retained hashes. Antivirus is unavailable, explicitly `scan_status:not_scanned`. Source/mesh files remain private on the persistent local media volume; snapshots/jobs remain in PostgreSQL. Back up both volumes together. WebGL failure preserves accessible element/property/quantity evidence. IFC scheduling/scenario adaptation, AI and approvals remain outside P05.

The real unmodified buildingSMART IFC fixtures include [license, attribution and hashes](fixtures/ifc/ATTRIBUTION.md). They are interoperability fixtures with retained attribution, not market prices or production seed data. Normal startup imports no fixtures; any opt-in demonstration import must remain visibly classified as synthetic/demo.

## Required reading map

- Requirements: `docs/01_PRD.md`; boundaries: `docs/00_PRODUCT_BRIEF.md`.
- Tech/architecture: `docs/02_ARCHITECTURE.md`.
- Entity design: `docs/03_DOMAIN_MODEL.md`; API: `docs/04_API_CONTRACTS.md`.
- AI/ML: `docs/05_AI_ML_DESIGN.md`; calculation rules: `docs/06_SIMULATION_SPEC.md`.
- UX: `docs/07_UX_FLOWS.md`; verification: `docs/08_QUALITY_AND_EVALUATION.md`.
- Data: `docs/09_DATA_STRATEGY.md`; security: `docs/10_SECURITY_OPERATIONS.md`.
- Decisions: `docs/11_ADRS_AND_OPEN_QUESTIONS.md`; competitive/context sources: `docs/12_RESEARCH_SOURCES.md`.
- Schedule of implementation: `planning/IMPLEMENTATION_BACKLOG.md`; completion gate `planning/DEFINITION_OF_DONE.md`.
- Contracts: `contracts/openapi-starter.yaml`; fixtures: `fixtures/`.

## Governing priority
A smaller, **numerically correct, reproducible** vertical slice wins over broad but fake AI. Every result must differentiate observed, derived, assumed, estimated, and unavailable data.

## Current confirmed stack (local-first)

- Frontend: Next.js / React / TypeScript; Tailwind; interactive BIM via Three.js and That Open.
- Backend: **FastAPI (Python)**, Pydantic v2, SQLAlchemy 2.x, Alembic. **Do not use Django or Django REST Framework.**
- DB and jobs: PostgreSQL; Redis + Celery worker.
- File storage: private local filesystem mounted with a persistent Docker named volume; no MinIO or cloud storage integration.
- Infrastructure: backend Docker Compose (`api`, `worker`, `migrate`, `postgres`, `redis`, optional AI and test profiles); the independent frontend Compose owns `web`. Local development only.
- AI: optional OpenAI Responses structured planning (disabled by default), or explicitly selected pinned local Ollama; server-only provider configuration and unchanged deterministic authority.

Start: open this folder in Codex and follow `codex/START_HERE.md`.

Fresh full-suite and browser results, resource bounds and remaining verification limits are recorded in [post-split regression](docs/34_POST_SPLIT_REGRESSION.md).

P09.2d is complete locally and adds [reviewed reference-photo patch matching](docs/35_REFERENCE_PHOTO_MATCHING.md): propose target pixels near a supplied camera using a previously reviewed photo of the same IFC version, inspect similarity/ambiguity and explicitly choose each pixel. This requires similar views and close calibration; semantic first-photo recognition and independent real-site accuracy remain unverified.

Offline reference-photo matcher evaluation is available in [the evaluation runbook](docs/36_PHOTO_MATCH_EVALUATION.md). It scores actual image proposals and abstentions against withheld target labels without starting services; the bundled example is synthetic, and full P09.2 real-site validation remains incomplete.

The generated concrete-textured IFC views and bounded matcher-v2 update are documented in [the current verification record](docs/37_TEXTURED_IFC_MATCHING.md). They supply reproducible synthetic calibration/labels and nine fixed local scale/rotation samples, not independent real-site accuracy or semantic recognition.

First-photo candidate appearance review: `docs/38_FIRST_PHOTO_CANDIDATE_REVIEW.md` explains supplied-camera selection, explicit OpenAI thumbnail consent, sampled visibility, strict uncertainty and verification limits.

[Predictive research](docs/39_PREDICTIVE_RESEARCH.md) evaluates supplied permissioned, project-separated historical cost/day records locally against a baseline and offers gated research-only forecasts; synthetic data establishes arithmetic only. [IFC placement editing](docs/40_IFC_PLACEMENT_EDITING.md) previews one isolated column translation, validates native vertices/quantities and creates a separately reviewed immutable revision with professional IFC/JSON handoff. Neither changes estimates, schedules or approvals automatically. Final executed checks and cleanup are recorded in [implementation closure](docs/41_IMPLEMENTATION_CLOSURE.md).

Use **Ask agent** in the bottom-right corner of any signed-in page to coordinate existing project operations through reviewed tools. No initial selections are required: a project page supplies context or the agent asks and resolves an authorized saved project. Account/authentication routes are excluded from its catalogue and dispatch. See [current agent UI](docs/45_REFERENCE_AGENT_UX.md) for the reference-style side panel and frontend verification. Questions, cited evidence and concept briefs now share that one chat; old assistant URLs redirect and saved interactions remain accessible there. Read [unified chat](docs/43_UNIFIED_AGENT_CHAT.md) and [agent workflows](docs/42_AGENT_WORKFLOWS.md) for usage, exact scope, confirmation rules and current acceptance status.

**Chat history:** the workspace menu now starts with **Getting started**, then **Projects** and **Chat history**. Open, rename or confirm deletion of your private chats from `/agent`; **Ask agent** remains available in the bottom-right corner. Contextual assistant links still open the dock. See [chat history and verification](docs/46_CHAT_HISTORY.md).

## GitHub checks

The Docker build context excludes common local credentials, private key files,
CLI settings, logs and editor metadata at any depth through `.dockerignore`.
Host virtual environments and generated Python/build outputs are also excluded.
Recursive rules follow [Docker's ignore syntax](https://docs.docker.com/build/concepts/context/#syntax).

In GitHub, open **Actions → Backend release checks → Run workflow** to recheck
a branch without creating a new commit. Pushes and pull requests also run checks.
Runs for the same branch cancel superseded work and use a 45-minute job limit.
Failure logs and container cleanup have separate 2- and 3-minute limits within
that budget; cleanup is best effort if the runner is cancelled or times out.
The workflow retains read-only repository permissions and local-only AI settings.

Every CI checkout sets `persist-credentials: false` so authentication is not
retained in local Git configuration for subsequent build/test steps; see the
[checkout input reference](https://github.com/actions/checkout/blob/v4/action.yml).

Open a workflow run's **Summary** page for the environment, backend release
command and cleanup outcomes. The final summary step also runs after failures
while the runner is available; cancellation or a job timeout can prevent it.
Frontend/browser acceptance and genuine AI evaluation run separately.
See [GitHub job summaries](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#adding-a-job-summary).

## Git line endings

Git ignores local package-manager credentials (`.npmrc`, `.pypirc`, `.netrc`),
SSH/CLI credential directories (`.ssh/`, `.aws/`), editor state, logs and archived
local history, including nested copies. Keep shareable configuration in the
tracked `.env.example` template.

Text files use LF line endings through `.gitattributes`, independent of local
Git settings. Image assets keep their original bytes. Existing files are not
rewritten by this change.
IFC fixtures also retain their exact source bytes for provenance checks.

The [2026-10-28 maintenance audit](docs/47_MAINTENANCE_AUDIT.md) records HTTP
error recovery, full-chat cancellation, dependency updates and verification limits.
