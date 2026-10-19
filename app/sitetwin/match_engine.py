"""Camera-guided, reference-photo patch matching; never semantic recognition."""

import math
from copy import deepcopy

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from app.sitetwin.registration_engine import project_world_point, validate_calibration, vector

ENGINE_VERSION = "sitetwin-patch-match/2.0.0"
PARAMETERS = {
    "patch_size_px": 15,
    "search_radius_px": 12,
    "min_stddev": 0.02,
    "min_correlation": 0.85,
    "min_peak_gap": 0.05,
    "peak_separation_px": 3,
    "boundary_distance_px": 11,
    "reference_sampling_scales": [0.8, 1.0, 1.25],
    "reference_sampling_angles_deg": [-15, 0, 15],
}
LIMITATIONS = [
    "Local grayscale patch similarity is not IFC identity, visibility or calibrated confidence.",
    "Requires a human-verified reference registration and a close target camera; only nine fixed local similarity transforms are searched.",
    "Large or unsampled rotation/scale changes, perspective, occlusion and changed appearance can defeat this matcher.",
    "Thresholds are fixed development support rules, not independently evaluated accuracy thresholds.",
    "Inspect every proposal. No pixel is copied, camera fitted, registration saved or review approved automatically.",
]


def reference_patch(gray, pixel, scale=1.0, angle_deg=0):
    """Bilinear sampling retains the supplied subpixel reference centre."""
    u, v = vector(pixel, 2, "Reference pixel")
    height, width = gray.shape
    ox, oy = np.meshgrid(np.arange(-7, 8), np.arange(-7, 8))
    angle = math.radians(angle_deg)
    x = u + scale * (math.cos(angle) * ox - math.sin(angle) * oy)
    y = v + scale * (math.sin(angle) * ox + math.cos(angle) * oy)
    if x.min() < 0 or y.min() < 0 or x.max() > width - 1 or y.max() > height - 1:
        return None
    ix, iy = np.floor(x).astype(int), np.floor(y).astype(int)
    dx, dy = x - ix, y - iy
    nx, ny = np.minimum(ix + 1, width - 1), np.minimum(iy + 1, height - 1)
    return (
        gray[iy, ix] * (1 - dx) * (1 - dy)
        + gray[iy, nx] * dx * (1 - dy)
        + gray[ny, ix] * (1 - dx) * dy
        + gray[ny, nx] * dx * dy
    ) / 255


def match_patch(source, target, pixel, projected):
    result = dict(
        observed_pixel=None,
        best_pixel=None,
        correlation=None,
        alternative_correlation=None,
        peak_gap=None,
        shared_with_labels=[],
        sampling_scale=None,
        sampling_angle_deg=None,
    )
    templates = []
    for scale in PARAMETERS["reference_sampling_scales"]:
        for angle in PARAMETERS["reference_sampling_angles_deg"]:
            template = reference_patch(source, pixel, scale, angle)
            if template is None:
                return dict(result, status="reference_border_unsupported")
            template -= template.mean()
            norm = float(np.linalg.norm(template))
            if norm / 15 >= PARAMETERS["min_stddev"]:
                templates.append((template, norm, scale, angle))
    if not templates:
        return dict(result, status="reference_low_texture")
    u, v = projected
    height, width = target.shape
    if not (19 <= u <= width - 20 and 19 <= v <= height - 20):
        return dict(result, status="border_unsupported")
    left, right = math.ceil(u - 12), math.floor(u + 12)
    top, bottom = math.ceil(v - 12), math.floor(v + 12)
    crop = target[top - 7 : bottom + 8, left - 7 : right + 8].astype(np.float64) / 255
    patches = sliding_window_view(crop, (15, 15)).copy()
    patches -= patches.mean(axis=(-2, -1), keepdims=True)
    norms = np.linalg.norm(patches, axis=(-2, -1))
    ys, xs = np.mgrid[top : bottom + 1, left : right + 1]
    valid = ((xs - u) ** 2 + (ys - v) ** 2 <= 12**2) & (norms / 15 >= PARAMETERS["min_stddev"])
    if not valid.any():
        return dict(result, status="target_low_texture")
    scores = np.full(norms.shape, -np.inf)
    winners = np.zeros(norms.shape, dtype=np.uint8)
    for index, (template, norm, _, _) in enumerate(templates):
        numerator = np.einsum("ijkl,kl->ij", patches, template)
        candidate = np.full(norms.shape, -np.inf)
        candidate[valid] = np.clip(numerator[valid] / (norm * norms[valid]), -1, 1)
        better = candidate > scores
        scores[better] = candidate[better]
        winners[better] = index
    # Compete across spatial positions after maximizing across transforms. Multiple
    # transforms of the same centre are not independent alternative locations.
    row, col = np.unravel_index(np.argmax(scores), scores.shape)
    best = [int(xs[row, col]), int(ys[row, col])]
    score = float(scores[row, col])
    alternatives = valid & ((xs - best[0]) ** 2 + (ys - best[1]) ** 2 >= 3**2)
    alternate = float(scores[alternatives].max()) if alternatives.any() else None
    gap = score - alternate if alternate is not None else None
    result.update(
        best_pixel=best,
        correlation=score,
        alternative_correlation=alternate,
        peak_gap=gap,
        sampling_scale=templates[winners[row, col]][2],
        sampling_angle_deg=templates[winners[row, col]][3],
    )
    if score < PARAMETERS["min_correlation"]:
        status = "weak_match"
    elif alternate is None or gap < PARAMETERS["min_peak_gap"]:
        status = "ambiguous"
    elif math.dist(best, projected) >= PARAMETERS["boundary_distance_px"]:
        status = "search_boundary"
    else:
        status = "proposed"
        result["observed_pixel"] = best
    return dict(result, status=status)


def match_pixels(calibration, points, reference_pixels, source, target):
    for gray in (source, target):
        if (
            not isinstance(gray, np.ndarray)
            or gray.ndim != 2
            or gray.dtype != np.uint8
            or not all(1 <= size <= 4096 for size in gray.shape)
            or gray.size > 12000000
        ):
            raise ValueError("Provide bounded canonical 8-bit grayscale previews")
    if not 1 <= len(points) <= 24 or len(reference_pixels) != len(points):
        raise ValueError("Select 1–24 references present in the reviewed registration")
    height, width = target.shape
    camera = validate_calibration(calibration, width, height)
    results, positions = [], set()
    for point, pixel in zip(points, reference_pixels, strict=True):
        world = vector(point["world_point_m"], 3, "IFC world vertex")
        if tuple(world) in positions:
            raise ValueError("Select distinct IFC world positions")
        positions.add(tuple(world))
        _, projected, status = project_world_point(world, camera, width, height)
        found = (
            match_patch(source, target, pixel, projected)
            if status == "projected"
            else dict(
                status=status,
                observed_pixel=None,
                best_pixel=None,
                correlation=None,
                alternative_correlation=None,
                peak_gap=None,
                shared_with_labels=[],
                sampling_scale=None,
                sampling_angle_deg=None,
            )
        )
        results.append(dict(point, reference_pixel=list(pixel), projected_pixel=projected, **found))
    # Do not resolve competing IFC identities by order or score. Abstain on all.
    proposals = [point for point in results if point["status"] == "proposed"]
    for point in proposals:
        shared = sorted(
            other["label"]
            for other in proposals
            if other is not point and math.dist(point["best_pixel"], other["best_pixel"]) < 3
        )
        if shared:
            point.update(status="conflict", observed_pixel=None, shared_with_labels=shared)
    return dict(
        engine_version=ENGINE_VERSION,
        calibration=deepcopy(calibration),
        parameters=deepcopy(PARAMETERS),
        points=results,
        persisted=False,
        review_status="needs_review",
        limitations=list(LIMITATIONS),
    )
