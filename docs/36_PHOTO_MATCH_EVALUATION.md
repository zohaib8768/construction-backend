# Offline reference-photo matcher evaluation

Status: offline evaluation tooling complete locally, 2026-10-19. Full P09.2 remains incomplete. This tool measures the existing pinned matcher against supplied target labels; it adds no recognition capability and establishes no real-site accuracy.

The [earlier registration evaluator](30_REGISTRATION_EVALUATION.md) checks saved camera projections. This evaluator instead reads actual reference/target preview bytes, calls the current pinned matcher (`sitetwin-patch-match/2.0.0` after the textured-view update), and scores its proposals and abstentions. Target labels never enter the matcher or any camera fit. It uses the existing locked NumPy/Pillow/Pydantic environment, with no provider, training, model download, new dependency, API, UI or database change.

## Prepare private inputs

1. Export a currently human-verified source registration using the existing authorized registration-detail endpoint. Download its exact canonical PNG preview and the target observation's canonical PNG preview through their authorized preview endpoints. Keep these in a private local directory. Do not use original EXIF-oriented images or browser-scaled screenshots as canonical coordinates.
2. Supply target rectified-pinhole calibration through the existing camera schema. Do not fit or tune it using the withheld target labels. A fitted camera may use separate labelled points, declared in `calibration_labels`; those points are excluded from matcher evaluation.
3. Independently label each selected native reference in the target as `visible` with a target pixel, or `unmatchable` with a null pixel. The latter means the annotator expects no usable correspondence, for example because of occlusion; the tool does not infer visibility. Document the labelling/calibration methods, permissions and any annotation uncertainty in `label_provenance`.
4. Assign all views, crops, visits and IFC revisions of one physical site to the same `project_group`, entirely in `development` or `evaluation`. Freeze the matcher and scoring tolerance before inspecting evaluation results. A shared reference within one group/split is permitted; repeat target bytes are rejected. Do not count related synthetic scenes as independent real projects.

The complete runnable example is [`synthetic-matches.json`](../fixtures/site-matches/synthetic-matches.json). It deliberately contains invented reference/review records and texture images, all classified synthetic. For real inputs replace the complete source export and both images, update their exact SHA256 values/classifications, supply actual calibration and independent labels, and retain the private manifest outside Git. This does not authenticate a human review or establish permission by itself.

The strict manifest contract is:

| Field | Requirement |
| --- | --- |
| `schema_version` | `site-match-evaluation/1.0.0` |
| `dataset_kind` | `synthetic` or `real`; all model/photo/preview demo flags must agree |
| `permission` | `evaluation_allowed: true` and nonempty permission/source `reference` |
| `correctness_tolerance_px` | Explicit finite number, greater than zero and at most 1000, chosen before evaluation; a scoring rule, not a production acceptance gate |
| `cases` | 1–100 cases, each with 1–24 evaluation points |

Each case requires `case_id`, `project_group` (1–80 ASCII letters/digits/underscore/hyphen), `split`, complete `reference_registration`, `reference_preview`, `target_preview`, `target_calibration`, `calibration_labels`, `evaluation_points`, `label_provenance`, and `confirm_target_labels_withheld: true`.

Each preview descriptor has `filename` (flat local filename only), exact `sha256`, and explicit boolean `is_demo_data`. The reference checksum/dimensions must match the exported provenance; target/reference preview bytes must differ. Each evaluation point has `reference_label`, `matchability` (`visible` or `unmatchable`) and `target_pixel` (two finite preview coordinates for visible points, null otherwise). Calibration/evaluation labels must be unique, disjoint and together cover the source registration's labels. Source references must have distinct world positions, consistent hashes/projections, supported source projections and declared verified review status with a review ID.

The evaluator checks exact shared source IFC/original-photo/preview hashes and exported project identity against declared groups and splits. Re-encoded photos, crops, different IFC revisions and undeclared related sites can evade these checks. Grouping and withholding remain operator responsibilities. It reads no original photo, IFC file, native mesh, database or review ledger, and cannot authenticate exported actors, review chains, coordinates, consent or physical correspondence. A self-consistent hash is not an authenticity signature. Neither local evaluation permission nor a verified application record grants training or hosted processing permission.

## Run without servers

From the backend repository, reuse the existing API image:

```sh
docker run --rm --network none --cpus 1 --memory 512m --pids-limit 64 \
  --read-only --tmpfs /tmp:rw,nosuid,size=64m \
  -e PYTHONPATH=/app \
  -v "$PWD/app:/app/app:ro" \
  -v "$PWD/scripts:/checks:ro" \
  -v "$PWD/fixtures/site-matches:/dataset:ro" \
  construction-ai-api:latest \
  python /checks/evaluate-site-matches.py /dataset/synthetic-matches.json \
  --assets /dataset
```

There is no `.env`, secret, network, Docker socket or persistent data mount. For private evaluation, replace only `/dataset` with a read-only mount of the private manifest/preview directory. For a retained report, mount a separate writable output directory, use `--user "$(id -u):$(id -g)"`, and append `--output /output/new-report.json`. Files are created exclusively with mode `0600`; existing files and symlinks are never overwritten. Reports omit filenames/paths, actor identity, free-text permission/provenance, raw camera/world/pixel coordinates and source point labels. Case/group identifiers and evidence hashes can still be confidential; the report is not anonymous.

The JSON input is at most 8 MiB; duplicate keys, unknown fields and nonfinite numbers are rejected. Previews must be regular non-symlink PNGs, opaque L/RGB/RGBA, one frame, at most 32 MiB each, 4096 pixels per side and 12 million pixels. Flat filenames are opened relative to a held directory descriptor with no symlink following; the selected asset directory itself cannot be a symlink. Each run reads at most 128 MiB of encoded image bytes, counting repeated references again. Images are decoded one pair at a time. Errors do not echo input, filenames or project notes. Exit codes: 0 completed diagnostics, 2 invalid/unavailable input, 3 unavailable/existing output. Exit 0 means neither acceptable matching nor verified real-world accuracy.

## Read the metrics

Only withheld evaluation points contribute. A proposal for a visible point is correct when its Euclidean pixel error is within the explicit scoring tolerance. A proposal for an unmatchable reference is always incorrect. Abstentions remain counted, including weak/ambiguous/conflict/border/behind-camera/outside-image results; a best-but-unusable pixel is never scored as a proposal.

Reports retain per-point index, declared matchability, engine status, nullable error and correctness, plus pooled per-case and per-split metrics:

- Proposal precision: correct proposals / all proposals, null when none were proposed.
- Visible-match recall: correct proposals / all visible labels, null when none were visible.
- Counts: visible/unmatchable, proposed/abstained, correct/incorrect proposals, proposals for unmatchable labels, correct rejections and every engine status.
- Proposed-visible RMSE/maximum: conditional on a usable proposal for a visible label; null with no such proposals. These values can look good while recall is poor.
- All-visible RMSE: available only when every visible label has a usable proposal, otherwise null. Wrong visible proposals still contribute their actual errors.

Split errors pool squared error per point, rather than averaging case RMSEs. An empty split has zero counts and null ratios/errors. The report pins engine/parameters, scoring tolerance, manifest hash, source hashes and reproducible report hash; it always leaves real-world accuracy and independent permission/label/review/native-source verification false. No threshold is calibrated, automatic review created or cost/schedule/geometry changed.

## Historical engine-v1 verification — 2026-10-19

The final complete standalone tooling suite passed **201 tests in 20.19 seconds**, including **77 new evaluator tests**. This includes existing backup/release/seed/evaluation/native fixture-generation regressions. Ruff lint passed for release tooling; the two new files also passed the backend's stricter configured rules. All 11 tooling Python files passed formatting. Shell syntax (`sh -n scripts/check.sh`) and whitespace checks (`git diff --check`) passed.

The new cases cover actual translated/brightness-adjusted PNG correspondence, a textureless unmatchable region, deliberately wrong visible labels, false proposals on declared unmatchable points, full-coverage missingness, inclusive scoring tolerance, point-weighted errors, independent evaluation groups, permitted shared references and excluded calibration points. Rotation/scale/unrelated-image stress cases produce weak-match abstentions and null all-visible RMSE. Tests also cover changed immutable records, hashes/projections/reviews, classification and grouping aliases, withheld labels not entering the matcher, unsafe paths/files/byte budgets, private exclusive reports and byte-identical fixture regeneration. These are synthetic algorithm/input-boundary checks, not site benchmarks.

The documented CLI completed with development results **3 correct proposals / 1 correct rejection**, zero proposed-visible pixel error, an empty evaluation split and `real_world_accuracy_established: false`. Its report hash was `0bfb4f55f71bd1a214700c2851915f6d39605eb27cbc9a2d03c2c5b6032f5d28`.

The complete test invocation was:

```sh
docker run --rm --network none --cpus 1 --memory 512m --pids-limit 64 \
  --read-only --tmpfs /tmp:rw,exec,nosuid,size=128m \
  --user "$(id -u):$(id -g)" -e PYTHONPATH=/app -e AI_ENABLED=false \
  -v "$PWD/app:/app/app:ro" -v "$PWD/scripts:/checks:ro" \
  -v "$PWD/fixtures:/fixtures:ro" construction-ai-api:latest \
  pytest -q -p no:cacheprovider /checks/tests
```

An initial complete-suite attempt used a non-executable temporary filesystem: 179 tests passed and 19 existing shell-wrapper tests failed when executing their fake Docker CLI. Changing only the temporary mount to `exec` produced 198 passing tests; the final independent-group/tolerance/immutable-record additions produced the 201-pass result above. A strict Ruff invocation initially mounted the project configuration under a generic TOML filename, which Ruff interpreted as its own configuration format; correcting the filename and the new file's import order passed. No assertion was weakened or application behavior changed for these harness corrections.

All checks reused the existing image with read-only current application/tool/fixture mounts, one CPU, 512 MiB and no network, `.env`, provider call, model/image download, Docker socket or persistent data volume. Every one-shot container was automatically removed; no Construction service remains running. Existing unrelated services, private configuration, runtime images, project volumes and prior uncommitted work were preserved. Retained example files total about 25 KiB including their README; no build cache or host test artifacts were added. Changes remain local and uncommitted.

Changed files in this slice: new `scripts/evaluate-site-matches.py`, `scripts/tests/test_site_match_evaluation.py`, the four files under `fixtures/site-matches/`, this document; updated `scripts/check.sh`, `README.md`, `codex/START_HERE.md`, `docs/11_ADRS_AND_OPEN_QUESTIONS.md`, `docs/30_REGISTRATION_EVALUATION.md`, `docs/35_REFERENCE_PHOTO_MATCHING.md` and `planning/IMPLEMENTATION_BACKLOG.md`. No application module, API contract, dependency, migration or frontend file changed in this slice.

Runtime/API/database/security/migration services, frontend/browser, canonical rebuilds, full `scripts/check.sh` and hosted CI were not rerun for this offline tooling change. Their earlier results and limits remain in the preceding verification records. Full P09.2 still requires independent permissioned real-site data, semantic correspondence/visibility work and measured acceptance criteria. P09.3/P09.4 remain unstarted.

Normal application startup, only when needed: `docker compose up --build -d --wait` in the backend repository, then the same command in the separate frontend repository. Neither is needed for the offline evaluator.

## Engine-v2 follow-up

The generated-texture/scale-rotation slice changes the runtime matcher and diagnostics contract; see [current verification](37_TEXTURED_IFC_MATCHING.md). The earlier no-runtime-change statement and report hash above describe only the original evaluator slice. The current CLI report hash is `70a8d995c94dcac6771fec0a0a826ae335f465777325468cf9f8903a15b6e6d3`; its synthetic example still has three correct proposals and one correct rejection, with no real-world accuracy established.
