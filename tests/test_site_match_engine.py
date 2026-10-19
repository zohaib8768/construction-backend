"""Original synthetic image pairs verify matching, never real-site accuracy."""

import copy

import numpy as np
import pytest

from app.sitetwin.match_engine import match_pixels, reference_patch
from tests.test_site_corner_engine import camera, point


def images(dx=4, dy=-3):
    source = np.random.default_rng(17).integers(40, 160, (96, 96), dtype=np.uint8)
    target = np.zeros_like(source)
    # Independent integer translation, with bounded positive brightness change.
    target[max(0, dy) : min(96, 96 + dy), max(0, dx) : min(96, 96 + dx)] = (
        source[max(0, -dy) : min(96, 96 - dy), max(0, -dx) : min(96, 96 - dx)] + 30
    )
    return source, target


def run(source, target, points=None, pixels=None, calibration=None):
    return match_pixels(
        calibration or camera(), points or [point()], pixels or [[32, 32]], source, target
    )


@pytest.mark.parametrize("dx,dy", [(4, -3), (-6, 2), (0, 0), (7, 7)])
def test_real_patch_pixels_recover_known_translation_and_brightness(dx, dy):
    source, target = images(dx, dy)
    before = source.copy(), target.copy()
    calibration, points = camera(), [point()]
    original = copy.deepcopy((calibration, points))
    result = run(source, target, points, calibration=calibration)
    assert result == run(source, target, points, calibration=calibration)
    found = result["points"][0]
    assert found["status"] == "proposed"
    assert found["observed_pixel"] == [32 + dx, 32 + dy]
    assert found["correlation"] == pytest.approx(1, abs=1e-12)
    assert found["peak_gap"] > 0.05
    assert result["persisted"] is False and result["review_status"] == "needs_review"
    assert (calibration, points) == original
    assert np.array_equal(source, before[0]) and np.array_equal(target, before[1])


def test_subpixel_reference_sampling_uses_bilinear_pixels():
    gray = np.arange(4096).reshape(64, 64).astype(np.uint8)
    patch = reference_patch(gray, [32.25, 32.5])
    expected = (
        sum(
            weight * gray[32 + dy, 32 + dx]
            for dx, dy, weight in [(0, 0, 0.375), (1, 0, 0.125), (0, 1, 0.375), (1, 1, 0.125)]
        )
        / 255
    )
    assert patch.shape == (15, 15)
    assert patch[7, 7] == expected


@pytest.mark.parametrize(
    "kind,status",
    [
        ("source_flat", "reference_low_texture"),
        ("target_flat", "target_low_texture"),
        ("unrelated", "weak_match"),
        ("repeated", "ambiguous"),
        ("boundary", "search_boundary"),
    ],
)
def test_unsupported_and_ambiguous_signals_abstain(kind, status):
    source, target = images()
    if kind == "source_flat":
        source[:] = 80
    elif kind == "target_flat":
        target[:] = 80
    elif kind == "unrelated":
        target = np.random.default_rng(39).integers(0, 256, source.shape, dtype=np.uint8)
    elif kind == "repeated":
        tile = np.random.default_rng(12).integers(0, 256, (4, 4), dtype=np.uint8)
        source = target = np.tile(tile, (24, 24))
    else:
        source, target = images(11, 0)
    result = run(source, target)["points"][0]
    assert result["status"] == status
    assert result["observed_pixel"] is None


def test_competing_ifc_references_abstain_for_every_owner():
    source, target = images()
    found = run(source, target, [point("A"), point("B", x=0.05, index=1)], [[32, 32], [32, 32]])[
        "points"
    ]
    assert [p["status"] for p in found] == ["conflict", "conflict"]
    assert [p["shared_with_labels"] for p in found] == [["B"], ["A"]]
    assert all(p["observed_pixel"] is None for p in found)


@pytest.mark.parametrize(
    "kind,status",
    [
        ("reference_border", "reference_border_unsupported"),
        ("target_border", "border_unsupported"),
        ("behind", "behind_camera"),
        ("outside", "outside_image"),
    ],
)
def test_source_and_projection_support_is_explicit(kind, status):
    source, target = images()
    p, pixels = point(), [[32, 32]]
    if kind == "reference_border":
        pixels = [[6.9, 32]]
    elif kind == "target_border":
        p["world_point_m"][0] = -2
    elif kind == "behind":
        p["world_point_m"][2] = -10
    else:
        p["world_point_m"][0] = 100
    found = run(source, target, [p], pixels)["points"][0]
    assert found["status"] == status
    assert found["observed_pixel"] is None


@pytest.mark.parametrize(
    "gray", [np.zeros((4, 4, 3), np.uint8), np.zeros((8, 8)), np.zeros((1, 4097), np.uint8)]
)
def test_engine_rejects_unbounded_or_noncanonical_arrays(gray):
    with pytest.raises(ValueError, match="canonical"):
        run(gray, np.zeros((64, 64), np.uint8))


def test_reference_counts_and_duplicate_world_points_are_rejected():
    source, target = images()
    with pytest.raises(ValueError, match="1–24"):
        match_pixels(camera(), [], [], source, target)
    with pytest.raises(ValueError, match="distinct"):
        run(source, target, [point("A"), point("B", index=1)], [[32, 32], [32, 32]])


@pytest.mark.parametrize("scale", [0.8, 1.0, 1.25])
@pytest.mark.parametrize("angle", [-15, 0, 15])
def test_fixed_similarity_bank_recovers_independently_warped_pixels(scale, angle):
    import math

    from PIL import Image

    source, _ = images()
    theta = math.radians(angle)
    a, b = scale * math.cos(theta), -scale * math.sin(theta)
    d, e = scale * math.sin(theta), scale * math.cos(theta)
    # Pillow works at pixel centres; convert its transform to integer preview coordinates.
    c, f = 32 * (1 - a - b) + (1 - a - b) / 2, 32 * (1 - d - e) + (1 - d - e) / 2
    target = np.asarray(
        Image.fromarray(source).transform(
            (96, 96), Image.Transform.AFFINE, (a, b, c, d, e, f), resample=Image.Resampling.BILINEAR
        )
    )
    found = run(source, target)["points"][0]
    assert found["status"] == "proposed"
    assert found["observed_pixel"] == [32, 32]
    assert found["correlation"] > 0.99
    assert found["sampling_scale"] == scale
    assert found["sampling_angle_deg"] == angle


def test_transform_parameters_cannot_be_mutated_through_preview():
    source, target = images()
    first = run(source, target)
    first["parameters"]["reference_sampling_scales"].clear()
    assert run(source, target)["parameters"]["reference_sampling_scales"] == [0.8, 1.0, 1.25]
