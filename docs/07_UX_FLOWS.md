# UX and information architecture
## Sitemap
`/login`, `/projects`, `/projects/new`, `/projects/[id]/overview`, `/projects/[id]/design`, `/projects/[id]/models`, `/projects/[id]/takeoff`, `/projects/[id]/estimate`, `/projects/[id]/schedule`, `/projects/[id]/scenarios`, `/projects/[id]/scenarios/[scenarioId]`, `/projects/[id]/assistant`, `/projects/[id]/reports`, `/projects/[id]/settings`.

## Onboarding stepper
Create Project -> Choose **Describe New Building** or **Upload IFC** -> verify inputs and model coverage -> quantity review -> rates -> activities -> baseline review -> scenarios.

## Page behaviors
- **Design:** concept editor with parameter controls, live preview, explicit design-status banner and assumptions; model-first path shows viewer + IFC properties/selection.
- **Takeoff:** table by element/category with provenance badges (imported/calculated/assumed/missing), original units and normalized units. User can resolve mappings.
- **Estimate:** editable rate library, categorized BOQ, subtotals, missing rates, cost coverage and scenario sensitivity; click a total -> show formula/source rows.
- **Schedule:** WBS task list, dependency view/Gantt, CPM critical path, activity assumptions, missing duration warnings.
- **Scenario Lab:** baseline pinned, change form allowlist, queue/run status, side-by-side cost/time/quantity deltas and compare; clear unsupported operations.
- **Assistant:** side-panel grounding to current project/model/scenario; source-citation links back to cells and element cards.
- **Reports:** review summary, calculation version, exclusions and generated export.

## Design guardrails
Avoid mock numeric widgets that look live. Empty states teach next step; error surfaces actionable remediation; progress jobs poll; currency visible next to every money total; scope status (conceptual/model-derived/reviewed) always visible. Accessible contrast, keyboard focus, basic mobile read-only support; large BIM viewer desktop-first.

## Three demo paths
1. Concept 10x8m / 2 floors -> edit width -> cost/time recalculation.
2. Import real small IFC -> element selection -> quantity/price coverage.
3. Change activity duration -> critical-path switch -> AI explains source graph.

## Implemented P01 navigation

The current constrained editor is `/projects/[id]/concept`, linked as **Open concept design** from the project overview. The broader `/design`, model-first and downstream takeoff/estimate/schedule/assistant/report routes above remain planned. P01 keeps the constrained concept flow explicit until those routes are implemented.

Editors/managers/admins enter dimensions and units, choose **Preview concept** for a server-calculated unsaved preview, or **Save new version** to persist a new immutable snapshot. Dimensions have no hidden computed defaults; optional slab thickness starts blank. Selecting a previous version restores its entered source units/inputs and saved results; a revision records that version as parent. Inputs changed after preview invalidate that preview. Existing saved results are clearly identified while new inputs await calculation.

Viewers/reviewers inspect the same saved geometry, quantities, formulas, warnings and references without a write form. Missing slab thickness is shown as **Unavailable**, with its reason. All numeric results remain SI even for feet input. The conceptual-status notice and human-review requirement are always present; no cost/time cards are shown. WebGL2 failure leaves the accessible textual data/provenance usable. The canvas provides drag orbit, scroll zoom, right-drag pan and reset; the editor/results stack on narrower screens.

## Implemented P02 navigation
The project overview links **Open estimating** to `/projects/[id]/estimating`. Upload the blank CSV template populated with your own rates, supplying a name, source, region, project currency and effective date. Each import creates a new version; the catalog shows source rows and warns when any row declares synthetic data. An original source text attachment is available to authorized readers.

Select a saved concept and rate version. For every quantity choose a compatible cost code, mark unpriced or explicitly exclude, and explain the scope. No mapping is preselected. The five additions display their shared direct-subtotal basis and require explicit confirmation, including zero values. **Save estimate version** computes/persists a new immutable BOQ. API errors preserve inputs. Currency mismatch requires a new matching import; historical estimates retain their saved currency.

The BOQ shows coverage counts, incomplete pricing, exclusions and conceptual/human-review warnings. Monetary strings come directly from the API. Missing amounts show unavailable/dashes. Expand line evidence for formula, unrounded value, source row, quantity inputs and IDs; expand overall provenance for source/date/region, versions, hashes and exclusions. **Download BOQ CSV** exports the same saved result with metadata/settings/coverage. History allows reading earlier versions after reimport. Separate pagination exposes older design/rate/estimate versions. Viewers/reviewers can read/export; they receive no import or estimate-save form. The table scrolls inside the page on narrow screens.

## Implemented P03 navigation
Project overview **Open schedule** -> download blank activity/dependency templates -> import both CSVs with explicit source and user/synthetic classification -> review workweek/hours/timezone/holidays and save an immutable calendar -> choose saved graph/calendar/optional quantity model -> provide start date and explicitly map missing durations or leave them unavailable -> confirm scope and save a run.

The saved run shows duration/start/finish, critical activities and actual critical links, earliest-start Gantt (working-day offsets), dependencies, ES/EF/LS/LF/float, per-activity duration evidence, hashes and frozen settings/calendar. Incomplete runs show unavailable dates with no Gantt. History/version selectors are paginated; historical source downloads reevaluate permission. Editors/managers/admins see import/calendar/calculation forms; reviewers/viewers see saved evidence/history only. Holidays are ISO dates separated by commas or whitespace; empty means explicitly no holidays. Fixed dates are local calendar dates. Users review overlapping quantities and conceptual schedule limitations; no completion promise/resource levelling/scenario approval.

## Implemented P04 navigation
Project overview **Open scenarios** -> select coherent saved concept/estimate/schedule -> review and capture an immutable named baseline -> select baseline -> enter supported changes with reasons -> confirm conceptual scope and save a comparison. The baseline pins versions, library, activity graph, calendar and settings; current project edits/imports do not change it.

The form supports dimension patches in the frozen original building unit, explicit frozen-library prices and frozen-graph integer durations. Thickness cannot be introduced when absent. An empty change set explicitly compares the unchanged baseline. Only admin/manager/editor see capture/save controls; viewers/reviewers inspect saved baselines/comparisons and download reports. Errors preserve entered changes and explain invalid targets/unsupported operations.

Comparison shows baseline/proposed/signed delta and percentage for each like-unit metric, quantity/cost/schedule coverage, contributor evidence, critical activities/dates and immutable provenance. Missing values show unavailable; a zero baseline percentage shows not applicable; zero deltas remain visible. Proposed geometry is conceptual and source IDs identify baseline correspondence. HTML and JSON downloads contain the saved review evidence. History remains immutable/paginated. No approval/apply button, cloud sharing, assistant claim, mutable draft or simulation queue is introduced.

## Implemented P05 navigation
Project overview **Open IFC models** -> provide a plain IFC4 file, name/source and explicit user/synthetic classification -> upload -> inspect real queued/running/completed/failed state -> select a published immutable version. Failed jobs preserve safe diagnostics/original source and expose an explicit bounded retry to write roles. Polling reports actual lifecycle, with no invented percentage. New uploads use idempotency keys so repeated delivery cannot duplicate publication.

The IFC page shows source/schema/hash/units, coverage and warnings; element list selection identifies the same persisted element as Fragments picking. Inspect class/GUID/EXPRESS ID/storey/properties and separate authored/geometry quantity evidence. Geometry failure or WebGL unavailability preserves accessible element/QTO tables; it does not invent a replacement shape. Original IFC and canonical mesh downloads remain authorized.

Select an immutable rate library, explicitly disposition every quantity, supply all required scope reasons and confirm the five additions before saving an estimate. Quantity labels include element identity/class and quantity kind; matching SI units alone do not prove pricing meaning. Saved BOQ/coverage/evidence and CSV use the existing estimate display. Missing/overlapping measurements and model-assisted/human-review status remain visible. History is paginated; viewers/reviewers read/select/download but receive no upload/retry/estimate-save controls.

Fragments worker/assets are served from the local application; no remote CDN/data upload. IFC edits, concept reinterpretation, schedule/scenario adaptation, revisions, copilot and approvals remain outside P05.

## Grounded questions and briefs in the project agent

Project overview **Open project agent** opens `/agent?project=[id]`. There is one conversation and one **Message** composer for questions, concept briefs and domain workflows. New questions use source-grounded assistant tools within that conversation; complete successful results display exact cited claims, missing values, source hashes, provider trace and saved evidence. Brief extraction displays literal source quotes and missing inputs in the same result stream. Every non-GET tool, including answer/brief generation, requires an explicit action confirmation; extracting a brief alone never saves geometry.

Editors can choose **Review concept draft** on a saved extraction, complete the normal concept form, check the source-quote/dimension/unit review and explicitly preview/save. Viewers and reviewers can read results without concept-write controls. **Saved answers and briefs** loads paginated earlier immutable interactions in this same page. Old `/projects/[id]/assistant` bookmarks redirect here, preserving interaction and explicit evidence links. There is no second question/brief input or separate assistant chat. Project changes remove the previous project's displayed history, evidence and draft controls.

The **Explicit tool panel** can inspect and run saved-evidence/status reads without AI planning; use exact source kind/version inputs for project, concept/IFC model, estimate, schedule or scenario evidence. It can also propose a literal brief or question with exact inputs for human confirmation. Source labels remain escaped and citation links remain project-local. Provider failures preserve saved conversation state without fabricating output. See [unified chat](43_UNIFIED_AGENT_CHAT.md) for compatibility and current verification.

## P07 IFC revision workflow

Project overview **Open IFC revisions** opens `/projects/[id]/revisions`. From an IFC model, **Compare IFC revisions** can preselect the before version; users still choose both sources explicitly. Editors enter **Comparison name**, **Before IFC version** and **After IFC version**, then choose **Compare and save IFC revisions**. Both source selectors start unselected. The result shows frozen source hashes, expandable full source warnings/limitations and all six server category counts. Filter added, removed, changed, unchanged, unmatched or ambiguous entries; inspect exact JSON field changes, presence flags labelled **Not present** versus null, source pointers and per-element links into the IFC viewer’s stored UUID selection. Quantity changes display their kind, unit, status, method and source UUID beside retained values. The property caption explicitly states that property-unit interpretation is unsupported. It never presents guessed geometry matching or invented financial/schedule deltas.

All project roles can read comparisons and exported evidence. Reviewer, manager and admin roles may choose a review decision, enter **Review comment** and explicitly **Append review**. Approval requires the checkbox **I reviewed the frozen comparison and understand that approval does not change models, costs or schedules.** Ambiguous or unmatched entries block approval. Duplicate or unnamed scalar-property identities and duplicate quantity kinds are ambiguous too. Missing quantities and scope warnings remain visible but do not add an automatic approval blocker. Approval covers retained supported evidence, not the complete original IFC. Neutral comments preserve the preceding decision. Comments allow at most 2000 characters. A concurrent append returns a conflict and requires **Refresh review chain**. The form preserves the comment, clears approval confirmation and never retries automatically.

Review history is chronological and paginated in groups of 50, preserving the comparison and selected review while paging. Inspect frozen actor identity, timestamp, effective status and comparison/review/previous hashes. **Download comparison HTML** and **Download comparison JSON** omit review selection. Selecting an immutable review enables **Download selected review HTML** and **Download selected review JSON**, which export the chain through that record; later reviews do not change the same export. Review history retains the actor and frozen decision evidence. The workflow does not apply a model, automatically reprice a BOQ, create an IFC schedule, approve a concept scenario or publish outside the local application. Candidate impacts remain clearly labelled for separate recalculation and human review.

## P09.1 Site observations

From a project overview choose **Site observations**. An editor, manager or admin selects a JPEG/PNG, explicitly supplies its observation time with timezone, location, manual description and demonstration classification, then saves one immutable photo/observation. Readers inspect the sanitized preview, original-byte download, source/preview hashes, limits and uploader-declared provenance. No image-derived finding or completion percentage is shown. Invalid files/metadata leave no published record and return actionable errors.

Reviewers, managers and admins select comment, verify or reject and supply a reason. Verification additionally requires an explicit checkbox. The review history is append-only; a neutral comment retains the previous status. A 409 conflict preserves typed text but requires a refreshed latest-review pointer and a new verification confirmation. New observations correct earlier statements without overwriting them. All links and forms remain scoped to the authorized project, with viewer/editor/reviewer roles distinguished.

## P09.2a supplied-camera workflow

Open site registrations from the project, choose a retained private photo and IFC version, inspect element vertex coordinates, and enter external calibration provenance, intrinsics, world-to-camera rotation/translation and 4–24 labelled image reference points. Explicitly confirm parameters describe the oriented rectified preview; original EXIF orientation is not a camera calibration. Save a new immutable registration, inspect observed/projected markers and the accessible point/residual/status table, and retain a review with expected-latest conflict handling. Unsupported points remain visible; readers retain scoped evidence access without write controls. See [runbook](28_SITE_REGISTRATION_RUNBOOK.md).

## P10 project agent

Workspace → **Ask agent** in the bottom-right corner → type immediately. No project, conversation or title selection is required. On a project page, the first message uses that project; otherwise describe the project or let the agent ask. **Chat history** resumes a private conversation; **New chat** opens an empty composer and uses the current page for its next task. Minimizing or navigating preserves the active chat and draft; a full reload restores saved messages through history. **More** contains optional project/tool controls, local attachments and earlier saved answers/briefs. Existing deep links open their authorized saved evidence in the same popup. Read saved evidence, review proposed inputs, acknowledge any required review/consent, then confirm/cancel; use Continue workflow for the next step. Changes never bypass human confirmation. Authentication and account administration stay in the account UI and are unavailable as agent tools. See docs 42 and 44 for support and acceptance results.

The current panel follows the reference-style interaction in doc 45: a light header with chat-history, new-chat, options and close icons; searchable history drawer; editable starter prompts; Enter to send / Shift+Enter for a newline; distinct message turns and expandable tool details. On wide screens the page reflows beside a bounded pointer/keyboard-resizable panel; close restores the workspace. Mobile uses the full viewport. Exact action inputs, source provenance, consent and confirmation remain accessible in the review card. No token-streaming or model-cancellation capability is invented by the presentation.

Current navigation: Getting started comes first; Chat history replaces the Project agent menu entry and supports private open, rename and confirmed deletion. `/agent` is the history page; contextual legacy links still open the dock. See [chat history](46_CHAT_HISTORY.md).
