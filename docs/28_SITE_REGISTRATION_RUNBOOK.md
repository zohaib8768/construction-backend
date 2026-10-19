# Supplied-camera photo / IFC registration

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

P09.2a implements deterministic projection and human review of supplied camera parameters. Full P09.2 first-photo IFC recognition and real-world registration evaluation remain pending. Executed supplied-camera checks belong in [verification](27_P09_REGISTRATION_VERIFICATION.md). P09.2b adds a separate [optional pose preview](31_CAMERA_POSE_PREVIEW.md) from known intrinsics and 6–24 manually matched non-coplanar points; the supplied-camera path below remains available.

## Prepare and register

1. Retain an authorized photo through **Open site observations** and an IFC4 version through **Open IFC models**. Declare demonstration inputs explicitly. The photo must already be rectified for this workflow. Source and sanitized preview remain private.
2. Obtain intrinsics and a world-to-camera pose externally, with traceable provenance. Use the saved preview's post-orientation dimensions and pixels. Stripping EXIF or correcting orientation does not remove lens distortion. Intrinsics for a resized, cropped or rotated image need the corresponding external adjustment; the app does not infer it.
3. Open **Open site registrations**, explicitly choose photo and IFC sources, and inspect an element's saved reference vertex catalogue. Indexes identify the exact saved mesh, not an IFC EXPRESS entity or a stable identifier across model revisions. Geometry may duplicate a spatial corner under different vertex indexes; choose useful, well-distributed references and review their meaning yourself.
4. Enter a name, positive focal lengths in pixels, in-image principal point, proper 3×3 rotation JSON, three-value translation JSON in metres and source/limitations. IFC engineering world is Z up; camera axes are right/down/forward. This is a world-to-camera translation, not the camera's world position. No map conversion or GIS reprojection is applied.
5. Enter 4–24 unique labelled saved element/vertex pairs and manually observed preview coordinates. Pixel origin is top-left; u increases right, v down. Explicitly confirm the calibrated rectified preview coordinates and save. No source model or photo is overwritten.
6. Inspect blue projected circles, orange supplied-point crosses and white residual lines, plus the accessible saved point table, source demo classifications and hashes. Large/off-image projections can be clipped in the overlay; the table retains their values. Source links remain scoped.
7. A reviewer, manager or admin may append a comment, verification or rejection. Verification requires fresh explicit confirmation and no unsupported points. Comments preserve the preceding status. A stale chain returns409: retain the comment, refresh, inspect the new record and confirm again. Corrections require a new registration.

## Interpret errors honestly

The server derives each world point from the pinned IFC mesh and inverts the existing viewer transform exactly once. IFC import has already applied native placement and units. The calculation follows the [official pinhole world-to-camera formulation](https://docs.opencv.org/4.13.0/d9/d0c/group__calib3d.html), implemented in bounded Python without a new dependency. See [exact formula and limits](06_SIMULATION_SPEC.md).

Residuals compare the supplied image coordinates with the supplied camera's projection. They are not independent accuracy, uncertainty, visibility or progress estimates. Even zero residual does not prove that a vertex is visible, a point was correctly labelled, the calibration is genuine or the scene matches the IFC model. No numerical acceptance threshold is invented. Human verification covers this saved evidence scope only.

Depth≤1e-6m is `behind_camera` with null projection/residual. Positive-depth out-of-image points retain projected pixels and residual but are `outside_image`. Either makes aggregate RMSE/maximum unavailable and blocks verification; comments/rejection remain available. Lens distortion, skew, unassisted IFC identity recognition, occlusion, ongoing camera tracking and GIS alignment are unsupported. Separate optional [reference-photo patch matching](35_REFERENCE_PHOTO_MATCHING.md) supplies bounded proposals for human inspection; it does not establish physical identity. The later optional linear pose preview has its own bounded support and fitting diagnostics; it does not change the saved projection/review scope. These inputs reject or remain explicitly outside the workflow; no engineering or certified construction-progress claim follows.

## Resources, retention and rollback

This slice adds no background job, optional AI service, image/model download or external integration. The existing API reads bounded private evidence and computes at most24 projections. Per-project history is limited to200 registrations and each chain to500 reviews. Existing photo and IFC upload/decoder limits still apply. PostgreSQL and local media use the retained named volumes.

Back up database/media together. Stop API/worker writers before an intentional schema rollback to `c19f0e74a2b1`; that removes registration/review metadata and guards while retaining earlier observations, IFC data, audit and private file bytes. Restore a paired backup if removed evidence is needed. Upgrade with the current application migration before restarting writers. Do not use rollback to correct an entered camera or review. The exact new migration revision and executed rollback evidence are recorded in verification.

The synthetic fixture `fixtures/site-registrations/analytic-column.json` invents a camera and analytic pixels for the unmodified, separately attributed buildingSMART inch-column geometry. The checkerboard is merely an unrelated pixel canvas, not a column photograph or permissioned site pair. Normal startup imports none of these fixtures.

For local batch diagnostics over saved registration JSON, including separate calibration/evaluation labels and project groups, use [offline evaluation preparation](30_REGISTRATION_EVALUATION.md). It requires no servers or AI calls. Its synthetic arithmetic checks do not complete P09.2 or establish real-world accuracy.

The bounded matcher-v2 follow-up searches nine fixed reference scale/angle samples and returns the winning sampling diagnostics; it does not estimate physical scale/pose or semantic IFC identity. Generated native IFC views remain synthetic development fixtures. Current method, verification and retained errors are in [textured IFC matching](37_TEXTURED_IFC_MATCHING.md).
