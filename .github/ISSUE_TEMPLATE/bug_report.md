---
name: "Bug report"
about: "Report a reproducible Construction AI backend problem"
title: "bug: "
---

## Problem

<!-- Briefly describe the task you were trying to complete and what went wrong. -->

## Reproduction

1. Start from this page, API call or saved synthetic state:
2. Perform these actions with the smallest reproducible input:
3. Observe the issue:

## Expected and actual behavior

- Expected:
- Actual:
- Does it happen consistently, intermittently or only on a first attempt?

## Environment

- Backend commit, and frontend commit if the problem begins in the browser:
- OS and Docker/Compose versions:
- Affected API route, worker job or concept/IFC workflow:
- For agent issues: enabled/provider/model settings without keys, and whether
  evidence came from a scripted provider or a genuine model:

## Diagnostics and checks already tried

Include the HTTP status, job state and a small redacted error excerpt. Use a
labelled synthetic fixture or describe the smallest permissioned input that
reproduces the issue. Keep project files, photos, tokens and `.env` contents out
of the report. Read `docs/14_P00_OPERATIONS.md` for local diagnostics; do not
remove volumes or overwrite a baseline to troubleshoot.

### Local Compose diagnostics

For a Compose issue, run these from the affected checkout and report the
validation result and any relevant, redacted log lines.

```sh
./scripts/check-compose.sh
./scripts/logs.sh --tail 20 api
```

Use `./scripts/check-compose.sh --services` to find a different service name.
The config check also works with the Docker daemon stopped. Log capture needs
Docker and an existing container for the selected service.

<!-- List the checks actually performed and their results. Mark anything not
checked explicitly; reporting a bug does not require running the full suite. -->
