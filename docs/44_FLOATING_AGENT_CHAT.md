# Floating project agent — 2026-10-19

## Interaction and boundaries

The user requested one bottom-right popup throughout the signed-in workspace, immediate typing without setup selections, previous/new chats, conversational project selection and no agent access to authentication.

The authenticated layout owns a non-modal dialog and launcher. Opening lazily reads authorized projects, private chat summaries and the fixed tool catalogue. It creates no conversation and makes no inference request until Send. The first message creates a durable conversation, using the message as its title and any explicit page project as its initial context. Chat history resumes saved messages; New chat clears the composer without an API mutation. Minimize/Escape and client-side page navigation preserve the active conversation, draft and in-flight work. Escape returns focus to the launcher; full reloads recover saved conversations through history. Drafts are in memory, not browser local storage. Signing out unmounts the widget; it never appears on login/register pages.

The current chat keeps its context when navigating; starting New chat uses the current page project. More contains optional project/tool controls, local attachments, saved earlier answers/briefs and deletion. These are not prerequisites for natural-language messages. The advanced explicit tool path remains usable with AI disabled. Existing /agent and legacy assistant/deep-evidence links open this same popup. Generic navigation retains the active chat; an explicit differing project/evidence deep link opens its authorized source. All earlier confirmation, photo-transfer consent, rich evidence and deterministic calculation boundaries remain.

The planner receives a bounded list of ten authorized project IDs/names, can page the existing project-list tool and can ask for missing/ambiguous context. A private project-selection decision accepts only an observed saved ID and reauthorizes it under the current conversation lease. Context changes cancel pending actions, increment the revision and drop previous project tool results. A workspace-to-project choice retains the user's original task and clarification replies. Project-to-project changes preserve only the current request. Unknown/foreign IDs and additional arguments fail closed. Prompt version is project-agent/1.1.0.

Authentication/sign-in, registration, passwords, sessions and organization administration are outside the agent's module allowlist. A second catalogue guard permits only /api/v1/projects/ paths, even if an account URL is accidentally assigned to an allowed module. Dispatch resolves fixed catalogue names, not arbitrary paths. The old screenshot described these exclusions; no auth tool was exposed. That confusing exclusions list is removed from the chat UI. Normal account UI and application authentication are retained.

No dependency, domain endpoint, migration, public API/schema change or channel adapter was introduced by this slice. Public OpenAPI remains 0.10.0. Existing user/tenant/project authorization and all non-GET human confirmations remain authoritative.

## Modules changed

Frontend:
- Authenticated layout and new components/agent-widget.tsx provide the persistent launcher, dialog, route context and lazy reads.
- components/agent-console.tsx supplies embedded chat/history/new-chat, automatic first-send creation, retry IDs, scrolling, a pinned composer and optional advanced controls.
- /agent opens the shared widget through AgentEntry; existing compatibility/result views remain.
- app/globals.css supplies desktop/mobile placement, keyboard focus and screen-reader styles.
- Widget/unified/onboarding tests and agent/assistant/case-study browser helpers cover the new interaction.
- README, UX flows, ADR-085, backlog and starting context point here.

Backend:
- app/agent/catalog.py hardens the project-route boundary.
- app/agent/schemas.py extends only the private planner decision.
- app/agent/planner.py resolves observed project choices and refreshes context safely.
- app/agent/service.py centralizes the existing context-change/cancellation behavior.
- tests/test_agent_planner.py covers conversational selection, user-task retention, access boundaries, cancellations and auth exclusion.

## Executed acceptance

| Gate | Result |
| --- | --- |
| Full frontend suite | 223 passed in 19 files, 44.83 seconds. |
| Final affected frontend rerun | 24 passed after the last history-reset and provider-disclosure adjustments. |
| Frontend lint/types | Passed; final production Next build passed. |
| Focused backend agent/planner suite | 42 passed in 45.56 seconds against isolated PostgreSQL/Redis, AI disabled. Includes scripted project choice/clarification, foreign/unobserved/extra-input rejection, stale-action cancellation, cross-project evidence isolation and denied auth names/URLs. |
| Backend static/contract | Ruff check/format passed; generated public OpenAPI equals the checked-in contract. Isolated test setup ran migration head/base/head and schema drift checks. |
| Real Chromium/API | Final five passed in 34.4 seconds: popup setup/history/draft/navigation/keyboard/mobile/logout, first-message page context, actual project/action/attachment/download/reload, earlier evidence/deep-link compatibility, and full synthetic concept/estimate/schedule/scenario/evidence/report workflow. |
| Visual inspection | Desktop welcome and resumed-chat plus mobile screenshots inspected; composer/launcher fit the viewport without page overflow. |
| Repository whitespace | git diff --check passed in both repositories. |

The first frontend pass found an onboarding mock missing usePathname; the mock was corrected and the full suite passed. An initial browser pass found the old test clicking a mobile sidebar covered by the open popup. The test now minimizes the dialog before navigating, as a user would; the final five all passed. Full frontend runs still emit existing duplicate fixture-key warnings in three revision tests, whose assertions pass.

Verification used pinned cached dependencies and installed host Chromium, one browser worker, CPU/memory-limited check containers (one CPU, 1 GiB and 640 MiB Node heap), and only an isolated PostgreSQL/Redis/API/production-web stack. No Celery/native model service was started for this slice. No genuine AI request, API charge, photo transfer or browser/model download occurred. Scripted planner decisions prove orchestration and permissions, not genuine-model reliability. Historical full-backend/native/worker/genuine-provider results in doc 42 remain historical and were not repeated here. This build reused the dependency stage; it is not evidence of a clean external package download.

## Reproduction

From the independently configured frontend, use npm run lint, npm run typecheck, npm test -- --maxWorkers=1 and npm run build, or its documented Docker checks. With a disposable compatible backend and AI disabled, run:

    playwright test agent-widget.spec.ts assistant.spec.ts agent.spec.ts case-study.spec.ts --workers=1 --grep 'floating agent|first message on a project|one chat|agent confirms project|synthetic case study'

From the backend, use its normal isolated test database setup, then:

    pytest -q -p no:cacheprovider tests/test_agent.py tests/test_agent_planner.py

Also run Ruff over app/agent and tests/test_agent_planner.py and compare app.openapi() with contracts/openapi.json. Do not use a normal project database for tests. Optional genuine-AI and IFC/worker browser cases are excluded from the five-case slice.

## Cleanup and handoff

The temporary construction-widget-qa Compose services, private network and QA-only database/media volumes were removed, along with the task's frontend/backend check containers and QA image tags. Temporary copied build/browser packages, screenshots and traces were deleted. Shared Docker build cache was retained to avoid pruning unrelated work. No server from this test task remains running. Normal Construction data, .env, original application images, stopped normal containers and unrelated services were preserved. The normal Construction stack was already stopped when browser QA began and was not restarted.

To load the updated application, run docker compose up --build -d --wait in construction-backend, then the same command in construction-frontend, and open http://localhost:3000. Backend must start first to own construction-ai-local. No commit or push was requested or performed.

## Subsequent reference-style refinement

Doc 45 supersedes the fixed popup geometry and visual/interaction description above. The bottom-right entry point, single chat, saved history, no required setup, authentication exclusion and backend project-selection behavior remain. The new panel docks beside the page on wide screens and fills the mobile viewport; its verification is separate.
