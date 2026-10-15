"""Bounded local corner proposals around supplied camera projections.

Scores measure image texture, never semantic identity, visibility or confidence.
Only small crops become floating-point arrays; native preview pixels are retained.
"""

import math
from copy import deepcopy

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from app.sitetwin.registration_engine import project_world_point, validate_calibration, vector

ENGINE_VERSION = "sitetwin-corners/1.0.0"
PARAMETERS = {
    "search_radius_px": 12,
    "min_response": 0.0001,
    "min_distance_px": 3,
    "max_candidates_per_point": 8,
}
LIMITATIONS = [
    "Local image corners are proposals, not identified IFC correspondences or confidence scores.",
    "The supplied camera may be inaccurate; visibility and occlusion are not determined.",
    "Several vertices may share candidates. Inspect the photo and choose each pixel explicitly.",
    "No camera is fitted, registration saved or review approved by this preview.",
    "Only opaque canonical previews are supported; flat regions and image borders may have no proposals.",
]


def local_candidates(gray, projected):
    """Sobel /8, 3x3 mean tensor, minimum eigenvalue; deterministic 3px NMS."""
    height, width = gray.shape
    u, v = projected
    if not (3 <= u < width - 3 and 3 <= v < height - 3):
        return [], False, "border_unsupported"
    radius = PARAMETERS["search_radius_px"]
    # Three pixels of support: derivative, tensor average, local maximum.
    x0, x1 = max(0, math.floor(u) - radius - 3), min(width, math.ceil(u) + radius + 4)
    y0, y1 = max(0, math.floor(v) - radius - 3), min(height, math.ceil(v) + radius + 4)
    patch = gray[y0:y1, x0:x1].astype(np.float64) / 255
    windows = sliding_window_view(patch, (3, 3))
    gx = (
        (windows[..., 0, 2] + 2 * windows[..., 1, 2] + windows[..., 2, 2])
        - (windows[..., 0, 0] + 2 * windows[..., 1, 0] + windows[..., 2, 0])
    ) / 8
    gy = (
        (windows[..., 2, 0] + 2 * windows[..., 2, 1] + windows[..., 2, 2])
        - (windows[..., 0, 0] + 2 * windows[..., 0, 1] + windows[..., 0, 2])
    ) / 8
    a, b, c = [
        sliding_window_view(field, (3, 3)).mean(axis=(-2, -1))
        for field in (gx * gx, gx * gy, gy * gy)
    ]
    response = np.maximum(0, (a + c - np.sqrt((a - c) ** 2 + 4 * b**2)) / 2)
    center = response[1:-1, 1:-1]
    maxima = (center >= PARAMETERS["min_response"]) & (
        center == sliding_window_view(response, (3, 3)).max(axis=(-2, -1))
    )
    proposed = []
    for row, col in np.argwhere(maxima):
        x, y = int(x0 + col + 3), int(y0 + row + 3)
        distance = math.hypot(x - u, y - v)
        if distance <= radius:
            proposed.append(
                {
                    "observed_pixel": [x, y],
                    "response": float(center[row, col]),
                    "distance_px": distance,
                    "shared_with_labels": [],
                }
            )
    proposed.sort(key=lambda p: (-p["response"], p["distance_px"], *reversed(p["observed_pixel"])))
    retained = []
    for point in proposed:
        if all(
            math.dist(point["observed_pixel"], other["observed_pixel"])
            >= PARAMETERS["min_distance_px"]
            for other in retained
        ):
            retained.append(point)
    retained.sort(key=lambda p: (p["distance_px"], -p["response"], *reversed(p["observed_pixel"])))
    maximum = PARAMETERS["max_candidates_per_point"]
    return retained[:maximum], len(retained) > maximum, "candidates" if retained else "no_features"


def suggest_pixels(calibration, points, gray):
    if not isinstance(gray, np.ndarray) or gray.ndim != 2 or gray.dtype != np.uint8:
        raise ValueError("Provide canonical 8-bit grayscale preview pixels")
    height, width = gray.shape
    parameters = validate_calibration(calibration, width, height)
    if not isinstance(points, list) or not 1 <= len(points) <= 24:
        raise ValueError("Select 1–24 labelled IFC vertices")
    results, labels, vertices, positions = [], set(), set(), set()
    for point in points:
        label, element, index = (
            point.get("label"),
            point.get("element_id"),
            point.get("vertex_index"),
        )
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 100:
            raise ValueError("Provide a reference label of 1–100 characters")
        if not isinstance(element, str) or not element or type(index) is not int or index < 0:
            raise ValueError("Provide a saved IFC element and vertex index")
        world = vector(point.get("world_point_m"), 3, "IFC world vertex")
        if label in labels or (element, index) in vertices or tuple(world) in positions:
            raise ValueError("Select distinct labels, vertices and world positions")
        labels.add(label)
        vertices.add((element, index))
        positions.add(tuple(world))
        _, projected, status = project_world_point(world, parameters, width, height)
        candidates, truncated = [], False
        if status == "projected":
            candidates, truncated, status = local_candidates(gray, projected)
        results.append(
            {
                "label": label,
                "element_id": element,
                "vertex_index": index,
                "world_point_m": world,
                "projected_pixel": projected,
                "status": status,
                "candidates": candidates,
                "truncated": truncated,
            }
        )
    owners = {}
    for point in results:
        for candidate in point["candidates"]:
            owners.setdefault(tuple(candidate["observed_pixel"]), []).append(point["label"])
    for point in results:
        for candidate in point["candidates"]:
            candidate["shared_with_labels"] = sorted(
                label
                for label in owners[tuple(candidate["observed_pixel"])]
                if label != point["label"]
            )
    return {
        "engine_version": ENGINE_VERSION,
        "calibration": deepcopy(calibration),
        "parameters": dict(PARAMETERS),
        "points": results,
        "persisted": False,
        "review_status": "needs_review",
        "limitations": list(LIMITATIONS),
    }
