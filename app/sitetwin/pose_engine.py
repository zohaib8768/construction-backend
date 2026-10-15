"""Small calibrated linear pose preview; no image matching or robust/nonlinear fit.

Hartley-normalized DLT on 6–24 non-coplanar correspondences, projection of the
linear camera onto SO(3), then a linear translation refit using all points.
Singular-value gates define numerical support, never real-world accuracy.
"""

import numpy as np

from app.sitetwin.registration_engine import validate_and_project

ENGINE_VERSION = "sitetwin-pose-dlt/1.0.0"
MIN_SPREAD_RATIO = 1e-3
MIN_DESIGN_RANK_RATIO = 1e-8
MIN_NULLSPACE_GAP = 10.0
LIMITATIONS = [
    "Linear estimate from all supplied correspondences; no automatic matching, outlier removal or nonlinear refinement.",
    "Intrinsics must describe the rectified, oriented saved preview; distortion is unsupported.",
    "Residuals use the same points used to fit the pose, not independent evaluation points or an accuracy guarantee.",
    "Visibility, site progress and real-world camera accuracy are unverified; explicit human save and review are required.",
]


def estimate_pose(intrinsics: dict, points: list[dict], width: int, height: int) -> dict:
    if not isinstance(points, list) or not 6 <= len(points) <= 24:
        raise ValueError("Pose estimation requires 6–24 non-coplanar correspondences")
    # Reuse the existing bounded point/intrinsics/frame contract before NumPy.
    calibration = {
        **intrinsics,
        "rotation_world_to_camera": np.eye(3).tolist(),
        "translation_world_to_camera_m": [0.0, 0.0, 0.0],
    }
    checked = validate_and_project(calibration, points, width, height)
    world = np.asarray([p["world_point_m"] for p in checked["points"]], dtype=np.float64)
    pixels = np.asarray([p["observed_pixel"] for p in checked["points"]], dtype=np.float64)
    if len({tuple(row) for row in world}) != len(points):
        raise ValueError("Pose estimation requires spatially distinct IFC vertices")
    if len({tuple(row) for row in pixels}) != len(points):
        raise ValueError("Pose estimation requires distinct observed pixels")
    try:
        with np.errstate(all="raise"):
            rotation, translation, diagnostics = _solve(intrinsics, world, pixels)
        calibration.update(
            rotation_world_to_camera=rotation.tolist(),
            translation_world_to_camera_m=translation.tolist(),
            provenance=(
                f"{ENGINE_VERSION}; normalized DLT, SO(3) projection, translation refit; "
                f"all {len(points)} supplied points used for fitting; no held-out accuracy. "
                f"Intrinsics source: {intrinsics['provenance']}"
            ),
        )
        if len(calibration["provenance"]) > 2000:
            raise ValueError("Shorten the intrinsics source to leave room for solver provenance")
        result = validate_and_project(calibration, points, width, height)
    except (np.linalg.LinAlgError, FloatingPointError, OverflowError) as exc:
        raise ValueError("Pose estimation is numerically unsupported for these points") from exc
    if any(point["status"] == "behind_camera" for point in result["points"]):
        raise ValueError("Estimated camera does not place all fit points in front of it")
    return {
        "engine_version": ENGINE_VERSION,
        "calibration": calibration,
        "result": result,
        "fit_point_count": len(points),
        "diagnostics": diagnostics,
        "persisted": False,
        "review_status": "needs_review",
        "limitations": LIMITATIONS.copy(),
    }


def _solve(intrinsics, world, pixels):
    center = world.mean(axis=0)
    centered = world - center
    world_s = np.linalg.svd(centered, compute_uv=False)
    if world_s[0] <= 1e-9 or world_s[-1] / world_s[0] < MIN_SPREAD_RATIO:
        raise ValueError("IFC points are coincident, collinear, coplanar or too nearly degenerate")
    world_ratio = float(world_s[-1] / world_s[0])
    world_scale = np.sqrt(3.0 / np.mean(np.sum(centered**2, axis=1)))
    homogeneous = np.column_stack((centered * world_scale, np.ones(len(world))))
    bearings = (pixels - [intrinsics["cx_px"], intrinsics["cy_px"]]) / [
        intrinsics["fx_px"],
        intrinsics["fy_px"],
    ]
    image_center = bearings.mean(axis=0)
    image = bearings - image_center
    image_s = np.linalg.svd(image, compute_uv=False)
    if image_s[0] <= 1e-12 or image_s[-1] / image_s[0] < MIN_SPREAD_RATIO:
        raise ValueError("Image points are coincident, collinear or too nearly degenerate")
    image_ratio = float(image_s[-1] / image_s[0])
    image_scale = np.sqrt(2.0 / np.mean(np.sum(image**2, axis=1)))
    image *= image_scale
    design = np.zeros((2 * len(world), 12))
    design[::2, :4] = homogeneous
    design[1::2, 4:8] = homogeneous
    design[::2, 8:] = -image[:, :1] * homogeneous
    design[1::2, 8:] = -image[:, 1:] * homogeneous
    _, singular, vh = np.linalg.svd(design, full_matrices=False)
    rank_ratio = float(singular[-2] / singular[0])
    gap = float(singular[-2] / max(singular[-1], np.finfo(float).eps * singular[0]))
    if rank_ratio < MIN_DESIGN_RANK_RATIO or gap < MIN_NULLSPACE_GAP:
        raise ValueError("Correspondences do not determine a numerically separated linear camera")
    image_inverse = np.array(
        [[1 / image_scale, 0, image_center[0]], [0, 1 / image_scale, image_center[1]], [0, 0, 1]]
    )
    camera = image_inverse @ vh[-1].reshape(3, 4)
    matrix = camera[:, :3]
    if np.linalg.det(matrix) < 0:
        matrix = -matrix
    u, values, vh = np.linalg.svd(matrix)
    if values[-1] / values[0] < MIN_SPREAD_RATIO:
        raise ValueError("Linear camera has an unsupported singular rotation component")
    rotation = u @ np.diag([1.0, 1.0, 1.0 if np.linalg.det(u @ vh) > 0 else -1.0]) @ vh
    # LAPACK can put an exact ±1 entry a few ulps outside the physical range.
    rotation = np.clip(rotation, -1.0, 1.0)
    # Refit translation in the centered metre frame, avoiding large-origin loss.
    rotated = centered @ rotation.T
    system = np.zeros((2 * len(world), 3))
    system[::2, 0] = 1
    system[1::2, 1] = 1
    system[::2, 2] = -bearings[:, 0]
    system[1::2, 2] = -bearings[:, 1]
    target = (bearings * rotated[:, 2:] - rotated[:, :2]).reshape(-1)
    local_translation, _, rank, _ = np.linalg.lstsq(system, target, rcond=1e-10)
    if rank != 3:
        raise ValueError("Translation is not determined by the supplied points")
    translation = local_translation - rotation @ center
    if not np.isfinite(rotation).all() or not np.isfinite(translation).all():
        raise ValueError("Estimated camera is nonfinite")
    return (
        rotation,
        translation,
        {
            "world_spread_ratio": world_ratio,
            "image_spread_ratio": image_ratio,
            "design_rank_ratio": rank_ratio,
            "nullspace_gap": gap,
        },
    )
