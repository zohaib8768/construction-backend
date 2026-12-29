# P10 — channel-independent project agent

> **Superseded in part (2026-12-09):** the planner, Continue-workflow and global-lock behaviour below are replaced by native tool calling. See [doc 48](48_AGENT_V2.md). The safety gates in this document still apply.

Implementation acceptance contract (2026-10-19). WhatsApp and other messaging transports are outside this slice.

The agent must use the existing authenticated application operations, not a second calculation/geometry engine. Its bounded catalog covers project administration, concepts, notes, IFC import/jobs/editing, rates/estimates, activities/calendars/schedules/baselines/scenarios, comparisons/reports, observations/registration/candidate review and predictive research. Account login/registration/logout and interactive 3D/camera point selection remain dedicated UI operations; the agent accepts their explicit saved IDs/coordinates. No engineering certification or unsupported authoring becomes available.

Acceptance gates:

1. Owner-private durable conversations have an explicitly selected authorized project (or workspace context for project listing/creation). Context changes invalidate pending proposals. Current session, organization and project roles are rechecked after inference and before action execution.
2. Only catalogued methods/paths are callable. Validated parameters bind the selected project. No arbitrary URL, shell, SQL, network tool, model-supplied credential or hidden project override. Existing endpoint validation and permissions remain authoritative.
3. Read tools run automatically. All POST/PUT/DELETE operations produce durable, expiring proposals with exact input hashes, explicit confirmation and cancellation. Human review/hosted-image consent fields require individually checked acknowledgements. LLM output cannot approve itself. Duplicate confirmations do not replay writes; interrupted writes become uncertain and require reconciliation rather than automatic retry.
4. Model planning uses the existing configured OpenAI default or explicitly configured Ollama transport, bounded structured plans, no provider fallback. Tool results retain exact values/provenance; model prose is labelled guidance. Inference failure saves a recoverable event, never a fabricated success. Uploaded bytes are not included in text planning.
5. Bounded local attachments can supply multipart tool inputs by conversation-owned UUID and verified checksum. Report/source/download tools return authenticated application links. Background IFC jobs are inspected using existing job tools; no extra always-on agent worker.
6. Web console supports conversation/project selection, chat/continue, tool schema inspection, editable explicit tool proposals, attachments, result/artifact links and confirm/cancel. Grounded assistant tools remain available; doc 43 supersedes the original separate-screen navigation with one canonical chat.
7. Tests cover genuine deterministic domain execution, owner/tenant/project isolation, current role/session changes, stale/duplicate confirmations, invalid/unknown tools, prompt-injected routes, attachment scope and integrity, bounded context/provider errors, UI behavior and browser acceptance. Provider transport tests are explicitly mocked; genuine-model accuracy is a separate opt-in evaluation.

Architecture: `app/agent/` owns orchestration, catalog, conversations/actions and local attachments. It dispatches to a fixed in-process ASGI adapter using only the current request's authenticated cookie/CSRF headers. Tokens are never persisted or sent to the model. The catalog is derived from an explicit allowlist of existing API route modules, using their request schemas; new modules are not silently enabled. Domain modules retain business rules. Conversation state is local PostgreSQL, attachments the existing media volume. No new framework dependency or cloud storage.

The planner emits a validated decision (inspect a tool schema, request a tool, ask for missing inputs, or finish). This is an application-specific structured plan, reused across configured providers, rather than hosted tools or provider-managed conversations. Reference: [OpenAI function calling](https://developers.openai.com/api/docs/guides/function-calling).

## Use the agent

Start the backend and frontend independently using each repository's README, then open **Project agent** in the workspace sidebar (`/agent`). Create a private conversation and select its project. Workspace context supports listing/creating authorized projects. Switching project cancels pending actions and starts a fresh visible context; earlier context events remain in PostgreSQL but are excluded from both the returned conversation and model history. Context changes never grant access to another project.

Describe the task and supply required dimensions, currency, saved IDs, dates or review decisions. The model discovers a tool group and its actual request schema, then selects one operation. If it skips schema discovery, the server saves the real schema and requests a fresh bounded decision without executing those inputs. Reads execute immediately. A write displays **Review proposed action**, exact validated inputs, a SHA-256 input hash, expiry and review checkboxes. Check every relevant acknowledgement and choose **Confirm action** or **Cancel action**. The model cannot confirm. After a completed action choose **Continue workflow** to plan the next step from saved results. No background model loop runs on page load or after confirmation.

For a broad progress question, the planner can request independent schedule, concept, IFC and scenario reads together. It validates the entire batch before executing any request, retains its turn lease across the reads and rechecks authorization before saving each result. Earlier results can resolve references such as “it.” An answer about current status needs evidence from the current turn. If the turn runs short of planning steps, it uses the remaining response opportunity to summarize what it verified. When synthesis fails, the chat still shows the available evidence and identifies the answer as partial. Questions about genuinely missing inputs and the separate confirmation for writes still apply.

Use **Explicit tool panel** to inspect a schema and supply JSON directly, including when AI is disabled/unavailable. Arguments have `path`, `query`, `body` and `files`; the server always binds `project_id`. Upload CSV/IFC/TXT/JSON/JPEG/PNG through **Local attachments**, then use `files: {"file": "attachment UUID"}` for multipart tools. Form `metadata` is a JSON string validated against the displayed embedded schema. For a large JSON body use `body_attachment: "UUID"`; for a research dataset use `body_attachment_field: "dataset"` plus the remaining explicit fields in `body`. The server parses the file locally, validates all inputs and shows the exact expanded proposal. Parsed attachment bodies are omitted from subsequent text-planning history regardless of size; only source metadata/hash remains.

The console retains exact saved tool fields, source/response hashes and authenticated download links. Large results show bounded facts with an explicit omission notice. **Check import job** reads the real durable Celery job after an IFC upload/edit/retry; a queued job is never represented as a completed import. Refresh saved state after interrupted requests. Uncertain actions cannot be replayed: inspect current records/job status before preparing another action. Selecting a catalogue entry does not override any domain support limit.

## Coverage and API contract

The allowlisted catalogue currently contains **86 operations across 16 route modules**: project CRUD/membership, notes, concepts, rates/estimates/BOQ, calendars/activities/schedules, baselines/scenarios/reports, IFC imports/jobs/source/viewer/editing, revision comparison/reviews, source-grounded answers/briefs, observations/photo previews, calibration/registration/pose/corner/match/candidate review and predictive research. Binary reports/source files use authenticated links, not model-forwarded bytes. The UI still handles sign-in, account credentials, organization invitations, interactive viewing and manual camera/point selection. Geometry, historical accuracy and engineering restrictions remain those of their existing modules.

API version **0.10.0** adds nine agent paths under `/api/v1/agent/`: tool catalogue/schema, conversation collection/detail, context, messages, explicit tools, action confirm/cancel and attachments. Both independent repositories retain byte-identical `contracts/openapi.json`. Session cookies, trusted Origin and CSRF are required; integration adapters must reuse these authenticated semantics rather than expose an unauthenticated bot endpoint. No channel adapter is installed.

## Persistence, concurrency and limits

Alembic `f45d20c81be2` follows `e34c19b70ad1`. It adds `agent_conversations`, `agent_events` and `agent_attachments` with scoped ownership/FKs, revision, unique client request IDs, finite event states and expiring execution leases. Domain migrations/tables remain owned by their original modules. Downgrade removes only agent metadata; backed-up domain records and media bytes remain. Stop writers and back up PostgreSQL/media before a data-bearing downgrade. Whole-project deletion cascades its currently linked conversations; audit remains and private bytes follow the existing media retention policy. Deleting a conversation explicitly removes its owned attachment files without deleting saved domain records.

The current project picker loads the first 100 authorized projects; the agent context API accepts any authorized project UUID.

Limits: 100 conversations per user/organization; 300 retained events per conversation; latest 100 events in the selected context returned and latest 20 used for planning; 30 attachments/100 MiB total per conversation, with each file/combined tool files bounded by the configured upload limit. Proposals expire after 15 minutes and execution leases expire after 180 seconds. Each turn has a 120-second deadline, at most six planning decisions plus one answer-only decision, and at most eight reads with up to five per batch. Redis manages global and per-project inference admission. The planner can cite up to 12 of 64 scalar facts across results. Full retained tool JSON is bounded to 64 KiB. OpenAI planning context is bounded to 23,000 bytes and its full provider envelope to 32 KiB. Ollama retains its 8 KiB envelope and 4,600-byte planning context.

Client request IDs deduplicate the same message/tool request and reject changed inputs under a reused ID. Confirmation locks/claims the action durably before invoking a separately committing domain endpoint; duplicate or concurrent confirmation never repeats the operation. Stale session/role/project/context/input hashes reject execution. Post-inference and post-execution access checks prevent publication to a revoked session. Interruptions/possible post-commit failures become uncertain rather than pretending exactly-once execution across an HTTP/DB boundary. Attachment UUID ownership, project scope, regular-file checks and checksums are revalidated before dispatch.

## Verification — 2026-10-19

The final verification ledger follows. Historical doc 41 results do not verify P10.

| Gate | Executed result |
| --- | --- |
| Full backend aggregate | **950 passed in 962.05 seconds**, before the last agent review fixes/four additional regressions. Included PostgreSQL/Redis integration, migration head → base → head/drift, contracts, security and native domain cases. |
| Final affected backend | **34 agent cases passed in 23.65 seconds** after all agent fixes, including nullable/default collection queries, every eligible default collection-read tool, context evidence isolation, small JSON attachment omission, skipped-schema recovery and concurrent confirmation. The full aggregate was not repeated after these isolated agent changes. Ruff lint/format passed for all 173 Python files. |
| Backend tooling | **206 passed in 65.18 seconds**; all 13 tooling files passed Ruff lint/format. |
| Final frontend | **216 passed across 17 files in 68.26 seconds**; ESLint, TypeScript and bounded production Next build passed. Existing revision test fixtures emitted duplicate-key warnings without failures. |
| Browser regression | **Six passed together in 1.9 minutes**, one optional live Ollama case skipped: two new agent workflows, existing saved assistant/mobile, native IFC viewer/import/estimate and native translation/handoff. Existing native-edit acceptance now waits for the exact new job/model instead of a potentially stale displayed completed status. |
| Final agent browser | **Two passed in 19.6 seconds** on final production UI/API, including the default project-list tool, confirmation, file integrity/download, saved state, IFC Celery job and mobile no-overflow. Final ESLint/TypeScript checks passed again after the last browser assertion. |
| Populated migration | Downgrade to `e34c19b70ad1` and re-upgrade/check preserved **32 existing domain-table fingerprints and 24 private-file hashes**. Four disposable agent conversations were deliberately removed by downgrade and stayed absent after re-upgrade. |
| Runtime/native/worker | Release gate passed **ten read-only HTTP checks, zero mutations** across API/frontend. Alembic reported no drift; IfcOpenShell **0.9.0** loaded; one Celery worker returned pong. The final rebuilt runtime repeated the ten read-only checks successfully before cleanup. |
| Compose/contracts | Canonical backend validation passed with a synthetic env-file path, eight configured services; independent frontend `.env.example` config passed. OpenAPI **0.10.0**, 86 paths, byte-identical copies. |
| Mobile review | Agent screenshot inspected at 390px. Tables scroll within their container; source links, exact proposal inputs, attachment hashes and messages remain contained. Native edit/handoff mobile also passed in the browser regression. |

An initial tooling run omitted the tooling harness's documented `/fixtures` mount and failed with missing fixture files; the corrected complete run above passed. The first browser run exposed an insufficient wait before uploading in the test, a duplicate bounded fact selector and a stale initial-import status in native-edit acceptance; the corrected regression passed. A final query regression caught removed `ModelField.required` in pinned FastAPI; validation now uses `field_info.is_required()`, omits null query values on the wire and passes all final agent cases. These earlier failed attempts are not counted as passing gates.

## Reproduce the verification

Normal entry points remain backend `./scripts/check.sh` and frontend `./scripts/check.sh`, production `docker compose build web`, and `./scripts/check-integration.sh agent.spec.ts assistant.spec.ts ifc.spec.ts` against a suitable disposable test backend. Do not enable optional live-AI flags for deterministic acceptance. Equivalent component commands executed here were:

```sh
# Backend: isolated *_test PostgreSQL database, Redis and private temporary media.
ruff check app migrations tests scripts/seed_demo.py
ruff format --check app migrations tests scripts/seed_demo.py
pytest -q --maxfail=1 --tb=short -p no:cacheprovider
pytest -q tests/test_agent.py tests/test_agent_planner.py --maxfail=1 --tb=short -p no:cacheprovider
pytest -q -p no:cacheprovider /checks/tests
alembic check
python /checks/check-release.py runtime --api-url http://localhost:8000 --web-url http://web:3000 --contract /app/contracts/openapi.json
# Frontend: separate pinned cached dependency environment.
npm run lint
npm run typecheck
npm test -- --run
npm run build
playwright test agent.spec.ts assistant.spec.ts ifc.spec.ts --workers=1
```

Acceptance used a separate temporary Compose project and databases, not the normal data-bearing stack. Current backend source ran on the previously installed pinned dependency image; a clean canonical backend OS/dependency rebuild was not performed. Frontend checks reused cached pinned npm dependencies; fresh production output and runtime packaging were built and used in real Chromium acceptance. Existing host Chromium was reused without downloads. Backend checks were bounded to one CPU/768 MiB, frontend checks/build to one CPU/1 GiB with a 640 MiB Node heap; test PostgreSQL/Redis and one worker were shared only by isolated QA namespaces. No model service/download or extra agent worker was started. Hosted CI and broad genuine-model reliability remain unverified.

## Cleanup

Completed: removed the temporary QA project/network, PostgreSQL/media volumes (including test/smoke databases), runtime/helper/build containers, all three frontend QA tags and recorded prior QA images, and temporary tooling/browser/report files. Inventory confirmed no remaining `construction-agent-*` container/image or QA volume. The normal `construction-ai` data/media/Redis/Ollama volumes, original application images, private `.env`, ignored legacy history and unrelated running services were preserved. Shared Docker build cache was retained to avoid pruning unrelated work. Changes are not committed or pushed in this task.

Genuine OpenAI evaluation was separately authorized. The initial approved call failed strict envelope validation (`invalid message count`); a single diagnostic returned one valid final plan. After explicit approval for up to eight additional requests, two requests hit a skipped-schema discovery failure. Five further requests successfully inspected/read the synthetic project and rendered saved evidence, then asked for confirmation instead of preparing the requested rename proposal. **Seven of the eight additional requests were used**, with no further calls, write confirmations or photo transfers. The served snapshot was `gpt-5.4-mini-2026-03-17` under the configured `gpt-5.4-mini` alias. This verifies a genuine read and safe abstention, not an end-to-end genuine write proposal or broad model reliability. Discovery recovery and a clearer proposal/confirmation prompt were added; the final prompt clarification was not rerun live. Deterministic/scripted provider tests and actual domain/browser execution remain separate evidence.


## Chat reliability — 2026-11-11

Changed `app/agent/planner.py` and `app/agent/service.py`, with regressions in
`tests/test_agent_planner.py`. Planner prompt version is `project-agent/1.2.0`.
The provider's structured schema now limits tool identifiers to discovered groups
and exact tool names. `finish` is unavailable without a completed tool result,
and the server independently rejects evidence-free completion. Error feedback
distinguishes invalid inputs, capacity, unavailable services and timeouts without
exposing raw transport details. Audit failures retain a status code. Conversation
reads include each event's client request ID for optimistic-message deduplication.
All existing authorization, read-only execution, proposal confirmation and
account-module exclusion boundaries remain in force. No database migration or
provider/model setting was changed. Schema constraints follow the
[official OpenAI Structured Outputs documentation](https://developers.openai.com/api/docs/guides/structured-outputs).

Verification: the isolated test database passed all **147** cases in
`tests/test_agent.py`, `tests/test_agent_planner.py` and
`tests/test_openai_provider.py` using `docker compose run --build --no-deps --rm
-T test pytest -q` with those paths. The test fixture exercised migration
head/base/head/check. Ruff lint/format for the agent and planner tests passed;
`docker compose exec -T api alembic check` found no schema drift. Normal API,
worker, PostgreSQL and Redis restarted healthy with existing data volumes.

The user-approved live browser test sent one “Show my projects” turn to the
configured OpenAI model. Four distinct Responses requests, one successful
authenticated project-list GET and zero non-GET tools completed in **9.034 s**
between the saved message and final guidance. The real project card appeared
and the panel returned to ready with an empty composer. No photo transfer or
project mutation was performed. This is a small genuine-model smoke test, not
full model-accuracy evaluation. The full backend aggregate/native/worker suites
were not rerun for this orchestration-only change.

## Project conversations

The configured planner handles ordinary chat messages. It receives the schemas
for the authorized project list and scoped project details, so it can choose
these reads in a single decision. When a follow-up refers to the sole project
in its last list, the planner can select that saved project and read its
current details. The agent proposes changes through the existing confirmation
flow. Completed replies include model-written prose and validated references
to exact tool results. OpenAI retries connection setup once within the request
deadline.
