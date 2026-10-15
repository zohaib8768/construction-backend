"""Actual source geometry and pixels, distinct from invented record fixtures."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from PIL import Image

from app.sitetwin.registration_engine import validate_and_project

spec = importlib.util.spec_from_file_location(
    "pair_builder", Path(__file__).parents[1] / "build-registration-pair.py"
)
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
PAIR_ROOT = builder.FIXTURE_ROOT / "site-registrations/rendered-column"


def pair():
    return json.loads((PAIR_ROOT / "pair.json").read_text())


def test_pair_is_small_licensed_synthetic_and_hashes_real_asset_bytes():
    value = pair()
    assert value["is_demo_data"] is True and value["split"] == "development"
    assert (
        value["source_ifc"]["license"] == value["derived_assets_license"] == "CC-BY-4.0"
    )
    assert value["source_ifc"]["modified"] is False
    assert (
        hashlib.sha256(builder.SOURCE.read_bytes()).hexdigest()
        == value["source_ifc"]["sha256"]
    )
    assert (PAIR_ROOT / "source.ifc").read_bytes() == builder.SOURCE.read_bytes()
    assert (
        hashlib.sha256((PAIR_ROOT / "SOURCE_LICENSE.txt").read_bytes()).hexdigest()
        == value["source_license_notice"]["sha256"]
    )
    for key in ("image", "label_overlay"):
        data = (PAIR_ROOT / value[key]["file"]).read_bytes()
        assert len(data) < 20000
        assert hashlib.sha256(data).hexdigest() == value[key]["sha256"]
    assert len(value["points"]) == 7
    assert value["calibration_labels"] == []
    assert value["evaluation_labels"] == [p["label"] for p in value["points"]]


def test_pair_regenerates_from_native_sandbox_geometry_without_changes(tmp_path):
    folder = tmp_path / "new-pair"
    value = builder.build(folder)
    assert value == pair()
    for filename in (
        "pair.json",
        "render.png",
        "labels.png",
        "source.ifc",
        "SOURCE_LICENSE.txt",
    ):
        assert (folder / filename).read_bytes() == (PAIR_ROOT / filename).read_bytes()


def test_authored_inch_corners_and_application_projection_agree():
    value = pair()
    corners = {
        (round(x * 0.0254, 10), round(y * 0.0254, 10), round(z * 0.0254, 10))
        for x in (428, 436)
        for y in (284, 292)
        for z in (48, 168)
    }
    points = []
    for point in value["points"]:
        assert tuple(round(n, 10) for n in point["world_point_m"]) in corners
        assert point["element_key"] == "ifc:71"
        assert 0 <= point["vertex_index"] < 8
        points.append(
            {
                key: point[key]
                for key in ("label", "vertex_index", "world_point_m", "observed_pixel")
            }
            | {"element_id": "synthetic-native-reference"}
        )
    computed = validate_and_project(value["calibration"], points, 512, 384)
    assert computed["unsupported_count"] == 0
    assert computed["rmse_px"] < 1e-9
    for original, projected in zip(value["points"], computed["points"], strict=True):
        assert original["observed_pixel"] == pytest.approx(
            projected["projected_pixel"], abs=1e-9
        )


def test_render_contains_geometry_at_labelled_corners_without_baked_label_markers():
    value = pair()
    with Image.open(PAIR_ROOT / "render.png") as image:
        assert image.size == (512, 384) and image.mode == "RGB"
        assert not image.getexif()
        for point in value["points"]:
            u, v = map(round, point["observed_pixel"])
            assert any(
                image.getpixel((u + x, v + y)) != (242, 245, 248)
                for x in range(-2, 3)
                for y in range(-2, 3)
            )
        with Image.open(PAIR_ROOT / "labels.png") as overlay:
            assert overlay.tobytes() != image.tobytes()


def test_segment_visibility_rejects_hidden_points_but_not_endpoint_faces():
    triangle = [[-1, -1, 1], [1, -1, 1], [0, 1, 1]]
    assert builder.occluded([0, 0, 0], [0, 0, 2], [triangle])
    assert not builder.occluded([0, 0, 0], [0, 0, 1], [triangle])
    assert not builder.occluded([0, 0, 0], [3, 0, 2], [triangle])


def test_modified_source_refuses_generation_without_output(tmp_path, monkeypatch):
    source = tmp_path / "modified.ifc"
    source.write_bytes(builder.SOURCE.read_bytes() + b"modified")
    monkeypatch.setattr(builder, "SOURCE", source)
    folder = tmp_path / "output"
    with pytest.raises(ValueError, match="checksum mismatch"):
        builder.build(folder)
    assert not folder.exists()


def test_renderer_refuses_unrelated_geometry():
    with pytest.raises(ValueError, match="eight-corner"):
        builder.render([], [], {}, [0, 0, 0])


def test_existing_pair_is_not_overwritten_or_reparsed(tmp_path, monkeypatch):
    folder = tmp_path / "existing"
    folder.mkdir()
    (folder / "keep.txt").write_text("retain")

    def forbidden(*_):
        raise AssertionError("No native parse should run for an existing destination")

    monkeypatch.setattr(builder, "parse_isolated", forbidden)
    with pytest.raises(FileExistsError):
        builder.build(folder)
    assert (folder / "keep.txt").read_text() == "retain"
