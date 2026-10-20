# API contracts — v1
All business routes start `/api/v1`; P00 uses HTTP-only opaque cookie sessions; `project_id` access is enforced by the backend. UUID identifiers. Standard error: `{code, message, details, request_id}`. FastAPI's `/openapi.json` and `contracts/openapi.json` describe implemented endpoints; the later-phase routes below are specifications.

## Implemented P00 endpoints

| Verb | Route (under /api/v1) | Result |
|---|---|---|
| POST | /auth/register | 201 organization-admin account + session/CSRF cookies |
| POST | /auth/login | 200 account + rotated cookies |
| GET | /auth/me | 200 current account/organization |
| POST | /auth/logout | 204 revoked session |
| GET, POST | /auth/members | Own-org members / 201 admin-provisioned member |
| GET, POST | /projects/ | Paginated authorized list / 201 persisted project |
| GET, PUT, DELETE | /projects/{project_id}/ | Detail / full validated replacement / 204 deletion |
| GET, PUT | /projects/{project_id}/members/ | Members / assign an own-org member's project role |
| DELETE | /projects/{project_id}/members/{user_id}/ | 204 access revocation |
| GET, POST | /projects/{project_id}/assets/ | Private note metadata list / 201 UTF-8 text note (multipart `file`) |
| GET | /projects/{project_id}/assets/{asset_id}/download | Authorized attachment stream |

Non-business operational endpoints are `/health/live` and `/health/ready`. Project writes require `name`, `currency`, `region`, `timezone`, `unit_preferences` and `calendar`; status defaults explicitly to `active`. Example:

```json
{"name":"Office","currency":"PKR","region":"Pakistan","timezone":"Asia/Karachi","unit_preferences":"SI","calendar":{"working_weekdays":[0,1,2,3,4],"hours_per_day":8}}
```

Lists return `{items,total,offset,limit}`; projects default to 50/page, at most 100. `PUT` is a complete replacement and validates all fields; no hidden partial-update defaults. `role` in project responses describes effective access. Org admins can access all own-org projects; other users need a current ProjectMembership. Unauthorized/foreign IDs return 404, accessible-role failures 403, unauthenticated requests 401. Cookie mutations require a trusted `Origin` and `X-CSRF-Token`; login/register require Origin and JSON. See the operations document for the exact role matrix.

## Implemented P01 endpoints

All routes below are under `/api/v1`, project-scoped and cookie-authenticated. Mutations require CSRF and trusted Origin.

| Verb | Route | Result |
|---|---|---|
| POST | /projects/{project_id}/concept-models/preview/ | 200 canonical geometry/quantities/hash; no persistence; write role required |
| POST | /projects/{project_id}/concept-models/ | 201 new immutable version with complete snapshot; write role required |
| GET | /projects/{project_id}/model-versions/ | `{items,total,offset,limit}`, newest ordinal first; default 50, max 100 |
| GET | /projects/{project_id}/model-versions/{version_id}/ | Version, original input, normalized parameters, elements, quantities and provenance |

Save and preview accept the same `ConceptInput`. `parent_version_id` is optional and must resolve within the accessible project. Only `rectangular` is supported. Input dimensions are finite positive decimals with at most four decimal places; plot/footprint normalized lengths must be 0.1–1000 m, floor height 0.1–20 m, and optional slab thickness positive and at most floor height. These are input/resource bounds, not engineering recommendations. Plot and building independently declare `m` or `ft` (1 ft = 0.3048 m); storeys are strict integers 1–8. Footprint must fit within the plot in both normalized dimensions. Unknown fields are rejected.

Snapshot results use decimal strings and SI (`m2`/`m3`). Each quantity includes `value`, `unit`, `status`, `source_type`, `method`, `inputs`, `warnings`, `element_key`, and persisted `element_id`/`id`. Missing thickness produces `slab_volume` with `value:null`, `status:unavailable` and an explicit warning; no slab geometry is generated. Preview IDs are null. Snapshot and model-version IDs anchor persisted evidence. GET responses return stored results rather than recalculating against a newer engine. No version-update/delete route exists; revisions use POST and a parent ID.

## Implemented P02 endpoints

All routes below are under `/api/v1`, require current project membership, and use the standard error contract. Admin/manager/editor may mutate with CSRF + trusted Origin; all project roles may read/export. No unscoped estimate route exists.

| Verb | Route | Result |
|---|---|---|
| GET | /projects/{project_id}/rate-libraries/template/ | Blank authorized CSV attachment; no example prices |
| POST | /projects/{project_id}/rate-libraries/import/ | Multipart `file` + `metadata` JSON string; synchronous 201 immutable library/items |
| GET | /projects/{project_id}/rate-libraries/ | Paginated newest-first library summaries |
| GET | /projects/{project_id}/rate-libraries/{library_id}/ | Library/source/currency version and typed rate items |
| GET | /projects/{project_id}/rate-libraries/{library_id}/source/ | Original UTF-8 source as authorized text attachment |
| POST | /projects/{project_id}/estimates/ | Synchronous 201 immutable estimate and traced lines |
| GET | /projects/{project_id}/estimates/ | Paginated newest-first estimate summaries |
| GET | /projects/{project_id}/estimates/{estimate_id}/ | Stored lines, additions, coverage, source/settings/hash provenance |
| GET | /projects/{project_id}/estimates/{estimate_id}/export/ | Authorized BOQ CSV including metadata/coverage/settings/evidence |

Lists default to 50/max100. Imports accept 1 MiB / 500 rows with exact header order `cost_code,description,category,unit,currency,rate,effective_date,is_demo_data`. All metadata fields are required: `{name,source,region,currency,effective_date}`. Dates must be `YYYY-MM-DD`; all row currencies/dates must match metadata, and currency must match the current project. Units `m,m2,m3,kg,h,each` only; category `material,labor,equipment,subcontract,other`; demo flags literally `true`/`false`. Case-insensitive duplicate codes, malformed headers/CSV/UTF-8, incompatible metadata and missing/invalid/negative rates reject the entire import. Zero rates require explicit `0`. Formula-like descriptions are treated as data and sanitized on BOQ export, never executed.

`EstimateInput` requires `name`, project-owned `model_version_id`, `rate_library_id`, `mappings` and all `additions`. Every saved quantity needs one `{quantity_id,disposition,rate_item_id,reason}`; disposition is `rate`, `unpriced` or `exclude`. A rate ID is required only for `rate`, belongs to the selected library and must have exactly the quantity unit. Reason is required for all dispositions. Additions `{allowance,overhead,contingency,tax,markup}` are explicit decimal **strings** representing percentages (0–1000; <=4 decimal places), each based on priced direct subtotal. Unsupported fields/bases are rejected.

Output money/quantity/rate/product values are strings; missing values null. Coverage exposes `total,priced,unpriced,unavailable,excluded,status`. `direct_subtotal` sums rounded priced lines; `priced_subtotal` includes separately rounded additions. Both remain null when there are no priced lines. `priced_scope` does not assert whole-project coverage. Library/estimate references and stored currency rules are immutable; new imports/settings produce new versions. See cost policy/ADRs for precise rounding/hash rules. CSV records include metadata, coverage, warnings, assumptions, exclusions, JSON settings, lines and additions; formula-like user cells are escaped, while raw source text preserves the original hash.

## Implemented P03 endpoints
All routes are authenticated/project-scoped under `/api/v1`. Editor/manager/admin may POST with CSRF/trusted Origin; all current project roles may GET/download. Foreign/unassigned IDs return404, write-role failures403; no unscoped run endpoint.

| Verb | Project-scoped route suffix | Result |
|---|---|---|
| GET | /activities/template/{kind}/ | Blank CSV; kind activities or dependencies |
| POST | /activities/import/ | Multipart activities + dependencies + metadata JSON string; synchronous201 immutable graph |
| GET | /activity-versions/ | Paginated graph summaries |
| GET | /activity-versions/{version_id}/ | Activities/dependencies/source/hash |
| GET | /activity-versions/{version_id}/source/{kind}/ | Exact original UTF-8 text attachment |
| POST, GET | /calendars/ | 201 new immutable calendar / paginated calendar list |
| GET | /calendars/{calendar_id}/ | Frozen workweek/hours/holidays/timezone/hash |
| POST | /schedules/calculate/ | Synchronous201 stored run, including incomplete runs |
| GET | /schedule-runs/ | Paginated run summaries |
| GET | /schedule-runs/{run_id}/ | Stored CPM, duration evidence, calendar/settings/source provenance |

Suffixes follow `/projects/{project_id}`. Lists default50/max100, newest ordinals first. Import metadata requires `{name,source,is_demo_data}` with strict boolean; templates/limits/FS0 rules are in the simulation spec. Uploads accept text/csv,application/csv,text/plain,application/vnd.ms-excel with actual UTF-8 CSV validation. All validation is atomic.

Calendar input requires `{name,working_weekdays,hours_per_day,holidays,timezone}`; no missing calendar defaults. Schedule input requires `{name,activity_version_id,calendar_id,start_date,duration_mappings}`, optional `model_version_id`. Empty mappings explicitly use fixed durations/leave missing durations unresolved. Each mapping `{activity_id,quantity_id,daily_productivity,unit,reason}` requires positive decimal-string productivity (<=18 integer/6 fractional digits), SI unit exactly matching a selected snapshot quantity, and no duplicate activity. Dates must beYYYY-MM-DD. Unknown fields rejected. Fixed activity duration cannot be overridden.

Result status complete/incomplete; complete has integer workday ES/EF/LS/LF/float, critical flags/actual critical links and local dates. Incomplete preserves available duration evidence while all CPM metrics/dates remain null. Result includes calendar/settings snapshot, original source hashes, quantity/model/snapshot provenance, engine/hash, assumptions/exclusions/warnings. GET never recalculates. No PATCH/DELETE graph/calendar/run, no implicit productivity or schedule jobs. P04 scenario comparison/reporting is separate and never changes these source records.

## Later-phase route specifications
| Verb | Route | Result |
|---|---|---|
| POST | /projects/ | 201 project |
| GET | /projects/ | paginated project list |
| GET | /model-versions/{id}/elements/ | paginated normalized elements |
| GET | /elements/{id}/ | properties, quantities, provenance |
| POST | /scenarios/{id}/reviews/ | 201 recorded human decision |
| GET | /jobs/{id}/ | status, percent if known, error |

## Canonical example: concept POST
```json
{"name":"Office concept A","plot":{"width":"40","depth":"30","unit":"m"},"building":{"footprint_width":"24","footprint_depth":"18","storeys":4,"floor_to_floor_height":"3.5","slab_thickness":null,"unit":"m","template":"rectangular"},"parent_version_id":null}
```
Reject if footprint exceeds plot or unsupported storeys; result `source_type: concept`, `design_status: conceptual`, with assumptions/exclusions.

## Example: P04 scenario creation
```json
{"name":"Width sensitivity","baseline_id":"uuid","changes":[{"operation":"concept_dimension_update","footprint_width":"12","unit":"m","reason":"Review a wider conceptual footprint"}]}
```
The baseline must exist in the authorized project. Only documented typed operations are accepted; no free-text geometry command is interpreted. IFC scenario baselines and geometry editing remain unavailable in P05; concept scenarios keep their P04 contract.

## Example: estimate detail
```json
{"estimate_id":"uuid","snapshot_id":"uuid","currency":"PKR","lines":[{"code":"CONC-001","description":"Concrete","quantity":"5.000","unit":"m3","rate":"20000.00","amount":"100000.00","rate_source":"user_csv","quantity_source":"model_derived"}],"direct_cost":"100000.00","allowances":"0.00","total":"100000.00","coverage":{"priced_lines":1,"unpriced_lines":0},"warnings":[]}
```
All numbers representing money/precise quantities use decimal strings.

## Example: assistant output
```json
{"answer":"The quoted direct-cost delta is PKR 100,000 because ...","citations":[{"kind":"estimate_line","id":"uuid","field":"amount"}],"calculated_by":"estimating_engine","limitations":[]}
```

## API security
No cross-project ID resolution even when IDs are guessed; rate limits and permission checks on expensive jobs; async tasks reevaluate scope; authorized local-file streaming routes; project audit for every write.

See `contracts/openapi-starter.yaml` as a seed only, not the full generated API contract. FastAPI-generated OpenAPI (/openapi.json) is source of truth once code exists.

## Implemented P04 endpoints
All routes are under `/api/v1/projects/{project_id}` and require current project access. Admin/manager/editor may POST with trusted Origin/CSRF; viewers/reviewers can read and export. Foreign or unassigned references return404; accessible write-role failures403.

| Verb | Route suffix | Result |
|---|---|---|
| POST, GET | /baselines/ | Synchronous201 immutable baseline / paginated summaries |
| GET | /baselines/{baseline_id}/ | Full frozen source/settings/context evidence |
| POST, GET | /scenarios/ | Synchronous201 calculated immutable run / paginated summaries |
| GET | /scenarios/{scenario_id}/ | Stored baseline/proposed/delta metrics and evidence |
| GET | /scenarios/{scenario_id}/report/?format=html | Authorized self-contained review HTML attachment |
| GET | /scenarios/{scenario_id}/report/?format=json | Authorized full stored JSON attachment |

Lists default50/max100, newest ordinal first. `BaselineInput` requires `{name,model_version_id,estimate_id,schedule_run_id}`. All three source versions must belong to the project and form a coherent snapshot selection. Library/graph/calendar and calculation settings are derived from those immutable sources, never from current defaults.

`ScenarioInput` requires `{name,baseline_id,changes}`. Explicit `changes:[]` saves a zero-change comparison. At most20 changes, one per target; combine dimensions in one concept patch. Every change requires a nonempty reason:

- `concept_dimension_update`: matching original building `unit` (`m`/`ft`), and at least one of decimal-string `footprint_width`, `footprint_depth`, `floor_to_floor_height`, `slab_thickness` or strict integer `storeys`. Lengths allow at most4 fractional places and remain subject to all P01 normalized bounds/plot fit. Thickness may change only when it already exists; explicit null/add/remove is unsupported. Plot, template and unit changes are unsupported.
- `rate_override`: selected frozen-library `rate_item_id`, nonnegative decimal-string `unit_rate` (at most18 integer/6 fractional places), and reason. It changes the scenario price without editing the imported library.
- `activity_duration_override`: selected frozen-graph `activity_id`, strict integer `duration_workdays`0–10000, and reason. It replaces any mapped productivity duration for that activity, retaining override evidence; it does not edit the graph.

Unknown operations/fields, duplicate targets and unsupported geometry return422 with an explicit explanation. Baseline engine/hash reproduction conflicts return409 rather than silently using changed rules. Stored results include `proposed_concept`, `proposed_estimate`, `proposed_schedule`, metrics and top contributors, source correspondence, changes, warnings/assumptions/exclusions, engine/report versions and hash. Metric values are exact strings or null; percentages are rounded to four decimal places and serialized without trailing zeros with `percentage_status:available|not_applicable|unavailable`. Zero baseline has no percentage denominator. Missing values preserve null. `status:compared|needs_review` does not approve the scenario.

Reports render the same stored result; JSON uses `{report_version,scope,provenance,scenario}` with the complete `ScenarioRead` under `scenario`. HTML includes that full evidence as escaped text. Proposed estimate/schedule hashes cover the reused pure calculator results; the outer scenario hash also covers changes, overrides, comparisons and frozen baseline. Unsupported pinned report version returns409. No mutation, apply/approve, draft append, simulate job or public report URL is exposed. Report downloads reevaluate membership and remain no-store/nosniff with a sandboxing Content-Security-Policy.

## Implemented P05 endpoints
All suffixes follow `/api/v1/projects/{project_id}`. Every request checks current project membership; POST requires admin/manager/editor, trusted Origin and CSRF. Foreign/unassigned IDs return404. No public asset URL or unscoped job/model download is exposed.

| Verb | Route suffix | Result |
|---|---|---|
| POST | /ifc-uploads/ | Multipart file + metadata JSON;202 durable import job |
| GET | /ifc-jobs/ | Paginated import jobs |
| GET | /ifc-jobs/{job_id}/ | Stored state/attempt/source/errors/publication identity |
| POST | /ifc-jobs/{job_id}/retry/ | 202 explicit bounded retry of a failed job |
| GET | /ifc-jobs/{job_id}/source/ | Authorized original IFC attachment, including failed imports |
| GET | /ifc-models/ | Paginated published IFC versions |
| GET | /ifc-models/{version_id}/ | Stored elements/properties/quantities/units/coverage/provenance |
| GET | /ifc-models/{version_id}/viewer-asset/ | Authorized canonical mesh JSON attachment |
| GET | /ifc-models/{version_id}/source/ | Authorized original IFC attachment |

Lists use `{items,total,offset,limit}`, default50/max100. Upload metadata requires `{name,source,is_demo_data,idempotency_key}`; classification is a strict boolean and the idempotency key a UUID. Only plain STEP `.ifc` with IFC4 schema is supported, bounded by the smaller of configured upload bytes and10 MiB (default10 MiB). ZIP/XML, unsupported schema, URLs and empty/signature-invalid sources reject before dispatch. Same project/key with identical bytes/metadata returns the existing job; a different payload returns409. At most20 queued/running imports may exist per project. A project lock serializes capacity checks for new upload and failed-job retry; excess capacity returns429, retaining neither a new job nor new source. Identical idempotency replay bypasses this capacity check because it creates no new active work. Filenames are display-only and sanitized; disk paths are UUIDs.

`IfcJobRead` exposes queued/running/completed/failed, attempt1–3, safe error code/message, warnings, optional model_version_id, engine, source/name/demo flag, sanitized filename/size/hash, `scan_status:not_scanned` and timestamps. Progress is represented by actual state, with no fabricated percent. Worker authorization uses the current requester/project write role at claim and publish. Explicit retry records its authorized requester for that attempt. Dispatcher scans every15s, suppresses successful dispatch for30s and marks running jobs interrupted after the lease (default240s); no automatic business retry bypasses review. Source/parser/artifact errors fail explicitly; publication is atomic. Retry is limited to failed jobs and the same retained source.

`IfcModelRead` includes immutable identity/source/schema/demo/import-job/viewer-hash/warnings/coverage and a typed snapshot. Elements have UUID/key/EXPRESS ID/nullable GUID/class/name/storey, geometry availability and bounded properties/provenance. Quantities include persisted IDs and element key, kind, exact value or null, SI unit, status, method/inputs/warnings. Seven slots distinguish authored net/gross measurements from geometry-derived volume. Mesh schema `ifc-mesh/1.0.0` uses stored element UUIDs/EXPRESS IDs, SI positions/indices, common origin and documented world-to-view transform. Downloads reevaluate access and SHA256-verify/rewind the same safely opened regular-file handle before streaming; corruption returns409.

Existing POST `/estimates/` accepts saved IFC `model_version_id` using the same P02 explicit dispositions/reasons/unit-compatible rates/additions; mapping bound2000 covers at most200 elements ×7 slots. Existing estimate read/export contracts remain unchanged. `/model-versions/` stays concept-only; `/ifc-models/` is the separate IFC list. Concept preview/revision, scheduling and scenario baseline readers explicitly reject IFC models rather than reinterpret IFC metadata as concept dimensions. No IFC edits, schedule adaptation, AI or approvals are added.

## P06 assistant endpoints
Routes follow `/api/v1/projects/{project_id}` and require current read membership. Every project role may ask or extract with trusted Origin/CSRF; this persists only validated AIInteraction/audit, never edits a design or calculation. Source IDs are independently scoped; foreign/unassigned references return 404. Publication reevaluates current authorization after inference.

| Verb | Route suffix | Result |
|---|---|---|
| GET | `/assistant/status/` | Selected provider/model, enabled/configuration status and curated message |
| GET | `/assistant/evidence/?kind=...&id=...` | Authorized exact saved facts/citations; usable without provider |
| POST | `/assistant/` | 201 immutable validated grounded interaction |
| POST | `/assistant/briefs/` | 201 immutable validated partial/complete brief draft |
| GET | `/assistant/` | Paginated project interaction history |
| GET | `/assistant/{interaction_id}/` | Stored validated answer/draft/evidence/provider trace |

`AssistantInput` requires a question of 1–2000 characters and `{kind,id}` source selection. `kind: project` requires a null ID; `model`, `estimate`, `schedule` and `scenario` require a UUID. `BriefInput` requires a brief of 1–4000 characters. Unknown fields/operations are rejected. Questions cannot override selected scope, endpoint/model configuration, tools or system policy.

`EvidenceBundle` uses `saved-project-evidence/1.0.0`, at most 64 facts and 32 KiB of serialized UTF-8, an explicit source, warnings, a truncation flag and a canonical hash. Display labels are limited to 160 characters and methods to 240; source text values to 256. Up to 12 warnings of 300 characters each are retained, plus an explicit truncation notice. Exact saved numeric strings remain unchanged. A fact has exact saved value/unit/status/method and a server citation with root/child ID, JSON pointer, relative scoped URL and source hash. Answer requests use a compact projection without citation URLs, targeting at most 6 KiB for instructions, context and dynamic schema within the shared 8 KiB provider limit and returns a private structured intent, at most 12 unique integer indexes restricted to the actual visible facts and limitation enum. Trusted code maps indexes to durable public fact IDs; request-specific schema and independent validation both constrain scope. Further model-context omission is recorded separately. Server-required retained summaries/coverage/missingness accompany valid selected facts. The server rejects unknown/fabricated facts and renders claims from retrieved values; no model-produced business numerics/free prose/URLs are accepted.

`AssistantRead` contains immutable interaction identity/project/kind/question/source, rendered answer/claims/evidence or BriefDraft, actual ProviderTrace, warnings and created_at. Trace records `provider: openai|ollama`, actual returned model, prompt/options, nullable usage and measured duration. OpenAI records its response ID in options and leaves model digest/server version null; Ollama retains its verified digest/server metadata. Historical interactions remain readable. The private brief plan selects exactly 12 nullable clause indexes: Ollama uses fixed-order `prefixItems`, while the OpenAI wire schema uses 12 required field-name keys with per-field eligible-index/null enums, mapped back into the same validated internal order. Trusted code extracts original literals/units/labels/quotes; model-produced values or quotations are never accepted. At most 64 source clauses of up to 256 characters each are allowed; excess returns 422. A public candidate exists only when required P01 inputs are valid. No thickness, dimensions, units, template, storeys or material is defaulted.

Disabled, unavailable or mismatched providers, and unavailable Redis limits, return 503. Invalid, unknown, extra, duplicate or nonfinite model output returns a curated 502; oversized request context returns 422. Rate or capacity limits return 429. Redis permits six attempts per project per minute and one active inference globally and per project, using 150-second leases. Total inference is bounded to 120 seconds, connections to 5 seconds and responses to 64 KiB. Ollama status probes are bounded to 3 seconds; OpenAI status makes no network request, and `available:true`/Ready means enabled with a configured key, not verified access. Lists default to 20 records, allow at most 50 and return saved history without rerunning a model. OpenAI uses Responses structured output at its fixed server endpoint with `store:false`; there are no retries/fallbacks, apply/approve operations, AI arithmetic, automatic model saves or model-directed arbitrary retrieval. See `docs/29_AI_PROVIDER_CONFIGURATION.md`.
## P07 IFC comparison, review and export endpoints

All routes follow `/api/v1/projects/{project_id}` and check current project membership. Comparison POST requires editor, manager or admin write access. Review POST requires reviewer, manager or admin review access; an editor cannot approve its own work through that role alone. All project roles may read and export. POSTs use existing trusted Origin and CSRF validation. Sources and selected reviews are independently scoped; foreign or inaccessible IDs return 404. These endpoints review IFC comparisons, not concept scenarios; the proposed scenario-review route above remains outside the implemented P07 slice.

| Verb | Route suffix | Result |
|---|---|---|
| POST | `/ifc-comparisons/` | 201 immutable saved comparison |
| GET | `/ifc-comparisons/` | Paginated comparison summaries, newest ordinal first |
| GET | `/ifc-comparisons/{comparison_id}/` | Frozen comparison plus validated current review status/latest ID |
| POST | `/ifc-comparisons/{comparison_id}/reviews/` | 201 immutable appended review |
| GET | `/ifc-comparisons/{comparison_id}/reviews/` | Paginated validated review chain, oldest ordinal first |
| GET | `/ifc-comparisons/{comparison_id}/reviews/{review_id}/` | Selected immutable review after chain verification |
| GET | `/ifc-comparisons/{comparison_id}/report/?format=html\|json` | Stored comparison-only attachment |
| GET | `/ifc-comparisons/{comparison_id}/report/?format=html\|json&review_id={review_id}` | Attachment pinned to the chain through that review |

`ComparisonInput` requires `{name,before_model_version_id,after_model_version_id}`. Name is a nonempty single line of at most 200 characters. Both IDs must identify distinct saved IFC versions in the current project; no concept or guessed revision matching is accepted. Unknown fields are rejected. `ComparisonRead` includes immutable root metadata, frozen creator UUID/email/role, engine/hash and full `ComparisonResult`. List/detail responses expose derived `review_status: needs_review|request_changes|approved` and `latest_review_id`; those fields do not modify the frozen comparison or comparison-only report.

`ComparisonResult` pins `ifc-revision-diff/1.0.0` and `ifc-revision-report/1.0.0`, both full saved IFC read models, entry counts, deterministic entries, warnings, assumptions, exclusions, `recalculation_required` and `approval_blockers`. Each entry retains its category, stable key, GUID or unresolved identity, reason and exact before/after element UUID lists. Each `FieldChange` retains a semantic path, `before_present`/`after_present`, typed before/after literals and JSON pointers into the frozen sources. Absence differs from explicit null. Quantity values remain exact saved strings; no numeric delta, cost or schedule is calculated. `recalculation_required: false` means only that no supported retained-field differences were detected; it cannot rule out full geometry, placement or material changes or authorize estimate/schedule reuse. Category counts describe entries rather than source elements; `matched_pairs` equals changed plus unchanged entries, and every source element appears exactly once, including grouped ambiguities.

Matching uses exact valid unique GUIDs. Original collisions remain ambiguous even when import cleared the canonical GUID. Invalid, missing or inconsistent identities remain unmatched. Duplicate property-set/name pairs, regardless of value type, empty or whitespace-only property identities, and duplicate quantity kinds are ambiguous. Supported attributes and property/quantity scope are specified in `docs/06_SIMULATION_SPEC.md`. Full geometry, property-unit conversion and semantic similarity matching are unsupported. Ordinary added, removed or changed entries do not block approval. `approval_blockers` contains exactly the ordered nonempty categories `ambiguous` and `unmatched`; unavailable quantities and retained scope warnings do not imply complete assessment or become additional automatic blockers.

`ReviewInput` requires `{decision,comment,expected_review_id,confirm_review}`. Decision is `comment`, `request_changes` or `approve`; the nonempty comment allows at most 2000 characters, with newlines/tabs but no other control characters. `expected_review_id` is the latest observed review UUID, or null for the first append. `confirm_review` is a strict boolean and must be true for approval. A stale pointer or blocked approval returns 409 without an append. `request_changes` sets that effective status; `approve` sets `approved`; `comment` preserves the preceding status, initially `needs_review`. `ReviewRead` freezes actor UUID/email/role, previous review UUID/hash, comparison hash, decision/comment/confirmation, effective status, pinned report version, content hash and timestamp. Chains cannot be edited or individually deleted.

Lists use `{items,total,offset,limit}`, default 50 and maximum 100. Each source is bounded to 200 elements and 1400 quantity slots; a comparison to 400 entries, 2000 field changes per entry and 16 MiB of canonical frozen JSON. Oversize returns 422 before persistence. At most 500 reviews may append to one comparison; excess returns 429. Readback checks retained content and pinned engine/report availability, returning 409 on incompatible or damaged provenance rather than recalculating.

Report `format` defaults to `html`; JSON includes full frozen sources and the selected review prefix. Omitting `review_id` excludes all reviews and the changing latest pointer. Selecting a review freezes status and the chain through that exact record, so later appends leave the attachment unchanged. `report_hash` is SHA256 of canonical UTF-8 JSON excluding its own hash field, using sorted keys, compact separators, ASCII escapes and no nonfinite values. `X-Report-SHA256` hashes the actual returned attachment bytes. Downloads use fixed UUID filenames, `no-store`, `nosniff` and sandboxed CSP; HTML escapes imported text/comments and includes complete frozen evidence. Rendering writes no files and performs no recalculation or source modification.

## P09.1 SiteTwin observation contracts

All paths below are relative to `/api/v1/projects/{project_id}` and require current session/project access. Writers are admin/manager/editor; human review append is admin/manager/reviewer. Reads include current viewers. Unknown metadata/review fields are rejected.

| Method | Path | Contract |
|---|---|---|
| POST | `/site-observations/` | 201 immutable photo+manual observation; multipart `file` and `metadata` JSON |
| GET | `/site-observations/` | Newest-first paginated summaries, `{items,total,offset,limit}` |
| GET | `/site-observations/{observation_id}/` | Saved observation/photo provenance and current review pointer/status |
| GET | `/site-observations/{observation_id}/photo/source/` | Original bytes, private attachment, exact source hash |
| GET | `/site-observations/{observation_id}/photo/preview/` | Metadata-stripped canonical PNG, private inline preview, exact preview hash |
| POST | `/site-observations/{observation_id}/reviews/` | 201 immutable append; optimistic history check |
| GET | `/site-observations/{observation_id}/reviews/` | Chronological paginated review records |
| GET | `/site-observations/{observation_id}/reviews/{review_id}/` | Authorized selected historical review |

Metadata requires `{observed_at,location,description,is_demo_data}`. `observed_at` is a timezone-aware ISO timestamp explicitly supplied by the author; it does not come from trusted camera/GPS evidence. Location is a nonempty single line of at most 200 characters, description at most 2000, and demo classification an explicit strict boolean. No detection, bounding boxes, progress percentage, coordinate registration, geometry or cost/schedule fields are accepted. Correction means another immutable upload/observation.

Review input is `{decision,comment,expected_review_id,confirm_review}`. Decision is `comment|verify|reject`; comment is required and bounded to 2000 characters. `expected_review_id` is required, explicitly null for the first review. Verification requires explicit `confirm_review:true`. Stale submissions return409; comments preserve the preceding `needs_review|verified|rejected` status. A review verifies/rejects the saved manual observation, never engineering fitness or measured construction completion. Original observation hash and preceding review ID/hash are retained. No update/delete/apply/automatic-approval route is exposed.

## P09.2a registration contracts

All routes are under `/api/v1/projects/{project_id}/site-registrations`; current project access, same-origin CSRF and existing roles apply. GET `/` lists immutable registrations (offset≥0,limit1–100); POST `/` creates one with `{observation_id,model_version_id,name,calibration,points}`. GET `/{registration_id}/` reads it. GET `/reference-vertices/` requires `model_version_id,element_id` and bounded pagination; returns pinned snapshot/source/viewer hashes plus native vertex index and IFC world SI coordinate. A vertex index is meaningful only for that immutable mesh/element.

Calibration explicitly requires `model:rectified_pinhole,fx_px,fy_px,cx_px,cy_px,rotation_world_to_camera` (3×3), `translation_world_to_camera_m` (3), `provenance` and strict-true `confirm_preview_coordinates`. Four to24 points each require `{label,element_id,vertex_index,observed_pixel:[u,v]}` with unique labels/vertex references. Unknown fields (including client world coordinates, distortion and inferred results) reject; numeric strings/booleans/nonfinite values reject. Saved reads retain calibration, server-resolved result, source provenance, hashes/engine/actor and derived review status/latest pointer. Point statuses and nullable aggregates are specified in [calculation rules](06_SIMULATION_SPEC.md).

GET/POST `/{registration_id}/reviews/` and GET `/{registration_id}/reviews/{review_id}/` retain append-only review. Write shape is `{decision:comment|verify|reject,comment,expected_review_id,confirm_review}`. Verification needs explicit confirmation and no unsupported reference points. Stale history returns409; caps return429; invalid/unsupported input422; source-integrity failure409. Current write/review roles are independently enforced at publication. Prior API contracts remain unchanged.

## P09.2b pose preview contract

POST `/api/v1/projects/{project_id}/site-registrations/estimate-pose/` requires current admin/manager/editor access and same-origin CSRF. Input: `{observation_id,model_version_id,intrinsics,points}`. Intrinsics contain the same rectified-pinhole focal lengths, principal point, explicit coordinate confirmation and source text (maximum1700 characters), without rotation/translation. Six to24 unique correspondences resolve actual saved IFC vertices; client world coordinates, camera guesses, distortion, estimator options and extra fields reject.

The 200 response is an unsaved `SitePosePreview`: pinned engine version, candidate full `calibration`, all fitting-point projections/residuals, current source `provenance`, `fit_point_count`, numerical `diagnostics`, `persisted:false`, `review_status:needs_review` and explicit limitations. Numerical/geometry scope failures return422; private source-integrity failures409; scope/role/session errors retain existing semantics. Preview writes no registration, review, audit or domain record. Saving is a separate existing POST `/`, revalidates all sources and retains the accepted camera/source text and frozen projection under the unchanged registration engine. Structured preview diagnostics are transient, not a new immutable solver certificate. See [pose workflow and numerical support](31_CAMERA_POSE_PREVIEW.md).

## P10 project agent — API 0.10.0

The versioned OpenAPI snapshot adds `/api/v1/agent/tools/`, conversation collection/detail, context, messages, explicit tools, action confirm/cancel and local attachment endpoints. Conversations remain owner-private with current project access; all mutations require trusted Origin/session/CSRF. Selected project IDs are server-bound for tool execution, and every non-GET domain tool requires its durable expiring input hash plus individual consent/review acknowledgements. Duplicate request/confirmation semantics and response/source evidence are detailed in `42_AGENT_WORKFLOWS.md`. Both repositories retain the same generated contract; no backend implementation is duplicated into the frontend.

Chat metadata follow-up: `PUT /api/v1/agent/conversations/{conversation_id}/` accepts a title-only strict payload, trims and validates 1–120 characters, locks/revalidates the owner and current project access, rejects active operations, audits the rename and returns AgentRead. It preserves revision, pending tool confirmations and project data. Existing DELETE removes only the private chat/attachments. These UI management routes are excluded from the AI tool catalogue. See [chat history](46_CHAT_HISTORY.md).
