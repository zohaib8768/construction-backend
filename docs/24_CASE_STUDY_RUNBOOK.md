# Local case-study runbook

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: P08 is complete locally as of 2026-10-15; the optional live-AI rerun was skipped at the user's request. Executed acceptance and benchmark results belong in [P08 verification](23_P08_VERIFICATION.md); the values below are reproducible fixture expectations, not measurements of a real construction project.

## Data disclosure and preparation

Use a dedicated local demonstration workspace/project. All rates, activity durations, productivity and revision models in this worked example are **synthetic demonstration data**, not market prices, an approved design or a construction programme. Preserve `is_demo_data: true` when importing synthetic CSVs or IFC files. Normal startup creates no seeded business data. Never replace a user's project with the worked example or use fixture adapters as genuine AI responses.

| Source | Purpose and scope |
|---|---|
| `fixtures/case-study/manifest.json` | Version `synthetic-case-study/1.0.0`, complete coherent inputs, expected figures and CSV byte/hash pins |
| `fixtures/concept-baseline.json` | Independent rectangular conceptual geometry and exact gross-quantity reference |
| `fixtures/case-study/rates.csv`, `fixtures/estimate-baseline.json` | Invented PKR rates, explicit exclusions and noncompounding additions |
| `fixtures/case-study/activities.csv`, `dependencies.csv` | Primary case-study graph with C blank for explicit area-productivity mapping |
| `fixtures/activities.csv`, `fixtures/dependencies.csv`, `fixtures/schedule-baseline.json` | Separate fixed-duration FS0 regression example |
| `fixtures/scenario-baseline.json` | Explicit price, duration and dimension sensitivities; its quantity/productivity schedule is distinct from the fixed-duration example |
| `fixtures/revisions/clean-before.ifc`, `clean-after.ifc` | Original synthetic revision pair, CC0-1.0, with pinned hashes in `metadata.json` |
| `fixtures/revisions/ambiguous-before.ifc`, `ambiguous-after.ifc`, `duplicate-properties-after.ifc` | Deliberate identity/property pathologies; approval must remain blocked |
| `fixtures/ifc/` | Unmodified buildingSMART interoperability examples, CC-BY-4.0 with attribution and exact hashes; not production seed data |

Start the backend from its retained private `.env` with `docker compose up --build -d --wait`, then start the independent frontend Compose from that repository with its own environment (`API_INTERNAL_URL=http://api:8000`). Backend creates `construction-ai-local`, which frontend joins externally. For a first backend installation, follow the README secret-generation procedure; never copy backend secrets into frontend configuration. Open http://localhost:3000 and create a local workspace and a clearly named synthetic project with PKR, an explicit region/timezone and chosen unit display. Registration credentials are local to this instance. Retain them privately and exclude them from benchmark/export artifacts.

The authenticated **Getting started** guide at `/getting-started` links to the existing workflows. Use **Follow the project guide** on a project overview for the authorized `?project={UUID}` context; **Open the workflow guide** on the project list starts without a project. Project context remains explicit; reading the guide performs no domain writes, prefills no production records and grants no permission. Viewer/reviewer roles can inspect evidence; normal write roles apply to creation and separate review roles to approvals.

## Optional authenticated demo preparation

Manual entry below remains available. To create the same coherent sources through existing public APIs, explicitly run `./scripts/seed-demo.sh` with a local account. By default it logs into an existing organization-admin account and creates a fresh, clearly labelled project. `--register` instead explicitly creates a new demonstration organization/account using the credentials you supply. It never selects an existing production project and does not import IFC, invoke AI or append an approval. The wrapper uses the current API image; rebuild through normal Compose startup after pulling changes so the image includes the CLI.

For Bash or Zsh, read credentials without putting the password in shell history or command arguments:

```sh
printf 'Local demo account email: '
read -r DEMO_EMAIL
printf 'Local demo account password: '
read -rs DEMO_PASSWORD
printf '\n'
export DEMO_EMAIL DEMO_PASSWORD
./scripts/seed-demo.sh --register
unset DEMO_PASSWORD
```

Omit `--register` when using an existing local organization admin. Credentials pass only through the temporary container environment and are omitted from the receipt. The wrapper mounts fixtures read-only and writes credential-free receipts under `${DEMO_RECEIPT_DIR}`, defaulting to `${TMPDIR:-/tmp}/construction-ai-demo`. Inside the container that directory is `/receipts`. The host receipt directory is mode 0700 and the wrapper runs with the host UID/GID; each 0600 receipt is exclusively reserved before any HTTP side effect and never replaced. Keep a completed or verified receipt: it retains dataset/source hashes, source UUIDs, exact expectations, bounded API timings, status and local navigation links.

`./scripts/seed-demo.sh --reuse /receipts/<prior-receipt>.json` logs in and verifies a completed or previously verified receipt through GETs only; supply the same account environment as above. It never repairs, reimports or overwrites source records. A verification invocation produces a new receipt with status `verified`; initial successful creation uses `completed`. Reuse never replaces its input receipt. A normal repeat creates a new project. Creation makes 19 public HTTP calls including readback; the CLI permits at most 32 calls and 2 MiB per response. HTTPX uses 30-second read/write/pool inactivity timeouts and a 5-second connection timeout; there is no overall request wall-clock deadline. Endpoints/origins are restricted to explicit local HTTP hosts, with redirects and inherited proxies disabled. On failure, preserve its receipt and inspect the explicitly created demo project; partially created records are not rolled back or silently repaired. Do not interpret setup API timings as a user study or benchmark of isolated engines.

## 1. Save the conceptual source

Choose **Open concept design**. Enter a 20 m × 20 m plot, 10 m × 8 m footprint, two storeys, 3 m floor height and 0.2 m slab thickness. Choose the supported rectangular template and give the model a synthetic name. Preview, inspect assumptions and save a version.

| Saved quantity | Expected exact value | Basis |
|---|---:|---|
| Footprint | 80 m2 | 10 × 8 |
| Gross floor area | 160 m2 | 10 × 8 × 2 |
| Gross envelope wall area | 216 m2 | 2 × (10 + 8) × (2 × 3) |
| Slab volume | 32 m3 | 10 × 8 × 2 × 0.2 |

These gross quantities exclude opening deductions and engineering components. Inspect the SI unit, method, source inputs, engine and snapshot hash. Browser geometry is a view of the canonical result, not a second takeoff calculation.

## 2. Price only the declared scope

Choose **Open estimating**, import `fixtures/case-study/rates.csv`, declare its synthetic source/classification and choose the saved concept. Map gross floor area to `FIN-001` at PKR 2000/m2 and slab volume to `CONC-001` at PKR 20000/m3. Explicitly exclude footprint and gross envelope wall area, with scope reasons; do not price overlapping quantities merely because units are compatible.

Confirm all five additions: allowance 0%, overhead 10%, contingency 0%, tax 5%, markup 0%. Each percentage independently uses the priced direct subtotal. Save a new estimate and inspect/download its BOQ.

| Saved amount | Expected PKR |
|---|---:|
| Gross floor area line | 320000.00 |
| Slab line | 640000.00 |
| Priced direct subtotal | 960000.00 |
| Overhead | 96000.00 |
| Tax | 48000.00 |
| Priced subtotal | 1104000.00 |

`fixtures/estimate-baseline.json` is the reference. This is the explicitly priced scope with exclusions, not a whole-project budget. Exact Decimal amounts and coverage must agree with the saved result; never fill missing values with zero.

## 3. Save a schedule with an explicit duration basis

Choose **Open schedule** and import `fixtures/case-study/activities.csv` and `fixtures/case-study/dependencies.csv` with synthetic source metadata. Save an explicit Monday–Friday calendar, eight hours per day, no holidays and `Asia/Karachi`. Start on 2026-10-16. Activities A=3, B=5 and D=2 workdays are fixed; C is deliberately blank. Select the saved concept and explicitly map C to gross floor area at **30 m2/workday**, with the manifest's synthetic scope reason.

C becomes ceil(160/30)=6 workdays. The saved project duration is **11 workdays**, critical activities A–C–D, and finish 2026-10-30. Inspect activity timing, calendar and dependency evidence. Project duration is the longest branch, not the sum of activities. `fixtures/case-study/manifest.json` and `fixtures/scenario-baseline.json` pin this quantity/productivity baseline.

For the separate fixed-duration regression example, import the top-level `fixtures/activities.csv` and `fixtures/dependencies.csv` as a new graph version, with C=2 and empty productivity mappings. Its project duration is **10 workdays**, critical A–B–D, C float 3, finish 2026-10-29, as pinned by `fixtures/schedule-baseline.json`. Never use that fixed schedule while expecting the primary case study's 11-to-12-workday width sensitivity.

## 4. Freeze and compare supported changes

Choose **Open scenarios** and freeze coherent saved concept, estimate and schedule versions. The estimate must use the concept; a quantity-mapped schedule must use it too. The baseline retains rates, graph, calendar, settings, hashes and engines. It is immutable and does not approve the sources.

On the quantity/productivity baseline above, change only footprint width from 10 to **12 m**, with a reason. Save the scenario through the normal review confirmation. `fixtures/scenario-baseline.json` expects:

| Metric | Baseline | Proposed | Signed delta |
|---|---:|---:|---:|
| Footprint, m2 | 80 | 96 | +16 |
| Gross floor area, m2 | 160 | 192 | +32 |
| Gross envelope wall area, m2 | 216 | 240 | +24 |
| Slab volume, m3 | 32 | 38.4 | +6.4 |
| Priced subtotal, PKR | 1104000.00 | 1324800.00 | +220800.00 |
| Project duration, workdays | 11 | 12 | +1 |
| Finish date | 2026-10-30 | 2026-11-02 | One additional working day |

Priced subtotal increases 20%. C becomes ceil(192/30)=7 workdays; the critical branch remains A–C–D. If the fixed-duration schedule was selected instead, width alone leaves its duration at **10 workdays**. An explicit C-duration override to 6 produces **11 workdays** on that fixed graph. Do not imply that all geometry changes automatically change time.

Inspect line contributors, missingness, provenance and original baseline values. Download authorized scenario HTML and JSON. Both render stored evidence without recalculation or applying the proposal.

## 5. Explain saved evidence, with AI optional

Choose **Open project assistant**, select the saved scenario and **View saved evidence**. This remains usable with `AI_ENABLED=false`. Inspect exact values, units, source hashes and local citation links.

For an actual local-model demonstration, follow README/local operations to run `./scripts/pull-ai-model.sh`, enable `AI_ENABLED=true` in the retained `.env` and start the `ai` profile. Ask why the saved priced subtotal changed. The model selects allowed fact indexes; trusted code renders exact saved values/citations. Check citation targets and retained coverage rather than accepting fluency as proof. Record actual model/server digests, latency and nullable usage separately from deterministic API timings. If disabled, unavailable or rejected, record that outcome and continue with saved evidence; never fabricate an answer.

A source-quoted concept brief is a separate optional path. Review exact quotes, complete missing fields and explicitly confirm conceptual review before normal preview/save. AI cannot create or approve a model automatically. Prior executed genuine inference evidence is in `docs/21_P06_VERIFICATION.md`; it is not a new P08 inference result.

## 6. Follow the IFC and revision path

Choose **Open IFC models**, import `fixtures/revisions/clean-before.ifc` and `clean-after.ifc` as explicitly synthetic sources, then wait for actual queued/running/completed states. Inspect the saved source hashes, warnings, properties, units and seven quantity slots. Select an element using Fragments or the accessible element list; the stored UUID must identify the same evidence. Missing geometry or WebGL preserves textual evidence and warnings. Source and canonical-mesh downloads require current authorization.

Choose **Open IFC revisions**, explicitly select before and after, and save a comparison. The clean pair contains one added, one removed, one changed and one unchanged entry. Inspect retained property literals and quantity unit/status/method/source UUID beside values, including absent versus null fields. Follow element links back to each source. No full geometry, property-unit interpretation, price or schedule comparison is implied.

A reviewer, manager or admin may append a comment or request changes. Approval requires explicit confirmation and no ambiguous/unmatched entries; it approves only retained supported scope. If demonstrating approval, perform it deliberately through the UI. Append a neutral comment and verify that it preserves the preceding decision. Select the earlier review and download its HTML/JSON prefix, then append another review and reproduce the same selected-cutoff bytes. Comparison-only reports omit all changing review pointers.

For the failure path, import the ambiguous or duplicate-property fixtures and compare them. Inspect preserved original GUID collisions, unmatched identities and duplicate properties. Approval must be blocked. Do not repair identities heuristically or bypass the conflict. IFC estimates remain a separate explicit quantity/rate mapping workflow; IFC scheduling and scenario geometry remain unsupported.

## Browser evidence and measurement scope

The case-study browser test writes `test-results/<case-study test>/case-study-benchmark.json` and attaches the same credential-free JSON to its result. Stages use monotonic automation wall milliseconds for registration, onboarding, concept, CSV estimating, scheduling, scenario creation, saved evidence and report downloads. Schema `case-study-browser-benchmark/1.0.0` retains the synthetic/dataset versions, browser/version/origin/platform/architecture/Node/workers environment, requested-AI flag, expected and observed exact values, fixture manifest/CSV hashes and sizes, saved engine/evidence/report-byte hashes, and completed/incomplete status. Its nine stages separately record registration/project setup, onboarding, concept, estimating, scheduling, baseline capture, scenario, saved evidence/optional AI, and report/mobile verification, each with monotonic wall milliseconds and a completion flag. One sample per stage provides no median, p95, throughput or human time-saved estimate. It includes UI rendering, waits and automation overhead rather than measuring isolated calculation-engine CPU time.

The standard case study records AI as `not_requested`. Only `P08_LIVE_AI=1` opts into an actual local-model stage. An opted-in browser run requires the provider to be available and an actual saved 201 response; disabled/unavailable/rejected inference fails that requested stage rather than silently skipping it. Successful genuine inference retains model digest, prompt version, token usage and duration. Screenshots include `case-study-desktop-guide.png`, `case-study-desktop-scenario.png` and `case-study-mobile-scenario.png` at mobile 390×844, with sidebar account identity masked, with basic skip-link/accessibility-name checks. Inspected screenshots and limited keyboard assertions do not establish comprehensive accessibility compliance. Artifacts exclude email, passwords, cookies, CSRF, headers and raw traces.

## Release, backup and evidence capture

Use `./scripts/check.sh` here for standalone backend Docker verification, or run its individual backend stages sequentially when CPU/memory contention requires it. Backend migrations are tested only against the `_test` database. `scripts/check-release.py` validates rendered backend Compose security/persistence without printing secrets, then checks API health, anonymous access/headers, rejected Origin and exact OpenAPI without account creation. Its default runtime gate has six API checks; an explicitly requested web URL also permits the ten-request combined gate. Run frontend lint/typecheck/component/build/browser verification separately from its repository using its own tests/fixtures and the running backend. Neither CI requires a sibling source checkout. Keep benchmark JSON/screenshots locally in ignored `test-results` and raw traces private; no cloud artifact upload or storage integration is configured. Historical P08 totals remain in the prior-layout ledger; fresh split checks are recorded in [repository layout](33_REPOSITORY_LAYOUT.md). A configured CI workflow is not a verified hosted execution or remote deployment.

Before retaining or replacing a demonstration environment, run `./scripts/backup.sh` with a new or empty destination to capture a matched PostgreSQL/media pair. Private staging, dump/archive validation and verified `SHA256SUMS` precede atomic publication; only previously running writers are paused and recovered. The host requires Python 3 and Docker Compose. Store backups and the corresponding `.env` privately. Verify `SHA256SUMS` before restore and use only the trusted paired procedure in `docs/14_P00_OPERATIONS.md`, including `pg_restore --exit-on-error`. Restore replaces data and must target the intended local environment; it is never automatic. Optional model weights are separately pinned and replaceable. Normal `docker compose down` preserves named volumes; `down -v` deletes them. Never use volume deletion as routine demo cleanup.

Benchmarks must disclose fixture identities/hashes, build/runtime versions, resource caps, warm/cold conditions, repetitions, individual samples, failures and measurement scope. A one-request or tiny-model fixture does not establish production throughput, model capacity, customer time savings, market accuracy or engineering validity. Test wall times are not user task times. Preserve immutable source/report hashes and distinguish screenshot observations, benchmark measurements and assertions from expected fixture arithmetic.

The delivered scope remains constrained conceptual geometry, explicit pricing/productivity, bounded IFC4 imports, exact retained-field comparisons and optional local grounded AI. Missing or unsupported evidence remains visible. No cloud storage, native IFC edits, structural certification, automated approvals, predictive ML or SiteTwin behavior is added by this case study.
