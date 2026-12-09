# Standalone repository layout and split verification

Status: standalone split **verified locally**, 2026-10-15, within the executed scope below. Historical feature acceptance remains recorded separately in the phase ledgers; no new product phase is delivered by moving files.

## Ownership

The workspace directory contains exactly `construction-backend` and `construction-frontend`. They are independent repositories, not submodules or nested application folders inside a shared parent repository. Each owns its Dockerfile, Compose file, environment template, CI, tests, fixtures, contracts and documentation. Neither build/check needs the other checkout's filesystem, and they may be cloned anywhere.

This backend repository owns `app/`, `migrations/`, `tests/`, `scripts/`, `pyproject.toml`, `uv.lock`, `Dockerfile`, `compose.yaml`, `contracts/`, `fixtures/`, `docs/`, `planning/` and `codex/`. Its copied contracts/fixtures carry their licences and provenance. The frontend independently owns its Next.js source, browser/unit tests, viewer assets and copies of supporting documentation/contracts/fixtures. Runtime API contracts coordinate behavior; no sibling bind mount or relative import coordinates the repositories.

The existing private backend `.env` was moved intact. Retain it rather than generating another secret or changing database credentials during this layout change. The former parent Git metadata is preserved in backend `.local-history/legacy-workspace.git`, ignored by Git/build context. This preservation is an archive, not an active parent repository, submodule, commit or push. No remote URL or successful remote CI execution is implied.

## Start backend, then frontend

From the backend repository, retain/configure its `.env` and run:

```sh
docker compose up --build -d --wait
```

Backend Compose owns API, PostgreSQL, Redis, migration, Celery worker and optional Ollama/bootstrap/test services. It retains project name `construction-ai` so the existing named PostgreSQL/media/Redis/Ollama volumes keep their identities. It creates the public application network `construction-ai-local`; private PostgreSQL/Redis/worker traffic remains on the internal backend network. API is reachable as DNS `api` on the shared application network and on default host loopback port 8000.

From the independent frontend repository, configure its own environment template (`API_INTERNAL_URL=http://api:8000`, web port 3000), then run:

```sh
docker compose up --build -d --wait
```

Frontend Compose joins the existing `construction-ai-local` external network. It does not depend on a sibling directory or declare cross-project `depends_on`. Start the backend first; frontend readiness/errors do not start or migrate the backend. Open http://localhost:3000 for the application and http://localhost:8000/docs for API documentation. Match the browser origin/port to backend `ALLOWED_ORIGINS`. The browser uses the same-origin web proxy; backend secrets, database credentials and media mounts must not enter the frontend environment.

Stop each repository's services from its own directory. Normal `docker compose down` preserves named data volumes. Do not use `down -v` for this split or normal restart. Stop frontend before intentionally taking down backend services or performing a coordinated restore; no backup/restore command in this repository controls the other Compose project.

## Verify independently

Backend entry point: `./scripts/check.sh` from this repository. Its scope is Python application/script tests, isolated PostgreSQL/Redis integration, reversible migrations/schema drift, Ruff, OpenAPI/backend security/health and native IFC/worker checks. It does not invoke frontend or browser services. Runtime release checks default to six API requests; an explicitly provided web URL enables the optional ten-request combined gate. Backend Ruff targets `app`, `migrations`, `tests` and `scripts/seed_demo.py` using the backend style; standalone legacy script checks retain their separate 88-column policy. Frontend checks/CI run from the frontend repository using its own scripts/assets; browser integration requires an available compatible backend runtime, not its source checkout.

Backend backups use `./scripts/backup.sh` and its local database/media volumes. Retain paired checksums and the private environment separately. Follow [operations](14_P00_OPERATIONS.md) for trusted manual restore; coordinate frontend shutdown explicitly. No data restore, cloud storage integration, external artifact upload, commit or push is introduced by the split.

## Read historical evidence correctly

Phase verification recorded before this split retains the exact historical commands, service counts, file paths and executed results. Those results are not fresh validation of the new layout. In those records:

| Historical location or command | Current ownership |
|---|---|
| `apps/api/app/…` | Backend `app/…` |
| `apps/api/tests/…`, `apps/api/migrations/…` | Backend `tests/…`, `migrations/…` |
| `apps/api/pyproject.toml`, `apps/api/uv.lock`, API Dockerfile | Backend root |
| `apps/web/…` | Separate frontend repository root |
| Shared root docs/contracts/fixtures/scripts | Repository-owned copies; backend scripts are here |
| Root `web`, `web-check`, `e2e` Compose services | Frontend Compose only |
| Root `./scripts/check.sh` including both applications | Historical combined invocation; current backend entry point checks backend only |

Current runbooks/instructions use the standalone paths. Do not run an old historical bind-mount command unchanged or rewrite its recorded results to imply a new execution.

## Fresh split checks

Executed from the respective repository roots on 2026-10-15:

- Both all-profile Compose configurations parsed successfully. Every rendered build context is its own repository root, and every bind source stays inside that repository. Backend release configuration gate passed for all eight declared services, including inactive optional profiles. No optional model was started or downloaded.
- `COMPOSE_PARALLEL_LIMIT=1 docker compose build api worker migrate test` passed from the backend root. Locked native dependencies installed successfully; later source-only rebuilds reused them. Image checks confirmed private `.env`, Git metadata/archive and local reports were excluded, with local licensed fixtures present and IfcOpenShell 0.9.0 available.
- Backend Ruff check passed for `app migrations tests scripts`; application/migration/test/seed formatting passed for 138 files under the existing 100-column policy, and the nine standalone tool/test files passed their existing 88-column policy. Shell syntax checks passed.
- Offline tooling: `pytest -q -p no:cacheprovider scripts/tests` passed **124 tests in 16.60s**, in a one-CPU/1 GiB, network-disabled container using this checkout and no `/fixtures` mount. This exercises local fixture fallback, licensed native-pair regeneration, evaluator, backup writer recovery and release gates. After changing the release CLI default contract path to the tool's own repository, all **52 release cases** passed again in 0.64s. These are repeated cases, not 176 unique tests.
- Selected real PostgreSQL/Redis backend regression command is recorded below. It first produced **264 passes and one failure in 130.63s**: the rendered-pair test still loaded its evaluator only from the old `/checks` mount. Added a repository-local script fallback, rebuilt the image, and the exact failing case passed in **27.63s**. Thus **265 unique selected cases** passed across the run and corrected rerun; there was no final clean rerun of the entire selection. Test containers deliberately omitted both old fixture/script mounts, reading their own baked-in repository files. Autouse migrations exercised upgrade → downgrade base → upgrade → drift check against the isolated `_test` database.
- Frontend `./scripts/check.sh` passed Compose validation, ESLint, TypeScript and **161 component tests in 13 files** (58.42s, one worker). `docker compose build web` passed the production build. A network-disabled check container also succeeded when configured with a deliberately nonexistent backend network, proving component checks need no backend service/network. Browser discovery via `npm run test:e2e -- --list` found **21 cases in 11 files** and resolved all local imports/fixtures. Existing test-only duplicate React-key warnings were nonfatal; no runtime source was changed to suppress them.
- Both Compose projects started independently and became healthy on `construction-ai-local`, with no published verification host ports. Temporary overrides limited CPU/memory, disabled AI/cleared the API key, routed API/worker/migrate to the isolated `_test` database and Redis DB 2, and used a newly created temporary media volume. The retained private environment file was not edited. The backend-only runtime gate passed **six requests / zero mutations**; explicitly adding `--web-url http://web:3000` passed **ten requests / zero mutations**. `alembic check` reported no new upgrade operations.
- A separate **24-check HTTP integration** through the actual frontend proxy passed registration/session/CSRF, project create/read/delete, real asynchronous Celery/native IFC import, exact source-byte download, canonical mesh download, three authenticated server-rendered project pages, logout and anonymous denial. It used labelled synthetic metadata and the pinned licensed column source. No provider request was made. This verifies proxy/worker/server rendering, not browser JavaScript/WebGL interactions.
- Preservation checks found all 288 recorded application/test/fixture/contract inputs present; all **201 runtime application/migration/asset files** were byte-identical. Local fixture data/contracts/licence notices match across the repos; fixture READMEs carry repo-specific guidance. Private backend `.env` hash and mode 0600 were unchanged. Both independent Git repositories remain unborn `main`, with no remotes, index entries or commits; private configuration and archived legacy history are ignored.

Selected backend command (inside the standalone test image):

```sh
pytest -q -p no:cacheprovider tests/test_foundation.py tests/test_concept.py tests/test_demo_seed.py tests/test_ifc.py tests/test_site_registration_engine.py tests/test_site_pose_engine.py tests/test_site_corner_engine.py tests/test_site_registrations.py
# Corrected-case rerun after rebuilding:
pytest -q -p no:cacheprovider tests/test_site_registrations.py::test_rendered_licensed_pair_upload_native_references_and_offline_evaluation
```

Runtime release commands, from the backend repository with services running:

```sh
docker compose exec -T api python scripts/check-release.py runtime
docker compose exec -T api python scripts/check-release.py runtime --web-url http://web:3000
docker compose exec -T api alembic check
```

The release tool now resolves its default contract relative to its own repository (`contracts/openapi.json`), also preserving the canonical `/checks` plus `/contracts` mounted invocation. An initial direct image invocation exposed the old absolute contract assumption; the corrected CLI cases and actual six-/ten-request gates passed afterward.

Scope limits: the full backend suite, full backend `./scripts/check.sh`, live Chromium cases and hosted GitHub CI were not rerun for this layout-only change. Browser discovery is not browser execution; HTTP/server rendering is not WebGL/picking evidence. Optional AI/model inference was deliberately not rerun. Previous feature acceptance remains historical, and full P09.2 real-site matching/evaluation is still incomplete. Initial commits/remotes/pushes remain pending the user's instruction.

Cleanup completed: both projects have no remaining containers or verification networks. The new temporary media volume and frontend-check/backend-test images were removed. All 18 new build-cache records were selectively pruned in dependency order; every pre-existing cache record was retained. Existing PostgreSQL/media/Redis/Ollama volumes remain, and the three unrelated running containers were left alone. Final runtime images remain available. Temporary helper files and the generated host Ruff cache were removed. All 180 checked relative documentation links resolve; shell and whitespace checks passed. No source, private configuration, legacy history or user data was deleted.

## Initial standalone Git history

After the split verification above, the user authorized local commits on 2026-10-15. The initial standalone history groups the existing verified snapshot into five commits: dependency/container setup, application implementation, regression tests/contracts/licensed fixtures, operations/CI, and documentation. These commits organize an existing implementation; they do not represent five newly implemented or independently tested phases. The unborn repository status above records the earlier split-verification checkpoint.

Private environment files, archived legacy Git metadata, generated assets and local artifacts remain excluded. This follow-up changes documentation and Git metadata only; it does not rerun application checks, start services, download models or change application code. The split verification and its scope limits remain as recorded above. GitHub remotes and pushes are pending the user's repository/account mapping.

Commit whitespace checks preserve the existing trailing space in the two verbatim upstream licence copies (`fixtures/ifc/LICENSE` and `fixtures/site-registrations/rendered-column/SOURCE_LICENSE.txt`); those files remain byte-identical to the verified inputs. Other staged files pass whitespace validation.

## Subsequent publication and full regression

The initial five-commit history was subsequently published to the matching repository under zohaib8768. Read [post-split regression](34_POST_SPLIT_REGRESSION.md) for the fresh 796 backend / 124 tooling / 161 component / 20 Chromium passes and one optional live-AI skip. This supersedes the earlier lack of full-suite/browser execution for the split; canonical backend dependency rebuilding and hosted CI retain the limits recorded there. Earlier publication-pending statements above describe historical checkpoints.

## CI maintenance — 2026-10-29

Added manual workflow dispatch and bounded failure-log/cleanup steps, preserving
the existing 45-minute release job and its check commands. Offline YAML parsing,
trigger/permission/concurrency/timeout assertions, embedded shell syntax,
README relative links and Git whitespace checks passed. No application source,
dependency lockfile, private environment or persistent data changed. Docker,
application/integration tests and hosted Actions were not run for this CI/docs
change; no services, package installations or AI calls were needed.

## Docker context maintenance — 2026-11-03

Extended `.dockerignore` for root/nested local credentials, private keys, CLI and
editor metadata, logs and host Python/build artifacts. Existing exclusion rules
remain unchanged. A limited static basename-pattern check covered 21 synthetic
root/nested paths; none of the 319 tracked files match an added exclusion.
Git whitespace checks passed. These checks are not Docker's matcher or an image
build. Application source, lockfiles and private files were not changed; Docker
builds, application/browser tests and hosted CI were not run locally for this
configuration/docs change. No services, installations or provider calls were needed.

## Git staging maintenance — 2026-11-04

Added Git exclusions for local package-manager credentials, SSH/CLI credential
directories and editor state, including nested copies. Git's `check-ignore
--no-index` passed with 36 private/artifact example paths at three directory
depths and 14 public/source/template example paths. The checks used disposable
repositories with global excludes disabled and also checked private paths in
this checkout. None of the 319 tracked inputs became newly ignored. Existing
rules and `.env.example` trackability are preserved; whitespace checks passed.
Temporary fixtures were removed. Application source and lockfiles did not
change; application/build/browser tests and hosted CI were not run locally.
No services, dependencies or AI calls were started for this Git/docs change.

## CI checkout maintenance — 2026-11-05

Disabled credential persistence on the CI checkout. Offline YAML parsing with
duplicate-key rejection, checkout-input assertions, exact comparison against
the previous workflow after removing that input, embedded shell syntax and Git
whitespace checks passed. Existing permissions, triggers, limits and check
commands are preserved. Application/build/browser tests and hosted Actions were
not run locally for this CI/docs change; no services, installs or AI calls were needed.

## CI result summaries — 2026-11-10

Added a bounded final job summary with environment, aggregate release-command
and cleanup outcomes. Offline YAML/unique-step/reference checks, exact preservation
of the old workflow after removing summary additions, shell syntax and six real
shell renders with simulated outcomes passed. Skipped/missing outcomes remain
explicit; the summary labels backend-only scope. Whitespace checks passed.
Application/build/browser tests and hosted Actions were not run locally for this
CI/docs change. No services, installations or provider calls were needed.

## Contributor documentation — 2026-11-11

Added a standalone contributor guide with verification choices, runtime costs
and review evidence requirements; linked it from the README. Relative links,
four command references, shell syntax, executable script paths and Git whitespace
checks passed. This documentation-only change did not execute application tests,
builds, browser workflows or hosted CI. No services, installs or AI calls were needed.


## Pull request review guidance — 2026-11-16

Added `.github/pull_request_template.md` and linked it from `CONTRIBUTING.md`.
The template asks for concrete behavior, scoped verification, unexecuted checks
and applicable compatibility notes, with repository-specific commands and clear
separation of offline, browser and genuine-provider evidence. It adds no CI gate
or runtime dependency.

Verification: local relative-link resolution, referenced script/Make/npm command
checks and Git whitespace checks passed. Application tests, builds, browser
workflows and hosted template rendering were not run for this documentation-only
change. No servers, Docker services, installs, seed/reset actions or provider calls
were needed.

## Editor defaults — 2026-11-18

Added a repository-local `.editorconfig` and contributor guidance. Scoped source
and documentation patterns use UTF-8, LF endings, final newlines and consistent
indentation. Markdown retains intentional trailing-space breaks. Python and shell
indentation use four spaces; existing Makefiles retain tab recipes. IFC and
binary fixture formats do not match the rules. No existing source or fixture was
reformatted, and lint/format tools remain authoritative.

Verification: the already installed Prettier resolved LF and indentation for
6 representative source/document paths, and five IFC/image/PDF/icon paths had
no matching editor configuration. Strict config parsing/property assertions,
contributor links, agreement with Git's LF policy and Git whitespace checks
passed. This validates configuration resolution, not editor UI behavior.
Application tests, builds, browser workflows and hosted CI were not run for this
editor-configuration/docs change. No services, dependency installs or provider
calls were needed.

## Bug report guidance — 2026-11-19

Added `.github/ISSUE_TEMPLATE/bug_report.md` with repository-specific environment
and diagnostic prompts, and linked it from `CONTRIBUTING.md`. Reports ask for a
minimal reproduction, expected/actual behavior, versions and checks actually
tried, distinguishing demonstration wiring from genuine model evidence. Existing
troubleshooting docs are referenced; no runtime or CI behavior changes.

Verification: YAML front matter parsed with duplicate-key rejection using the
existing local PyYAML installation. Metadata fields, Markdown sections/comments,
relative links, diagnostic-document paths, documentation-only change scope and
Git whitespace checks passed. Application tests, builds, browser workflows and
hosted GitHub template rendering were not run for this docs-only change. No
servers, installs, seed/reset operations or provider calls were needed.

## Bounded log inspection — 2026-11-23

Added executable `scripts/logs.sh` and contributor usage guidance. The helper
resolves its own checkout and prints the last 100 lines per container, with
timestamps and no color. Optional arguments select services; frontend defaults
to `web`, while backend defaults to this Compose project's services. Empty or
option-like arguments are rejected so callers cannot enable follow mode or
replace the line limit. Docker exit status is preserved. The helper does not
start services or redact output.

Verification: shell syntax and seven disposable Docker-stub execution cases
passed, covering defaults, explicit services, three invalid arguments, failure
exit propagation and standalone relocation to a path containing spaces. Temporary
paths were resolved canonically for macOS aliases. Contributor links, intended
file scope and Git whitespace checks passed. The installed Compose CLI's logs
help confirmed the flags. Actual service-log retrieval, application tests,
builds, browser workflows and hosted CI were not run for this tooling change.
No servers, installs, seed/reset operations or provider calls were needed.

## Log helper usage — 2026-11-24

Added standalone `-h`/`--help` to `scripts/logs.sh` and documented it in the
contributor guide. Help describes service selection, repository defaults and the
100-line limit, exits successfully without Docker and runs before directory
resolution. Mixed help/service arguments remain usage errors. Normal bounded
logging and Docker error propagation remain intact.

Verification: shell syntax and 12 execution cases passed, including both help
flags with an empty PATH, six invalid/mixed argument cases, default and explicit
service selection, Docker failure propagation and standalone relocation to a
path containing spaces. Docker calls used a disposable stub. Contributor links,
intended file scope and Git whitespace checks passed. Temporary fixtures were
removed. Actual service-log retrieval, application tests, builds, browser
workflows and hosted CI were not run for this helper change. No servers,
installs, seed/reset operations or provider calls were needed.

## Log excerpt size — 2026-11-25

`scripts/logs.sh --tail N` accepts 1 to 1000 lines per container before any
service names. Omitting the option still returns the latest 100 lines.
The contributor guide shows how to request a short excerpt.

Shell syntax, Git whitespace and 18 local execution cases passed. The cases
covered help, default and explicit services, the line limits, rejection of
invalid inputs and Docker exit status propagation. The checks used a temporary
Docker stub. Live log retrieval and application suites were outside this check.

## Compose configuration preflight — 2026-11-26

Added `scripts/check-compose.sh` to validate local Compose inputs across all
profiles, with usage in the contributor guide. The installed Compose CLI passed
from outside the checkout with an unavailable Docker socket. A malformed
temporary Compose file returned a validation error. Shell syntax, argument
rejection, contributor links and Git whitespace checks passed. This check covers
configuration parsing. Application tests and container startup were outside this check.

## Compose log rotation — 2026-11-29

Set Docker's `json-file` log rotation to 10 MB per file and up to three files
per container. The contributor guide explains when the new settings take effect.

The Compose CLI validated all profiles without a Docker daemon. Comparison with
HEAD confirmed the expected logging options on every service and found no other
resolved configuration differences. Git whitespace checks passed.
The existing offline Compose release gate also passed.
Runtime log rotation remains unverified.

## Compose service listing — 2026-12-01

Added `./scripts/check-compose.sh --services` to list service names from all
profiles for use with the log helper. Calling the script without arguments
still validates quietly.

Both modes passed with the Compose CLI from another directory and an unavailable
Docker socket. The checks verified the expected service names, argument handling
and failure on malformed YAML. Shell syntax and Git whitespace checks passed.

## Compose diagnostics in bug reports — 2026-12-01

The bug report template now points reporters to the Compose config check and a
short log excerpt for the relevant service. Verified the documented service
name using the Compose CLI, ran configuration validation with an unavailable
Docker socket, and checked the log helper's usage output. Template content
outside the new section and Git whitespace checks passed. Log retrieval
requires an existing container and was outside this documentation check.

## Compose validation before builds — 2026-12-03

The backend release command runs the all-profile Compose check before starting services. Verified in an isolated checkout with an unavailable Docker socket. The Compose CLI accepted valid configuration and rejected malformed YAML before the build path. Shell syntax and the check command’s preflight order were checked. The Docker builds and runtime suites were outside this local check.

## Local container status — 2026-12-07

Run `./scripts/status.sh` to list running and stopped containers across all Compose profiles. Shell syntax, help and invalid arguments, checkout resolution, Compose arguments, and error propagation passed with a Docker stub. The real CLI reported the expected error with an unavailable Docker socket. Listing live containers requires a running Docker engine.

The `--running` option filters the listing by Docker’s running state. Verified shell syntax and used a Docker stub to check the default and filtered arguments, rejection of invalid arguments, and propagation of Docker’s exit status. The Compose CLI accepted the filter and reached the intentionally unavailable socket. Live container output was outside this check.

## Time-filtered log excerpts — 2026-12-08

The log helper accepts `--since` with a duration or a timestamp and keeps the existing per-container line limit. Shell syntax and Git whitespace checks passed. A Docker stub verified default and filtered arguments, both option orders, rejected arguments, and exit status propagation. The Compose CLI reached an intentionally unavailable Docker socket with both filters selected. Live log retrieval was outside this check.

## Offline Compose helper checks — 2026-12-09

The CI workflow runs `./scripts/check-compose-helpers.sh` before its build steps. The check uses a Docker stub to verify Compose command arguments, checkout resolution, help, and rejection of invalid options. Ran the check locally from outside the checkout with an unavailable Docker socket. Deliberate changes to service listing, status filtering, and log filtering in temporary copies each caused the check to fail. Also verified CI step order, workflow YAML and shell syntax, and Git whitespace. Full builds and runtime tests were outside this local check.
