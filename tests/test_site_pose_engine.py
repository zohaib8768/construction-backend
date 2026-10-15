"""Synthetic pose recovery and numerical limits, not real-site evaluation."""

import copy
import json
import math
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from app.sitetwin.pose_engine import ENGINE_VERSION, estimate_pose
from app.sitetwin.pose_schemas import PoseIntrinsics
from app.sitetwin.registration_engine import validate_and_project


def analytic(count=12, scale=1.0, offset=(0, 0, 0)):
    intrinsics = dict(
        model="rectified_pinhole",
        fx_px=800,
        fy_px=760,
        cx_px=512,
        cy_px=384,
        provenance="Original synthetic points, independently calculated rotated camera",
        confirm_preview_coordinates=True,
    )
    c, s = math.cos(0.37), math.sin(0.37)
    rotation = [[c, s, 0], [0, 0, -1], [-s, c, 0]]
    local_t = [0.3, -0.2, 8]
    coordinates = [
        [-1, -1, -1],
        [1, -1, 0.7],
        [1, 1, -0.4],
        [-1, 1, 1],
        [0.2, -0.8, 0.9],
        [-0.7, 0.6, -0.5],
        [0.9, 0.7, 0.8],
        [-0.6, -0.2, -0.9],
        [0.4, 0.3, 0.1],
        [-0.3, 0.9, 0.6],
        [0.8, -0.4, -0.2],
        [-0.9, 0.1, 0.4],
    ][:count]
    points = []
    for index, (x, y, z) in enumerate(coordinates):
        # Explicit independent world->camera formula, no production projector.
        camera = [c * x + s * y + 0.3, -z - 0.2, -s * x + c * y + 8]
        points.append(
            dict(
                label=f"synthetic-{index}",
                element_id="original-synthetic-solid",
                vertex_index=index,
                world_point_m=[
                    value * scale + shift for value, shift in zip((x, y, z), offset, strict=True)
                ],
                observed_pixel=[
                    800 * camera[0] / camera[2] + 512,
                    760 * camera[1] / camera[2] + 384,
                ],
            )
        )
    translation = [
        scale * local_t[i] - sum(rotation[i][j] * offset[j] for j in range(3)) for i in range(3)
    ]
    return intrinsics, points, rotation, translation


@pytest.mark.parametrize(
    "count,scale,offset",
    [
        (6, 1, (0, 0, 0)),
        (12, 1, (0, 0, 0)),
        (12, 0.01, (10, -20, 30)),
        (12, 100, (1000, -2000, 3000)),
        (12, 1, (50000, -20000, 40000)),
    ],
)
def test_independent_known_camera_recovery_units_large_origins_and_no_mutation(
    count, scale, offset
):
    intrinsics, points, rotation, translation = analytic(count, scale, offset)
    before = copy.deepcopy((intrinsics, points))
    preview = estimate_pose(intrinsics, points, 1024, 768)
    assert (intrinsics, points) == before
    assert np.allclose(preview["calibration"]["rotation_world_to_camera"], rotation, atol=1e-9)
    assert preview["calibration"]["translation_world_to_camera_m"] == pytest.approx(
        translation, abs=1e-7
    )
    assert preview["result"]["rmse_px"] < 1e-7
    assert preview["result"]["projected_count"] == count
    assert preview["persisted"] is False and preview["review_status"] == "needs_review"
    assert preview["engine_version"] == ENGINE_VERSION
    assert f"all {count} supplied points used for fitting" in preview["calibration"]["provenance"]


def test_matching_licensed_render_recovers_known_virtual_pose():
    root = Path("/fixtures")
    if not root.exists():
        root = Path(__file__).resolve().parents[1] / "fixtures"
    pair = json.loads((root / "site-registrations/rendered-column/pair.json").read_text())
    calibration = pair["calibration"]
    intrinsics = {
        k: v
        for k, v in calibration.items()
        if k not in {"rotation_world_to_camera", "translation_world_to_camera_m"}
    }
    points = [
        {k: v for k, v in point.items() if k not in {"element_key", "label_method"}}
        | {"element_id": "licensed-synthetic-column"}
        for point in pair["points"]
    ]
    result = estimate_pose(intrinsics, points, 512, 384)
    assert np.allclose(
        result["calibration"]["rotation_world_to_camera"],
        calibration["rotation_world_to_camera"],
        atol=1e-9,
    )
    assert result["calibration"]["translation_world_to_camera_m"] == pytest.approx(
        calibration["translation_world_to_camera_m"], abs=1e-8
    )
    assert result["result"]["rmse_px"] < 1e-8


def test_original_synthetic_withheld_points_are_projected_without_fitting_them():
    intrinsics, points, _, _ = analytic()
    fit, withheld = points[:8], points[8:]
    preview = estimate_pose(intrinsics, fit, 1024, 768)
    projected = validate_and_project(preview["calibration"], withheld, 1024, 768)
    assert preview["fit_point_count"] == 8 and len(projected["points"]) == 4
    assert {p["label"] for p in preview["result"]["points"]}.isdisjoint(
        p["label"] for p in projected["points"]
    )
    assert projected["rmse_px"] < 1e-8


def test_small_pixel_noise_retained_in_all_fit_residuals_and_proper_rotation():
    intrinsics, points, _, _ = analytic()
    for index, point in enumerate(points):
        point["observed_pixel"][index % 2] += 0.02 * (-1 if index % 3 else 1)
    result = estimate_pose(intrinsics, points, 1024, 768)
    rotation = np.array(result["calibration"]["rotation_world_to_camera"])
    assert np.allclose(rotation @ rotation.T, np.eye(3), atol=1e-12)
    assert np.linalg.det(rotation) == pytest.approx(1, abs=1e-12)
    residuals = [p["residual_px"] for p in result["result"]["points"]]
    assert len(residuals) == len(points)
    assert 0 < result["result"]["rmse_px"] < 0.1
    assert result["result"]["rmse_px"] == pytest.approx(
        math.sqrt(sum(r * r for r in residuals) / len(points))
    )


@pytest.mark.parametrize(
    "kind",
    [
        "coplanar",
        "near_coplanar",
        "collinear",
        "duplicate_world",
        "duplicate_pixel",
        "image_line",
        "ambiguous",
        "reflection",
        "behind",
    ],
)
def test_unsupported_geometry_or_camera_is_explicit(kind):
    intrinsics, points, _, _ = analytic()
    for index, point in enumerate(points):
        if kind in {"coplanar", "near_coplanar"}:
            point["world_point_m"][2] *= 0 if kind == "coplanar" else 1e-6
        elif kind == "collinear":
            point["world_point_m"] = [index, 2 * index, 3 * index]
        elif kind == "image_line":
            point["observed_pixel"] = [100 + index, 100 + index]
        elif kind == "ambiguous":
            point["observed_pixel"] = [100 + (index * 107) % 800, 100 + (index * 179) % 500]
        elif kind == "reflection":
            point["observed_pixel"][0] = 1024 - point["observed_pixel"][0]
        elif kind == "behind":
            point["world_point_m"] = [-x for x in point["world_point_m"]]
    if kind == "duplicate_world":
        points[1]["world_point_m"] = points[0]["world_point_m"].copy()
    if kind == "duplicate_pixel":
        points[1]["observed_pixel"] = points[0]["observed_pixel"].copy()
    with pytest.raises(ValueError):
        estimate_pose(intrinsics, points, 1024, 768)


@pytest.mark.parametrize(
    "kind",
    [
        "too_few",
        "too_many",
        "outside",
        "bool",
        "extra",
        "no_confirm",
        "nonfinite",
        "huge",
        "duplicate_label",
    ],
)
def test_existing_projection_input_boundaries_apply_before_fitting(kind):
    intrinsics, points, _, _ = analytic()
    if kind == "too_few":
        points = points[:5]
    if kind == "too_many":
        points = points * 3
    if kind == "outside":
        points[0]["observed_pixel"] = [1024, 100]
    if kind == "bool":
        intrinsics["fx_px"] = True
    if kind == "extra":
        intrinsics["distortion"] = [0, 0, 0, 0]
    if kind == "no_confirm":
        intrinsics["confirm_preview_coordinates"] = False
    if kind == "nonfinite":
        points[0]["world_point_m"][0] = float("nan")
    if kind == "huge":
        points[0]["world_point_m"][0] = 100001
    if kind == "duplicate_label":
        points[1]["label"] = points[0]["label"]
    with pytest.raises(ValueError):
        estimate_pose(intrinsics, points, 1024, 768)


@pytest.mark.parametrize("value", [True, "800", float("inf"), float("nan"), 0, -1, 100001])
def test_intrinsics_schema_rejects_non_numeric_or_unbounded_values(value):
    intrinsics, _, _, _ = analytic()
    intrinsics["fx_px"] = value
    with pytest.raises(ValidationError):
        PoseIntrinsics.model_validate(intrinsics)


def test_native_numerical_failure_is_bounded_value_error(monkeypatch):
    intrinsics, points, _, _ = analytic()

    def fail(*args, **kwargs):
        raise np.linalg.LinAlgError("private native detail")

    monkeypatch.setattr(np.linalg, "svd", fail)
    with pytest.raises(ValueError, match="numerically unsupported"):
        estimate_pose(intrinsics, points, 1024, 768)
