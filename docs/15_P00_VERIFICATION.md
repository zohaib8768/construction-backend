# P00 verification — 2026-10-14

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: **P00 complete locally.** All applicable acceptance tests and persistence/backup smoke checks passed. P01 has not started.

Implemented scope: local Docker monorepo; Next/React/TypeScript UI; FastAPI/Pydantic v2 async SQLAlchemy API; Alembic revision; PostgreSQL/Redis/Celery; persistent DB/media volumes; local accounts, session/CSRF protection, organization and project roles; project CRUD/calendar context; authorized private text notes; audit, health and CI.

The full test command `./scripts/check.sh` exited 0 against the finalized configuration:

| Check | Result |
|---|---|
| Compose production build and healthy boot | Passed: web, API, worker, PostgreSQL, Redis |
| Alembic real PostgreSQL upgrade / downgrade / upgrade | Passed in isolated construction_test DB |
| ORM / migration schema drift (`alembic check`) | Passed, no new operations |
| Backend integration (`pytest -q`) | 27 passed (22.08s in final run) |
| Backend Ruff / format | Passed, 31 Python files formatted |
| Frontend ESLint | Passed |
| Frontend TypeScript (`tsc --noEmit`) | Passed |
| Frontend Vitest | 5 tests passed in 2 files |
| Production Next.js build | Passed in Linux Docker |
| Playwright Chromium against real containers | 3 passed (8.1s in final run) |
| Native IfcOpenShell import | Passed: 0.9.0 on Linux ARM64, glibc 2.41 |
| Three.js import in Linux frontend toolchain | Passed: revision 186 |
| Celery inspect ping | Passed, one worker responded pong |
| npm dependency audit | 0 vulnerabilities at lockfile installation |
| Manual Chrome visual check | Login layout verified; project route redirects to login |

Backend cases cover session hash/password storage, login/logout revocation, expiry, CSRF/Origin checks, duplicate email normalization, project CRUD/pagination/audit, all four project roles, organization/project isolation, foreign-member assignment, input validation, file scope/hash/content/size, symlink denial, request-body bounds, rate limiting and health/OpenAPI. Browser workflows cover register/create/edit/upload/logout/login persistence, guessed project IDs from another org and viewer write denial.

No P01+ calculation, BIM, estimation, schedule or AI fixture test applies to P00. CI is configured to execute the same Docker command; a hosted GitHub Actions run is unverified because this local repo has no configured remote and was not pushed.

## Persistent volumes and backup verification

`docker compose down` (without `-v`) followed by `docker compose up -d --wait` recreated every container and network. Before/after database counts and the aggregate file fingerprint were identical: 6 E2E projects, 10 E2E accounts, 2 private notes. Every note's bytes matched its stored SHA256 after restart.

`./scripts/backup.sh /tmp/construction-p00-backup` succeeded and restarted writers. The database dump restored successfully into a newly created `construction_restore_test` database with the same 6 projects / 10 accounts / 2 asset records. The media archive extracted into a temporary directory with every original checksum and aggregate fingerprint unchanged. Only the disposable restore-test database was dropped afterward; the application database and volumes were preserved. The final application remains running on http://localhost:3001 (API http://localhost:8001).

## Failures found and resolved

- Host Turbopack build was blocked by the execution sandbox's port-binding restriction. Production builds passed inside Docker, the required runtime.
- One test replayed a session cookie with a different domain and produced HTTPX CookieConflict. The test now uses the correct domain; all backend tests pass.
- Existing unrelated apps occupied host ports 3000/8000. Current gitignored configuration uses web 3001 / API 8001; example defaults stay 3000/8000.
- Node 22.20.0 did not satisfy current jsdom engine requirements. Pin the official Node 22.23.3 image; current Docker checks pass without engine warnings.
- The Next lint preset's unpatched braces advisory was removed by selecting compatible TypeScript/React Hooks ESLint rules. Audit reports zero vulnerabilities.
- IfcOpenShell 0.9.0's ARM64 native wheel required GLIBC_2.38 and failed on Bookworm despite installation succeeding. Python 3.12.13/Trixie with libstdc++6 imports successfully; ADR-018 records this conflict.

## Changed files

New application files are under `apps/api` (core, accounts, projects, models/storage, audit, worker, migrations, tests and Python lock/config) and `apps/web` (App Router pages/proxy, reusable forms, API/types, unit/E2E tests, lock/config). Added root `.gitignore`, `.env.example`, `compose.yaml`, `.github/workflows/ci.yml`, and `scripts/{check,init-test-db,backup}.sh`. Updated README, architecture/API/ADR docs, annotated the historical starter contract and generated `contracts/openapi.json`. Added operations and verification documents. Marked P00 complete in the backlog. Planning fixtures and later-phase prompts remain unchanged.

## Commands run

Registry verification: official PyPI JSON endpoints and npm version/peer queries. Dependency locks/install: `uv lock --python 3.12`, `uv sync --frozen --group dev`, `npm install`. Migration creation: `docker compose run --rm --no-deps --user 0 -v "$PWD/apps/api/migrations:/app/migrations" api alembic revision --autogenerate -m p00_foundation`. Host frontend: `npm run lint`, `npm run typecheck`, `npm test` (passed); `npm run build` (sandbox restriction, recovered with Docker).

Final acceptance: `./scripts/check.sh` (passed), which includes Compose build/boot, `scripts/init-test-db.sh`, `docker compose run --build --rm test`, Ruff, schema drift, Docker web checks, E2E and IfcOpenShell/Celery imports. Additional native check: `docker compose run --rm --no-deps web-check node --input-type=module -e 'import { REVISION } from "three"; console.log(REVISION)'` (passed).

Known phase boundaries: no concept or IFC business implementation, no job API, no invitation/recovery/MFA flow, no password-change UI, no retention cleanup, no human review workflow. P00 uses currency-code syntax validation; semantic currency/minor-unit rules are deferred to P02. This is a local development foundation, with no cloud integration.
