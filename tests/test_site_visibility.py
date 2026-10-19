"""Analytic native triangle rays only, not a real-photo accuracy evaluation."""

import copy

import pytest

from app.sitetwin.visibility_engine import candidates


def camera():
    return dict(
        model="rectified_pinhole",
        fx_px=40,
        fy_px=40,
        cx_px=50,
        cy_px=50,
        rotation_world_to_camera=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        translation_world_to_camera_m=[0, 0, 0],
        provenance="Synthetic camera",
        confirm_preview_coordinates=True,
    )


def mesh(depth=4, x=0):
    # Viewer x,y,z => world x,-z,y. One triangle facing the synthetic camera.
    return dict(positions=[x - 1, depth, 1, x + 1, depth, 1, x, depth, -1], indices=[0, 1, 2])


def run(meshes, selected=None, calibration=None):
    return candidates(
        calibration or camera(),
        meshes,
        [0, 0, 0],
        selected or [(key, "IfcColumn") for key in meshes],
        100,
        100,
    )


def test_visible_native_triangle_and_projection_without_mutation():
    meshes = {"front": mesh()}
    before = copy.deepcopy(meshes)
    result = run(meshes)[0]
    assert result["geometry_status"] == "sampled_visible"
    assert result["projected_bounds_px"] == [40, 40, 60, 60]
    assert result["sampled_count"] == result["visible_sample_count"] == 1
    assert meshes == before and run(meshes)[0] == result


def test_other_native_surface_blocks_far_triangle():
    results = run({"near": mesh(2), "far": mesh(4)}, [("near", "IfcWall"), ("far", "IfcColumn")])
    assert [r["geometry_status"] for r in results] == ["sampled_visible", "sampled_occluded"]
    assert results[1]["visible_sample_count"] == 0


def test_competing_same_class_projections_abstain_even_if_one_is_occluded():
    result = run({"near": mesh(3), "far": mesh(4)})
    assert result[0]["assessment"] == "ambiguous"


@pytest.mark.parametrize("depth,x,status", [(-4, 0, "behind_camera"), (4, 100, "outside_image")])
def test_out_of_view(depth, x, status):
    result = run({"element": mesh(depth, x)})[0]
    assert result["geometry_status"] == status
    assert result["sampled_count"] == 0 and result["projected_bounds_px"] is None


def test_near_plane_crossing_and_degenerate_faces_do_not_claim_visibility():
    crossing = mesh()
    crossing["positions"][1] = -1
    assert run({"element": crossing})[0]["geometry_status"] == "unsupported"
    degenerate = mesh()
    degenerate["indices"] = [0, 0, 0]
    assert run({"element": degenerate})[0]["visible_sample_count"] == 0


@pytest.mark.parametrize("indices", [[0, 1], [0, 1, 3], [True, 1, 2], [-1, 1, 2], [], [0.0, 1, 2]])
def test_invalid_indices_fail_closed(indices):
    with pytest.raises(ValueError, match="indices"):
        run({"element": mesh() | {"indices": indices}})


def test_triangle_budget_and_sample_budget():
    with pytest.raises(ValueError, match="budget"):
        run({"element": mesh() | {"indices": [0, 1, 2] * 20001}})
    record = run({"element": mesh() | {"indices": [0, 1, 2] * 20}})[0]
    assert record["sampled_count"] == record["visible_sample_count"] == 8


def test_bad_rotation_or_nonfinite_mesh_fails_closed():
    invalid = camera()
    invalid["rotation_world_to_camera"][0][0] = 2
    with pytest.raises(ValueError):
        run({"element": mesh()}, calibration=invalid)
    with pytest.raises(ValueError):
        run({"element": mesh() | {"positions": [float("nan"), 4, 1] * 3}})
