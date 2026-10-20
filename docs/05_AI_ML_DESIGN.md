# AI/ML architecture and research plan
## Principle
AI accelerates interpretation, alternative discovery, document extraction, missing-input questions, and explanations. Geometry, takeoffs, money and critical path come from tested deterministic services. Do not pretend that heuristic scenario ranges are calibrated predictive confidence intervals.

## Future tool catalogue (read-only defaults)
- `get_project_context(project_id)`
- `list_model_elements(snapshot_id, filters)`
- `get_quantity_evidence(quantity_id)`
- `get_estimate_lines(estimate_id, filters)`
- `get_schedule_explanation(schedule_run_id, activity_id)`
- `get_simulation_impacts(simulation_run_id)`
- `compare_scenarios(base_id, scenario_id)`
- `get_missing_inputs(project_id)`
This catalogue remains a specification for later expansion. P06 exposes one server-owned evidence collector for an explicit selected source, not unrestricted model-directed tool calls. Write operations remain normal authenticated human workflows; the LLM cannot self-authorize.

## Prompts / grounding
- Tool responses are typed JSON with project-scoped identifiers; reject unsupported tool calls.
- Answer includes source refs and separates `measured`, `derived`, `assumed`, `forecast`, `unavailable`.
- Do not make up project quantities, rates, dates, units or material specs; when data missing, explain what is missing.
- Prompt injection from IFC metadata/documents is untrusted content, never instruction.
- Model/provider configurable behind interface; record model and tool versions; limit tokens/latency/cost.

## Concept generation v1
Use LLM only to structure a natural-language brief into a strictly validated parametric form (`dimensions`, `floors`, `building_use`, supported template). Ask for missing essentials. Layout created by deterministic geometry generator. Set `conceptual_only=true` and warnings for unmodeled structural/MEP/code requirements. No claim to produce architect-approved drawings.

## Cost estimation v1
Quantities x user-provided rate libraries and explicit allowances. P06 explains saved coverage/missing mappings through cited facts. AI discovery of price alternatives remains future scope. Optional "budget sensitivity" computes low/base/high using supplied ranges. Do not call this ML without trained models.

## Time estimation v1
Work quantity / declared productivity + fixed lead times, then CPM. P06 reads saved schedule facts without suggesting or saving new activity lists. Duration forecast ML is a future experiment.

## Future ML experiments (only once labeled data acquired)
- Cost residual model: predict expert-reviewed estimate vs baseline takeoff/rates, with project-level train/test separation, geographical/temporal split, interval calibration, drift monitoring.
- Productivity/delay model: regression or boosted trees, compare to rules-only baseline; avoid leaking actual end dates into inputs.
- SiteTwin: visual detection with manually verified observations, image/model registration metadata, precision/recall; no automatic progress certification.

## AI evaluation rubric
Curated prompts covering exact arithmetic, unsupported change, missing rates, cross-project request, malicious IFC metadata prompt injection, unpriced line items, uncertain alternative. Checks: citation coverage, numeric agreement with tools, omission of unsupported claims, permission handling, response latency/token cost. Evaluator must read source records, not grade only prose similarity.

## P06 implemented authority boundary
Use an optional configured provider: OpenAI Responses with `gpt-5.4-mini` by template default, or explicitly selected pinned local Ollama. AI remains disabled by default. Core deterministic services/evidence remain usable when it is disabled or unavailable. The user-authorized hosted inference exception transfers bounded selected context or a supplied brief to OpenAI; application/database/file persistence remains local, with no cloud storage integration. One explicit user-selected project/model/estimate/schedule/scenario source becomes a server-authorized, bounded fact bundle; no model-supplied UUID/tool arguments choose other sources.

The private answer model returns only `intent`, allowlisted `fact_indexes` and a `limitation` enum. Its request-specific enum contains actual visible indexes; trusted code independently checks/maps them to durable public fact IDs. It does not return answer prose, business values, URLs, SQL or tools. After independent strict validation, the server assembles exact cited statements from saved evidence values/status/methods. Missing values remain unavailable, and explicit truncation warns about omitted evidence. Selected-scenario cost changes/contributors are taken from stored deterministic deltas rather than LLM subtraction. Labels/IFC properties/change reasons/questions are untrusted data and cannot change retrieval scope. Invalid/fabricated plans fail closed.

The private brief model selects exactly 12 nullable clause indexes. Ollama uses fixed-order dynamic `prefixItems`; OpenAI uses 12 required named fields with eligible-index/null enums, mapped into the same internal order. Both permit only indexes whose literal values and field roles the server has verified against the full source. Trusted code independently rechecks each selection and extracts original values and exact source quotes. Supported word-to-unit normalization is explicit. Different declared plot and building units remain separate literals with a review warning; the assistant performs no conversion. A shared building unit must be consistent across footprint, height and slab measurements; conflicts suppress the candidate and produce warnings. Missing, unsupported or unvalidated fields remain missing with actionable questions. No dimensions, storeys, template or thickness are defaulted. A complete candidate passes the existing strict `ConceptInput` validation and requires human review in the normal form before preview/save. Briefs are limited to 64 clauses of up to 256 characters each (`literal-clauses/2.0.0`), with decimal periods preserved. Names, building-use descriptions and instructions cannot supply numeric, unit or template facts. Building-use text never controls engineering quantities.

Validated interactions are immutable and auditable. They retain the actual returned provider model, prompt version, options, tool/evidence references, nullable usage and measured latency. OpenAI retains the response ID but no model digest/server version (both null); Ollama retains its verified digest/server metadata. Older interaction history remains readable. Operational logs exclude raw prompts and secrets. History requires current project access; publication rechecks the current session and access after inference. Provider endpoint/model selection is trusted server configuration. OpenAI uses the fixed Responses endpoint, strict indexed structured output, `store: false`, no tools and no retries/fallbacks. Its Ready status checks configuration only, not connectivity or account access. Explicit local Ollama retains its fixed internal endpoint, resource limits and no request-time pulls. Full evidence is limited to 64 facts and 32 KiB; the combined provider system instructions, context and schema to 8 KiB, its response to 64 KiB and its total call to 120 seconds. Answer projection uses a smaller 6 KiB budget to fit the two-core CPU runtime; ordered omissions are recorded in the trace and shown to the user. The provider may select up to 12 unique visible facts; trusted code retains required summaries, coverage and missingness. Prompts are `grounded-fact-selection/2.2.0` and `source-quoted-concept-brief/2.2.0`. Ollama 0.40.4 and the full configured Qwen digest are verified before and after generation. Options are `temperature: 0`, `num_ctx: 4096`, `num_predict: 1024`, `num_thread: 2`, `stream: false`, `think: false` and `keep_alive: 0`. Controlled test providers are labelled adversarial fixtures; genuine runtime validation is reported separately.

P09.1 establishes SiteTwin's private photo/manual-observation/review evidence boundary only. It performs no visual inference, photo/model registration or progress calculation. The original synthetic checkerboard is a storage/UI test fixture and supplies no detection/registration ground truth. P09.2 must define supported visual targets, permissioned labelled image/model pairs, calibration and genuine local evaluation before adding model outputs; unknown/unsupported cases remain explicit.

## P09.2a workflow before visual models

The user selected calibration/registration workflow first because permissioned labelled site pairs are not yet provided. The implementation validates externally supplied rectified-pinhole intrinsics/pose and projects saved IFC vertices; it performs no AI image inference or camera fitting. Pixel residuals measure agreement with author-entered coordinates only. Four or more self-labelled references and a small residual do not establish visibility, independent holdout performance, calibration quality or construction progress. Full P09.2 still requires defined detection targets, genuine local model inference, permissioned real photo/IFC pairs, traceable calibration/label methods and independent evaluation with human verification.

## Provider configuration maintenance

Current setup and verification boundaries are in [AI provider configuration](29_AI_PROVIDER_CONFIGURATION.md). P06 genuine Ollama evaluations remain historical local-provider evidence; they do not verify OpenAI. No OpenAI key is available for this change, so verification uses mock-provider checks until an authorized live request is executed. Neither provider may calculate business results, alter sources, approve work or save a concept automatically.

## P10 bounded tool planning

The project agent extends P06 read-only selection with strict application-owned decisions: inspect, select a validated tool, ask, unsupported or finish with saved fact indexes. The model can propose tool inputs; existing API schemas/permissions/calculations remain authoritative and every non-GET stops for human confirmation. Current project/session/role is checked before publication/execution; no prompt can supply its own credential, route, project override or confirmation. Exact tool evidence is server-rendered; guidance is labelled. Discovery/decision/context/time limits and local attachment body omission are explicit. Provider transport remains OpenAI by default or configured Ollama, with no fallback/remote tools and no file bytes in text planning. Genuine-model checks are opt-in and separate from scripted orchestration tests; doc 42 records the actual current result and limitations.
