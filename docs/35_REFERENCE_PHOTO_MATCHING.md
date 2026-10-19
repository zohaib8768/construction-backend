# Reference-photo patch matching — P09.2d

Status: bounded P09.2d complete locally, 2026-10-18. Full P09.2 unassisted photo-to-IFC recognition and independent real-site evaluation remain incomplete.

This bounded local computer-vision workflow transfers reviewed native IFC point references from a reference photo to a different target photo. It compares actual grayscale image patches near a supplied target camera's projections. It requires an existing human-verified registration, the same immutable IFC model version, similar views/scales and a close camera estimate. It does not discover IFC identity from an arbitrary first photo. A strong patch correlation can still be the wrong physical point.

## Workflow

1. Retain a source photo, native IFC version and labelled observed pixels through the existing [registration workflow](28_SITE_REGISTRATION_RUNBOOK.md). A reviewer explicitly verifies the saved registration; this remains a human statement about the retained scope, not independent accuracy evidence.
2. Select a different target observation and the same IFC version. In the registration form choose **Verified reference registration**. Eligible choices come from the current registration-history page, plus its explicitly selected record; use history pagination to find older references.
3. **Copy reference labels** explicitly replaces the form's point rows with the source labels/native vertex identities and blank target pixels. It clears coordinate confirmation; a previously fitted camera is invalidated. Supply or review the target camera and confirm canonical preview coordinates. Alternatively, enter a subset of reference vertices manually; the API supports 1–24, while the existing save form supports 4–24.
4. **Preview reference photo matches** computes transient matches without copying any pixel, fitting a camera, saving a record or changing review state. Inspect the private reference/target previews, proposed overlay and diagnostics. Correlation and peak gap describe local similarity, never confidence, visibility or IFC identity. Explicit failure statuses require manual input.
5. **Use proposed pixel for LABEL** fills that row only, clears all transient previews and fitted-camera status, retains the camera for manual review and requires renewed coordinate confirmation. A provenance note includes the matching engine, immutable reference registration ID/hash and latest checked review ID/hash, explicitly verified at preview time. The note is part of the existing editable calibration source text; no structured match ledger or persisted score is added. Source text is never silently truncated; overlong text needs explicit editing.
6. Review/complete every target point and camera, then explicitly save through the existing immutable registration endpoint. The new registration starts with `needs_review`; any human verification is a separate action. No source registration/photo/model, estimate or schedule is modified. A changed reference-review checkpoint hides prior use actions when refreshed props arrive; edits/source changes abort requests and prevent late preview restoration.

## Pinned method and support rules

Engine `sitetwin-patch-match/2.0.0` uses existing NumPy/Pillow, without a new dependency, model download, provider call or database migration. Source/target inputs are verified, opaque canonical previews, each bounded to 4096 pixels per side, 12 million pixels and the existing 32 MiB canonical-byte limit. Transparent previews return an explicit error. Source originals, canonical previews and IFC source/mesh hashes are checked again; native world points are always server-resolved.

The source template is a 15 × 15 grayscale patch centred on the reviewed observed pixel, sampled bilinearly at its exact subpixel coordinate for nine fixed reference-sampling transforms: scales 0.8, 1, 1.25 crossed with angles −15°, 0°, 15°. The scale/angle map target patch offsets into reference coordinates; they are not fitted camera/physical object parameters. Source borders without full support for every transform are unavailable; low-texture transforms are excluded. Values are normalized to 0–1 and mean-centred. Both source and target patch standard deviations must be at least 0.02.

The target search evaluates every integer pixel centre within 12 px of the projected native IFC point, using 15 × 15 target patches. The entire search and patch support must fit in the target image. The score is the dot product of the mean-centred patches divided by the product of their Euclidean norms, clipped to −1…1. This is zero-mean normalized cross-correlation, as described by the [official template-matching formula](https://docs.opencv.org/4.13.0/de/da9/tutorial_template_matching.html). No OpenCV package is installed or called.

At each target centre the best score across supported transforms competes against other spatial centres. Multiple transforms at the same centre are not separate alternatives. Transform ties retain scale/angle order, and spatial ties retain row/column order. The selected reference sampling scale/angle are returned and shown in the UI. Its alternative is the maximum among supported centres at least 3 px from that winner. A proposal requires correlation ≥0.85, peak gap ≥0.05, an available alternative, and distance <11 px from the camera projection. Winners near the search boundary abstain because the true maximum might lie beyond it. Proposals for different IFC references within 3 px of each other all become conflicts. No arbitrary winner resolves identity competition.

These fixed numbers define development support, not independently calibrated acceptance or accuracy thresholds. Search is camera-guided and bounded; only the nine declared scale/rotation samples are searched; there is no general perspective search, occlusion/visibility inference, semantic descriptor, robust geometric fitting, automatic progress, approval or engineering claim. Large view/lighting/material changes, repeated textures, wrongly reviewed source pixels and inaccurate cameras can fail or produce plausible incorrect proposals. Manual inspection remains essential.

Statuses are `proposed`, `weak_match`, `ambiguous`, `conflict`, `search_boundary`, `reference_border_unsupported`, `reference_low_texture`, `target_low_texture`, `border_unsupported`, `behind_camera` and `outside_image`. Only `proposed` exposes a usable observed pixel; abstentions retain null observed pixels and any available best/alternative diagnostics.

## API and module boundaries

`POST /api/v1/projects/{project_id}/site-registrations/match-pixels/` accepts the existing corner-reference camera/source input plus `reference_registration_id`. It rejects client world coordinates, observed pixels, scores and algorithm parameters. Current project write permission, authenticated session and trusted Origin/CSRF are required. Reference registration and complete review chain must be scoped, intact and currently effectively verified. A missing/rejected reference, changed native evidence, wrong IFC version, missing reviewed vertex or duplicate source/preview bytes fails explicitly. Reference and target demo classifications remain separately visible.

The response pins engine/parameters, target calibration/provenance, reference registration/hash, latest checked review/hash, source observation/provenance and per-reference diagnostics. `persisted:false` and `review_status:needs_review` are constant. Analysis is synchronous and bounded to one request per API process while it runs; it is not a distributed concurrency limit. Only small search crops become floating-point template tensors, with at most 625 integer candidates per point and 24 points. No background thread or task survives cancellation.

Backend owns `app/sitetwin/match_engine.py`, `match_schemas.py`, `match_service.py` and routing; frontend owns `components/site-match-preview.tsx`, registration form/page/types and UI/browser tests. Both independent repositories carry the additive pinned OpenAPI contract. Existing persistence/calculation/provider boundaries are unchanged.

## Verification

The results below are historical engine-v1 verification. Current engine-v2 checks and generated-data limitations are in the 2026-10-19 verification record, `docs/37_TEXTURED_IFC_MATCHING.md`.

Checks began on 2026-10-15; production/browser verification resumed on 2026-10-18 after the interrupted session. Completed checks from both parts of the session are recorded below.

| Check | Result |
| --- | --- |
| Complete backend `./scripts/check.sh` | 827 tests passed in 240.99s; 124 standalone tooling tests passed |
| Backend style and formatting | Passed; 143 application/migration/test/seed files and nine tooling files |
| Database and native pipeline | Upgrade → base → head, schema drift, PostgreSQL/Redis, IfcOpenShell 0.9.0 and Celery ping passed |
| Frontend `./scripts/check.sh` | ESLint/TypeScript passed; 172 tests across 13 files passed in 22.46s |
| Production frontend Docker build | Passed; reconfirmed from cache on 2026-10-18 |
| Release gates | Eight-service Compose configuration and six backend HTTP checks passed before interruption; ten frontend/backend HTTP checks passed on 2026-10-18, with zero gate mutations |
| Contract compatibility | Both pinned copies byte-identical; every prior path/schema unchanged; matching endpoint/schemas additive |
| Browser acceptance | 21 passed, one optional live-AI case skipped, 2.6 minutes; no retries or assertion changes |

The first complete backend run passed 826 tests and failed one newly added isolation test because its `outside@example.test` email was rejected by existing validation. Correcting that fixture to `outside@example.com` produced the complete 827-pass rerun above; no production behavior or assertion was weakened. Existing duplicate React-key warnings in unrelated revision component fixtures remain nonfatal.

Synthetic shifted/brightness-adjusted random texture canvases test image correspondence and full workflow, without depicting a physical IFC scene or establishing real-site accuracy. The browser creates its original PNG pair deterministically at runtime; no new large image fixture, dependency or hosted dataset is downloaded. The existing licensed IFC geometry/camera fixture retains its original attribution.


Backend verification used the existing locked image environment with a temporary inline Compose build that copied the current checkout, avoiding another Debian/dependency download. It does not establish a fresh canonical backend dependency rebuild. The canonical frontend production build passed. AI was disabled for this verification; there was no provider call or new model/browser download, dependency or migration. Existing private `.env` files and persistent project volumes were preserved; task data uses separate temporary PostgreSQL, media and Redis volumes. Services use bounded resources and tests run sequentially. Hosted GitHub Actions remain unverified as described in [post-split regression](34_POST_SPLIT_REGRESSION.md); no account or remote was changed, and no new changes were committed or pushed.

The browser setup uses the unmodified repository E2E files/fixtures copied into a temporary directory, pinned Playwright 1.64.0 and the already-installed host Chromium 153.0.8010.12 (revision 1243). A temporary config selects that executable and retains the repository's assertions, timeouts, one-worker setting and software WebGL flags. This does not verify Playwright's default Chromium revision 1248 or its Linux browser image. The optional live-Ollama case is intentionally excluded; earlier provider results retain their documented meaning.

The full browser suite exercised accounts/projects, organization isolation, viewer write denial, concepts, BOQ/schedule/scenario/report history, real Celery IFC import/viewing, revisions, private photo evidence, supplied-camera registration, pose/corner previews and the new reference-photo matcher. The new case verified all seven known synthetic (+4, −3) pixel displacements with a +20 brightness offset, native IFC/source/review hashes, zero implicit pixel copying or persistence, explicit one-row use, renewed confirmation, unchanged source registration and target `needs_review` status after manual save. The 390 px viewport had no document overflow; the actual match-preview screenshot was visually inspected. Synthetic correspondence remains development evidence only.

## Remaining scope

Full P09.2 remains partial. First-photo semantic IFC identification, large viewpoint/scale/rotation changes, visibility/occlusion inference, independent permissioned real-site calibration/label holdouts and measured real-world acceptance thresholds are not implemented or established by these tests. The next registration milestone needs those independent evaluation inputs. P09.3 predictive research and P09.4 advanced IFC editing remain unstarted.

To start the application normally, run `docker compose up --build -d --wait` in the backend repository, then the same command in the frontend repository. Each repository retains its own Compose/Dockerfile/docs; neither runtime requires the sibling source checkout.

## Cleanup

All Construction AI verification containers and networks were stopped/removed. The three isolated test-data volumes and two test/check images were removed; the original 34 volumes and unrelated containers were preserved. No new build-cache record was created on resumption, and all 80 pre-resumption cache records were retained. Verified API/worker/migration/frontend runtime images remain available. Temporary browser copies, extracted runner packages, screenshots, reports and helper logs were removed after recording these results. Private configuration, original PostgreSQL/media/Redis/Ollama data, installed browsers and Git history remain unchanged. The implementation and documentation changes remain local and uncommitted.

## Next evaluation tooling

The [offline matcher evaluator](36_PHOTO_MATCH_EVALUATION.md), added 2026-10-19, runs the pinned engine over actual preview pairs with withheld target labels and explicit matchability. It reports wrong proposals and abstentions as well as error, with project-level split checks and a small development-only synthetic example. It adds evaluation capability, not first-photo recognition or established real-site accuracy.
