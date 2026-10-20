# One assistant/agent chat — 2026-10-19

## Accepted scope

The user required one chat. The canonical frontend is `/agent`, optionally scoped by `?project=<uuid>`. Its single Message composer handles questions, source-grounded answers, literal concept briefs and existing project tool workflows. Questions and briefs use the already implemented assistant tools through the agent; all non-GET tools still require explicit human confirmation.

The old `/projects/<uuid>/assistant` UI redirects to this page. Redirects preserve saved `interaction`, explicit evidence `kind`/`source` and the earlier interaction-page `hp` query, without accepting arbitrary redirect targets. The server validates UUIDs, authorizes a selected project even beyond the initial 100-project page, and loads only explicitly requested saved records/evidence. Query changes remount the client state so earlier project/interaction data does not remain on screen. Opening a conversation outside the initial project list resolves its current project metadata/role.

Successful complete assistant interaction/evidence tool results reuse the grounded-answer, exact citation/missingness, provider-trace and quoted-brief views inside the agent conversation. Foreign-project, unconfirmed, truncated and unrelated tool responses do not become rich brief write controls. Editors still explicitly open/complete/review the existing concept form and preview/save through normal authorized domain APIs. Viewers receive no concept-write form. The raw tool JSON, response hashes and generic evidence remain available.

Earlier immutable P06 interactions are read through a paginated Saved answers and briefs section in the same page. They are not rewritten into new conversation events or passed to a model automatically. Project switches clear the displayed earlier history/evidence/draft controls. The separate two-form AssistantForms component was removed; overview/sidebar links lead to the canonical agent. The explicit tool panel retains status/evidence reads and exact question/source/brief inputs when automatic planning is unavailable. Provider-transfer scope is disclosed in the chat.

## Repository ownership

The independent frontend owns the canonical/redirect pages, conversation integration, `components/agent-assistant-results.tsx`, reused assistant result/evidence views, tests and browser helpers. The backend retains `app/agent` orchestration and `app/assistant` evidence/immutable interactions as separate internal modules. This slice changes no backend implementation, route, OpenAPI contract, dependency, migration, provider or storage configuration. Separate internal persistence responsibilities do not expose two chat interfaces.

## Verification

Final local frontend verification passed on 2026-10-19:

| Check | Result |
| --- | --- |
| ESLint and TypeScript | Passed; repeated against final source after the last browser assertion change. |
| Full component/reference suite | **218 passed, 18 files, 40.69 seconds** on final application source. Includes ten unified-chat cases plus existing rich answer/brief review and agent confirmation regressions. The eight retired-form tests were replaced; seven shared rich-result tests remain. |
| Production build | Passed with the pinned cached dependency stage; fresh final standalone/static output was packaged into the runtime used below. |
| Real Chromium/API workflows | **Three passed in 34.5 seconds** on final production output: agent project/action/file/download/state/mobile workflow; legacy redirects, one composer, exact evidence, empty history and query/back-navigation isolation; full synthetic concept → estimate → schedule → baseline → scenario → cited evidence → report/mobile case study. |
| Source/repository checks | `git diff --check` passed in both repositories. Backend code/contracts/schema unchanged by this slice. |

The full frontend run emits existing duplicate fixture-key warnings from three revision tests; those tests passed and their production code was unchanged. An initial pre-navigation-fix pass also passed 216 component cases and three browser workflows; it is superseded by the final results above. Historical P10 backend/model verification remains in doc 42; it is not a fresh backend result for this UI slice. No genuine AI inference, API charge or image transfer occurred. Rich AI result/brief views are covered with explicitly synthetic component fixtures, not a claim of fresh model accuracy.

Verification reused pinned cached Docker dependencies and installed host Chromium; no dependency/model/browser download or worker/model service was needed. Final checks/build were bounded to one CPU and 1 GiB/640 MiB Node heap; the isolated QA stack used only PostgreSQL, Redis, API and production web. A clean OS/dependency rebuild and optional live-AI browser cases were not run. Earlier private records remain in their original backend ledger; they were not migrated.

## Reproduction

With a disposable compatible backend and the independently configured frontend:

```sh
npm run lint
npm run typecheck
npm test -- --maxWorkers=1
npm run build
```

The browser slice uses real production Next/FastAPI/PostgreSQL/Redis, with AI disabled:

```sh
playwright test assistant.spec.ts agent.spec.ts case-study.spec.ts --workers=1 --grep 'one chat|agent confirms project|synthetic case study'
```

The optional genuine Ollama answer/brief case is adapted to the unified tool/confirmation interface but is excluded from this deterministic run. Full native IFC/worker and backend suites are unchanged and were not repeated for frontend-only work. Genuine-model planning reliability is not established by fixture/component or AI-disabled browser checks.

## Cleanup and handoff

Removed this task's isolated Compose project/network, database/media volumes, frontend check/runtime containers and QA image tags, plus temporary browser/build/test files. Normal Construction data, the private backend environment, original application images and unrelated running services were preserved. Shared Docker build cache was retained to avoid pruning unrelated work. No application/test server from this task remains running. Changes remain uncommitted; no commit or push was requested for this UI slice.

## Subsequent popup interaction

The single-chat/result compatibility above remains. Doc 44 supersedes its full-page setup/navigation description: /agent now opens the same global popup, ordinary page navigation preserves an active chat, and explicit project/evidence deep links open their scoped source. Doc 43 verification counts remain historical.
