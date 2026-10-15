#!/usr/bin/env python3
"""Build a tiny synthetic, calibrated image of the pinned licensed IFC column."""

import argparse
import hashlib
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

from app.models.ifc_sandbox import parse_isolated
from app.sitetwin.registration_engine import viewer_to_world

VERSION = "rendered-ifc-pair/1.0.0"
FIXTURE_ROOT = (
    Path("/fixtures")
    if Path("/fixtures").is_dir()
    else Path(__file__).resolve().parents[1] / "fixtures"
)
SOURCE = FIXTURE_ROOT / "ifc/column-straight-rectangle-tessellation.ifc"
SOURCE_HASH = "58bb9b2cae96edf2c368de95f526650f3f282e4e7fc37c0065c501bdbeed00a1"
SOURCE_URL = "https://github.com/buildingSMART/Certification-datasets/blob/80d976a9b193a26a8e928c3e79bff67af1de68a8/IFC%204.0.2.1%20%28IFC%204%20ADD2%20TC1%29/ISO%20Spec%20-%20ReferenceView_V1.2/column-straight-rectangle-tessellation.ifc"
WIDTH, HEIGHT = 512, 384


def cross(a, b):
    return [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def subtract(a, b):
    return [x - y for x, y in zip(a, b, strict=True)]


def normalized(vector):
    length = math.sqrt(dot(vector, vector))
    if length < 1e-12:
        raise ValueError("Degenerate synthetic camera or triangle")
    return [value / length for value in vector]


def camera_for(points):
    centre = [
        (min(p[i] for p in points) + max(p[i] for p in points)) / 2 for i in range(3)
    ]
    eye = [centre[i] + offset for i, offset in enumerate((4.0, -6.0, 2.0))]
    forward = normalized(subtract(centre, eye))
    right = normalized(cross(forward, [0, 0, 1]))
    down = cross(forward, right)
    rotation = [right, down, forward]
    return eye, {
        "model": "rectified_pinhole",
        "fx_px": 650.0,
        "fy_px": 650.0,
        "cx_px": WIDTH / 2,
        "cy_px": HEIGHT / 2,
        "rotation_world_to_camera": rotation,
        "translation_world_to_camera_m": [-dot(row, eye) for row in rotation],
        "provenance": "Synthetic virtual pinhole camera, generated from a chosen eye/target before image labels. No real camera, lens distortion, photograph or fitted pose. Pixel coordinates refer to the full 512x384 rendered image. IFC source: buildingSMART International Ltd., CC BY 4.0; attribution and pinned source retained beside this pair.",
        "confirm_preview_coordinates": True,
    }


def project(point, camera):
    """Renderer projection, independent of the application projection function."""
    transformed = [
        dot(row, point) + offset
        for row, offset in zip(
            camera["rotation_world_to_camera"],
            camera["translation_world_to_camera_m"],
            strict=True,
        )
    ]
    if transformed[2] <= 0:
        raise ValueError("The fixed virtual scene must be in front of the camera")
    return [
        camera["fx_px"] * transformed[0] / transformed[2] + camera["cx_px"],
        camera["fy_px"] * transformed[1] / transformed[2] + camera["cy_px"],
    ], transformed[2]


def occluded(eye, point, triangles):
    """Two-sided segment/triangle intersection, excluding the reference endpoint."""
    direction = subtract(point, eye)
    for a, b, c in triangles:
        edge1, edge2 = subtract(b, a), subtract(c, a)
        p = cross(direction, edge2)
        determinant = dot(edge1, p)
        if abs(determinant) < 1e-12:
            continue
        offset = subtract(eye, a)
        u = dot(offset, p) / determinant
        q = cross(offset, edge1)
        v = dot(direction, q) / determinant
        t = dot(edge2, q) / determinant
        if (
            -1e-9 <= u <= 1 + 1e-9
            and v >= -1e-9
            and u + v <= 1 + 1e-9
            and 1e-8 < t < 1 - 1e-8
        ):
            return True
    return False


def render(world, indices, camera, eye):
    # The pinned source is a convex box: far-to-near triangle painting is sufficient.
    # This is intentionally not a general mesh renderer or a photorealistic scene.
    if len(world) != 8 or len(indices) != 36:
        raise ValueError(
            "This small renderer supports only the pinned eight-corner column"
        )
    image = Image.new("RGB", (WIDTH, HEIGHT), (242, 245, 248))
    draw = ImageDraw.Draw(image)
    projected = [project(point, camera) for point in world]
    faces = [indices[i : i + 3] for i in range(0, len(indices), 3)]
    faces.sort(key=lambda face: sum(projected[i][1] for i in face), reverse=True)
    centre = [
        (min(p[i] for p in world) + max(p[i] for p in world)) / 2 for i in range(3)
    ]
    for face in faces:
        a, b, c = [world[i] for i in face]
        normal = normalized(cross(subtract(b, a), subtract(c, a)))
        face_centre = [(a[i] + b[i] + c[i]) / 3 for i in range(3)]
        if dot(normal, subtract(face_centre, centre)) < 0:
            normal = [-value for value in normal]
        if dot(normal, subtract(eye, face_centre)) <= 0:
            continue
        brightness = 0.45 + 0.45 * abs(dot(normal, normalized([1, -2, 3])))
        color = tuple(int(channel * brightness) for channel in (140, 178, 193))
        draw.polygon([tuple(projected[i][0]) for i in face], fill=color)
    draw.text((12, 12), "SYNTHETIC IFC RENDER - NOT A SITE PHOTO", fill=(30, 40, 55))
    draw.text((12, HEIGHT - 24), "buildingSMART column / CC BY 4.0", fill=(30, 40, 55))
    return image


def build(output):
    if output.exists():
        raise FileExistsError(
            "Choose a new directory; existing pairs are never overwritten"
        )
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != SOURCE_HASH:
        raise ValueError("Pinned IFC source checksum mismatch")
    parsed = parse_isolated(SOURCE, SOURCE_HASH)
    mesh = parsed["viewer"]["meshes"][0]
    world = [
        viewer_to_world(mesh["positions"][i : i + 3], parsed["viewer"]["origin_m"])
        for i in range(0, len(mesh["positions"]), 3)
    ]
    eye, camera = camera_for(world)
    triangles = [
        [world[i] for i in mesh["indices"][j : j + 3]]
        for j in range(0, len(mesh["indices"]), 3)
    ]
    labels = []
    for index, point in enumerate(world):
        pixel, _ = project(point, camera)
        if (
            not occluded(eye, point, triangles)
            and 0 <= pixel[0] < WIDTH
            and 0 <= pixel[1] < HEIGHT
        ):
            labels.append(
                {
                    "label": f"V{index}",
                    "element_key": mesh["element_key"],
                    "vertex_index": index,
                    "world_point_m": point,
                    "observed_pixel": pixel,
                    "label_method": "Exact virtual-camera projection of a native mesh vertex; synthetic ray visibility only",
                }
            )
    if len(labels) < 4:
        raise ValueError(
            "The fixed scene must expose at least four labelled reference corners"
        )
    image = render(world, mesh["indices"], camera, eye)
    overlay = image.copy()
    draw = ImageDraw.Draw(overlay)
    for upper in (True, False):
        group = sorted(
            [
                point
                for point in labels
                if (point["observed_pixel"][1] < HEIGHT / 2) == upper
            ],
            key=lambda point: point["observed_pixel"][0],
        )
        for index, point in enumerate(group):
            u, v = point["observed_pixel"]
            x = WIDTH / 2 + (index - (len(group) - 1) / 2) * 54
            y = 36 if upper else HEIGHT - 48
            draw.line((u, v, x + 6, y + (12 if upper else 0)), fill=(180, 75, 20))
            draw.ellipse((u - 2, v - 2, u + 2, v + 2), outline=(200, 60, 0))
            draw.text((x, y), point["label"], fill=(160, 40, 0))
    output.mkdir()  # Never overwrite a prepared pair.
    (output / "source.ifc").write_bytes(SOURCE.read_bytes())
    (output / "SOURCE_LICENSE.txt").write_bytes(
        (SOURCE.parent / "LICENSE").read_bytes()
    )
    image.save(output / "render.png", compress_level=6)
    overlay.save(output / "labels.png", compress_level=6)
    pair = {
        "schema_version": "synthetic-ifc-image-pair/1.0.0",
        "generator_version": VERSION,
        "is_demo_data": True,
        "project_group": "buildingsmart-inch-column",
        "split": "development",
        "source_ifc": {
            "file": "source.ifc",
            "fixture": "ifc/column-straight-rectangle-tessellation.ifc",
            "sha256": SOURCE_HASH,
            "author": "buildingSMART International Ltd.",
            "license": "CC-BY-4.0",
            "source_url": SOURCE_URL,
            "modified": False,
        },
        "derived_assets_license": "CC-BY-4.0",
        "source_license_notice": {
            "file": "SOURCE_LICENSE.txt",
            "sha256": hashlib.sha256(
                (output / "SOURCE_LICENSE.txt").read_bytes()
            ).hexdigest(),
        },
        "ifc_engine_version": parsed["engine_version"],
        "native_viewer_content_hash": hashlib.sha256(
            json.dumps(
                parsed["viewer"], sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode()
        ).hexdigest(),
        "image": {
            "file": "render.png",
            "width": WIDTH,
            "height": HEIGHT,
            "sha256": hashlib.sha256((output / "render.png").read_bytes()).hexdigest(),
        },
        "label_overlay": {
            "file": "labels.png",
            "sha256": hashlib.sha256((output / "labels.png").read_bytes()).hexdigest(),
        },
        "calibration": camera,
        "points": labels,
        "calibration_labels": [],
        "evaluation_labels": [point["label"] for point in labels],
        "label_provenance": "Generated from the actual pinned native mesh and an independently specified virtual camera. No image label was used to fit the camera. Renderer and application share pinhole mathematics; this is synthetic workflow consistency, not independent real-world accuracy. All views of this source belong to one development group, with no held-out project.",
        "limitations": [
            "Synthetic shaded render, not a photograph or real construction site",
            "No detection, pose fitting, real sensor calibration, progress or accuracy certification",
            "Known virtual labels are ground truth by construction; no independent measurement or real-project holdout",
        ],
    }
    (output / "pair.json").write_text(
        json.dumps(pair, indent=2, allow_nan=False) + "\n"
    )
    return pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="New directory for the small synthetic pair",
    )
    args = parser.parse_args()
    pair = build(args.output)
    print(
        json.dumps(
            {
                "status": "created",
                "is_demo_data": True,
                "labelled_points": len(pair["points"]),
                "source_sha256": SOURCE_HASH,
            }
        )
    )


if __name__ == "__main__":
    main()
