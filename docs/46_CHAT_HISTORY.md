# Chat history and navigation — 2026-10-19

## Behavior

The workspace menu now starts with Getting started, then Projects and Chat history. Organization members stays available to admins. The former Project agent menu entry is replaced by Chat history at `/agent`; it does not automatically open the agent panel. Login destinations are unchanged. The bottom-right Ask agent launcher remains available on every authenticated page.

Chat history lists the signed-in user's existing authorized conversations with project context, case-insensitive search, explicit refresh, Open chat, Rename and Delete. New chat opens an empty composer without a database write or inference request; the first sent message still creates the chat. Opening an existing chat uses a GET and resumes the same saved conversation in the dock. Bookmarked project and earlier assistant/evidence URLs continue to open the same panel with their authorized context.

Rename uses an inline editor, trims the name and allows 1–120 characters. Errors retain the original row and editable name. Delete requires an inline confirmation describing the removal of the private conversation and its attachments. Cancellation performs no deletion. Project assets, models, estimates, schedules, source evidence and other saved project records are not deleted by the chat operation. Active backend operations reject rename/delete with 409; the user can retry after they finish.

A small authenticated React context publishes in-memory conversation changes between the history page and the dock. Renaming an open chat updates its title without remounting or losing its draft. Deleting it clears the open conversation. Chats created or deleted from the dock update the history page. No additional chat ledger, localStorage, provider call, account-management capability or cross-tab background polling was added. Refresh retrieves current server history when another tab/session has changed it.

## API and boundaries

`PUT /api/v1/agent/conversations/{conversation_id}/` accepts only `{title: string}` and returns the existing AgentRead response. It takes the existing owner lock, revalidates current user/session/organization/project access, checks the active-operation lease and records `agent.conversation_renamed`. It does not change conversation revision, event history, pending action arguments/hashes, approvals or attachments. Renaming still works at the 300-event limit. Existing owner-scoped DELETE behavior is reused. Neither route is exposed to the AI tool catalogue; authentication/account operations remain excluded.

The title column already exists, so no database migration is necessary. The generated OpenAPI snapshot is updated in each independent repository. Runtime/build inputs remain local to each repository.

## Modules and checks

Backend: app/agent/router.py and schemas.py; tests/test_agent_history.py. Frontend: components/chat-history.tsx, lib/agent-workspace.tsx and agent-types.ts, dock/console synchronization, workspace layout, `/agent` page and scoped CSS. Existing component/browser checks retain legacy deep-link and dock behavior. New checks cover history/search, rename persistence/draft retention, confirmation/cancellation, failure/retry, new-chat laziness and private authorization, CSRF, validation, busy leases, pending-action preservation and attachment cleanup without project deletion.

## Executed verification

- Backend: `pytest -q -p no:cacheprovider tests/test_agent.py tests/test_agent_planner.py tests/test_agent_history.py tests/test_foundation.py` — **85 passed**, with the suite's real PostgreSQL/Redis fixtures and automatic Alembic upgrade → downgrade → upgrade → drift checks. Ruff format/lint passed for the affected modules and new test file. The running API OpenAPI response matched the generated snapshot; the frontend and backend snapshots matched each other.
- Frontend: lint, TypeScript and the affected component gate — **43 passed in six files** (chat-history, agent-widget, agent, unified-agent, onboarding and agent-timeline). The new tests' initial query typings and asynchronous panel-update assertions were corrected before the final passing gate. Production build passed. Full unrelated release/native/IFC suites were not rerun for this navigation/title-only slice.
- Browser: **five workflows passed** against the production UI: new chat-history management; dock/history/draft/navigation/resizing/mobile; first-message project binding; actual project/action/attachment/download/reload flow; and legacy evidence links/mobile compatibility. Rename and deletion persisted across reload. The final CSS-only button-spacing correction is covered by a repeat of the history workflow. Desktop/mobile screenshots were inspected.
- AI was disabled and no model/provider request, model download, worker, cloud service or external message was needed. The tests used cached runtimes/dependencies, one browser worker and disposable CPU/memory-bounded services; normal application services and data remained untouched.

## Cleanup

Temporary QA services, private network/database/media volumes, owned check containers, two tagged QA images and temporary browser/build directories were removed. Shared Docker cache, normal data/volumes/images and unrelated services were preserved. Normal Construction services remain stopped. One small desktop preview is retained at `/private/tmp/construction-chat-history-preview.png`. Neither repository was committed or pushed by this slice.
