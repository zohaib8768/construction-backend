#!/usr/bin/env python3
"""Calibrated synthetic IFC views with a pinned AI-generated concrete texture."""

import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

spec = importlib.util.spec_from_file_location(
    "column_pair", Path(__file__).with_name("build-registration-pair.py")
)
column = importlib.util.module_from_spec(spec)
spec.loader.exec_module(column)
TEXTURE = column.FIXTURE_ROOT / "site-registrations/textured-column/ai-concrete.png"
TEXTURE_HASH = "7407b19ba63dc76177cf3e1a37b5f112290f69e7bcfd8baa8682affc6bfd0a91"
VERSION = "textured-ifc-views/1.0.0"


def render(world, indices, camera, texture):
    """Perspective-correct texture rasterization with an explicit depth buffer."""
    world = np.asarray(world, dtype=float)
    projected = [column.project(point, camera) for point in world]
    screen = np.asarray([p[0] for p in projected])
    depths = np.asarray([p[1] for p in projected])
    canvas = np.full((column.HEIGHT, column.WIDTH, 3), 235, dtype=np.uint8)
    zbuffer = np.full(canvas.shape[:2], np.inf)
    minimum, span = world.min(axis=0), np.ptp(world, axis=0)
    for offset in range(0, len(indices), 3):
        face = indices[offset : offset + 3]
        a, b, c = screen[face]
        left, top = np.maximum(np.floor(screen[face].min(axis=0)).astype(int), [0, 0])
        right, bottom = np.minimum(
            np.ceil(screen[face].max(axis=0)).astype(int),
            [column.WIDTH - 1, column.HEIGHT - 1],
        )
        if right < left or bottom < top:
            continue
        denominator = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(denominator) < 1e-10:
            continue
        yy, xx = np.mgrid[top : bottom + 1, left : right + 1]
        wa = ((b[1] - c[1]) * (xx - c[0]) + (c[0] - b[0]) * (yy - c[1])) / denominator
        wb = ((c[1] - a[1]) * (xx - c[0]) + (a[0] - c[0]) * (yy - c[1])) / denominator
        weights = np.stack([wa, wb, 1 - wa - wb], axis=-1)
        inverse = weights / depths[face]
        inverse_depth = inverse.sum(axis=-1)
        inside = (weights.min(axis=-1) >= -1e-9) & (inverse_depth > 0)
        depth = np.divide(
            1,
            inverse_depth,
            out=np.full_like(inverse_depth, np.inf),
            where=inverse_depth > 0,
        )
        visible = inside & (depth < zbuffer[top : bottom + 1, left : right + 1])
        xyz = np.einsum("ijk,kl->ijl", inverse, world[face]) / np.where(
            inverse_depth[..., None] == 0, 1, inverse_depth[..., None]
        )
        normal = np.cross(
            world[face[1]] - world[face[0]], world[face[2]] - world[face[0]]
        )
        axes = [axis for axis in range(3) if axis != np.argmax(np.abs(normal))]
        coordinates = (xyz[..., axes] - minimum[axes]) / span[axes]
        coords = np.clip(coordinates, 0, 1) * np.array(
            [texture.shape[1] - 1, texture.shape[0] - 1]
        )
        lo = np.floor(coords).astype(int)
        hi = np.minimum(lo + 1, [texture.shape[1] - 1, texture.shape[0] - 1])
        dx, dy = coords[..., 0:1] - lo[..., 0:1], coords[..., 1:2] - lo[..., 1:2]
        sampled = (
            texture[lo[..., 1], lo[..., 0]] * (1 - dx) * (1 - dy)
            + texture[lo[..., 1], hi[..., 0]] * dx * (1 - dy)
            + texture[hi[..., 1], lo[..., 0]] * (1 - dx) * dy
            + texture[hi[..., 1], hi[..., 0]] * dx * dy
        )
        canvas[top : bottom + 1, left : right + 1][visible] = sampled.clip(
            0, 255
        ).astype(np.uint8)[visible]
        zbuffer[top : bottom + 1, left : right + 1][visible] = depth[visible]
    return Image.fromarray(canvas)


def build(output):
    if output.exists():
        raise FileExistsError("Choose a new dataset directory")
    if hashlib.sha256(TEXTURE.read_bytes()).hexdigest() != TEXTURE_HASH:
        raise ValueError("Pinned generated texture changed")
    if hashlib.sha256(column.SOURCE.read_bytes()).hexdigest() != column.SOURCE_HASH:
        raise ValueError("Pinned IFC source changed")
    parsed = column.parse_isolated(column.SOURCE, column.SOURCE_HASH)
    mesh = parsed["viewer"]["meshes"][0]
    world = [
        column.viewer_to_world(
            mesh["positions"][i : i + 3], parsed["viewer"]["origin_m"]
        )
        for i in range(0, len(mesh["positions"]), 3)
    ]
    eye, source_camera = column.camera_for(world)
    triangles = [
        [world[i] for i in mesh["indices"][j : j + 3]]
        for j in range(0, len(mesh["indices"]), 3)
    ]
    selected = [
        i for i, point in enumerate(world) if not column.occluded(eye, point, triangles)
    ]
    with Image.open(TEXTURE) as image:
        texture = np.asarray(image.convert("RGB"), dtype=float)
    output.mkdir()
    views = []
    for name, zoom, roll, occlusion in [
        ("reference", 1.0, 0, False),
        ("zoom-roll", 1.25, 15, False),
        ("wide-roll", 0.8, -15, False),
        ("occluded", 1.25, 15, True),
    ]:
        camera = json.loads(json.dumps(source_camera))
        angle = math.radians(roll)
        rotation = np.array(
            [
                [math.cos(angle), -math.sin(angle), 0],
                [math.sin(angle), math.cos(angle), 0],
                [0, 0, 1],
            ]
        )
        camera["rotation_world_to_camera"] = (
            rotation @ np.array(source_camera["rotation_world_to_camera"])
        ).tolist()
        camera["translation_world_to_camera_m"] = (
            rotation @ np.array(source_camera["translation_world_to_camera_m"])
        ).tolist()
        camera["fx_px"] *= zoom
        camera["fy_px"] *= zoom
        camera["provenance"] = (
            "Synthetic predeclared virtual camera; independently chosen zoom/roll. AI-generated texture on licensed native IFC geometry. No physical camera calibration or real site."
        )
        image = render(world, mesh["indices"], camera, texture)
        pixels = [column.project(world[i], camera)[0] for i in selected]
        box = None
        if occlusion:
            u, v = pixels[0]
            box = [
                math.floor(u) - 18,
                math.floor(v) - 18,
                math.floor(u) + 18,
                math.floor(v) + 18,
            ]
            ImageDraw.Draw(image).rectangle(box, fill=(150, 150, 150))
        # Notice is outside the subject/search regions and present in every view.
        ImageDraw.Draw(image).text(
            (12, 12),
            "SYNTHETIC IFC VIEW - AI TEXTURE - NOT A SITE PHOTO",
            fill=(20, 20, 20),
        )
        image.save(output / f"{name}.png")
        points = []
        for index, pixel in zip(selected, pixels, strict=True):
            visible = box is None or not (
                box[0] <= pixel[0] <= box[2] and box[1] <= pixel[1] <= box[3]
            )
            points.append(
                dict(
                    label=f"V{index}",
                    vertex_index=index,
                    world_point_m=world[index],
                    observed_pixel=pixel if visible else None,
                    matchability="visible" if visible else "unmatchable",
                )
            )
        views.append(
            dict(
                name=name,
                filename=f"{name}.png",
                sha256=hashlib.sha256(
                    (output / f"{name}.png").read_bytes()
                ).hexdigest(),
                calibration=camera,
                points=points,
                declared_zoom=zoom,
                declared_roll_deg=roll,
            )
        )
    bundle = dict(
        schema_version=VERSION,
        is_demo_data=True,
        project_group="buildingsmart-inch-column",
        split="development",
        source_ifc_sha256=column.SOURCE_HASH,
        source_ifc_fixture="ifc/column-straight-rectangle-tessellation.ifc",
        element_key=mesh["element_key"],
        texture_sha256=TEXTURE_HASH,
        views=views,
        limitations=[
            "Synthetic render/AI material; no real project or independent real-world benchmark.",
            "Native geometry and predeclared cameras generate labels; all views stay in one development group.",
            "The occluder is a declared synthetic image-space mask, not physical visibility inference.",
        ],
    )
    (output / "bundle.json").write_text(
        json.dumps(bundle, indent=2, allow_nan=False) + "\n"
    )
    return bundle


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    result = build(parser.parse_args().output)
    print(
        json.dumps(
            {"status": "created", "views": len(result["views"]), "is_demo_data": True}
        )
    )
