# Contributing to the backend

Start with [AGENTS.md](AGENTS.md), the [README](README.md) and the
[repository boundary](docs/33_REPOSITORY_LAYOUT.md). Work from this checkout;
backend builds and checks use files owned by this repository.

## Choose the relevant verification

| Change | Check | Runtime needed |
| --- | --- | --- |
| Documentation or Git configuration | `git diff --check` and verify relative links | None |
| Backend behavior, migrations, workers or native IFC handling | `./scripts/check.sh` | Docker; starts the backend and runs isolated test-database checks |
| Compose configuration | `./scripts/check-compose.sh`, followed by the backend gate for runtime changes | Docker Compose CLI and valid local configuration |
| API contract | Update `contracts/openapi.json` and run the backend gate | Docker; coordinate the frontend contract separately |

The backend gate includes lint/format, migrations/drift, PostgreSQL/Redis,
contract, tooling and native/worker checks. Read the script before running it:
it builds images and starts services. Its test database must use the `_test`
suffix. Stop this project's services with `docker compose down` after inspection;
named data volumes are retained.

Frontend/browser checks belong to the independent frontend repository. Genuine
provider evaluation is an explicit additional workflow; keep it separate from
offline or fake-provider evidence.

## Keep changes reviewable

Keep domain logic in its owning module. Schema changes need Alembic migrations;
API changes need a coordinated contract update. Preserve licensed fixture bytes
and provenance unless deliberately updating that source. Use labelled synthetic
records for verification and retain human review for proposed agent changes.

Describe the behavior changed and the exact commands executed, including failures,
skips and checks left pending. Record scoped verification in the
[repository ledger](docs/33_REPOSITORY_LAYOUT.md) or the relevant feature document;
earlier phase results do not establish a fresh pass for a new change.


## Pull request descriptions

Use the [pull request template](.github/pull_request_template.md) to describe the
problem, resulting behavior, exact verification and compatibility notes. Replace
the guidance with evidence for the current change; list unexecuted checks rather
than implying they passed. Keep validation proportional to the files changed.

## Editor settings

This checkout's [.editorconfig](.editorconfig) sets UTF-8, LF endings and consistent
indentation for source and documentation in supporting editors. Markdown keeps
intentional trailing-space line breaks. The rules exclude IFC and binary fixture
formats and do not replace the existing lint/format commands. No bulk reformat is
required when enabling these settings; keep existing fixture bytes intact.

## Reporting bugs

Use the [bug report template](.github/ISSUE_TEMPLATE/bug_report.md) for reproducible
problems. Include expected and actual behavior, the relevant commit/version,
minimal reproduction steps and redacted diagnostics. Note which checks were
actually tried and distinguish demonstration fixtures from genuine model output.

## Inspect recent logs

Run `./scripts/logs.sh --help` to see usage without Docker. The helper prints
the latest 100 lines per container with timestamps and no color. By default it
shows this Compose project's services.

To see the last 20 lines for `api`, run `./scripts/logs.sh --tail 20 api`.
For a recent incident, run `./scripts/logs.sh --since 15m --tail 20 api`.
The excerpt is limited to 20 lines per container from the last 15 minutes.
You can also pass an RFC 3339 timestamp such as `2026-12-08T09:30:00Z`.
Place both options before service names. `--tail` accepts 1 to 1000 lines.

The helper resolves its own checkout and reads logs once. Docker must already
be available. Review excerpts for sensitive information before attaching them
to bug reports.

## Validate Compose configuration

Run `./scripts/check-compose-helpers.sh` to check the arguments passed to
Compose by the config, status, and log helpers. It uses a Docker stub and runs
without Docker installed. CI runs it before the build steps.

Run `./scripts/check-compose.sh` to validate this checkout's Compose configuration
with all profiles enabled. It uses your local Compose settings, returns the
validation result and keeps the rendered configuration out of the terminal.
The check runs without starting containers. For runtime changes, also use the
applicable build or application checks above.

Run `./scripts/check-compose.sh --services` to list service names from all profiles.
Use those names to select output with `./scripts/logs.sh`.

## Container log rotation

Compose configures Docker to rotate each container's JSON logs at 10 MB per
file and keep up to three files. The settings apply when a container is created.
If you need logs from an existing container, save the relevant excerpts before
recreating it. Use the log helper above to inspect retained output.
[Docker JSON log settings](https://docs.docker.com/engine/logging/drivers/json-file/)
