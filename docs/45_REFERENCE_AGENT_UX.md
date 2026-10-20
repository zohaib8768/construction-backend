# Reference-style agent UI — 2026-10-19

Navigation and chat metadata management were subsequently extended in [chat history](46_CHAT_HISTORY.md); `/agent` now lists chats, while contextual links still launch this same dock.

## Reference and accepted scope

The user asked to read the AI agent in Documents/projects/frontend and Documents/projects/backend and follow that UI/UX. These checkouts were read only as references. The relevant frontend implementation is src/components/ai-agent/global-ai-agent.tsx and agent-conversation.tsx: docked light panel, icon header, history drawer/search, starter cards, distinct message turns, compact composer, expandable tool steps and approval cards. The reference backend's api/ai/agent_views.py, ai/agent/service.py, proposal_labels.py and result_references.py explain its private sessions, streaming, confirmations and trusted result-link boundaries.

Construction AI adapts the presentation to its own existing API and deterministic project domain. No reference repository file, brand asset, package, credential or Django implementation becomes a runtime/build input. Construction's backend source, contracts, migrations, provider configuration, account exclusion and all authorization/confirmation rules remain unchanged by this slice. Backend documentation points to the current UI; prior backend verification remains in docs 42 and 44.

## Current interaction

- Ask agent remains at the bottom right on every signed-in page. Opening docks a 420px light panel beside the page on screens above 1024px; the page reflows instead of hiding behind the agent.
- Drag its left edge to resize, or focus the resize handle and use Left/Right, Home/End. Width is bounded to 340–680px and available desktop space, leaving at least 620px for the workspace including its navigation. Below the dock threshold it becomes an overlay; phones at 600px or narrower use the full viewport. No chat content or width is written to localStorage.
- The compact header contains history, agent identity/readiness, new chat, options and close. Close/minimize preserves the same mounted chat, draft and in-flight request. Escape returns focus to the launcher. Private history and authentication behavior from doc 44 remain.
- Chat history opens an internal drawer with case-insensitive search, active conversation indication and project subtitles. Search uses only the current user's authorized server-provided list. No new history API, rename endpoint or alternate chat ledger is introduced.
- Starter cards prepare an editable message and focus the composer. They do not create a conversation or invoke AI. Enter sends; Shift+Enter adds a line and IME composition does not send. The composer grows with input and shrinks again after clearing.
- User messages, assistant guidance and request failures have separate readable presentation. Copy response copies saved assistant text without interpreting it as HTML.
- Tool activity is collapsed by default in the panel, with a readable title/status and expandable exact results/provenance. Existing rich grounded answers, citations and brief review remain visible outside that disclosure. This is not token streaming: working indicators correspond to actual pending requests.
- A pending action keeps its review card visible. A short summary displays up to eight simple supplied body fields, omitting identifier fields from this summary. The full unmodified arguments, attachment provenance, expiry, route and hashes remain available under Exact inputs and source. Summaries never replace exact inputs; the exact-input checkbox, separate consent/review acknowledgements, confirmation and cancellation are unchanged.
- More retains optional project selection, local attachments, explicit schema/tool controls, old saved answers/briefs and deletion. Natural-language chat requires none of those initial selections. Account/sign-in/password/organization-admin routes remain outside the server's agent catalogue.

The UI uses existing React/Next/CSS with small local SVG icons. No dependency or external icon/image service was added. Existing open/new chat, server-bound project choices, request-id retries and permission checks remain authoritative. No reference streaming/stop/generative-title or user-management capability is implied.

## Changed modules

Frontend: components/agent-widget.tsx owns dock/resizing/state; components/agent-console.tsx owns header/history/composer; new components/agent-timeline.tsx owns exact saved messages, activity and action review; new components/agent-icons.tsx supplies small local icons. app/globals.css handles dock/container/mobile layouts and reduced motion. Widget/timeline/agent component tests and browser helpers cover the changed interaction. README, UX, ADR-086, backlog and starting context describe it.

Backend: documentation only for this UI refinement. No backend test or migration result is claimed from frontend verification.

## Reproduction

Use the frontend's Docker checks or run npm run lint, npm run typecheck, npm test -- --maxWorkers=1 and npm run build. Against a disposable backend with AI disabled:

    playwright test agent-widget.spec.ts assistant.spec.ts agent.spec.ts case-study.spec.ts --workers=1 --grep 'floating agent|first message on a project|one chat|agent confirms project|synthetic case study'

The widget workflow checks starter preparation without inference, private search/resume, draft/navigation persistence, keyboard/pointer resizing and page reflow, mobile viewport bounds, Escape and logout. Other cases cover first-send project context, real project confirmation/attachments/download/reload, earlier evidence redirects and the full deterministic synthetic concept-to-report workflow. Optional live-AI and IFC/worker cases are excluded.

## Verification and cleanup

- Frontend lint, TypeScript and production build passed. The full component gate passed 226 tests in 19 files before the final small composer/focus refinements; the final affected gate passed all 29 tests in four files (agent, unified-agent, widget and timeline) after those refinements. These counts are overlapping gates, not an aggregate total. Existing revision fixture duplicate-key warnings did not fail the suite.
- Four agent browser workflows passed against the final production build: dock/history/search/starters/resize/page reflow/mobile/Escape/logout; first-send project context; real action confirmation/attachments/download/reload; and legacy evidence/deep-link compatibility. Desktop welcome, resized conversation and mobile screenshots were inspected.
- The broader synthetic concept → estimate → schedule → scenario → evidence → report workflow passed separately against the same build with a 15-second expectation timeout. Its first run failed the existing native mobile-table arrow-scroll check at the default five-second timeout; a diagnostic rerun also timed out waiting for concept preview. The final bounded-wait run passed, including native keyboard scrolling (296px table viewport, 781px scroll width, 390px document/viewport), report contents and frozen-baseline checks. No domain implementation was changed to satisfy these checks; short-wait flakiness remains a limitation under the throttled QA environment.
- QA used a disposable PostgreSQL/media volume, current backend source and migrations, AI_ENABLED=false, an empty provider key, one browser worker, bounded container CPU/memory, and cached dependencies/images. No paid inference, model download, photo transfer, Celery worker or normal application service was needed. Backend source was unchanged, so no new backend unit-test result is claimed.
- Both repository diff whitespace checks passed. Temporary QA services, private network/volumes, owned check containers, two tagged QA images and temporary build/browser directories were removed. Normal application data, shared Docker cache and unrelated services were preserved; normal Construction services remain stopped. One small visual preview remains at /private/tmp/construction-agent-preview.png for user review. No commits or pushes were made in this UI slice.
