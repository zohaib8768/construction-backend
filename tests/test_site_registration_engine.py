"""Synthetic, independently calculated projection checks; no site accuracy evidence."""

from copy import deepcopy

import pytest

from app.sitetwin.registration_engine import validate_and_project, viewer_to_world


def fixture():
    calibration = {
        "model": "rectified_pinhole",
        "fx_px": 40,
        "fy_px": 40,
        "cx_px": 48,
        "cy_px": 32,
        "rotation_world_to_camera": [[1, 0, 0], [0, 0, -1], [0, 1, 0]],
        "translation_world_to_camera_m": [0, 0, 5],
        "provenance": "Synthetic analytic projection; no camera or site photograph",
        "confirm_preview_coordinates": True,
    }
    # World Z up -> image up. World Y points forward. No engine is used to
    # generate expected image positions: each equals K*(R*X+t)/depth.
    points = [
        {
            "label": "A",
            "element_id": "synthetic",
            "vertex_index": 0,
            "world_point_m": [0, 0, 0],
            "observed_pixel": [48, 32],
        },
        {
            "label": "B",
            "element_id": "synthetic",
            "vertex_index": 1,
            "world_point_m": [1, 0, 0],
            "observed_pixel": [56, 32],
        },
        {
            "label": "C",
            "element_id": "synthetic",
            "vertex_index": 2,
            "world_point_m": [0, 0, 1],
            "observed_pixel": [48, 24],
        },
        {
            "label": "D",
            "element_id": "synthetic",
            "vertex_index": 3,
            "world_point_m": [0, 3, 0],
            "observed_pixel": [48, 32],
        },
    ]
    return calibration, points


def test_independent_projection_axes_depth_si_and_no_input_mutation():
    calibration, points = fixture()
    before = deepcopy((calibration, points))
    result = validate_and_project(calibration, points, 96, 64)
    assert (calibration, points) == before
    assert [point["projected_pixel"] for point in result["points"]] == [
        [48, 32],
        [56, 32],
        [48, 24],
        [48, 32],
    ]
    assert result["points"][3]["camera_point_m"] == [0, 0, 8]
    assert result["rmse_px"] == result["max_residual_px"] == 0
    assert result["projected_count"] == 4 and result["unsupported_count"] == 0


def test_nonzero_residual_and_rmse_use_euclidean_pixels():
    calibration, points = fixture()
    points[0]["observed_pixel"] = [51, 36]  # independently known 3-4-5 residual
    result = validate_and_project(calibration, points, 96, 64)
    assert result["points"][0]["residual_px"] == 5
    assert result["max_residual_px"] == 5
    assert result["rmse_px"] == 2.5


@pytest.mark.parametrize(
    "world,status",
    [
        ([0, -6, 0], "behind_camera"),
        ([0, -5, 0], "behind_camera"),
        ([100, 0, 0], "outside_image"),
        ([6, 0, 0], "outside_image"),
    ],
)
def test_unsupported_projection_never_reports_partial_aggregate(world, status):
    calibration, points = fixture()
    points[0]["world_point_m"] = world
    result = validate_and_project(calibration, points, 96, 64)
    point = result["points"][0]
    assert point["status"] == status
    assert (point["projected_pixel"] is None) == (status == "behind_camera")
    assert (point["residual_px"] is None) == (status == "behind_camera")
    assert result["projected_count"] == 3 and result["unsupported_count"] == 1
    assert result["rmse_px"] is None and result["max_residual_px"] is None


@pytest.mark.parametrize(
    "key,value",
    [
        ("fx_px", 0),
        ("fy_px", -1),
        ("fx_px", True),
        ("fx_px", "40"),
        ("fx_px", 10**1000),
        ("fx_px", float("nan")),
        ("fy_px", float("inf")),
        ("cx_px", 96),
        ("cy_px", 64),
        ("cx_px", -0.01),
        ("model", "distorted_pinhole"),
        ("confirm_preview_coordinates", 1),
        ("provenance", " "),
        ("translation_world_to_camera_m", [0, 0, 100001]),
        ("rotation_world_to_camera", [[1, 0, 0], [0, 1, 0], [0, 0, -1]]),
        ("rotation_world_to_camera", [[1, 0, 0], [0, 1, 0], [0, 0.1, 1]]),
        ("rotation_world_to_camera", [[1, 0, 0]]),
    ],
)
def test_invalid_supplied_calibrations_rejected(key, value):
    calibration, points = fixture()
    calibration[key] = value
    with pytest.raises(ValueError):
        validate_and_project(calibration, points, 96, 64)


@pytest.mark.parametrize("width,height", [(0, 64), (96, 0), (4097, 64), (4000, 4000), (True, 64)])
def test_invalid_preview_size_rejected(width, height):
    calibration, points = fixture()
    with pytest.raises(ValueError):
        validate_and_project(calibration, points, width, height)


@pytest.mark.parametrize(
    "field,value",
    [
        ("observed_pixel", [96, 0]),
        ("observed_pixel", [0, 64]),
        ("observed_pixel", [False, 0]),
        ("world_point_m", [0, 0, float("nan")]),
        ("world_point_m", [0, 0, 100001]),
        ("vertex_index", True),
    ],
)
def test_invalid_reference_points_rejected(field, value):
    calibration, points = fixture()
    points[0][field] = value
    with pytest.raises(ValueError):
        validate_and_project(calibration, points, 96, 64)


def test_duplicate_and_missing_points_and_unsupported_distortion_rejected():
    calibration, points = fixture()
    for invalid in [points[:3], points * 7, points[:3] + [deepcopy(points[0])]]:
        with pytest.raises(ValueError):
            validate_and_project(calibration, invalid, 96, 64)
    calibration["distortion"] = [0, 0, 0, 0]
    with pytest.raises(ValueError):
        validate_and_project(calibration, points, 96, 64)


def test_viewer_recenter_rotation_inverse_with_nonzero_origin():
    assert viewer_to_world([2, 4, -3], [100, 200, 300]) == [102, 203, 304]
    # Millimetre IFC import conversion happened before mesh creation; no second
    # unit conversion is applied here.
    assert viewer_to_world([0.001, 0.003, -0.002], [1, 2, 3]) == [1.001, 2.002, 3.003]
    with pytest.raises(ValueError):
        viewer_to_world([0, 0, 0], [100001, 0, 0])


def test_versioned_analytic_fixture_independently_pins_inch_column_and_canvas():
    import hashlib
    import json
    from pathlib import Path

    fixtures = Path("/fixtures")
    if not fixtures.exists():
        fixtures = Path(__file__).resolve().parents[1] / "fixtures"
    raw = (fixtures / "site-registrations/analytic-column.json").read_bytes()
    assert (
        hashlib.sha256(raw).hexdigest()
        == "203233c704556ec2be6e94a4cec25f2cda6cd9aa36b592b7c9c0965056cb5235"
    )
    data = json.loads(raw)
    assert data["is_demo_data"] is True
    for kind, path in [
        ("ifc", "ifc/column-straight-rectangle-tessellation.ifc"),
        ("photo", "site-observations/synthetic-grid.png"),
    ]:
        assert (
            hashlib.sha256((fixtures / path).read_bytes()).hexdigest()
            == data[f"{kind}_source_hash"]
        )
    assert {tuple(point["world_point_m"]) for point in data["expected_corners"]} == {
        (x, y, z) for x in (10.8712, 11.0744) for y in (7.2136, 7.4168) for z in (1.2192, 4.2672)
    }
    points = [
        {"label": str(index), "element_id": "analytic", "vertex_index": index, **point}
        for index, point in enumerate(data["expected_corners"])
    ]
    result = validate_and_project(
        data["calibration"], points, data["image_width"], data["image_height"]
    )
    assert result["unsupported_count"] == 0
    assert result["rmse_px"] < 1e-12
    for actual, expected in zip(result["points"], data["expected_corners"], strict=True):
        assert actual["projected_pixel"] == pytest.approx(expected["observed_pixel"], abs=1e-12)
