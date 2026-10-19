# Product Requirements Document — MVP v1
## Users
- Estimator: prepare/edit BOQ, rate assumptions and budget; export estimate.
- Planner: prepare/edit activities, productivity assumptions, calendar and schedule.
- BIM coordinator: import IFC, inspect elements, review revision changes.
- Project manager: create scenarios, compare options, sign off review of findings.
- Org admin: authorize project access. Single organization/project access foundation; future organization SaaS isolation built in from day 1.

## User journeys
1. Create project -> select currency/region/unit display -> select concept or IFC route.
2. Concept: form inputs -> validated parametric model/preview -> quantities; unsupported detail and exclusions visible.
3. IFC: upload -> virus/type/size validation -> async parse -> object list and viewer -> coverage diagnostics -> quantities.
4. Assign work packages/rates/productivity -> BOQ -> estimate bands/status and risk notes.
5. Create schedule -> activities, dependencies and calendar -> CPM finish date / float / critical path.
6. Clone baseline into scenario -> modify supported dimensions/material/rates/activity inputs -> recompute impacted takeoff, cost and time -> compare with baseline.
7. Ask grounded copilot "why did budget change?" -> tool calls -> exact citations to estimate lines/results.
8. Review -> export report with assumptions, exclusions and scenario diff; baseline stays unchanged.

## Functional requirements and acceptance criteria
| ID | Priority | Requirement | Acceptance |
|---|---|---|---|
| PR-01 | P0 | Auth, project access, activity audit | unauthorized project and object-storage access denied |
| PR-02 | P0 | Create projects; choose locale/currency/calendar | persisted and returned by APIs |
| PR-03 | P0 | Conceptual parameterized building massing (rectangle footprints, 1–8 storeys, floor-to-floor heights, simple envelope & slabs) | valid input yields consistent element geometry/quantity map; labeled conceptual |
| PR-04 | P0 | IFC4 upload, immutable versions, parsing status | supported fixture produces element records, warnings for unsupported |
| PR-05 | P0 | 3D viewer, select/highlight/show element info | selected visual component maps to stored element id |
| PR-06 | P0 | Quantity takeoff (supported areas, lengths, volumes, counts) with provenance | fixtures and unit conversions match references |
| PR-07 | P0 | Rate library CSV; line items by quantity x rate; contingencies explicit | price totals exactly match Decimal reference fixtures |
| PR-08 | P0 | Activities, calendars, dependencies; baseline schedule via CPM | reference DAG yields expected earliest/latest dates & critical path |
| PR-09 | P0 | Controlled scenario (concept dimensions, material rate, activity duration; IFC: annotations/rate/schedule only until geometry engine proven) | baseline immutable, deltas reproducible; unsupported edits rejected |
| PR-10 | P1 | Version/revision compare: same GUID, changed attributes; ambiguous => review | audit of added, removed, changed, unmatched |
| PR-11 | P1 | Explain results via LLM tools and retrieval | no uncited numerics or undocumented assumptions in evaluation fixtures |
| PR-12 | P1 | Export report: cost/schedule/quantities/change/assumptions | report regenerates from immutable inputs |
| PR-13 | P1 | Reviewer status/comments, audit | approvals don't silently apply scenarios |
| PR-14 | P2 | SiteTwin image observations + human verification | explicitly separate roadmap; not required for MVP |

## Estimation confidence tiers
- **Concept estimate:** assembled from assumptions and parametric quantities; early-stage uncertainty explicitly shown; cannot imply detailed bill of materials.
- **Model-assisted estimate:** sourced from supported IFC measurements but dependent on model completeness and mapping.
- **Reviewed estimate:** human has reviewed coverage/rates/assumptions; not a binding offer unless separately authorized.
No statistical confidence interval without calibrated historical data. Instead provide scenario sensitivity ranges and assumption ranges labeled as such.

## Edge cases
IFC lacks quantities; geometry fails; elements have unexpected units; no rate mapped; schedule has cycles; missing durations or procurement lead times; ambiguous revision match; no local price data; conceptual building footprint exceeds plot or unsupported shape; LLM unavailable. All must yield partial results with warnings or explicit errors rather than fabricated certainty.

## UX acceptance
User can finish demo via web UI, not API-only; surface loading/failed states; show "why?" on numerical cells; see baseline vs scenario and zero-delta changes; keyboard basic access; responsive layouts.


## Authorized P09 implementation boundary (2026-10-19)

The implemented extensions add transient first-photo appearance review with explicit hosted-thumbnail consent; local supplied-historical cost/day research with leakage/baseline/forecast gates; and one bounded isolated IFC4 column translation through native validation and a new immutable import. The IFC operation is separate from concept scenario edits. Professional IFC/JSON handoff uses the existing comparison/review workflow, and comparison attribute counts do not measure placement differences. Neither AI nor research automatically changes estimates, schedules, baselines or approvals.

These bounded workflows do not imply general photo-to-IFC identity, measured real-site accuracy, representative historical forecast accuracy, unrestricted authoring or external structural solver integration. Support/acceptance contracts are in docs 38–40; final executed verification and resource cleanup are in `docs/41_IMPLEMENTATION_CLOSURE.md`.
