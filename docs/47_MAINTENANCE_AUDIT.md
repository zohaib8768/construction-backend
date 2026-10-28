# Maintenance audit — 2026-10-28

## Reviewed scope and fixes

This focused pass reviewed the shared HTTP error client, agent cancellation and
capacity/lease handling, their regression tests, and frontend production dependency
advisories. It is not a complete penetration test, model evaluation or new release
certification.

1. **Malformed error bodies hid HTTP failures.** `lib/api.ts` assumed that any
   decoded error was an object and its `details` field supported `.map`. Null,
   primitive or malformed responses could throw a TypeError and lose the original
   status needed for recovery. The client now validates the envelope and each
   field error, retains valid messages and always preserves the HTTP status.
2. **Full chats could not cancel pending actions.** Cancellation applied the
   new-event capacity gate even though it only changes an existing action. It
   now bypasses only that gate. Owner/session/project checks, row locking and
   active-operation leases still apply. The regression checks cancellation and
   idempotent retry at exactly 300 events, unchanged event count/input hash/project
   records, a single audit event, and continued rejection during a busy lease.
3. **Next.js production advisories.** npm identified the installed Next.js release
   as affected. The frontend and lockfile now pin **16.4.3**. The final
   `npm audit --omit=dev --json` reports **zero production vulnerabilities** as of
   this check. This is registry advisory evidence, not proof of overall security.

Advisory references: [SVG image optimization](https://github.com/advisories/GHSA-2464-fhr4-w9xw),
[typed-array cache results](https://github.com/advisories/GHSA-673q-mjm6-r5xr),
[Server Actions denial of service](https://github.com/advisories/GHSA-p3m5-59mp-jv5r).

## Executed checks

- Backend: `pytest -q -p no:cacheprovider tests/test_agent.py tests/test_agent_planner.py tests/test_agent_history.py tests/test_foundation.py`
  — **87 passed**, with real disposable PostgreSQL/Redis. The fixture exercised
  Alembic upgrade, downgrade, upgrade and schema drift. Ruff lint/format passed
  for the changed Python modules. Runtime OpenAPI matched the existing snapshot;
  there is no schema/migration change.
- Frontend, including patched Next.js: lint, TypeScript, **245 component tests in
  21 files**, and `npm run build -- --webpack` passed. The default host Turbopack
  build failed because its CSS worker could not bind a local port; the supported
  webpack production builder completed. No permanent builder setting was changed.
- The frontend/backend API snapshots remain identical. Whitespace and local
  documentation links were checked before committing.

## Scope limits and next verification

No full backend/native IFC/Linux sandbox suite, Docker image build, browser
workflow or genuine provider run was executed here. Docker remained stopped.
The normal application services/data were untouched. The next release gate should
include the existing real browser confirmation/history flows and Linux native
checks against the final images; earlier results remain historical evidence.

The disposable database/cache processes were stopped, and their data, temporary
Python environment/cache and the frontend dependencies/build artifacts created by
this pass were removed after checks. Existing unrelated environments and caches
were preserved. No AI call, model download, seeding or project reset was needed.
