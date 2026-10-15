# Codex instructions — Construction AI backend
These instructions apply throughout the repository.

## Repository boundary
- This standalone backend owns FastAPI source in `app/`, Alembic in `migrations/`, Python tests in `tests/`, and its own Dockerfile, Compose, scripts, contracts, fixtures and docs. Read `docs/33_REPOSITORY_LAYOUT.md` for the current split and historical-path mapping.
- The independent frontend repository owns Next.js/React/TypeScript, browser assets and UI/browser checks. Do not require its sibling checkout for backend builds, tests or CI; communicate through the versioned API contract and `construction-ai-local` network.
- Run Git commands in the repository being edited. No parent Git repository or shared root Compose is required. Preserve ignored `.local-history/legacy-workspace.git`; do not commit/push or alter archived history without authorization.
- Retain backend Compose project name `construction-ai`, existing private `.env` and persistent volume identities. Start backend before the independently configured frontend; no cross-project `depends_on` or shared secrets.

## Operating mode
- First read `README.md`, `docs/00_PRODUCT_BRIEF.md`, `docs/01_PRD.md`, `docs/02_ARCHITECTURE.md`, `docs/06_SIMULATION_SPEC.md` and the relevant backlog phase.
- In a new unimplemented repository start with **P00** only. Here, preserve completed slices and implement only the user's authorized next work from the backlog. Verify one slice before starting another.
- Before coding: give short implementation plan, affected modules, acceptance tests, and assumptions. After coding: list files changed, commands run, tests, and remaining limitations.
- Prefer cohesive, end-to-end vertical slices over frontend-only scaffolds.
- Backend stack: FastAPI/Python, PostgreSQL with SQLAlchemy 2.x and Alembic, Celery/Redis, local Docker-volume file storage and IfcOpenShell. The separate frontend uses Next.js/React/TypeScript and That Open/Three.js. Verify current SDK/library APIs before coding, lock versions and document conflicts.
- Keep modules isolated: accounts, projects, models, design, quantities, estimating, scheduling, scenarios, assistant, reports, audit.
- Alembic migrations required for database schema edits; FastAPI OpenAPI schemas updated alongside endpoint changes; tests required for nontrivial behavior.

## Non-negotiable rules
1. **Do not fake AI results** or hard-code cost/time figures in production endpoints. Clearly label demonstration fixtures.
2. LLMs are **not** the authority for units, quantities, costs, geometry, structural adequacy, schedule arithmetic, or approvals. Call validated deterministic tools.
3. No unbounded prompt-to-construction-ready BIM. First release: editable parametric massing/concept, labeled conceptual only.
4. Preserve immutable import versions, baseline snapshot, rate library version, calendar, calculation engine version, assumptions, provenance and audit events.
5. Explicit SI base units internally; retain original units/currency. Decimal for money; rounding policy documented. No silent missing data defaults.
6. Auth and authorization on every project-scoped endpoint, local-file download endpoint and asynchronous job. Test tenant/project isolation.
7. Treat IFC and uploaded documents as untrusted. Set file-size limits, sandbox workers, sanitize filenames, avoid SSRF and unsafe parsing.
8. Only support change operations actually computed. Unsupported geometry/edit/class => explicit `unsupported` with explanation.
9. No engineering certification, code compliance or structural safety claims; human review required.
10. Don't automatically approve, publish, overwrite a baseline, send external messages, or purchase materials.
11. No secrets committed; avoid dependency creep; implement meaningful logging and error handling.
12. When uncertain, record the assumption in `docs/11_ADRS_AND_OPEN_QUESTIONS.md` and choose the narrowest workable implementation.

## Completion
Run applicable backend tests/scripts, Ruff, migrations/schema drift, PostgreSQL/Redis integration, contract/security/native/worker checks and reference fixtures from this repository. Use `./scripts/check.sh` as the backend entry point. Run frontend/typecheck/browser acceptance independently in the frontend repository when that repository or an end-to-end product workflow is in scope; backend-only checks must not require its checkout. Record exact scope/results honestly and leave unexecuted split or integration checks pending. Historical phase results predate the split and do not establish fresh layout verification.
