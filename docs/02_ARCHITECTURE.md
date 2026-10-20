# Technical architecture
## Modular monolith
- Separate frontend repository: Next.js/React/TypeScript, protected routes, same-origin API proxy, Tailwind and canonical Three.js/Fragments rendering. It owns its source, assets, Docker/Compose configuration and tests independently.
- This backend repository: FastAPI/Pydantic v2, async SQLAlchemy 2.x, Alembic/PostgreSQL and private local storage. Domain source is `app/`, migrations are `migrations/`, tests are `tests/`; Dockerfile, Compose, contracts, fixtures and scripts are repository-local.
- Worker: Celery + Redis for IFC parsing, model conversions, report generation and large simulations. Start sync deterministic small operations behind async-ready task abstraction.
- Storage: local Docker named-volume filesystem for private assets; bounded P02 rate CSV sources are retained as immutable PostgreSQL text with exact-byte hashes and source rows. Downloads always require authenticated project access. No cloud storage integration is implemented or required.
- AI: vendor-neutral LLM adapter with tool routing, schemas and tracing; no LLM required for core cost/schedule functions.

## API persistence and local file design
- FastAPI uses Pydantic v2 request/response models, SQLAlchemy 2.x async sessions, Alembic revisions and project-scoped authorization dependencies.
- Authentication: locally managed Argon2id password hashes and revocable HTTP-only opaque DB sessions with CSRF/Origin checks (ADR-013); no external identity service required.
- Docker named volume mounted at `/app/data/media` into both `api` and `worker`; PostgreSQL data on a separate named volume. Store file metadata in PostgreSQL, use UUID-based opaque disk names, enforce upload limits, verify hashes and content signatures, prevent traversal/symlinks.
- Files are never exposed by unprotected static routes. Authenticated FastAPI endpoints stream authorized files. Use temp file + atomic rename for writes. Back up DB and media together.
- Cloud storage and Google Cloud integrations are intentionally out of scope for now.

## Logical data flow
```
Concept form --> parameter validation --> canonical DesignSnapshot
IFC upload --> quarantined object --> parse worker --> canonical DesignSnapshot
                                         |               |
                                       warnings       BIM viewer asset
                                         |               |
                           Element + normalized units + provenance
                                         |
                                Quantity takeoff service
                                         |
             Rate Library --> BOQ / Estimate <-- Productivity + WBS template
                                         |
             Calendar + activity dependencies --> CPM Schedule
                                         |
                            Immutable baseline snapshot
                                         |
            Scenario changes --> recompute diff --> impact comparison
                                         |
                              Read-only AI explanation
                                         |
                              Reviewer / audit / export
```

## Boundaries
- `accounts`: organizations, users, organization memberships, passwords and sessions.
- `projects`: project context, calendars in P00, project memberships and scoped authorization.
- `audit`: transactional modification history shared by domain services.
- `models`: uploads, model versions, IFC extraction, viewer mapping.
- `design`: conceptual parameters, derived geometry/elements, version snapshots.
- `quantities`: unit conversion and takeoff. Treat geometry engine output as inputs; do not compute through LLM.
- `estimating`: cost library, assignments, itemized line items, allowances, estimate versions.
- `scheduling`: activities, calendars, dependencies, CPM, productivity models.
- `scenarios`: typed scenario modifications, versioned engine, immutable run results and differences.
- `assistant`: evidence retrieval, tool orchestration, response generation and evals.
- `reports`: review and export; modifications use the shared audit service.

## Crosscutting decisions
- DesignSnapshot stores provenance: `source_type` (concept/ifc), `source_version_id`, schema, parameters and normalization context. Each line item references the exact `design_snapshot_id`.
- Job lifecycle queued/running/completed/failed; idempotency key and retries safe; immutable results.
- Internal money: Decimal with currency; no currency conversion without explicitly sourced exchange rate; prices pinned to library version.
- Internal units: m, m², m³, count, working-day; source units stored and converted. Coordinate frame + IFC placements specified; never mix local/world frames silently.
- Postgres first for graph adjacency, no Neo4j unless measured need.
- Integrations via adapters; domain algorithms pure functions where possible for fast unit testing.

## Deployment
Backend Docker Compose runs postgres, redis, api, migrate and worker, with persistent named volumes for PostgreSQL, Redis and private media. Its stable project name is `construction-ai`. It creates `construction-ai-local` for API DNS `api`; the independent frontend Compose starts web and joins that external network after backend startup. No cross-project dependency or sibling build context exists. Include Docker health checks, Alembic migration command, local backups, .env configuration and fixture-driven tests. The authorized optional OpenAI inference exception is documented below; it does not add cloud storage or a managed application/database dependency.

## Design parity rule
Model visualization and quantities must come from the same canonical snapshot. A browser-only box that does not map to estimated components is a failed implementation.

## P01 concept slice
`design.router` checks project access and CSRF through the existing session dependency, then orchestrates `design.generator` and `quantities.calculator`. These pure functions normalize source metres/feet and emit bounded rectangular geometry and explicit gross quantities. The browser consumes canonical element dimensions/centers; it does not calculate takeoff.

`models.ModelVersion` owns project identity and ordinal/parent lineage. `design.DesignSnapshot` retains original input, SI parameters, engine, coordinate frame, assumptions, exclusions and semantic hash. `design.Element` stores canonical geometry/provenance; `quantities.Quantity` stores exact numeric results and missingness, each linked to the building aggregate element. All four tables are persisted atomically with an audit event. Project-row locking serializes ordinal assignment; a composite FK prevents cross-project parents.

PostgreSQL triggers reject updates, individual deletions and later appends to a saved version. Child inserts must share the creation transaction. The existing authorized whole-project deletion remains supported and removes concept rows; audit events remain. Preview requests generate the same canonical content without database writes. Revisions always create a new version and can branch from an older version; this is not the P04 baseline/scenario workflow.

## Implemented P02 estimating flow
`CSV + explicit source metadata -> estimating.csv_io -> immutable RateLibrary/RateItem -> saved DesignSnapshot/Quantity + explicit mappings -> estimating.calculator -> immutable EstimateVersion/EstimateLine -> BOQ UI/authorized CSV`.

The estimating module reads the design service and quantity records but never changes them. Pure Decimal arithmetic is isolated from authentication, persistence and export. Imports are bounded to 1 MiB / 500 rows; estimates contain every quantity from the selected P01 snapshot (four currently). These small operations return synchronous 201 responses; no Celery business job is introduced. Project row locks serialize import/estimate ordinals and coordinate project deletion. Database triggers enforce immutable roots/children and same-project snapshot/library references. Transactional audit records accompany each import/save. Original CSV bytes survive UTF-8 text round-tripping in PostgreSQL and are backed up with the database; source downloads are plain text attachments.

## Implemented P03 scheduling flow
`two CSVs + explicit source/demo metadata -> scheduling.csv_io -> immutable ActivityVersion/Activity/Dependency -> CalendarVersion + optional saved quantity snapshot + explicit productivity -> scheduling.calculator -> ScheduleRun/ScheduleLine -> Gantt/CPM evidence UI`.

Scheduling reads the design service; it does not import estimating or mutate source quantities. Exact Fraction arithmetic calculates integer daily durations; topological forward/backward passes calculate FS0 CPM. Calendar dates and immutable settings are independent of mutable project defaults. Imports (1 MiB each, 500 nodes/2000 edges) and runs (10000-workday horizon) are bounded synchronous 201 operations. No new dependencies or Celery business job. Row locks serialize project-wide ordinals. PostgreSQL triggers enforce immutable versions, same-project root references, same-graph nodes and snapshot-owned mapped quantities. Original CSVs are PostgreSQL text, backed up with the database; local media remains on its existing named volume. Resource scheduling remains deferred; P04 composes these read-only engines as described below.

## Implemented P04 scenario flow
`coherent saved concept + estimate + schedule -> scenarios.service -> immutable Baseline -> typed supported changes -> scenarios.calculator -> immutable ScenarioRun -> comparison UI / reports renderer`.

The scenario module composes the existing design, estimating and scheduling engines through read-only inputs. Capturing a baseline requires all three saved versions from the current project; the estimate must use the selected concept, and a quantity-mapped schedule must use that same concept. A fixed-duration schedule may have no concept reference. The baseline freezes project context, complete concept, estimate, schedule, rate library, activity graph, calendar, settings, source hashes and engine versions. It is a reproducibility boundary, not an approval.

Scenario creation calculates and saves one immutable run synchronously. It does not append changes to a mutable draft, create new source model/rate/graph versions or apply results to the baseline. Project locks serialize ordinals; PostgreSQL guards reject updates/individual deletion and cross-project or incoherent references. Audit events share the save transaction. Whole-project deletion retains the prior cascade/audit policy.

`reports` renders authorized stored scenario evidence as self-contained escaped HTML or full JSON. It does not recalculate, write artifacts to media, fetch remote resources or add a new service/dependency. Existing Docker volumes, backups and authentication remain the runtime foundation. Approvals and resource scheduling remain future phases. IFC input is implemented separately in P05 below; optional read-only AI is the P06 slice below.

## Implemented P05 model-first flow
`authenticated plain IFC4 upload -> private source asset + durable IfcImportJob -> current-permission worker claim -> isolated IfcOpenShell parser -> immutable ModelVersion/DesignSnapshot/Element/Quantity + private canonical mesh -> IFC page/Fragments selection -> explicit existing estimate engine`.

The API validates size/STEP signature/schema and stores an opaque UUID source on the shared private media volume. A persistent PostgreSQL job records source/idempotency/attempt/state. Project locking bounds active queued/running imports to20 per project across new uploads and explicit retries. Capacity rejection returns429 without retaining a new source; replay of an identical existing idempotency request returns its job without consuming capacity. Existing Celery/Redis dispatch work; the worker rechecks the requesting user's current organization/project write access at claim and publication. Parsing occurs outside database transactions in a restricted child process. Atomic publication saves the immutable version, snapshot, elements, all quantity evidence, completed job and audit together. Crashes/revocation/malformed/unsupported models produce bounded explicit failed states; there are no partially published model versions.

The parser uses pinned IfcOpenShell0.9.0 native geometry and actual IFC occurrence quantities/declared units. Seven separate slots per physical element expose authored net/gross volume, authored net/gross area, authored length, observed entity count and qualified geometry-derived volume. Missing/invalid/ambiguous measurements remain null. Source placement/units and IFC world Z-up are retained; the viewer receives SI meshes with a common-origin Y-up transform. Geometry failure preserves usable authored quantities and exposes warnings.

The web uses `@thatopen/fragments`3.4.8 with pinned peer `web-ifc`0.0.77 and existing Three.js0.186.1. The peer satisfies the package contract; it does not parse IFC in the browser. It loads an authenticated canonical mesh attachment, converts those same stored meshes to Fragments, and maps EXPRESS IDs to exact stored element UUIDs. The matching Fragments worker is copied at build and served at `/vendor/fragments/worker-3.4.8.mjs`; no CDN/browser IFC parser or remote asset fetch is required. Accessible element/QTO/property tables survive WebGL unavailability.

Separate IFC DTOs/routes keep existing concept contracts and concept-only scheduling/scenarios unchanged. IFC estimates reuse the exact existing cost engine and explicit compatible-unit dispositions/reasons/additions; every quantity receives a disposition and coverage remains visible. IFC schedule/scenario geometry remains unavailable. P06 reads saved IFC evidence without editing or recalculating it. Persistent PostgreSQL and private media volumes, local backups and current authorization are unchanged; no cloud/service integration is added.

## P06 local grounded assistant
`explicit project/source selection -> server-authorized evidence retrieval -> bounded selected-provider structured plan -> server validation/exact source claims -> immutable AIInteraction + audit -> citation/history UI`.

`assistant` reads existing project, concept/IFC model, estimate, schedule and scenario services. It does not compute geometry, quantity, price, duration or deltas. Each request selects one source explicitly; server code independently authorizes/scopes its records and assembles saved values, status, methods, hashes and citation links. Source labels/reasons/properties are untrusted data. The private model plan selects bounded integer indexes from a request-specific allowlist and intent/limitation enums; trusted code maps them to durable fact IDs; it cannot supply answer prose, business numerical values, URLs, SQL, arbitrary tool names or domain writes. The server renders cited claims from exact stored facts. Unsupported/invalid/fabricated plans fail explicitly; unavailable values stay unavailable.

A separate brief path chooses exactly 12 nullable source-clause indexes in fixed field order. A request-specific schema limits each position to role/literal-verified eligible clauses; trusted code extracts original field literals and exact quotes. The server verifies quoted literal values, units and template and validates any complete candidate through the existing `ConceptInput`. Partial drafts retain missing fields and questions without inferred defaults. A human reviews and edits the draft, then uses normal P01 preview and save; extraction never saves a design automatically.

Trusted API configuration selects OpenAI Responses (`AI_PROVIDER=openai`, `AI_MODEL=gpt-5.4-mini`) or explicit local Ollama (`AI_PROVIDER=ollama`, `AI_MODEL=qwen3:1.7b`); `AI_ENABLED=false` remains the default. The user-authorized hosted inference exception sends only the bounded selected context/question or brief to fixed `api.openai.com`, using a server-only key, strict indexed plans and `store: false`; it adds no cloud storage. There are no retries or provider fallbacks. The optional local `ai` profile retains pinned Ollama, persistent weights, internal-only inference and cloud disabled. Its separate bootstrap downloads weights without project content. Core health, saved evidence and calculations remain usable without inference. OpenAI readiness is configuration-only and performs no network probe. Inference retains one global/per-project active request, 150-second Redis leases and six attempts per project per minute. Current configuration and verification limits are in `docs/29_AI_PROVIDER_CONFIGURATION.md`; historical genuine local results remain in P06 verification.

The evidence tool `saved-project-evidence/1.0.0` caps full bundles at 64 facts and 32 KiB; answer requests target at most 6 KiB for their combined system instructions, context and dynamic schema, within the shared 8 KiB provider limit, with visible omission. The server adds required saved summaries/coverage/missingness to valid selected claims, so a model cannot silently omit retained unresolved scope. HTTPX 0.28.1 is promoted to a pinned runtime dependency for the local transport.

Only validated interactions, traces and audit persist, atomically and immutably. Publication reevaluates current session and project permissions after model latency. History GETs require current project membership. No model/source changes, approvals, background autonomous agent or provider-triggered resource fetching are introduced.

## P07 IFC revision comparison and review

`two explicit saved IFC versions -> models comparison service -> immutable GUID/property/quantity evidence -> append-only human review -> reports renderer`.

Comparison reads two distinct immutable IFC imports in the authorized project. A valid GUID must identify exactly one eligible occurrence in each selected version before it can form a pair. Original GUID evidence is retained, including collisions whose canonical `external_guid` was cleared during import. Missing, invalid or colliding identities remain unmatched or ambiguous; the service does not infer correspondence from names, STEP numbers, geometry or property similarity. A GUID match is source correspondence, not proof that the author intended the same physical object.

The pure comparison algorithm examines the bounded saved occurrence attributes, scalar properties and normalized quantity records. It never reparses IFC, reads viewer meshes, edits a model or calls the estimate, schedule, scenario or AI engines. Its immutable result pins both sources, hashes, algorithm and report versions, row identities, warnings, unresolved cases and a recalculation-required flag. Candidate cost or schedule effects are notices requiring separate recalculation and review, not calculated impacts or automatically identified estimate lines. Any new pricing or schedule uses its existing explicit workflow.

Human reviews are separate append-only records over the frozen comparison. Only current reviewer, manager or admin roles may append them. Each append names the expected latest review, so concurrent writers cannot overwrite a decision. Neutral comments retain the preceding decision. Approval is explicit and blocked by ambiguous or unmatched comparison entries; it never applies a revision, changes calculated results or certifies a building. Audit is atomic with persistence. Current project authorization protects every comparison, review and report request.

`reports` renders stored comparison evidence as escaped self-contained HTML or full JSON. Omitting a review selects the immutable comparison-only report; selecting a review freezes the chain through that exact record, excluding later appends. Rendering does not recalculate or write files. Existing PostgreSQL and media volumes remain the local persistence foundation; no service, dependency or external integration is added.

## P08 case-study and release boundary

P08 composes the existing vertical slices rather than adding another calculation engine. The authenticated getting-started guide links to current project workflows, preserves role boundaries and performs no domain writes. Demonstration preparation is explicit and isolated in a labelled synthetic workspace/project; normal startup remains unseeded. Scripts use existing authenticated public APIs, preserving ordinary validation, immutable versions, provenance and audit rather than inserting application rows directly.

The case-study browser workflow exercises conceptual input, explicit CSV pricing, fixed or explicitly mapped durations, frozen scenario evidence and report downloads. IFC imports/revisions retain their existing worker sandbox and bounded comparison/review rules. Optional genuine local inference is a separate stage; skipped or unavailable AI remains explicit and does not invalidate deterministic saved evidence. Benchmark output describes the actual measured browser/API scope, fixtures, versions, samples and failures. It does not establish engineering correctness outside supported rules, market validity, production throughput or human time saved.

The release target remains local Docker Compose with persistent database/media/model-weight volumes. Repository CI runs local services and checks; a configured workflow does not prove a hosted execution or authorize external deployment. Existing backup/restore and migration procedures remain authoritative. No cloud platform, storage service, new domain authority or later-phase SiteTwin behavior is introduced.

## P09.1 SiteTwin evidence boundary

The separate `sitetwin` module owns immutable photo/observation records and append-only human reviews. An authenticated multipart create publishes a photo and its manual description atomically after bounded image validation. Project roles and CSRF checks are reused; publication and review recheck current permissions under project/session locks. Source files and metadata-stripped PNG previews use opaque keys on the existing private media volume. Private download/preview routes verify exact bytes and current project access; no public image directory or image CDN exists.

Each observation retains uploader-declared time/location, explicit demo classification, actor identity, original filename/media type/byte hash, canonical preview metadata and a content hash. Capture metadata is not independently verified. Review chains retain the selected observation hash, actor, decision, prior review ID/hash and explicit verification confirmation. Comments retain the preceding status; stale submissions must refresh. Database constraints/triggers enforce immutable same-project evidence; authorized project deletion removes metadata while private files follow the existing retention policy.

SiteTwin reads shared authorization/storage/isolation helpers and never imports domain calculation engines or writes models, estimates, schedules or scenarios. The first slice performs no vision inference, image/model registration, automated progress measurement or engineering approval. Later slices require independently defined data/evaluation contracts.

## P09.2a supplied-calibration registration boundary

`private observation + immutable IFC model/mesh -> SiteTwin supplied-camera validation -> deterministic world-to-camera projection -> immutable registration -> overlay/residual table + append-only human review`. This reads shared model/storage contracts and never edits IFC, design quantities, estimates, schedules or scenarios. No added service, model download or dependency is required. Authenticated reference-vertex pages expose bounded canonical mesh indexes and their inverse-transformed IFC engineering-world SI coordinates. Intrinsics and pose are supplied by the user; calibration estimation, rectification, lens distortion, occlusion, automatic correspondence/detection and real-world accuracy evaluation remain pending. See [registration workflow](28_SITE_REGISTRATION_RUNBOOK.md).

## P09.2b pose preview boundary

`SiteTwin pose request -> current write authorization -> shared verified photo/native-IFC source resolution -> pure bounded pose_engine -> transient calibrated camera/projection preview`. Known intrinsics and manual pixel/native-vertex matches are the only inputs; world points always come from the pinned local mesh. Explicit use and normal registration save remain separate actions. No task, persistence schema, external inference or source mutation is added. Numerical support and review limits are documented in [camera-pose preview](31_CAMERA_POSE_PREVIEW.md).

## P09.2c pose-guided corner-suggestion boundary

`supplied full camera + selected native IFC references -> current write authorization/verified source resolution -> local canonical-preview grayscale and bounded corner_engine patches -> transient unselected candidate overlay/table`. The detector uses deterministic NumPy minimum-eigenvalue corner responses near supplied-camera projections; it performs no semantic correspondence, visibility inference or camera fitting. Raw responses/distances are not confidence. Native world coordinates are server-resolved, transparent previews are unsupported, and shared candidate pixels stay explicitly ambiguous. Only an explicit per-row choice fills an observed pixel; the UI clears stale solver/suggestion state, retains the camera for manual review and requires renewed confirmation. Existing immutable save/review remain separate. No dependency, database schema, job, provider call or external transfer is added. Executed checks and limits are in [corner suggestions](32_SITE_CORNER_SUGGESTIONS.md).

## Independent application repositories

The workspace contains only `construction-backend` and `construction-frontend`, each a self-contained repository with Docker/Compose, CI, tests, contracts/fixtures and docs. Backend code lives directly in `app/`; no shared parent repository, sibling source checkout, bind mount or submodule is needed. Backend integration/CI is independent of UI checks. Full browser acceptance uses the two running services and the API contract, not a filesystem dependency. Existing backend secrets and volume identities are retained. The old parent Git history is privately archived in ignored `.local-history/legacy-workspace.git`; no commit/push accompanies the move. Current startup/layout and fresh split evidence are in [repository layout](33_REPOSITORY_LAYOUT.md). Historical ledgers retain their original `apps/api`/`apps/web` commands and results.

## P09.2d reviewed-reference photo matching boundary

`match_service` checks current write scope, a verified immutable source registration/review chain, both private photo sources/previews and the same native IFC version. `match_engine` performs bounded local zero-mean normalized cross-correlation; `match_schemas` returns transient proposals/abstentions and separate source/target provenance. The independent frontend exposes explicit reference-label copy, matching preview and individual pixel use, followed by renewed confirmation and existing save/review. No provider, persistence schema, domain calculation or source record changes. See [method and limits](35_REFERENCE_PHOTO_MATCHING.md).

The bounded matcher-v2 follow-up searches nine fixed reference scale/angle samples and returns the winning sampling diagnostics; it does not estimate physical scale/pose or semantic IFC identity. Generated native IFC views remain synthetic development fixtures. Current method, verification and retained errors are in [textured IFC matching](37_TEXTURED_IFC_MATCHING.md).

First-photo review remains inside SiteTwin: pure native-triangle visibility, strict transient schemas/service, and image review over the existing fixed provider transport/limiter. Inference spans no SQL transaction; current access and immutable source hashes are rechecked before results are returned. The frontend owns independent consent and stale-request handling. See `docs/38_FIRST_PHOTO_CANDIDATE_REVIEW.md`.

## Bounded predictive research and native IFC edit extensions

`predictions` owns supplied historical research schemas, local log-OLS fitting/evaluation and transient forecast responses; it has no provider or persistence path into financial/scheduling authority. `models/edit_*` owns explicit preview/apply orchestration and resource admission; `models/ifc_editor` is child-only native code invoked by the existing sandbox. Generated IFC bytes enter the normal private upload/durable import pipeline, with immutable job parent/proof, child model linkage, audit and frozen snapshot provenance. Common current-session/role publication authorization lives in `projects/publication`; site workflows retain a compatibility import. The frontend exposes research under project overview and native edits under IFC models; exact canonical long-work POST routes use a 130-second proxy budget. Existing P07 attribute/quantity comparisons retain the edit proof and display its separate placement scope, with explicit professional handoff and no automatic approval. See docs 39–41 for algorithms, boundaries and actual verification.

## P10 orchestration boundary

`app/agent` is the backend-owned orchestration module over the existing authenticated route modules, with durable private state in PostgreSQL and attachments in the media volume. It does not import calculation engines or replace domain validation. Its allowlist/schema catalog, fixed ASGI dispatcher, current-session checks, bounded structured planner and durable confirmation/uncertainty state are described in `42_AGENT_WORKFLOWS.md`. The independent frontend owns `/agent` and the console; both repositories carry API contract 0.10.0. No new framework, storage service, background agent or messaging transport is required.
