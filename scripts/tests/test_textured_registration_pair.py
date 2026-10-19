"""Calibrated generated views test native-source consistency, not real-site accuracy."""

import hashlib
import importlib.util
import json
import math
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

spec = importlib.util.spec_from_file_location(
    "textured_pair", Path(__file__).parents[1] / "build-textured-registration-pair.py"
)
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)
FIXTURES = generator.column.FIXTURE_ROOT
BUNDLE_ROOT = FIXTURES / "site-registrations/textured-column/views"


def test_generated_texture_and_rendered_views_regenerate_exactly(tmp_path):
    assert (
        hashlib.sha256(generator.TEXTURE.read_bytes()).hexdigest()
        == generator.TEXTURE_HASH
    )
    output = tmp_path / "regenerated"
    generated = generator.build(output)
    assert generated == json.loads((BUNDLE_ROOT / "bundle.json").read_text())
    for view in generated["views"]:
        raw = (output / view["filename"]).read_bytes()
        assert raw == (BUNDLE_ROOT / view["filename"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == view["sha256"]
    assert generated["is_demo_data"] is True and generated["split"] == "development"
    assert len(generated["views"]) == 4


def test_existing_output_refused_before_parsing(tmp_path, monkeypatch):
    monkeypatch.setattr(
        generator.column, "parse_isolated", lambda *_: pytest.fail("must not parse")
    )
    with pytest.raises(FileExistsError):
        generator.build(tmp_path)


def test_texture_tampering_refused_before_native_parse(tmp_path, monkeypatch):
    texture = tmp_path / "changed.png"
    texture.write_bytes(b"tampered")
    monkeypatch.setattr(generator, "TEXTURE", texture)
    monkeypatch.setattr(
        generator.column, "parse_isolated", lambda *_: pytest.fail("must not parse")
    )
    with pytest.raises(ValueError, match="texture"):
        generator.build(tmp_path / "new")


def test_native_ifc_projection_and_known_virtual_camera_correspondence():
    from app.sitetwin.registration_engine import (
        project_world_point,
        validate_calibration,
    )

    bundle = json.loads((BUNDLE_ROOT / "bundle.json").read_text())
    assert bundle["source_ifc_sha256"] == generator.column.SOURCE_HASH
    for view in bundle["views"]:
        camera = validate_calibration(view["calibration"], 512, 384)
        for point in view["points"]:
            _, projected, status = project_world_point(
                point["world_point_m"], camera, 512, 384
            )
            assert status == "projected"
            if point["matchability"] == "visible":
                assert projected == pytest.approx(point["observed_pixel"], abs=1e-9)
            else:
                assert point["observed_pixel"] is None
    assert any(
        p["matchability"] == "unmatchable" for p in bundle["views"][-1]["points"]
    )


def test_actual_generated_native_views_record_errors_and_abstentions():
    from app.sitetwin.match_engine import match_pixels

    bundle = json.loads((BUNDLE_ROOT / "bundle.json").read_text())
    reference = bundle["views"][0]
    points = [
        {
            "label": p["label"],
            "element_id": "synthetic-native-column",
            "vertex_index": p["vertex_index"],
            "world_point_m": p["world_point_m"],
        }
        for p in reference["points"]
    ]
    pixels = [p["observed_pixel"] for p in reference["points"]]
    with Image.open(BUNDLE_ROOT / reference["filename"]) as image:
        source = np.asarray(image.convert("L"))
    proposed, abstained, incorrect, unmatchable_proposals = 0, 0, 0, 0
    errors = []
    for view in bundle["views"][1:]:
        with Image.open(BUNDLE_ROOT / view["filename"]) as image:
            target = np.asarray(image.convert("L"))
        result = match_pixels(view["calibration"], points, pixels, source, target)
        for prediction, truth in zip(result["points"], view["points"], strict=True):
            if prediction["status"] != "proposed":
                abstained += 1
                assert prediction["observed_pixel"] is None
            else:
                proposed += 1
                if truth["matchability"] == "unmatchable":
                    unmatchable_proposals += 1
                else:
                    error = math.dist(
                        prediction["observed_pixel"], truth["observed_pixel"]
                    )
                    errors.append(error)
                    incorrect += error > 2.0
    # Honest pinned development diagnostics, including errors above the 2px scoring rule.
    assert proposed == 6 and abstained == 15
    assert incorrect == 2 and unmatchable_proposals == 0
    assert 2.09 < max(errors) < 2.10
