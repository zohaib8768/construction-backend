# Local-only Docker deployment specification

Current application deployment remains Docker Compose only. No Google Cloud, AWS, Azure, MinIO, hosted database or cloud storage. The user-authorized optional OpenAI inference exception is a server-side HTTPS call, not application hosting or file/database storage; local Ollama remains explicitly selectable.

## Backend Compose services

- `api`: FastAPI application (Uvicorn), binds localhost:8000, project-specific auth and file routes
- `worker`: Celery for IFC parsing and expensive computations; uses same app code and media mount
- `postgres`: PostgreSQL with named `postgres_data` volume
- `redis`: broker/cache with persistent `redis_data`; internal backend network only
- `migrate`: one-shot Alembic upgrade before API/worker boot
- `test`: backend-only test profile with local fixtures/scripts; no frontend checkout
- Optional `ollama` (`ai`) and weight-only `ai-pull` (`ai-setup`)

## Local persistence

- `media_data` named volume mounted at `/app/data/media` in `api` and `worker`
- `postgres_data` named volume for database
- Files referenced by `Asset` DB records; UUID opaque paths, checksums, size limits, content sniffing, safe atomic writes and deletion policy
- Never serve `/app/data/media` through static web hosting or an open container port; FastAPI authenticates/authorizes downloads and streams files
- Provide `MEDIA_ROOT=/app/data/media`, `DATABASE_URL`, `REDIS_URL`, `APP_SECRET_KEY`, `AI_ENABLED=false`, `AI_PROVIDER=openai`, `AI_MODEL=gpt-5.4-mini` and a blank optional `OPENAI_API_KEY` in `.env.example`. Keep the real key in the private gitignored `.env` and API container only; never expose it to web/browser, worker or test containers.
- Ensure migrations run explicitly or via a documented one-shot migration command, not concurrently in each worker
- Document `docker compose up --build`, test commands, DB/media backup+restore, and volume persistence

## Out-of-scope
Cloud deployment, GCS/S3 object storage, managed Postgres/Redis, CDN, external secrets manager, cloud IAM and cloud observability. Future adapters may be specified but must not be implemented in MVP.

## Optional provider configuration

Follow [AI provider configuration](29_AI_PROVIDER_CONFIGURATION.md) for the disabled-by-default OpenAI setup or explicit pinned Ollama profile. Core health, local calculations and saved evidence do not depend on either provider. OpenAI readiness checks configuration without a network probe; successful authenticated inference must be verified separately. Its bounded selected context/brief leaves the local Docker network only after AI is enabled and requested. There is no provider fallback, background upload or cloud storage integration.

## Independent frontend and shared runtime network

From this backend repository run `docker compose up --build -d --wait` first. Compose keeps project name `construction-ai`, reuses existing named database/media/Redis/Ollama volumes and creates `construction-ai-local`. The API joins that network as DNS `api`; database, broker and worker stay on the private internal network.

The independent frontend repository owns its own Dockerfile/Compose, source/assets/tests, environment and CI. Configure its `API_INTERNAL_URL=http://api:8000` and web port (default 3000), then run `docker compose up --build -d --wait` from that repository. It joins the existing external `construction-ai-local` network without a cross-project `depends_on` or sibling path. Match its browser origin to backend `ALLOWED_ORIGINS`; copy no backend secret or storage mount to the frontend. Stop each Compose project from its own repository; coordinate frontend shutdown before a backend restore.

`./scripts/check.sh` here checks backend integration/scripts, migrations/style/contracts/security and native/worker behavior independently. Frontend/browser checks run separately from the frontend repository. Fresh split verification is recorded in [repository layout](33_REPOSITORY_LAYOUT.md); historical combined-layout acceptance does not establish a new execution.
