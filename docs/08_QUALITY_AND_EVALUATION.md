# QA, evaluation, acceptance
## CI checks
Backend: pytest, migration check, Ruff/format, type check as practical; frontend: ESLint, TS typecheck, component tests; API integration tests; E2E Playwright happy-path and isolation paths. No CI bypass for demo delivery.

## Golden fixtures
- `fixtures/concept-baseline.json` expected footprint/GFA/envelope; modified width comparison.
- `fixtures/rates.csv` for money/coverage.
- `fixtures/activities.csv` + `fixtures/dependencies.csv` for CPM.
- IFC fixtures chosen from sources in `docs/12_RESEARCH_SOURCES.md` with license, size, schema and hash logged before use. Do not claim these are prebundled.

## Key verification cases
Q01 concept dimensions positive; W/D within plot and N in range.
Q02 concept quantities exact in chosen decimal tolerance.
Q03 invalid dimension/unsupported IFC class safely rejected or flagged.
Q04 missing IFC geometry doesn't crash processing; returns warning.
Q05 rates mismatched units rejected, not silently multiplied.
Q06 missing price -> unpriced item and incomplete estimate status.
Q07 CPM path A-B-D 10d; C change to 6d => 11d.
Q08 cyclic dependency rejects with explanation.
Q09 scenario re-run gives same deterministic results/hash.
Q10 changing rate library after baseline does not retroactively change baseline.
Q11 cross-organization listing, ID guessing, signed assets and task retrieval denied.
Q12 LLM explains cost with exact line refs, refuses when sources unavailable.
Q13 prompt injection inside imported model metadata cannot override tool scope.
Q14 baseline/proposed comparison reports matching unit & signed delta.
Q15 export includes assumptions/coverage/model+engine version.

## Case study metrics
Time-to-first-budget; time-to-adjust-scenario; quantity error against independently computed fixtures; cost-line arithmetic correctness; CPM correctness; model element extraction completeness; unresolved coverage count; AI factual agreement with tool outputs; unsupported-claim rate; user task completion rate. Any real-world percentage gains must be measured with expert-reviewed comparison tasks.

## Explicit release gates
P0 accepts no fake data in production calculations; critical security tests pass; every displayed estimate shows coverage and units; full concept-to-scenario end-to-end test passes; IFC parser fixture imported or clearly documented as phase-limited.

## Implemented P03 gates
Shared synthetic activities/dependencies/schedule golden JSON drives API and Chromium acceptance. Verify 10d/11d branches, noncritical delay within float, multiple critical branches, independent tasks/milestones, weekend/holiday alignment, cycle/unsupported-link rejection, incomplete dates, exact productivity ceiling near an integer, unit/snapshot/graph scope, immutable source/calendar/run records and deterministic hashes. Real PostgreSQL/Redis integration covers roles, tenants, current membership, CSRF, raw source downloads, atomic malformed uploads, limits, concurrent ordinals, pagination and project cascades. Component tests preserve exact decimal input/errors/missingness; browser tests exercise uploaded bytes, saved concept mappings, Gantt/history and mobile overflow. Run full prior-phase regressions and reversible Alembic migrations before completion; see P03 verification for observed results.

## P04 acceptance gates
Use shared clearly synthetic fixtures for width10→12m quantities80→96m2/160→192m2/216→240m2/32→38.4m3, exact mapped estimate deltas, and schedule10→11d/critical-branch switch. Quantity-driven duration changes must use explicit existing productivity; fixed durations remain unchanged after geometry changes. Verify noncritical delay within float, no-op zero deltas, zero-baseline percentage not applicable, null missingness, storey correspondence and exact large/rounded Decimal results.

Verify coherent same-project baseline capture, original-unit patches/plot fit, thickness-present rule, unique/bounded changes, explicit zero price/milestone, unsupported operation422, engine/hash drift409 and deterministic canonical replay. Assert all source records/baseline remain byte-identical after calculation and later project/import changes. Real PostgreSQL tests must cover update/delete guards, foreign references, ordinals/concurrency/pagination, transactional audit and whole-project cascade with retained audit.

Authorization gates include current role/membership, CSRF/Origin, tenant/project ID guessing, all list/detail/report routes and revoked downloads. HTML/JSON report evidence must match stored results, escape malicious labels/reasons and use no remote resources. Browser tests cover baseline capture → supported change → comparison/history → actual authorized download, error recovery and mobile overflow. Run full prior-phase tests, production build, lint/typecheck and reversible migrations before marking P04 complete. Observed results belong in `docs/19_P04_VERIFICATION.md`; these gates alone are not passed-test claims.

## P05 acceptance gates
Use the licensed unmodified buildingSMART IFC4 fixtures in `fixtures/ifc/`; verify size/hash/license attribution before native import. Tests inspect actual source entities and geometry rather than seeded production output. Verify millimetre/inch declarations, explicit quantity units/factors, occurrence-only base quantities, placements/openings, duplicate GUID handling, missing geometry and unsupported/ambiguous measurements. Each physical element exposes seven slots; geometry_volume stays separate from authored net/gross. Check watertight/orientation conditions and numerical tolerance; no bounding-box takeoff.

Run actual authenticated upload → persisted queued job → Celery/isolated parser → atomic publication → element selection/QTO → explicit estimate mapping/read/export. Verify broker interruption/durable dispatch, duplicate delivery/idempotency conflict, failed/retried/interrupted state, concurrent claim, revocation before claim/publish and source/artifact hash mismatch. No test may present direct parser-only output as proof of the async path.

Security checks cover byte/body/entity/element/mesh/output/time/memory bounds, malformed STEP/schema/ZIP/XML rejection, curated errors, Linux sandbox fail-closed setup, socket/process/filesystem denial and no access to secrets/other private media. No antivirus result may be claimed without a scanner. Verify current roles/project/tenant scope for jobs, models and every source/viewer download, including revocation/CSRF; immutable model/quantity/source publication and whole-project cascade/audit.

Browser gates cover the local pinned Fragments worker, real mesh conversion/rendering/picking-to-stored UUID, properties/QTO/missingness, upload/poll/errors/retry/history, mapping and authorized exports, accessibility fallback and mobile overflow. Run all P00–P04 regressions and reversible migrations, OpenAPI/lint/typecheck/build/native checks before completion. Record executed results and corrections in `docs/20_P05_VERIFICATION.md`; acceptance descriptions alone are not passed claims.

## P06 acceptance gates
Curated questions cover saved quantities, priced subtotals/coverage, critical schedule metrics, scenario signed deltas/contributors, explicit zero, missing data and unsupported work. Verify claims equal retrieved saved strings/units/status/citation pointers exactly; no LLM arithmetic or invented claims. Test numeric/reference/URL/tool hallucinations, malicious imported labels/reasons/IFC properties, user attempts to change scope, wrong-source UUIDs, omitted/truncated evidence and invalid structured output. Citation targets must identify authorized root/child evidence and retain source hashes. Exercise dynamic visible-index enums, invalid indexes and trusted durable-ID mapping; the model cannot supply fact values or URLs.

Brief tests verify the 12-position `prefixItems` schema, eligible indexes or null, and independent selection validation. They cover the 64-clause and 256-character limits, splitting that preserves decimal periods, source quote and literal validation, closed field roles, metres/feet word normalization, unsupported units and shapes, conflicting building units and explicitly preserved plot/building mixed units. They also cover missing essentials, noninteger storeys, ranges, plot-fit errors and human-reviewed `ConceptInput` validation. Fabricated thickness, templates, storeys, materials or measurements must not pass. Invalid proposals fail safely or leave fields missing with warnings; partial drafts do not auto-save models.

Provider tests distinguish mock adapters from genuine requests and label the selected provider. For OpenAI, verify fixed-endpoint Responses payloads, strict indexed schemas, `store:false`, secret redaction, configuration-only Ready status, returned model/response ID/usage, null digest/server metadata, failures and no retries/fallback. For Ollama, retain pinned installed model digest/server checks and local endpoint/cloud-tag rejection. Both require independent plan validation, byte/context/time bounds, rate/concurrency and exact saved-value/citation agreement. Neither mock success nor Ready proves genuine account/model access or answer quality. After the user supplied a key, one genuine answer and one brief extraction passed over clearly synthetic project data; this smoke check does not establish real-project accuracy or complete P09.2 vision evaluation. Executed checks are recorded in `docs/29_AI_PROVIDER_CONFIGURATION.md`.

Current tenant/project/session/role access must be checked for evidence/history and again before publication; test revocation/session expiry during latency, CSRF/Origin, immutable interactions/audit/cascade and no domain mutations. Run all previous phases, migrations/OpenAPI/build/lint/typechecks/component/real browser checks. Record actual executed results in `docs/21_P06_VERIFICATION.md`; no acceptance description is a passed-test claim.

## P07 acceptance gates

Reference comparison fixtures must distinguish exact unique GUID matches, additions, removals, changed and unchanged retained records, and unmatched or ambiguous identities. Cover missing and invalid GUIDs, duplicates within either source, and collisions already cleared from canonical import fields while preserved in `original_guid`. Permuting input order must preserve deterministic row ordering and calculation identity. Names, STEP IDs, geometry similarity and property similarity must not become fallback matching heuristics.

Verify supported scalar property identity, duplicate property keys, type changes, absent keys versus explicit null, unsupported values and import truncation diagnostics. Compare exact saved quantity strings and typed evidence without new arithmetic, preserving units, missingness, status, method and original units. Include metric/imperial source values, zero quantities and unavailable operands. An unchanged result must clearly disclose retained property scope and lack of full geometry comparison. Candidate impacts must remain a recalculation notice without invented costs, schedules or automatic affected-line matching.

Test current tenant/project access, CSRF and Origin, write-role versus review-role distinctions, wrong-project or concept sources, immutable roots and review appends, audit, project cascade and migration reversal. Approval requires an explicit confirmation and must reject unresolved comparisons. Stale expected-latest pointers must produce a conflict; comments must preserve the preceding decision. Reports must reproduce frozen comparison-only output or the selected review-chain prefix, remain unaffected by later reviews, escape hostile text and reject foreign review IDs or unavailable renderer versions.

Run the prior phase regression suite, lint, format, typecheck, production build, migrations, deployed OpenAPI comparison and real browser workflows. Record only executed results in `docs/22_P07_VERIFICATION.md`; acceptance requirements are not passing-test claims.

## P08 evidence and release gates

The worked example must traverse real authenticated UI/API paths with synthetic classification, immutable sources and explicit scope. Verify expected quantities, Decimal costs, graph/calendar timing and scenario comparisons against the named fixture versions. Distinguish fixed-duration and quantity/productivity schedules. Exercise saved evidence and report links with AI disabled, and require separate genuine model evidence for any optional live-AI claim. Imported IFC and revision fixtures retain licenses, warnings, unmatched/ambiguous states and explicit review permissions.

The browser artifact records one measured automation sample per stage with monotonic elapsed milliseconds, fixture hashes, expected/observed exact values and saved engine/content hashes. It must identify environment, status and last completed stage, preserve failures and exclude authentication secrets. Browser automation wall time includes rendering, waits and orchestration; it is neither isolated engine CPU time nor a human task-completion study. Do not derive a median, p95, throughput SLA, market-price accuracy or time-saved percentage from one sample.

Verify keyboard skip navigation, accessible names, visible focus/error handling and desktop/mobile guide/result/report flow. Retain inspected screenshots without claiming a comprehensive accessibility certification. Run prior regression, lint/format/typecheck/build, native/worker health, schema/OpenAPI compatibility and relevant backup/restart checks before phase completion. Record actual commands, counts, benchmark artifact and corrected failures in `docs/23_P08_VERIFICATION.md`; hosted CI remains unverified until actually executed.

## P09.1 SiteTwin acceptance gates

Exercise original JPEG/PNG bytes through the real bounded decoder, canonical metadata-free preview and exact hash-checked private downloads. Reject corrupt/truncated/animated/unsupported/mismatched/oversize/decompression-bomb inputs; fail closed on unavailable isolation/time/resource limits. Verify no retained files/records after failed publication. Authentication, current role/tenant/project isolation, CSRF, audit, DB immutability/scope, concurrent stale review, explicit human confirmation, pagination and project deletion must be covered.

Run full backend/frontend regression, new real browser upload/review/reload/download/mobile flow, reversible migrations/drift and generated OpenAPI/security/runtime checks. Keep deterministic cost/schedule/IFC fixtures unchanged. The synthetic grid supplies no genuine site or vision ground truth. No AI quality, progress accuracy or engineering acceptance claim follows from manual observation/review tests. Record executed results in `docs/25_P09_SITE_OBSERVATIONS_VERIFICATION.md`; P09.2–P09.4 remain unstarted.

## P09.2a registration acceptance

Require independent analytic projection/axis/depth/RMSE tests, actual native inch-unit IFC reference vertices (including original placements), strict malformed/nonfinite/improper-rotation and unsupported-point tests, current-role/tenant/object isolation and CSRF tests, immutable rows/chained reviews/source integrity, reversible/populated migrations and drift. Run backend/frontend/scripts regression and actual browser creation/overlay/review/reload/mobile checks. Synthetic checkerboard + invented camera coordinates test wiring and arithmetic only; they are not genuine image/model registration ground truth. Full P09.2 remains incomplete until permissioned labelled real-world data and genuine inference evaluation exist. Executed evidence goes in [verification](27_P09_REGISTRATION_VERIFICATION.md).

## Standalone repository verification

Backend tests/scripts, migrations, Ruff, contracts/security and native/worker checks use only this repository's source/assets and backend Compose. Frontend lint/typecheck/components/build/browser checks use the separate frontend repository. UI/API acceptance needs compatible running services on `construction-ai-local`, not a sibling checkout or shared-root Compose. The API-only runtime release gate defaults to six public checks; an explicitly supplied web URL enables the ten-check combined mode. Record actual mode/results and do not carry earlier service/test counts forward as new split evidence. See [repository layout](33_REPOSITORY_LAYOUT.md); fresh split results and scope limits are recorded there.
