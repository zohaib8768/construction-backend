# Offline registration evaluation preparation

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

This P09.2 preparation step evaluates supplied-camera pixel diagnostics over exported saved registrations. It does not add a visual model, fit a camera, or complete P09.2. No permissioned real photo/IFC evaluation dataset has been supplied. All executed numerical checks below use original, explicitly synthetic fixtures.

A [matching synthetic image/IFC pair](../fixtures/site-registrations/rendered-column/README.md) is now available for explicit demo upload and source-bound workflow testing. Its calibrated render and native-vertex labels are a separate dataset from the invented saved-record arithmetic fixture below. It belongs to one development group and supplies no held-out real project.

## Collect inputs

1. Use the existing authenticated **Open site registrations** workflow to retain a photo, IFC version, supplied camera and labelled correspondences. Use rectified preview coordinates and the source requirements in the [registration runbook](28_SITE_REGISTRATION_RUNBOOK.md).
2. Reserve at least four labelled points that were not used to determine or tune the camera. Retain the independent labelling method, calibration method and permission reference. A checkbox cannot establish independence; a human must inspect the collection process. If all available labels influenced the camera, collect new withheld labels before evaluation.
3. Obtain the normal JSON response from `GET /api/v1/projects/{project_id}/site-registrations/{registration_id}/` in your authenticated local session. Preserve the complete object as the `registration` value below. This existing endpoint checks current project access and saved provenance; no new export endpoint or authentication method is introduced. Never put session cookies or `.env` credentials in a manifest.
4. Build a private local JSON manifest. Use opaque case/group identifiers. Treat every view, crop, revision and visit of the same physical project as one group, even if it was imported into multiple application projects. Keep an entire group in either `development` or `evaluation`. The tool can catch exact identifiers/hashes but cannot discover undeclared related scenes or near-duplicates.

The manifest has these required fields; extra fields are rejected:

| Field | Value |
| --- | --- |
| `schema_version` | `site-registration-evaluation/1.0.0` |
| `dataset_kind` | `real` or `synthetic`; both source demo flags must match |
| `permission.evaluation_allowed` | Explicit boolean `true` |
| `permission.reference` | Nonempty permission/source reference, up to 1,000 characters |
| `cases` | 1–100 case objects |

Each case requires `case_id` and `project_group` (1–80 ASCII letters, digits, hyphen or underscore), `split` (`development` or `evaluation`), the complete `registration` JSON object, `calibration_labels`, `evaluation_labels`, `label_provenance` (1–2,000 characters), and `confirm_evaluation_labels_withheld: true`. Lists use the exact saved point labels. They must be unique, disjoint and cover all saved points, with at least four evaluation labels. `calibration_labels` may be empty when none of the saved references were used to obtain the externally supplied camera; describe that method explicitly. All reference points must be spatially distinct, even when duplicated mesh corners have different vertex indexes.

Keep real manifests outside the repository, with restricted file permissions. They contain saved actor identities, project identifiers, camera parameters and world/pixel coordinates. The report omits actor identities, free-text permission/calibration/label notes and raw coordinates; it retains case/group identifiers, registration UUIDs, source hashes and numerical diagnostics. These identifiers can still be confidential. Permission for local evaluation does not grant training or external processing permission. This tool performs neither.

## Run without servers

From the repository root, using the existing API image built during normal setup:

```sh
docker run --rm --network none --cpus 1 --memory 512m \
  -e PYTHONPATH=/app \
  -v "$PWD/scripts:/checks:ro" \
  -v "$PWD/fixtures:/fixtures:ro" \
  construction-ai-api:latest \
  python /checks/evaluate-site-registrations.py \
  /fixtures/site-registrations/synthetic-evaluation.json
```

This prints a credential-free report for the synthetic fixture. It has no environment file, key, database/media mount, network access, model download or service dependency. To evaluate private data, replace the fixture mount with a read-only mount of your manifest directory and use that mounted file as the argument. For a private saved report, mount a separate writable directory, run with `--user "$(id -u):$(id -g)"`, and append `--output /output/new-report.json`. The output must not already exist; new report files use mode `0600`. The input must be a regular, non-symlink JSON file of at most 8 MiB. Duplicate JSON keys, nonfinite numbers, unknown fields and malformed documents reject with a generic error that does not echo input contents. Exit codes are 0 for completed diagnostics, 2 for invalid/unavailable input, and 3 for unavailable output. Exit 0 and `status: evaluated` do not mean acceptable accuracy.

## Interpret the report

The tool validates the public saved-registration schema, its pinned engine and canonical content hash, then recomputes every frozen projection with the existing pure engine. It rejects mismatched diagnostics. A hash establishes self-consistency, not authenticity; this offline tool does not reauthorize the exporter, authenticate the hash, read source photos/IFC bytes, verify consent, or establish correct physical correspondence. All of those limitations remain explicit in the report.

The tool rejects repeated case/registration/original-photo evidence, a project group crossing splits, one saved project assigned to multiple groups, and the same IFC source crossing splits. Re-encoded/cropped photos and different IFC revisions can evade exact-hash checks, so operator grouping remains essential. Synthetic and real source flags cannot be mixed or relabelled by the manifest alone.

Only declared withheld evaluation points contribute to each case's metrics. Per-split RMSE pools squared pixel errors across points, rather than averaging case RMSEs. The maximum is the largest evaluation-point residual. An empty split has zero points and null metrics. A split with any behind-camera or outside-image evaluation point has null RMSE/maximum, with explicit projected/unsupported counts; unsupported observations are never silently dropped. Calibration-point diagnostics are checked for consistency but excluded from those evaluation metrics.

Canonical manifest and report hashes make repeated diagnostics reproducible. The report always declares independently verified permission, label independence, source asset bytes and real-world accuracy as false. Zero residuals cannot verify visibility, label quality, pose quality or construction progress. No acceptance threshold, automatic review decision, model mutation or cost/schedule effect is introduced. Later genuine vision/pose evaluation must define its targets and independent reference process separately.

## Executed verification — 2026-10-15

The existing API image, read-only application/fixture mounts and a temporary script mount ran offline with one CPU and 512 MiB, no secrets and no servers. Ruff lint and format checks passed. The complete standalone script suite passed **87 tests in 16.48 seconds**, including 41 new parameterized cases covering fixed analytic errors, pooled weighting, exact hashes/projection, invalid partitions, duplicate/spatial/split leakage, classification, unsupported/null results, privacy, deterministic output, bounded/unsafe input and exclusive private reports.

The CLI entry point also completed against the retained runtime image, producing evaluation RMSE 3.5355339059327378 px, maximum 5.0 px and `real_world_accuracy_established: false`. Shell syntax (`sh -n scripts/check.sh`) and whitespace checks (`git diff --check`) passed.

The original CC0-1.0 synthetic fixture invents every record, UUID, vertex index, camera, coordinate and marker hash. It has no source photo/IFC files. Its development evaluation residuals are zero; its evaluation case has residuals 0, 0, 5, 5 px from explicit (3,4) offsets, giving RMSE `sqrt(12.5)` px and maximum 5 px. This is independently specified arithmetic, not measured registration accuracy. The existing `analytic-column.json` and attributed IFC fixtures remain unchanged.

The first check attempt could not initialize Ruff's cache on the read-only application mount; rerunning with a container-local cache and the workspace owner's UID passed. No dependency, API contract, runtime application, frontend or database schema changed. Backend integration/migrations, frontend and browser suites were not rerun for this offline tooling step; their preceding evidence remains in the phase/provider verification documents. The release script now includes the evaluator's lint and tests, with fixtures mounted and hosted AI disabled for script tests. Full `scripts/check.sh` and hosted CI were not executed for this step.

All one-shot verification containers were automatically removed. No application services were started, images built/downloaded or host build caches created. No hosted inference was requested. The existing private `.env`, runtime images, persistent volumes and unrelated applications were left intact.

Changed files: `scripts/evaluate-site-registrations.py`, `scripts/tests/test_site_registration_evaluation.py`, `scripts/check.sh`, `fixtures/site-registrations/synthetic-evaluation.json`, its fixture README, the repository README, this runbook, the registration runbook, ADR-070 and the implementation backlog. Runtime application modules and existing fixtures were unchanged.

## Evaluating actual image matches

For the pinned reference-photo matcher, use the separate [photo match evaluator](36_PHOTO_MATCH_EVALUATION.md). It reads preview bytes and reports withheld-label proposal precision, visible recall, abstention counts and conditional error. This original tool remains a saved-camera projection diagnostic; neither tool establishes independent real-site accuracy by itself.
