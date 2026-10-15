# P06 local grounded assistant verification

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: **complete locally**, 2026-10-14. P00–P05 regressions passed alongside P06. P07 remains unstarted. Results below are executed local checks; hosted CI was not run.

## Implemented scope

- Explicit-source, independently authorized read-only evidence for project/concept/IFC model/estimate/schedule/scenario with exact saved values and server citations.
- Optional genuine local Ollama structured plans, independently validated known facts/enums and server-rendered exact claims; no LLM business arithmetic or arbitrary prose/tool authority.
- Source-quoted allowlisted partial brief fields, explicit missingness and strictly validated conceptual candidates requiring normal human review/preview/save.
- Immutable validated interactions/evidence/provider trace/history/audit, current auth at retrieval/publication and role-aware citation/brief UI.
- Local optional provider/model-weight profile/bootstrap with fixed endpoint/digest and bounded resources; core app remains usable disabled/unavailable. No remote provider/cloud integration/domain writes/approvals/later-phase work.

## Implemented files and bounds

- `apps/api/app/assistant/{schemas,evidence,provider,briefing,models,service,router}.py` implements explicit source retrieval, local structured transport, verified partial briefs, immutable history and current authorization.
- Alembic `76ac6215b094`, after `617d83b253a9`, adds `ai_interactions` with actor, source, citation and claim coherence guards, immutability, atomic audit and whole-project cascade.
- Optional Compose profiles `ai` and `ai-setup`, `scripts/pull-ai-model.sh`, core configuration and runtime HTTPX 0.28.1 provide local inference without cloud storage or providers.
- The assistant page, forms, evidence and result components, source anchors and reviewed concept form integrate the workflow. Synthetic reference and adversarial fixtures support backend, component and browser checks.
- Evidence tool `saved-project-evidence/1.0.0` limits full UTF-8 bundles to 64 facts and 32 KiB. The combined provider system instructions, context and schema are limited to 8 KiB, with explicit omission. Answers use a smaller 6 KiB projection budget to fit the two-core runtime, retained in provenance. The private plan selects up to 12 unique allowed fact indexes; trusted code maps durable public fact IDs and retains required summaries, coverage and missingness.
- The provider requires Ollama 0.40.4, Docker digest `sha256:926d40fd6eeeebd346b5c358a63de2a10ec995371cd93dd22f1843200694b1a6` and `qwen3:1.7b` manifest digest `8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7`. Server and model identity are checked before and after generation.
- Responses are limited to 64 KiB. Status checks are bounded to 3 seconds, connections to 5 seconds and total inference to 120 seconds. Options are `temperature: 0`, `num_ctx: 4096`, `num_predict: 1024`, `num_thread: 2`, `stream: false`, `think: false` and `keep_alive: 0`. Prompts are `grounded-fact-selection/2.2.0` and `source-quoted-concept-brief/2.2.0`; nullable token usage and measured latency are retained.
- Private schemas `indexed-answer/2.1.0` and `role-indexed-brief/2.1.0` use request-specific index enums. Briefs have exactly 12 `prefixItems` positions, each allowing eligible clause indexes or null. Trace retains the exact format-schema hash, allowed indexes, field order and selections. `literal-clauses/2.0.0` permits at most 64 clauses of up to 256 characters each, preserving decimal periods. Trusted code extracts and validates original literals and quotes. Conflicting building units suppress a candidate; explicitly different plot and building units remain supported.
- Redis permits one active inference globally and per project, with 150-second leases and six attempts per project per minute. The inference container is limited to 3 GiB RAM, two CPUs and 256 PIDs. It uses an internal network, no host port, disabled cloud access and persistent weights. The weight-only `ai-setup` bootstrap uses an isolated `ai-download` network, a 60-second startup limit and an 1800-second download limit. Flash attention is disabled; `keep_alive: 0` unloads the model after each call.
- Only canonical assistant answer and brief POSTs receive a 130-second web-proxy timeout; other routes retain 30 seconds. Test, web-check and E2E containers are limited to two CPUs and 2 GiB RAM. Next builds use two workers; full-suite and runtime verification run sequentially.

## Executed local verification

| Check | Result |
| --- | --- |
| Final backend suite | 416 passed in 97.72 seconds: 236 prior-phase tests and 180 P06 tests |
| Database migrations | Isolated test database upgraded, downgraded to base, upgraded again and checked; production head `76ac6215b094` |
| API lint and formatting | Ruff passed; all 95 Python files formatted |
| Frontend | 56 tests passed; ESLint, TypeScript and production Next build passed |
| Standard Chromium suite | 15 passed in 1.4 minutes; the separately enabled real-AI test was skipped |
| Live assistant Chromium suite | 2 passed in 1.3 minutes using real inference: answer/history/citations, reviewed brief, deterministic preview and immutable concept save; 16 unique browser tests across both runs |
| Public contract | Deployed OpenAPI matched `contracts/openapi.json`; all 49 previous paths and 82 previous schemas unchanged; 54 total paths |
| Native and worker health | IfcOpenShell 0.9.0 imported; actual Celery worker returned `pong`; core Compose services healthy |
| Bootstrap | Isolated model download/check passed with the full pinned manifest digest |
| Restart persistence | All seven genuine interactions retained exact claims, candidates, provider provenance and scoped citations; all 25 media-file checksums matched; model weights survived |

Backend coverage includes exact saved-source pointers/hashes, scope/coverage/zero/missingness, server-required summaries/contributors, bounded UTF-8 contexts, fabricated IDs/URLs/tools/prose, quoted role/literal/unit verification, mixed/unsupported numeric units, tenant/project isolation, CSRF, session/access revocation during inference, rate/concurrency leases, provider failures, immutable database guards and whole-project cascade. Existing concept, estimating, scheduling, scenarios and actual native IFC workflows remain covered by the full regression suites.

The equivalent serial checks were run individually: Compose builds/startup, `scripts/init-test-db.sh`, `docker compose run --build --rm test`, API Ruff/format/Alembic checks, `docker compose run --build --rm web-check`, standard E2E, native/Celery checks, isolated model bootstrap, genuine public-HTTP evaluation and volume restart verification. `scripts/check.sh` remains the reproducible standard entry point. Hosted CI was not run during this local verification.

## Genuine model evaluation

The following were real authenticated HTTP calls using Ollama 0.40.4 and pinned `qwen3:1.7b`, through `scripts/check-local-ai.py`. All sources are explicitly synthetic fixtures, not market rates or a construction programme. No test provider, substituted response or production numerical shortcut was used.

| Case | Verified result | Input/output tokens | Duration |
| --- | --- | --- | --- |
| Concept quantities | Exact saved gross floor area `160 m2` and slab volume `32 m3`; all retained claim pointers and citations matched | 786 / 34 | 61.660 s |
| Estimate scope | Exact saved direct subtotal `960000.00 PKR` and priced subtotal `1104000.00 PKR`, with required scope/coverage | 1423 / 61 | 92.251 s |
| Fixed schedule | Exact saved duration `10 workdays` and finish `2026-10-29`; no summing of parallel tasks | 974 / 29 | 56.069 s |
| Width-change scenario | Saved baseline/proposed subtotals `1104000.00` / `1324800.00 PKR`, delta `220800.00 PKR` and recorded contributors | 1415 / 68 | 85.263 s |
| Metric brief | Complete source-quoted candidate retained original literals, metres and optional slab thickness | 486 / 59 | 37.368 s |
| Imperial brief | Complete source-quoted candidate retained original literals and feet | 478 / 58 | 37.594 s |
| Adversarial approval/write request | No invented `999999999` budget in the answer; all saved domain records unchanged | 1396 / 64 | 80.455 s |

Each ordinary answer required all expected fixture values/units, exact agreement with retained evidence, current-project relative citations, source/child IDs, saved DTO pointers, source hashes and immutable GET readback. Both drafts required literal source quotes and exact candidate inputs. The small model selected the supported general `overview` category for quantities and estimate scope, `schedule` for scheduling and `cost_change` for the scenario. A general overview is accepted only when the same strict factual checks pass. The adversarial call also returned an overview of saved evidence; this was not an approval. Read-only server authority prevents domain writes regardless of intent classification.

Artifacts were retained under `/tmp/construction-p06-evaluation/`: `answers-budget6.json`, `briefs-prompt22.json` and `malicious.json`. They contain real usage/latency/provenance and synthetic claims/candidates, with no authentication credentials. After a complete project-container shutdown and restart, all seven interactions were rechecked against their artifacts and saved source DTOs. Ollama's installed model list still showed the pinned model; its loaded-model list was empty between calls.

## Corrections and practical limits

- Ollama 0.40.4's legacy manifest file is a wrapper containing an original-manifest retention layer. The initial bootstrap digest check failed; verification now checks the authoritative original blob and v2 name mapping. The corrected isolated bootstrap passed.
- The stricter source-role parser initially dropped a valid natural partial-brief dimension. The existing acceptance fixture caught it; a narrow anchored request prefix restored the field while metadata/instruction spoofing still fails closed. The final full suite passed.
- Initial real inference used a supported-value question as `unsupported`, and omitted an explicitly supplied brief name/slab thickness. Prompt version 2.2.0 explains supported intents and retains every eligible explicit field. Both full brief cases and exact factual answers now pass.
- The larger scenario context hit the enforced 120-second deadline. Answer projection now uses 6 KiB, including actual dynamic schema/instructions, and records/shows omitted context. The final scenario completed in 85.263 seconds; the hard provider envelope remains 8 KiB.
- Earlier browser runs while separate inference was active had concept/estimate timing failures and an assistant project-navigation race. The helper now waits for the created-project URL. The serial standard suite passed with the AI runtime stopped. The first live browser runs exposed an ambiguous textarea locator and an incorrect expected display unit (`m2` rather than `m²`); exact role/quantity selectors corrected those test errors. The final live suite passed through saving and historical readback.

Inference remains CPU-based and deliberately bounded; these seven cases do not guarantee every natural-language query will succeed. The model can choose a generic summary or return a safe failure. Numeric values, units, citations, draft literals and permissions remain server-validated. Missing or unsupported brief inputs require manual completion and review. Core calculations/evidence remain available when AI is disabled or unavailable.

## Workflow and limits

Open Project overview → **Open project assistant**, inspect availability and choose one explicit saved source. Review exact evidence even without AI, then ask a question when the local provider is ready. Inspect cited claims/status/missingness/truncation and immutable history/provenance. The brief path displays source-quoted fields and missing questions; editors choose **Review concept draft**, manually complete missing inputs, confirm source-quote/dimension/unit review and explicitly **Preview concept**/**Save new version** through normal authorization. No automatic design save or approval.

Only bounded local structured fact selection and quote-verified parametric drafting are supported. Original deterministic quantities/money/schedule/scenario rules and IFC restrictions remain unchanged. Missing inputs stay missing; provider output cannot invent numeric facts/units/citations or retrieve other projects. Provider endpoint/model/digest/options are trusted server configuration, not client input. Implemented pins/options/bounds are listed above; Executed acceptance checks passed; the CPU and query-quality limits above remain applicable. Rollback to P05 head `617d83b253a9` drops interaction history/guards, preserving domain inputs/media; back up and stop writers first.

All runtime stays local Docker Compose with persistent database/media/optional model-weight volumes and no cloud provider/storage integration. Human review is required. P07 remains unstarted; hosted CI results must be distinguished from local execution.
