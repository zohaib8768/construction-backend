"""Independent synthetic image signals; no claim of real-world correspondence accuracy."""

import copy
import math

import numpy as np
import pytest

from app.sitetwin.corner_engine import PARAMETERS, suggest_pixels
from app.sitetwin.registration_engine import validate_and_project


def camera():
    return {
        "model": "rectified_pinhole",
        "fx_px": 100,
        "fy_px": 100,
        "cx_px": 32,
        "cy_px": 32,
        "rotation_world_to_camera": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        "translation_world_to_camera_m": [0, 0, 0],
        "provenance": "Synthetic analytic image and camera",
        "confirm_preview_coordinates": True,
    }


def point(label="P", x=0, y=0, z=10, index=0):
    return {
        "label": label,
        "element_id": "synthetic-element",
        "vertex_index": index,
        "world_point_m": [x, y, z],
    }


def corner():
    image = np.zeros((64, 64), dtype=np.uint8)
    image[32:, 32:] = 255
    return image


def test_corner_is_detected_from_pixels_with_bounded_deterministic_scores():
    image, calibration, points = corner(), camera(), [point()]
    original = copy.deepcopy(points)
    first = suggest_pixels(calibration, points, image)
    assert first == suggest_pixels(calibration, points, image)
    assert first["parameters"] == PARAMETERS
    assert first["persisted"] is False and first["review_status"] == "needs_review"
    found = first["points"][0]
    assert found["projected_pixel"] == [32, 32]
    assert found["status"] == "candidates"
    assert 1 <= len(found["candidates"]) <= 8
    candidate = found["candidates"][0]
    assert math.dist(candidate["observed_pixel"], [32, 32]) <= math.sqrt(2)
    # Analytic quadrant at (32,32): tensor diagonals=13/144, cross=1/36.
    # Its minimum eigenvalue is 1/16 under the declared Sobel /8 and 3x3 mean.
    assert candidate["observed_pixel"] == [32, 32]
    assert candidate["response"] == pytest.approx(1 / 16, abs=1e-15)
    assert candidate["distance_px"] == math.dist(candidate["observed_pixel"], [32, 32])
    assert candidate["shared_with_labels"] == []
    assert points == original and np.array_equal(image, corner())
    assert "observed_pixel" not in found
    assert first["calibration"] is not calibration


@pytest.mark.parametrize("kind", ["black", "white", "edge"])
def test_flat_or_single_straight_edge_is_not_a_corner(kind):
    image = np.zeros((64, 64), np.uint8)
    if kind == "white":
        image[:] = 255
    if kind == "edge":
        image[:, 32:] = 255
    result = suggest_pixels(camera(), [point()], image)["points"][0]
    assert result["status"] == "no_features"
    assert result["candidates"] == [] and result["truncated"] is False


def test_features_move_when_the_real_pixels_move_and_shared_pixels_are_explicit():
    image = np.zeros((64, 64), np.uint8)
    image[36:, 37:] = 255
    points = [point("A"), point("B", x=0.1, index=1)]
    result = suggest_pixels(camera(), points, image)["points"]
    for reference, other in zip(result, ["B", "A"], strict=True):
        candidate = reference["candidates"][0]
        assert math.dist(candidate["observed_pixel"], [37, 36]) <= math.sqrt(2)
        assert candidate["shared_with_labels"] == [other]
    assert (
        result[0]["candidates"][0]["observed_pixel"]
        != suggest_pixels(camera(), [point()], corner())["points"][0]["candidates"][0][
            "observed_pixel"
        ]
    )


def test_many_features_are_suppressed_bounded_nearest_sorted_and_truncated():
    # Analytic high-contrast grid creates many real corner signals in the search disk.
    rows, cols = np.indices((64, 64))
    image = (((rows // 4 + cols // 4) % 2) * 255).astype(np.uint8)
    result = suggest_pixels(camera(), [point()], image)["points"][0]
    candidates = result["candidates"]
    assert len(candidates) == 8 and result["truncated"] is True
    assert [c["distance_px"] for c in candidates] == sorted(c["distance_px"] for c in candidates)
    for i, candidate in enumerate(candidates):
        assert candidate["distance_px"] <= 12
        assert all(type(n) is int and 3 <= n < 61 for n in candidate["observed_pixel"])
        assert all(
            math.dist(candidate["observed_pixel"], other["observed_pixel"]) >= 3
            for other in candidates[i + 1 :]
        )


@pytest.mark.parametrize(
    ("reference", "status", "projected"),
    [
        (point(z=-1), "behind_camera", None),
        (point(z=0.000001), "behind_camera", None),
        (point(x=10), "outside_image", [132, 32]),
        (point(x=-3), "border_unsupported", [2, 32]),
        (point(x=3), "border_unsupported", [62, 32]),
    ],
)
def test_unusable_projection_is_explicit(reference, status, projected):
    result = suggest_pixels(camera(), [reference], corner())["points"][0]
    assert result["status"] == status and result["projected_pixel"] == projected
    assert result["candidates"] == [] and not result["truncated"]


def test_corner_outside_search_radius_is_not_returned():
    image = np.zeros((64, 64), np.uint8)
    image[48:, 48:] = 255
    assert suggest_pixels(camera(), [point()], image)["points"][0]["status"] == "no_features"


def test_single_point_small_image_and_24_point_boundary():
    calibration = camera()
    calibration["cx_px"] = calibration["cy_px"] = 2
    result = suggest_pixels(calibration, [point()], np.zeros((5, 5), np.uint8))
    assert result["points"][0]["status"] == "border_unsupported"
    points = [point(str(i), x=i / 100, index=i) for i in range(24)]
    assert len(suggest_pixels(camera(), points, corner())["points"]) == 24


@pytest.mark.parametrize(
    "image",
    [
        None,
        np.zeros((64, 64), float),
        np.zeros((64, 64, 3), np.uint8),
        np.zeros((0, 64), np.uint8),
        np.zeros((4097, 1), np.uint8),
    ],
)
def test_rejects_noncanonical_image_arrays(image):
    with pytest.raises(ValueError):
        suggest_pixels(camera(), [point()], image)


@pytest.mark.parametrize(
    "points",
    [
        [],
        [point()] * 25,
        [point(), point()],
        [point(), point("B", index=1)],
        [point("A"), point("A", x=1, index=1)],
        [point(index=True)],
        [point(x=float("nan"))],
    ],
)
def test_rejects_unbounded_duplicate_and_invalid_references(points):
    with pytest.raises(ValueError):
        suggest_pixels(camera(), points, corner())


def test_projection_matches_frozen_registration_arithmetic_including_unsupported_points():
    calibration = camera()
    points = [
        point(str(i), x=x, y=y, z=z, index=i)
        for i, (x, y, z) in enumerate([(0.1, 0.2, 3), (-0.2, 1, 7), (10, 0, 10), (0, 0, -1)])
    ]
    suggestions = suggest_pixels(calibration, points, corner())["points"]
    registered = validate_and_project(
        calibration, [{**p, "observed_pixel": [10, 20]} for p in points], 64, 64
    )["points"]
    assert [p["projected_pixel"] for p in suggestions] == [p["projected_pixel"] for p in registered]
