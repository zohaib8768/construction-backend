# Data strategy and cost library
## Dataset classes
1. **Reference synthetic conceptual inputs** — deterministic fixtures for geometry/cost/schedule tests.
2. **Public IFC examples** — interoperability tests, not representative cost benchmarks; inspect license and validate file. See `docs/12_RESEARCH_SOURCES.md`.
3. **User/project IFC** — permissioned, confidential and versioned; exclude from training by default.
4. **User cost catalogs** — explicit region, currency, effective date, source and unit. Starter CSV contains invented rates for tests only, not market prices.
5. **Historical real projects** — only if permissioned, representative, anonymized and labeled; future ML model training.

## Price strategy
No "live Pakistan rates" without named sources and freshness. Default example project currency PKR, but international currency supported. Users import their own rate library. Display `rate_source`, `effective_date`, `region`, `is_demo_data`. Separate equipment/labor/material and indirect allowances; no external price feed in v1.

## Missingness & coverage
Track quantity coverage by category, rate coverage by cost code, schedule mapping coverage by activity, source confidence (`measured`, `derived`, `assumed`, `unknown`). Incomplete coverage means quoted total is a **priced subtotal**, not full project cost. Warn prominently.

## Required IFC importer test matrix
Schema IFC4 first; IFC2x3 and IFC4x3 experimental until validated. Inputs with no geometry, optional units, distinct storeys, deleted elements, duplicate GUIDs, massive file, malformed file; reproduce parsing failures and protect worker resources.

## Data license / privacy
Store attribution/licensing info for public test files. Do not upload customers' BIM files to public LLM providers without documented consent, contract and data-control configuration. Never use demo rates in sales/real contracts.

## Implemented P02 catalogs
`fixtures/rates.csv` and `fixtures/estimate-baseline.json` are synthetic acceptance data only, never startup seeds. Importers require row-level `is_demo_data` explicitly and preserve original source hash/rows, category, unit, currency and effective date. No source URL is fetched, no prices are externally verified, and no regional freshness/market benchmark is inferred. Source/region are user declarations and shown with estimates.

`app/core/currencies.json` contains factual ISO codes with numeric minor units from the official SIX List One published 2026-09-17 (retrieved 2026-10-14); source URL and full source SHA256 are included. Codes with undefined minor units (including precious metals/test/no-currency codes) are unsupported. This is a pinned local reference, not a live currency/FX integration. An intentional update requires a reviewed data/rules revision; historical rate libraries keep their stored version/minor units. P00 legacy unknown three-letter project currencies remain readable and can be corrected, but new project writes/imports validate the catalog.

## Implemented P03 activity data
Users supply both CSVs and explicit source/demo classification. No business durations, productivity or calendars are seeded. Exact original UTF-8 bytes (including BOM), independent file hashes and original rows are preserved in PostgreSQL. Graph/calendar versions and mapped concept quantities anchor evidence. Synthetic activity/dependency/golden files under `fixtures/` serve deterministic tests only. Productivity is a user-supplied positive exact decimal in the quantity's SI unit per workday; no market benchmark/crew scaling inference. Missing duration/quantity remains unavailable and blocks complete CPM dates.

## P04 frozen comparison evidence
Baselines retain full immutable concept, estimate, schedule, library, graph/calendar/settings and captured project context in PostgreSQL. Scenarios retain typed user changes/reasons and full proposed/delta evidence. User source declarations and demo flags remain visible; a price override is a scenario assumption, not a sourced market quotation or library correction. No new rate/productivity benchmark, live feed, AI-generated business data or startup seed is added.

Geometry/quantity results are scenario-only: null proposed persisted IDs distinguish them from frozen baseline correspondence in cost/schedule evidence. Exact decimal strings, null missingness, original units, pinned currency/rules, source hashes and engine/report versions support reproducibility. HTML/JSON reports disclose scope/coverage/assumptions/exclusions and require human review. They are downloads from stored database evidence, with no new storage integration or external upload.

## P05 licensed IFC data and retained evidence
`fixtures/ifc/` contains unmodified real buildingSMART International certification datasets at commit `80d976a9b193a26a8e928c3e79bff67af1de68a8`, retrieved2026-10-14 under CC-BY4.0. `ATTRIBUTION.md`, `LICENSE` and `metadata.json` retain author/source/original paths/license/size/hash. These are interoperability examples, not prices, representative construction benchmarks or startup business seeds.

| File | Bytes | SHA256 |
|---|---|---|
| Building-Architecture.ifc | 142325 | 8790a1e193e82b8e7e7f337ec2633cd40f2120590317a1443503a25b079e2e80 |
| column-straight-rectangle-tessellation.ifc | 4594 | 58bb9b2cae96edf2c368de95f526650f3f282e4e7fc37c0065c501bdbeed00a1 |

The architecture source has millimetre length units, separately authored square/cubic metre units, occurrence quantities/properties/placements and missing geometry. The small column has conversion-based inch units and placed tessellation. [Pinned license notice](https://raw.githubusercontent.com/buildingSMART/Certification-datasets/80d976a9b193a26a8e928c3e79bff67af1de68a8/LICENSE) confirms attribution terms; full source links are retained beside the files.

User IFC is confidential and excluded from training/external processing. Original source and canonical mesh bytes/hash live in private local media; typed normalized snapshots/quantities/job evidence live in PostgreSQL. Original units/STEP/source precision, source demo flags, warnings and methods remain visible. `scan_status:not_scanned` states antivirus availability honestly. Published mesh does not prove model completeness, engineering adequacy or rate coverage. Each of seven quantity slots remains independently available/unavailable; geometry-derived volume is separately identified and not promoted to authored net/gross.

## P06 local AI inputs and traces
Only the explicitly selected authorized source contributes a bounded frozen evidence bundle. Saved quantities/money/dates/deltas are read verbatim, not recalculated by AI. Imported source names/properties and user questions/reasons are untrusted input; no training permission or tool authority is inferred. Provider receives only validated bounded project evidence locally; no cloud provider/storage integration or external document transfer.

The optional model-weight bootstrap accesses the model registry without project data; runtime inference remains internal with cloud disabled. Model name/full digest/server/prompt/options and actual usage/latency are retained per validated interaction. The configured local model is `qwen3:1.7b` (Q4_K_M, approximately 1.4 GB), with approved manifest SHA256 `8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7`. [Ollama model metadata](https://ollama.com/library/qwen3) identifies the model family/size; the [official Qwen3-1.7B license](https://huggingface.co/Qwen/Qwen3-1.7B/blob/main/LICENSE) is Apache 2.0. Registry metadata is not proof of installed runtime quality; actual installed digest/calls belong in P06 verification. No private project corpus is trained or uploaded, no statistical predictive confidence or time-saving claim is produced.

Interaction evidence, source hashes, citations and verified brief quotes preserve provenance. Missing fields remain explicit, original units survive extraction and normal P01 validation governs candidates. Test-only mocked outputs are labelled adversarial fixtures. Reading history returns immutable output rather than a new model response. Visible truncation prevents a limited bundle from implying full-project coverage. The full evidence snapshot, limited to 64 facts and 32 KiB, is distinct from the provider projection, whose answer target is 6 KiB within an 8 KiB hard limit; trace retains visible context fact IDs and omission state. Private selections are integer indexes. Trace also retains schema version 2.1.0, clause version 2.0.0, the exact format-schema hash, allowed indexes, field order and selections. Trusted code extracts original literals and quotes. Project source hashes cover the captured `ProjectRead`; immutable model, estimate, schedule and scenario facts retain their saved hashes. Fact IDs derive from canonical server citation JSON; evidence hashes cover the retained bundle excluding the hash itself.

## P07 revision evidence and provenance

Comparisons use existing immutable IFC versions; they do not upload or transform another model. Source bytes remain private in existing media storage. Comparisons freeze both model and snapshot identities, source and content hashes, exact occurrence UUIDs, original GUID evidence, source attribute/property records, quantity methods, units and warnings. Comparison identity includes ordered sources and pinned deterministic rules. Generated presentation metadata must not masquerade as calculation evidence.

GUID pairing is limited to exact valid unique identities. Missing, invalid or colliding GUIDs stay unresolved with their source occurrence references. Original source bytes remain the authority for unsupported or truncated attributes. Occurrence scalar-property diffing does not cover all IFC attributes, inherited type properties, relationships or geometry. Missing keys and explicit null values are represented separately, and incomplete scope stays visible even when retained values are unchanged.

Human reviews append immutable actor, decision, comment and chain provenance to the frozen comparison. A neutral comment cannot silently revoke or grant approval. Selecting a report review pins the chain through that record; later reviews cannot change the same export. Comparison-only exports contain no mutable latest decision. Database, private source/media and audit continue to follow the existing local backup and authorization policies. Synthetic revision fixtures are test data, not production seed models or quantities.

## P09.1 site observation data

Photographs are confidential, permissioned project evidence and are excluded from training by default. The exact original may retain camera/GPS/EXIF metadata; an authorized source download preserves these bytes. The canonical inline preview removes metadata and applies supported orientation, retaining its own byte hash/dimensions. Neither checksum nor conversion proves authenticity, capture time/location or the truth of a description. Those values remain explicit author declarations.

The manual observation and each human review retain immutable actor/provenance hashes. A verification is a human decision about that saved observation, not calibrated progress, geometry alignment, safety or commercial approval. No training consent or vision ground truth is inferred. The original CC0-1.0 generated checkerboard in `fixtures/site-observations/` is distinctly synthetic upload/render acceptance data; it depicts no actual site and supports no image-analysis accuracy claim.

## P09.2a registration input provenance

A registration freezes user-supplied calibration provenance, canonical photo pixels/hashes, IFC source/snapshot/mesh hashes, source demo flags and explicit element/vertex correspondence. A user declaration does not prove calibration, pixel labels, consent or capture time. The original CC0-1.0 `fixtures/site-registrations/analytic-column.json` supplies invented camera parameters and analytic corner coordinates for the separately licensed unmodified buildingSMART inch column. The checkerboard is an unrelated pixel canvas, not a photograph of that column. These inputs establish no visual match, real calibration or registration accuracy. No new training data or permissioned real site dataset is implied.

## Matching synthetic registration pair

At the user’s request to obtain or set up data, `fixtures/site-registrations/rendered-column/` reuses the pinned CC-BY-4.0 buildingSMART inch-column IFC and retains an identical source copy/licence notice. Derived shaded pixels, virtual-camera parameters, seven ray-visible native-vertex labels and their byte hashes are distributed with attribution under CC BY 4.0. No customer image, physical sensor calibration or real-site correspondence is implied. All views of this one source remain in one development group; label generation and rendering share geometry/camera mathematics, so low error cannot establish independent real-world accuracy. The earlier checkerboard and invented-record arithmetic fixtures retain their original limits. No automatic import or training/external-processing permission is inferred. See the bundle README for provenance, local setup and reproduction.
