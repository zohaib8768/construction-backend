# Contributing to the backend

Start with [AGENTS.md](AGENTS.md), the [README](README.md) and the
[repository boundary](docs/33_REPOSITORY_LAYOUT.md). Work from this checkout;
backend builds and checks use files owned by this repository.

## Choose the relevant verification

| Change | Check | Runtime needed |
| --- | --- | --- |
| Documentation or Git configuration | `git diff --check` and verify relative links | None |
| Backend behavior, migrations, workers or native IFC handling | `./scripts/check.sh` | Docker; starts the backend and runs isolated test-database checks |
| Compose configuration | `docker compose config --quiet`, followed by the backend gate for runtime changes | Valid local configuration; configuration parsing starts no services |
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

Run `./scripts/logs.sh --help` (or `-h`) to see usage and defaults without
Docker. Help flags must be used alone; normal arguments are service names.

The [log helper](scripts/logs.sh) prints the latest 100 lines per container with
timestamps and no color. With no service arguments it shows this Compose
project's services.
Pass service names to narrow the output, for example `./scripts/logs.sh api`.
The helper resolves its own checkout, accepts service names only and never follows
logs or starts containers. Docker must already be available; the helper does not
redact log contents, so review excerpts before attaching them to bug reports.
