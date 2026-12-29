# Assistant provider configuration

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: implemented and verified locally, 2026-10-15. Executed checks and limitations are recorded below. No OpenAI API key is available for this change, and no genuine OpenAI request or quality evaluation is claimed.

## Disabled-by-default configuration

The application, PostgreSQL, Redis, workers and private file storage continue to run locally with Docker Compose and persistent volumes. The user authorized optional hosted OpenAI inference as a specific exception; no cloud storage, hosted database or application deployment is introduced. Saved evidence, existing history, geometry, quantities, estimating, scheduling and scenarios remain usable with AI disabled or unavailable.

The template contains:

```dotenv
AI_ENABLED=false
AI_PROVIDER=openai
AI_MODEL=gpt-5.4-mini
OPENAI_API_KEY=
```

Keep the real key only in the retained private gitignored `.env`. Compose supplies it to the API server, not the web/browser, worker or test services. Never use a `NEXT_PUBLIC_` key, embed it in screenshots/receipts, pass it as a CLI argument or print rendered Compose configuration. Configuration selects the provider/model; user requests cannot override them.

## Enable OpenAI

Set `AI_ENABLED=true` and `OPENAI_API_KEY` privately, retain `AI_PROVIDER=openai` and `AI_MODEL=gpt-5.4-mini`, then recreate the API:

```sh
docker compose up -d --build api
```

Change `AI_MODEL` in `.env` to another OpenAI model supporting Responses and strict Structured Outputs, then recreate the API; no source edit is needed. The integration uses the existing Python FastAPI/Pydantic application and HTTPX client directly, without a new agent framework or SDK dependency.

No local model download or `ai` profile is required. Open a project's assistant and inspect status. **Ready** (`available:true`) means that AI is enabled and a key is configured; the status endpoint performs no OpenAI network request. It does not establish valid credentials, billing/limits, model access, connectivity or output quality. Those are checked only by an actual requested answer/brief. A disabled or failed provider leaves saved evidence and deterministic workflows available.

An enabled requested call sends the bounded selected evidence projection plus question, or the supplied brief and verified clause context, to fixed `https://api.openai.com/v1/responses`. Saved selected evidence can include imported text/labels and exact values. Raw IFC/mesh/photo files, database dumps and private file assets are not uploaded. Select context with this disclosure in mind; the local application boundary does not make hosted inference local processing.

The Responses request uses strict JSON-schema structured output, `store:false`, `stream:false`, at most 4096 output tokens and an empty hosted tool list. The transport retries connection setup once within the existing time limit. `store:false` disables Response storage for later API retrieval; it is not a claim about every provider retention policy. The API independently checks the completed response, returned model, strict JSON, schema, eligible indexes and usage before publishing a validated interaction. Refusals, incomplete/invalid plans, network/access errors and limits produce curated failures rather than fabricated answers. The [official model page](https://developers.openai.com/api/docs/models/gpt-5.4-mini) lists Responses and structured-output support; request/schema behavior is documented in [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses) [Responses migration guidance](https://developers.openai.com/api/docs/guides/migrate-to-responses?lang=javascript) and the [Responses create reference](https://developers.openai.com/api/reference/resources/responses/methods/create).

The parser skips intermediate `commentary` messages and validates the single completed final message. A missing or ambiguous final message produces a retry prompt. The API logs the validation category without recording provider text. [OpenAI message phases](https://developers.openai.com/api/docs/guides/latest-model?model=gpt-5.4#new-phase-parameter).

## Keep deterministic authority

Answers select indexes into one server-authorized saved evidence source. The server maps them to exact saved facts, units, missingness and citation URLs, and renders the answer. The model cannot supply business numbers, citations, free-form calculation results, SQL or arbitrary tool arguments.

Briefs select a verified clause index or null for each of 12 fields. OpenAI's wire schema uses required named fields with per-field eligible-index/null enums, rather than Ollama's tuple-style `prefixItems`; both map to the same internal validated field order. Trusted code extracts source literals/quotes, reports missing/conflicting inputs and validates any complete candidate against the existing conceptual form. Normal write permissions and explicit human review still govern preview/save. Neither provider edits sources, calculates cost/time, approves work or saves a model automatically.

Evidence remains limited to 64 facts and 32 KiB. Answers target a 6 KiB instructions/context/schema budget within the overall 8 KiB provider envelope; responses are bounded to 64 KiB. Total inference has a 120-second deadline, with a 5-second connection timeout. Redis allows one active inference globally and per project, 150-second leases and six attempts per project per minute. Brief input allows at most 64 clauses of up to 256 characters each. Truncation/missingness is explicit, and current authorization is rechecked before interaction publication.

## Explicit local Ollama selection

For the retained local provider, set these values in the existing `.env` while preserving other configuration:

```dotenv
AI_ENABLED=true
AI_PROVIDER=ollama
AI_MODEL=qwen3:1.7b
AI_ENDPOINT=http://ollama:11434
AI_MODEL_DIGEST=8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7
```

```sh
./scripts/pull-ai-model.sh
docker compose --profile ai up --build -d --wait
```

Ollama 0.40.4 remains pinned by image digest. Runtime verifies the configured model digest/server before and after generation. The weight-only bootstrap is isolated from application files/credentials; inference uses the internal network, no host port/internet egress, persistent `ollama_data`, two CPUs, 3 GiB and 256 PIDs. Its status probe is bounded to 3 seconds. Local options/pins and genuine historical evaluations remain in [P06 verification](21_P06_VERIFICATION.md) and [operations](14_P00_OPERATIONS.md). Those evaluations do not verify OpenAI. There is no fallback between providers.

To disable either provider, set `AI_ENABLED=false` and recreate the API. Stop `ollama` if it is running and no longer needed. Normal shutdown preserves named volumes; do not use `down -v` to change providers.

## Provenance and history

Validated interactions remain immutable. OpenAI retains the actual returned model, response ID in provider options, requested model, schema/prompt/tool metadata, usage and measured duration. `model_digest` and `server_version` are null because no local model/server identity is available. These fields are not invented from the requested model name. Ollama retains its genuine pinned digest/server metadata. Existing stored Ollama history stays readable after switching provider; reading it never reruns inference. Provider secrets are excluded from traces and operational logs.

## Initial provider-change verification

The complete backend and standalone script run passed: **769 tests** (723 API and 46 script tests) in 265.93 seconds. It included isolated PostgreSQL migration upgrade/downgrade/upgrade and Alembic drift checking, authentication/project isolation, immutable assistant publication/audit and retained Ollama history, deterministic reference fixtures, and the existing IFC/SiteTwin suites. New OpenAI tests use synthetic HTTPX responses only: configuration/dispatch, no-network status, authorization headers, strict request-specific schemas and source mapping, returned snapshots, nullable provenance, usage including documented cache-write tokens, refusal/incomplete/tool/malformed output, bounded contexts/responses, sanitized network/access failures, and no retry/fallback. The first focused run found five existing Ollama wire-schema expectations; retaining its original enum-only format while using explicitly typed OpenAI enums resolved them in the complete passing run.

Backend Ruff lint/format and script lint/format passed. Frontend ESLint, TypeScript, production build and all **132 component tests** passed with one Vitest worker. The pre-existing P07 comparison-key React warning remains nonfatal. Provider UI tests cover OpenAI Ready/disabled/unavailable status and disclosures, returned-model/null provenance, and historical Ollama metadata.

The all-profile Compose gate passed (11 services), including API-only key isolation; the runtime gate passed (10 HTTP requests, no successful mutations), verifying core health, authentication, trusted Origin, private-response/security headers and exact OpenAPI equality. API 0.9.2 keeps all paths unchanged; only AssistantStatus/ProviderTrace provider enums and trace nullability change. No database schema change/migration was required because provider evidence uses the existing immutable JSON column.

Commands were run inside the existing Docker API environment with source/fixture/script mounts, an isolated `_test` database and Redis DB 1, `AI_ENABLED=false` and an empty key: `pytest -q -p no:cacheprovider tests /checks/tests`, `ruff check .`, `ruff format --check .`, and corresponding script checks. Frontend used `docker compose build web-check` and `docker compose run --no-deps --rm web-check sh -c 'npm run lint && npm run typecheck && npm test -- --maxWorkers=1'`. Runtime images reused unchanged API dependencies and the already verified frontend standalone output to avoid duplicate installation/compilation. `check-release.py compose` received resolved configuration through a private pipe; `check-release.py runtime` used the checked-in contract. Runtime checks used temporary loopback ports 8011/3011 without editing retained port settings.

Focused Chromium checks passed: **5 passed, 1 optional live-Ollama test skipped** in 35.7 seconds, using one worker. The tests exercised authentication/project access, normal project CRUD/upload/login persistence, foreign-organization and viewer write denial, saved assistant evidence with mobile layout, and the guided deterministic case study/reports. Command: `docker compose run --no-deps --rm -v "$PWD/test-results/openai-provider:/app/test-results" e2e npm run test:e2e -- foundation.spec.ts assistant.spec.ts case-study.spec.ts`. Legacy P06/P08 live-evaluation flags now require Ollama before any inference, preventing an old local test command from silently making hosted calls. The complete unrelated 19-case browser suite and hosted CI were not rerun for this maintenance change; the prior P09.2a full regression evidence remains historical.

All verification containers were stopped and removed with `docker compose down`; the current API/worker/migrate/web runtime images, private `.env`, and all four named data volumes were retained. Temporary web-check/Chromium images, this task's browser artifacts, Ruff cache and temporary build files/logs were removed. Scoped pruning removed 17 of 26 task-created cache records; Docker retained nine internal/parent records (about 801 MB logical size) despite individual prune requests. No broader cache purge was attempted; the filesystem reported 31 GiB free after cleanup. Unrelated applications/images and the pre-existing cache were excluded from cleanup. At that initial implementation, the optional Ollama image/model download and all genuine inference were skipped because no OpenAI key was available. These mock-transport results establish integration behavior only. Subsequent authorized genuine requests are recorded separately below; historical Ollama tests retain their original meaning.

## Genuine OpenAI smoke verification — 2026-10-15

After the user privately supplied `OPENAI_API_KEY` and requested continuation, the enabled configuration was checked without printing its value. Only API, web, PostgreSQL and Redis were started from existing images; no worker, local model service, model download or Chromium installation was needed. A temporary Python/HTTPX harness called the normal authenticated web API proxy using a newly registered synthetic workspace and the checked-in `fixtures/assistant/evaluation.json` inputs. The runner had an empty OpenAI key; the real application API alone made the hosted requests. Temporary loopback ports 8011/3011 avoided an unrelated occupied port without changing `.env`.

**Three hosted inference attempts were made in total:** the first received HTTP 200 from OpenAI but the application rejected the output with HTTP 502 before saving an interaction. Its response body/usage were not retained, so its exact rejection cause and billed token count are unknown. Review identified that the parser rejected the documented optional message `phase`; it now accepts absent/null/`final_answer` and still rejects commentary/invalid phases. No wider validation or retry/fallback behavior changed. The [Responses create reference](https://developers.openai.com/api/reference/resources/responses/methods/create) documents that field. After the fix, the following two genuine calls passed; there were no automatic retries.

| Check | Actual returned model | Input/output tokens | Measured provider duration | Result |
| --- | --- | --- | --- | --- |
| Grounded answer | `gpt-5.4-mini-2026-03-17` | 902 / 40 | 1,679 ms | Passed |
| Quoted conceptual brief | `gpt-5.4-mini-2026-03-17` | 731 / 77 | 1,632 ms | Passed |

The requested model remained `gpt-5.4-mini`. Both successful interactions retained real response IDs, model snapshots, prompt versions, usage and durations, with null local digest/server metadata. The synthetic project was `79a621cb-eb7f-48da-aff6-c02346dcce86`; the answer and brief interaction IDs were `4a113960-1b80-4abf-b8e4-aaf1ebc60b51` and `66dc2d2b-a1f9-4929-bb89-9db3fff07fd8`.

The answer contained 11 exact saved claims, including the reference office's 160 m² gross floor area and 32 m³ slab volume. Every retained fact matched the saved evidence, its canonical hash, the project-scoped citation and the cited concept field. The model selected more context than the two requested quantities; this check establishes faithful values/citations, not optimal selection precision. The complete brief extracted all 12 expected literals with quotes present in the original input, no missing fields and a conceptual-only candidate. That candidate passed the deterministic preview endpoint; neither extraction nor preview created another saved design version. Reading both saved interactions returned unchanged payloads, and both authenticated server-rendered assistant pages showed the actual model/response provenance and OpenAI disclosure. History remained at two records after reads, with no repeated inference. The harness logged out its temporary session.

For the phase compatibility fix, Ruff lint and format checks passed, and **286 focused tests passed in 24.58 seconds**: `tests/test_assistant_provider.py`, `tests/test_openai_provider.py`, `tests/test_assistant.py`, and `tests/test_assistant_briefing.py`. Eight new parameterized cases cover valid null/final phases and rejection of commentary/unknown/invalid phases. The command used the existing API image with source/fixture mounts, an isolated `_test` database, Redis DB 1, `AI_ENABLED=false`, an empty key and `pytest -q -p no:cacheprovider`; migration round-trip/drift checks ran through the test fixture. The unchanged frontend, standalone scripts and full release suite were not rerun for this two-line parser fix; their preceding results remain listed above. No database schema, API contract or dependency changed.

All project verification containers were then stopped/removed with `docker compose down`; the private `.env`, current runtime images, named volumes and labelled synthetic database evidence were retained. The temporary harness, session scratch file and result summaries were removed after documenting these credential-free results. Only this task’s build-cache IDs were targeted for pruning; pre-existing caches and unrelated applications were preserved.

This is a two-case synthetic hosted-provider smoke test, not the full six-case Ollama evaluation, real-project quality assessment, broad latency benchmark or SiteTwin vision evaluation. Full P09.2 still requires permissioned real photo/IFC pairs, calibration, labelled reference points and independent visual-registration evaluation. The current OpenAI text provider does not add photo detection or camera-pose fitting.

## Changed files

- `.env.example`
- `README.md`
- `apps/api/app/assistant/provider.py`
- `apps/api/app/assistant/schemas.py`
- `apps/api/app/assistant/service.py`
- `apps/api/app/core/config.py`
- `apps/api/app/main.py`
- `apps/api/tests/test_assistant.py`
- `apps/api/tests/test_assistant_provider.py`
- `apps/api/tests/test_openai_provider.py`
- `apps/web/app/(workspace)/projects/[id]/assistant/page.tsx`
- `apps/web/app/(workspace)/projects/[id]/overview/page.tsx`
- `apps/web/app/(workspace)/projects/page.tsx`
- `apps/web/components/assistant-forms.tsx`
- `apps/web/components/assistant-results.tsx`
- `apps/web/components/workflow-guide.tsx`
- `apps/web/e2e/assistant.spec.ts`
- `apps/web/e2e/case-study.spec.ts`
- `apps/web/lib/assistant-types.ts`
- `apps/web/tests/assistant.test.tsx`
- `apps/web/tests/onboarding.test.tsx`
- `compose.yaml`
- `contracts/openapi.json`
- `docs/02_ARCHITECTURE.md`
- `docs/04_API_CONTRACTS.md`
- `docs/05_AI_ML_DESIGN.md`
- `docs/08_QUALITY_AND_EVALUATION.md`
- `docs/10_SECURITY_OPERATIONS.md`
- `docs/11_ADRS_AND_OPEN_QUESTIONS.md`
- `docs/13_LOCAL_DOCKER_DEPLOYMENT.md`
- `docs/14_P00_OPERATIONS.md`
- `docs/29_AI_PROVIDER_CONFIGURATION.md`
- `planning/IMPLEMENTATION_BACKLOG.md`
- `scripts/check-local-ai.py`
- `scripts/check-release.py`
- `scripts/tests/test_release.py`
