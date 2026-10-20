# Logical data model and invariants
## Entities (proposed SQLAlchemy 2.x ORM models, migrated with Alembic)
| Entity | Core fields / relationships |
|---|---|
| Organization | id UUID, name, created_at |
| User | id; email (unique), auth data |
| Membership | user_id, organization_id, role; unique pair |
| Project | id, organization_id, name, currency ISO4217, region, timezone, unit_preferences, status |
| ProjectMembership | user_id, project_id, role; unique pair |
| Asset | id, project_id, object_key, sha256, content_type, size, scan_status |
| ModelVersion | id, project_id, asset_id optional, source_type enum concept/ifc, schema, status, ordinal, parent_version_id, imported_at, import_warnings JSON |
| DesignSnapshot | id, model_version_id, parameter_json, coordinate_system, canonical_unit_system, engine_version, immutable hash |
| Element | id, snapshot_id, external_guid nullable, element_type, name, storey, geometry_ref, geometric_properties JSON, derived_property_sources JSON |
| ElementLink | snapshot_id, source_element_id, target_element_id, relation_type, provenance, confidence_category |
| Quantity | id, element_id, kind, Decimal value, unit, source_type, method, coverage_status |
| RateLibraryVersion | id, project_id, currency, effective_date, source, status |
| RateItem | id, library_version_id, cost_code, description, Decimal unit_rate, unit, cost_type, assumptions |
| EstimateVersion | id, snapshot_id, rate_library_version_id, calculation_rules_version, settings_snapshot, immutable created_at |
| EstimateLine | estimate_version_id, element_id nullable, quantity_id nullable, rate_item_id nullable, Decimal quantity, unit, Decimal rate, Decimal amount, basis, warning |
| ProjectCalendar | id, project_id, working_weekdays JSON, holidays JSON, hours_per_day |
| Activity | id, project_id, wbs_code, name, duration_days Decimal, duration_source, calendar_id, planned_dates nullable |
| ActivityLink | predecessor_id, successor_id, link_type, lag_days, unique edge |
| ElementActivityMap | element_id, activity_id, proportion or quantity_basis, mapping_source |
| ScheduleRun | id, project_id, snapshot_id, activity_graph_hash, calendar_version, algorithm_version, finish_date, total_duration, details JSON |
| Scenario | id, project_id, baseline_snapshot_id, baseline_estimate_id, baseline_schedule_run_id, name, state, creator_id |
| ScenarioChange | id, scenario_id, operation enum, target_kind/id, validated payload JSON, sequence |
| SimulationRun | id, scenario_id, input_hash, engine_version, state, started_at, completed_at, result_hash, warnings JSON |
| ImpactLine | run_id, category, target_id, baseline_value, proposed_value, delta, unit/currency, method, evidence_json |
| Review | scenario_id, reviewer_id, decision, comment, created_at |
| AIInteraction | project_id, user_id, model_identifier, prompt redaction metadata, tools_called JSON, output_refs JSON, safety_flags JSON |
| AuditEvent | actor_id, organization_id, project_id nullable, action, object_type/id, before_after_hashes, timestamp |

## Database constraints
- UUIDs; project_id enforced on every project-scoped query and serializer. For FK lookup scope by authorized project, not just UUID.
- Model versions, design snapshots, estimate versions and completed simulation runs are immutable; create new version instead of overwriting.
- Decimal quantities/rates/amounts and non-negative constraints where appropriate. Signed deltas permitted.
- Uniqueness constraints for `(snapshot_id, external_guid)` where nonnull, with warnings on duplicates; provenance must not be omitted.
- Activity DAG check in scheduling service, not just DB constraints; reject cycles before calculating.
- Cost line represents a **single** canonical unit; convert before multiplying, never combine m² and m³.
- Use foreign keys for modeled links, not string IDs in the canonical store. JSON used only for heterogeneous metadata and immutable calculation payloads.

## Data snapshots
Each scenario locks baseline snapshot, rate library, activity graph, calendar, units and engine version. Changes must not mutate source Element/Quantity. Store calculated outputs as immutable result records; verify hashes for reproducibility.

## Implemented P01 subset

ModelVersion currently supports `source_type=concept`, `design_status=conceptual`, name, created timestamp, project-wide ordinal, optional parent and creation transaction ID. IFC asset/schema/import fields are deferred to P05. Unique `(project_id, ordinal)` and `(project_id, id)` constraints plus a composite parent FK enforce lineage within a project.

DesignSnapshot owns one model version, original validated input, normalized SI parameters, coordinate frame, engine, SHA256 semantic content hash and explicit assumptions/exclusions. Element has a deterministic key unique within its snapshot, element type/name/storey, canonical box/plane geometry, method and normalized source inputs. External IFC GUIDs and ElementLink are deferred. Quantity links to an aggregate building Element and stores Numeric(48,24) or null, SI unit, status, source, formula, inputs and warnings. Available values must be nonnegative; unavailable values must be null; duplicate element/kind pairs are rejected.

All four concept tables are immutable after their atomic creation transaction, with database trigger enforcement. Original input, element and quantity records cannot be appended later. Revisions create new versions and lineage; deleting the owning project still cascades its concept data, while audit records persist. Hashes cover normalized semantic content and engine/provenance, excluding UUIDs/timestamps/names/parent/original units. See ADR-019 through ADR-024 for the implemented limits and rules.

## Implemented P02 persistence
- `rate_libraries`: project FK, ordinal, name, currency/minor units/currency rules version, explicit source/region/effective date, any-row demo flag, SHA256 of exact imported bytes, original UTF-8 CSV text, creation transaction ID.
- `rate_items`: library FK, unique cost code, description/category, supported SI unit, `Numeric(24,6)` nonnegative unit rate, effective date/demo flag, source row number and original row JSON. Imports reject case-insensitive duplicate codes.
- `estimate_versions`: project/snapshot/library FKs, ordinal/name, calculation rules version, content hash and immutable typed calculation payload. Payload retains settings, currency, coverage, rounded decimal-string subtotals/additions, assumptions/exclusions and source hashes.
- `estimate_lines`: estimate/quantity/element/optional rate FKs, unique `(estimate_id,quantity_id)`, nullable `Numeric(60,6)` amount and immutable evidence JSON with exact decimal-string inputs and unrounded product. Missing/excluded amounts are null; explicit zero rates are priced zero.

Alembic revision `5eeb2b393e86` adds these four tables. Triggers reject updates, individual deletes and later child inserts; inserts enforce project/snapshot/library scope. Authorized whole-project deletion still cascades all business rows and retains audit history. No individual import or estimate deletion/overwrite is exposed. All quantities receive one explicit disposition. Historical results use stored evidence, not recalculation or current project currency. This is estimate versioning, not P04 baseline approval.

## Implemented P03 persistence
Alembic `27246522f33f` adds six scheduling tables:

- `activity_versions`: project FK/ordinal/name/source/explicit demo flag, separate SHA256 hashes and exact UTF-8 CSV texts, creation transaction ID.
- `activities`: version FK, unique activity key, name, nullable integer duration 0–10000, source row and original row JSON. Imports reject case-insensitive duplicate keys. Null is missing; zero is an explicit milestone.
- `dependencies`: version/predecessor/successor FKs, unique edge, no self links, source row/original row. Only FS0 is accepted; relationship/lag are retained in original source and typed responses. Cycles are rejected by the service before persistence.
- `calendar_versions`: project FK/ordinal/name, sorted workweek/holidays, explicit hours/timezone, hash and transaction ID. Project calendar JSON only provides editable UI defaults.
- `schedule_runs`: project/graph/calendar/optional snapshot FKs, ordinal/name/engine/hash, immutable settings/provenance/CPM result JSON and creation transaction ID.
- `schedule_lines`: run/activity/optional quantity FKs, unique run/activity, immutable exact duration evidence and integer/null timings/date/float JSON.

Triggers reject updates, individual deletes and child insertion outside the root creation transaction. Root references must belong to the same project; dependency nodes must belong to the graph; line activities/quantities must match the selected graph/snapshot. Authorized project deletion still cascades all business data; audit is retained. GET returns stored results, never recalculates with current calendars/productivity. No baseline approval or schedule override is implemented in P03.

## Implemented P04 persistence
Alembic revision `94d875ec2c14` follows P03 `27246522f33f`. The scenario lab narrows the proposed Scenario/ScenarioChange/SimulationRun/ImpactLine design to two immutable roots:

- `baselines`: project FK, project-wide ordinal/name, real concept-version/estimate/schedule FKs, scenario engine version, canonical content hash and frozen typed result JSON. The payload includes full source versions/library/graph/calendar and project context. The selected estimate must reference the selected concept snapshot; the selected schedule snapshot must either match it or be absent for a fixed-only schedule.
- `scenario_runs`: project/baseline FKs, project-wide ordinal/name, scenario engine/hash and immutable typed result JSON. Changes, proposed concept/cost/schedule, exact metric deltas, contributors, warnings, assumptions/exclusions and report version are retained together.

Database guards reject updates and individual deletion, enforce same-project references and baseline coherence, and permit authorized whole-project cascades. Audit history survives project deletion. Creation is atomic and project-row locking serializes ordinals; no mutable draft or separately appended change rows exist in P04.

Proposed geometry and quantities are scenario-only results with null persisted IDs. Existing quantity/element/rate/activity references in cost and schedule evidence identify frozen baseline logical correspondence, not newly persisted proposed objects. Kind/element-key correspondence permits deterministic recomputation, including an explicit list of added/removed concept element keys after a storey change. Every reference remains project scoped. The full result is immutable; GET and reports read the stored payload.

## Implemented P05 persistence
Alembic `617d83b253a9` follows `94d875ec2c14`. `ifc_import_jobs` adds durable mutable import lifecycle: project/organization/requester/source-asset FKs, unique project/idempotency key, explicit name/source/demo classification, state queued/running/completed/failed, attempt1–3, claim token/dispatch/start/finish timestamps, curated errors/warnings, engine, optional published model FK and private viewer key/hash. Completed jobs retain immutable publication/source evidence. Source assets honestly carry `scan_status:not_scanned` because antivirus is unavailable.

Published IFC content reuses existing immutable tables in one creation transaction:

- ModelVersion supports `source_type:ifc`, `design_status:model_assisted` and an optional same-project source-asset FK; ordinals share project-wide model history.
- DesignSnapshot retains IFC upload/source metadata, declared units/projects/storeys, original IFC world Z-up, canonical SI, engine/hash, assumptions/exclusions and warnings/coverage.
- Element retains stable `ifc:{express_id}` key, native class/name/storey, source properties/provenance, mesh availability and nullable `external_guid`. A unique snapshot/GUID constraint protects nonnull values. Duplicated source GUIDs become null with warnings, while original GUID text remains in source evidence; EXPRESS identity remains distinct.
- Quantity retains exact string-derived Decimal measurements in existing Numeric storage, supported units m/m2/m3/each, available/unavailable state, occurrence/STEP/unit/formula evidence and warnings. Each physical element has seven slots: net_volume, gross_volume, net_area, gross_area, length, count and geometry_volume. Geometry volume never fills authored net/gross slots.

Immutable table guards, same-project source/publication scope and whole-project cascades retain audit. Source/viewer bytes use UUID filenames and SHA256; viewer key/hash are pinned to the published job/model evidence. No intermediate mutable model version is created. Source snapshots stay immutable after estimating. Separate IFC read models leave original concept schemas unchanged; the concept-only reader rejects unsupported IFC scheduling/scenario use explicitly.

## P06 AI evidence and interaction persistence
Alembic `76ac6215b094` follows P05 `617d83b253a9` and adds `ai_interactions`. AIInteraction is an immutable project-scoped result root, not a mutable chat thread or calculation authority. It retains project/requesting-user identity, kind answer/brief, question/source selection, validated rendered answer/claims or partial brief draft, frozen evidence bundle/hash, actual provider trace, versions/settings/warnings and timestamp. Trace includes local provider/model/full digest/server version/prompt version/options, actual token counts when supplied and measured latency; missing counts remain null. Stored question/source, trace `context_fact_ids`, `tool_version` and `evidence_hash`, plus cited claims/quoted fields retain request/tool/output correspondence. Trace options retain `indexed-answer/2.1.0`, `role-indexed-brief/2.1.0` and `literal-clauses/2.0.0`, together with the exact format-schema hash, allowed indexes, field order and selected indexes. Operational logs exclude secrets/raw prompts; frozen interaction content remains confidential project data.

Evidence facts contain a stable opaque fact ID, server label, exact string/boolean/null saved value, unit, observed/derived/assumed/unavailable status, method and server-generated citation. Citations retain scoped source/child identity, JSON field pointer, relative vetted project URL and source hash. One explicit SourceSelection identifies project (null ID), model, estimate, schedule or scenario (required ID). Retrieval reads source records without recalculation or writes.

BriefField retains value and an actual source quote; BriefDraft retains allowlisted fields, missing fields, warnings, conceptual-only status and optional strictly validated ConceptInput candidate. Missing dimensions/units/storeys/template/name remain missing. Only normal human-reviewed concept save creates domain records; AIInteraction never implies a model version.

Database guards enforce immutable interaction rows and same-project organization/user/source references where modeled; whole-project deletion cascades interaction metadata while audit persists. Current membership protects list/detail/evidence access and publication. Imported content cannot assign tool scope or citation URLs. PostgreSQL insertion guards check actor access, coherent source/evidence selection, claims contained in retained facts, and each citation belonging to the selected project/source; updates/individual deletes are forbidden.

## P07 IFC comparison and review persistence

Alembic `258470ad9b63` follows P06 `76ac6215b094` and adds `ifc_comparisons` and `ifc_comparison_reviews`. `models.IfcComparison` is an immutable project-scoped result over two explicitly ordered, distinct saved IFC versions. It freezes both model/snapshot identities and hashes, exact source occurrence references, the supported attribute/property/quantity diff, warnings, unresolved cases, the recalculation-required flag and calculation/report versions. The comparison service reads source records; it never creates another model version or modifies quantities, estimates, schedules or scenarios.

Matching evidence retains canonical and original GUIDs. Exact valid unique GUIDs form pairs; missing, invalid or colliding identities remain unresolved with their source UUID and EXPRESS identity. Property evidence distinguishes an absent retained key from an explicit null. Quantity evidence preserves exact normalized values, units, missingness, methods and original source units. Imported truncation and unsupported scope remain visible rather than being converted into a claim of complete equality.

`reports.ComparisonReview` records append to this frozen result. Each retains the previous review identity, actor UUID, frozen email and current role, explicit decision or neutral comment, text and timestamp. The expected-latest pointer prevents lost updates. A neutral comment preserves the effective decision; approval is explicit and cannot bypass ambiguous or unmatched entries. Readers do not derive a new comparison or mutate the chain. Review-selected reports retain the chain only through the selected immutable record. Current project authorization governs retrieval and append, with narrower reviewer/manager/admin permission for decisions. Whole-project cascade follows the existing policy and retains audit.

Comparison rows retain a project ordinal, creator UUID/email/effective role, both source model UUIDs, engine version, canonical result hash and full frozen result. Review rows retain an ordinal of 1–500 and validated effective status. PostgreSQL guards require current actor access, coherent same-project IFC source/snapshot/hash references, nested element and quantity UUID ownership with complete source counts, a coherent comparison hash/report version, and an append to the latest review UUID/hash. They reject individual updates/deletes, skipped chain ordinals, actor-role spoofing, invalid state transitions and approval without confirmation or with blockers. Whole-project deletion remains authorized and cascades both tables while retaining audit. Downgrading to `76ac6215b094` removes comparison/review history and guards while retaining prior IFC imports, domain results and private file bytes; back up and stop writers before rollback.

The canonical comparison hash covers the complete ordered result, including frozen source IDs/hashes and rules, while excluding the new comparison name, creator and creation timestamp. Review hashes cover the complete retained review except its own hash, including actor/time and previous hash. Readback verifies source coherence, pinned engine/report versions, result hashes and the full review chain. List/detail review status is a derived view of immutable history, not a mutable comparison field.


## P09.1 SiteTwin photo evidence and manual review

Alembic `c19f0e74a2b1` follows P07 `258470ad9b63` (P08 added no schema). `site_observations` atomically retains a private source/preview pair and one uploader-authored observation. Its project ordinal, UTC capture timestamp, declared location/description/demo classification, actor identity/email/effective role, engine version, canonical content hash and creation time are immutable. Photo JSON retains sanitized original filename, media types, byte counts, SHA256 hashes, decoded dimensions and orientation handling. Opaque source/preview keys reference the existing private media volume, separately from P00 notes and IFC assets.

`site_observation_reviews` retains append-only comment/verify/reject records with ordinal, actor snapshot, text, explicit verification confirmation, observation hash, previous review UUID/hash, effective status, engine version and content hash. A required expected-latest pointer prevents stale writes; comments preserve prior status. Current status/latest review are derived from checked immutable history. Human verification makes no automated progress, image analysis or engineering claim.

PostgreSQL guards enforce current actor scope/role, project/observation ownership, immutable rows, unique private keys, coherent chain ordinals/status and bounded histories. Authorized whole-project deletion cascades metadata and retains audit; private files follow the existing retention policy. No update or individual delete endpoint exists. Rollback removes these two tables/guards while retaining previous domain records and file bytes; stop writers and back up PostgreSQL plus media before considering it.

## P09.2a immutable registration evidence

`site_registrations` pins a same-project observation and immutable IFC model, source/preview/model/snapshot/viewer hashes, dimensions, both source demo flags, supplied calibration, resolved element UUID/mesh vertex index/world points, projected camera/pixel points and residual/unsupported states. Names, actor snapshots, ordinals, engine and content hashes are retained. Four to 24 unique labelled vertex correspondences are supported; 200 saved registrations per project. `site_registration_reviews` appends up to 500 comment/verify/reject records with the registration hash and preceding record UUID/hash; current status is derived. Verification requires explicit human confirmation and all references in front of the camera and within the image. It applies to this saved scope and does not certify accuracy. Database guards enforce scoped source/actor references and immutable history. Whole-project deletion retains audit and existing private-file retention policy.


## P09 research and bounded native-edit persistence

First-photo appearance review and predictive research return transient reports; they add no database tables or automatic registrations, estimates, schedules or approvals. Research reports retain explicit supplied-data classification, partition IDs, engine version and reproducible hashes. Appearance results retain source hashes and actual provider/thumbnail provenance when inference occurs; they do not establish IFC identity.

Alembic `e34c19b70ad1` adds paired nullable `ifc_import_jobs.parent_version_id` and `edit_provenance` with a same-project composite parent FK and immutable proof guards. Ordinary imports retain SQL NULL for both. A reviewed native translation creates a new source asset and normal durable import job; publication retains the parent in the immutable `ModelVersion` and the native proof in `DesignSnapshot.original_input.edit_provenance`. The proof pins source/output/snapshot/element identities, world-metre vector, native engine and numerical invariants; audit retains explicit human confirmation. Existing estimates, schedules and approvals are unchanged. P07 reports freeze this source proof while their attribute counts still exclude placement differences.

Rollback removes only the new job fields/guards; existing child models, snapshot proofs, audit and file bytes remain, and re-upgrade does not reconstruct the removed job metadata. Stop writers and back up PostgreSQL and media before a data-bearing rollback. See docs 38–41 for support limits, migration behavior and current acceptance evidence.

## P10 workflow state

`agent_conversations` scopes a private owner/organization, optional current project, context revision and execution lease. `agent_events` retains bounded message/inspection/guidance/tool events, unique client request IDs, validated inputs, source evidence, provider trace, expiry, authorization/input hashes and finite pending/working/completed/failed/cancelled/uncertain state. `agent_attachments` binds local file UUID/name/type/size/checksum to its conversation and upload project. Domain results remain in their original modules. Context switches cancel proposals and exclude earlier revision evidence from reads/planning; attachment use requires its original project scope. Migration `f45d20c81be2` is reversible; media/audit retention and deletion behavior are in doc 42.
