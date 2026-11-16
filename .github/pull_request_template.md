## Change

<!-- Describe the concrete problem and resulting behavior. Include a before/after
example when it helps; link the relevant issue or feature document. -->

## Verification

<!-- Execute checks appropriate to the change, following CONTRIBUTING.md.
Replace this guidance with exact commands, results, failures/skips and checks
left unexecuted. Historical results do not establish a fresh pass. -->

For backend behavior, choose applicable checks from `./scripts/check.sh` and record
any narrower commands used. The full script builds images and starts services;
record migrations/drift, PostgreSQL/Redis, worker/native IFC and contract coverage
when relevant. Frontend checks belong to their own repository.

## Compatibility and follow-up

Describe Alembic revisions, API contract coordination, configuration changes and
rollback steps when applicable. For agent changes, explain tool evidence and
confirmation behavior. Distinguish scripted-provider tests from genuine model
results, and retain deterministic calculation provenance.
