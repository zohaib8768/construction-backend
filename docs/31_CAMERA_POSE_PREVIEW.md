# Camera-pose preview — P09.2b

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

This slice estimates world-to-camera rotation and translation from supplied rectified-preview intrinsics and six to24 manually matched native IFC vertices. It adds a deterministic numerical tool to the existing SiteTwin workflow. Full P09.2 automatic visual correspondence and independent real-site evaluation remain incomplete.

## Use the workflow

1. Upload an authorized rectified photo and IFC through the existing workflows. For development, explicitly classify the [matching licensed synthetic pair](../fixtures/site-registrations/rendered-column/README.md) as demo data; its image is a render, not a site photo.
2. Select both sources in **Open site registrations**. Supply focal lengths, principal point and intrinsics source/limitations in the canonical, orientation-applied preview frame. The original calibration/source rules in the [registration runbook](28_SITE_REGISTRATION_RUNBOOK.md) still apply. Use at most1700 source characters when estimating.
3. Enter six to24 distinct, well-distributed, non-coplanar native-vertex/pixel correspondences. Obtain vertex indexes from the selected immutable mesh catalogue. Pixels must be manually supplied in the canonical preview; the app detects no features or matches. The supplied rotation/translation fields can remain blank for estimation.
4. Confirm the coordinate convention and choose **Preview estimated camera pose**. Inspect the private overlay, all point residuals, candidate camera, exact source hashes, fit count and numerical diagnostics. Nothing is saved or applied. If numerical support fails, improve/recheck the correspondences or provide an independently calibrated camera through the existing four-to24-point manual workflow.
5. Choose **Use estimated camera** explicitly to copy the camera/source text into the form. Review it and renew coordinate confirmation, then explicitly **Project and save registration**. This separate action verifies source bytes again and creates an immutable projection needing human review. There is no automatic verification or model change.
6. Input changes invalidate a pending/returned preview, and late responses cannot restore it. After applying a candidate, changing intrinsics or point correspondences clears the copied camera and requires a new estimate or supplied camera. Saved corrections remain new immutable registrations.

The saved registration retains the accepted camera, all projection points, exact source provenance and engine-labelled free-text calibration source. The estimator's structured conditioning diagnostics are preview-only. The saved record certifies neither an optimizer run nor field accuracy; the existing registration engine/hash contract and human review scope remain unchanged.

## Numerical method and support

Engine `sitetwin-pose-dlt/1.0.0` uses the same world Z-up SI metres and camera right/down/forward convention as `sitetwin-registration/1.0.0`. Intrinsics are supplied, not estimated. The implementation uses NumPy2.5.4, already present through the pinned IFC dependency and now declared directly at that same version; no OpenCV or new numerical package is installed. API/worker images constrain OpenBLAS/OpenMP to one thread. The [NumPy SVD](https://numpy.org/doc/stable/reference/generated/numpy.linalg.svd.html) and [least-squares](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html) APIs were verified. The [OpenCV PnP documentation](https://docs.opencv.org/4.13.0/d5/d1f/calib3d_solvePnP.html) describes the common camera/frame convention and non-planar DLT initialization; this implementation does not call OpenCV's nonlinear solver.

World coordinates are centered and scaled to root-mean-square radius√3. Observed pixels are first converted to calibrated bearing coordinates, then centered/scaled to RMS radius√2. A bounded 2N×12 linear homogeneous system determines the camera by its smallest right singular vector. Image normalization is undone; camera sign is chosen for a proper rotation, then the 3×3 part is projected onto SO(3) by SVD. Entry roundoff a few ulps outside±1 is clipped. Translation is refitted from every bearing and the rotated centered metre coordinates, then shifted back to the world frame. The unchanged projection engine validates the candidate and computes all residuals. Any fit point behind the camera rejects the candidate; off-image projections retain explicit unsupported status/null aggregates and cannot be human-verified through the existing review rules.

Support gates are deterministic numerical restrictions, not calibrated quality/accuracy thresholds:

| Check | Supported bound |
|---|---|
| Fit points | 6–24; unique labels, element/vertex pairs, spatial world positions and observed pixels |
| Existing input bounds | Rectified canonical preview≤4096 per dimension and≤12MP; finite supported intrinsics/world coordinates; observed pixels in image |
| Centered world spread | Largest singular value>1e-9m; smallest/largest≥1e-3 |
| Centered bearing spread | Largest singular value>1e-12; smallest/largest≥1e-3 |
| DLT design rank | Second-smallest/largest singular value≥1e-8 |
| Separated camera direction | Second-smallest / max(smallest, machine-epsilon×largest)≥10 |
| Linear camera rotation part | Smallest/largest singular value≥1e-3 |
| Translation refit | Rank3 with explicit least-squares `rcond=1e-10` |
| Result | Finite proper rotation, bounded translation and every fit point at depth>1e-6m |

No random sampling, retries, outlier removal, weighting, nonlinear refinement, intrinsic calibration, distortion correction, planar fallback, visibility inference, uncertainty estimate or acceptance threshold is implemented. Tight point layouts and noisy/inconsistent labels can reject or produce a candidate with poor residuals. Reprojection errors are computed on **the points that fitted the camera** and must never be reported as independent accuracy. The tiny synthetic column and original analytic fixtures are development checks, not a representative dataset.

For the offline evaluation tool, every point used for this pose must be declared a calibration label. Only separately withheld points qualify as evaluation labels. The seven-point rendered bundle alone supplies no four-point withheld set after a six-point fit, and no independent project holdout. Do not relabel its fit residuals as evaluation results; the older known-camera evaluator examples retain their original meaning.

## Boundaries and operations

`sitetwin.pose_engine` contains the bounded numerical calculation; `pose_schemas` describes strict requests/responses; `pose_service` orchestrates authorization and the same verified native/photo evidence loader used by immutable registrations. The frontend explicitly previews/applies/saves through these contracts. Preview needs write permission, performs no persistence/audit/domain mutation, calls no LLM/provider and creates no task, external integration or service. Both source originals/previews and source/viewer hashes are checked; client world coordinates are rejected. Existing local PostgreSQL/media volumes and keys are preserved. No database schema change or migration is needed.

## Executed verification — 2026-10-15

| Check | Result |
|---|---|
| Related API suite | **180 passed** in128.56s: pose/projection engines, registration integration/security, observations and foundation |
| Final offline checks | **129 passed** in65.52s: all34 pose unit cases plus all95 standalone script cases |
| Frontend | **146 passed** in53.07s; full ESLint and TypeScript checks passed |
| Chromium | **2 passed** in1.6m: existing manual/review/role regression and new matching-pair pose flow |
| Production builds | API and web Docker builds passed; identical API image reused for worker/migrate |
| API style | Ruff lint/format passed across135 files |
| Dependencies | `uv lock --check --offline` resolved the same64 packages; no numerical package/version added |
| Database | Related suite exercised upgrade→base→head, schema drift check and populated registration rollback/source retention; no new migration |
| Runtime | Health, private anonymous responses, Origin protections and exact served OpenAPI gate passed;10 requests/0 writes |
| Contracts/Compose | Existing API paths/schemas unchanged; one path/four schemas added. Compose validation and whitespace checks passed |

The final pose case adds four original synthetic withheld points after the180-test related run. Thus181 distinct related backend tests passed across those runs; the34 final pose checks overlap33 earlier cases and must not be added again to180. The known rendered camera was recovered in genuine browser HTTP calls; the photographed scene is still synthetic, with no real-world or independent-project accuracy established. The screenshot was visually inspected; expanded diagnostics also passed the390px-wide overflow check.

Commands used the existing local API image with read-only fixtures/scripts and the source under test, a separate `_test` database, AI disabled/empty API key, and CPU/memory caps. Representative commands from repository root:

```sh
./scripts/init-test-db.sh
# In the resource-capped one-shot API container, DATABASE_URL ends in _test:
pytest -q -p no:cacheprovider tests/test_site_pose_engine.py tests/test_site_registration_engine.py tests/test_site_registrations.py tests/test_site_observations.py tests/test_foundation.py
# Network-free one-shot, PYTHONPATH=/app, /checks=scripts and /fixtures=fixtures:
pytest --noconftest -q -p no:cacheprovider tests/test_site_pose_engine.py /checks/tests
ruff check .
ruff format --check .
uv lock --check --offline
# Frontend-check container:
npm run lint && npm run typecheck && npm test
# Temporary browser container against actual local runtime:
npm run test:e2e -- site-registrations.spec.ts
# API container with scripts/contracts mounted read-only:
python /checks/check-release.py runtime
docker compose --profile test config --quiet
```

Two frontend typing errors in the new event handler/test were corrected before the final successful build/checks. An earlier superseded check container was stopped to save resources. Existing revision fixture duplicate-key console warnings were unchanged and non-failing. The configured host API port was occupied by unrelated work; the browser runtime used internal Docker networking without publishing host ports. No unrelated process was stopped.

The complete backend/release/browser suite and optional live-AI evaluations were **not** rerun for this bounded slice; the related checks above are the executed evidence. No OpenAI/Ollama request, model download or real-site evaluation occurred. The temporary Chromium/check images and this work's eligible selected build-cache records were pruned (2.364GB reported reclaimed) after verification; current runtime images and all PostgreSQL/media/Redis/Ollama volumes were retained. Project services were stopped after the browser/runtime checks.

To start the application deliberately later, retain the private `.env` and run `docker compose up --build -d --wait`. A currently occupied configured host port must be freed or explicitly configured to a free loopback port first. Normal startup still imports no fixture/demo data.
