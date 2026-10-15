"""Bounded supplied-pose projection; no camera estimation or visual inference.

IFC engineering world coordinates are already SI metres. Camera axes are right,
down, forward. Intrinsics refer to the oriented, rectified saved preview pixels.
"""

import math
from copy import deepcopy

ENGINE_VERSION = "sitetwin-registration/1.0.0"
NEAR_PLANE_M = 1e-6
ROTATION_TOLERANCE = 1e-6
MAX_COORDINATE_M = 100_000


def number(value, name, bound=MAX_COORDINATE_M):
    if type(value) not in (int, float) or abs(value) > bound or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number within ±{bound}")
    return float(value)


def vector(value, length, name, bound=MAX_COORDINATE_M):
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise ValueError(f"{name} must contain exactly {length} numbers")
    return [number(item, name, bound) for item in value]


def validate_calibration(calibration, width, height):
    if (
        type(width) is not int
        or type(height) is not int
        or not (1 <= width <= 4096 and 1 <= height <= 4096 and width * height <= 12_000_000)
    ):
        raise ValueError("Unsupported preview dimensions")
    required = {
        "model",
        "fx_px",
        "fy_px",
        "cx_px",
        "cy_px",
        "rotation_world_to_camera",
        "translation_world_to_camera_m",
        "provenance",
        "confirm_preview_coordinates",
    }
    if not isinstance(calibration, dict) or set(calibration) != required:
        raise ValueError("Provide the complete supported calibration without extra fields")
    if calibration["model"] != "rectified_pinhole":
        raise ValueError("Only rectified pinhole calibration is supported")
    if calibration["confirm_preview_coordinates"] is not True:
        raise ValueError("Confirm calibration describes the oriented rectified preview")
    provenance = calibration["provenance"]
    if not isinstance(provenance, str) or not 1 <= len(provenance.strip()) <= 2000:
        raise ValueError("Explain the source of the supplied calibration")
    fx, fy, cx, cy = [number(calibration[key], key) for key in ("fx_px", "fy_px", "cx_px", "cy_px")]
    if fx <= 0 or fy <= 0 or not (0 <= cx < width and 0 <= cy < height):
        raise ValueError(
            "Focal lengths must be positive and the principal point within the preview"
        )
    raw_rotation = calibration["rotation_world_to_camera"]
    if not isinstance(raw_rotation, (list, tuple)) or len(raw_rotation) != 3:
        raise ValueError("World-to-camera rotation must be 3 by 3")
    rotation = [vector(row, 3, "rotation", 1) for row in raw_rotation]
    for i in range(3):
        for j in range(3):
            dot = math.fsum(rotation[i][k] * rotation[j][k] for k in range(3))
            if abs(dot - int(i == j)) > ROTATION_TOLERANCE:
                raise ValueError("World-to-camera rotation must be orthonormal")
    a, b, c = rotation
    determinant = (
        a[0] * (b[1] * c[2] - b[2] * c[1])
        - a[1] * (b[0] * c[2] - b[2] * c[0])
        + a[2] * (b[0] * c[1] - b[1] * c[0])
    )
    if abs(determinant - 1) > ROTATION_TOLERANCE:
        raise ValueError("World-to-camera rotation must be proper (determinant +1)")
    translation = vector(calibration["translation_world_to_camera_m"], 3, "translation")
    return fx, fy, cx, cy, rotation, translation


def viewer_to_world(vertex, origin):
    """Invert the pinned IFC viewer transform exactly once, retaining world Z up."""
    x, y, z = vector(vertex, 3, "viewer vertex", 200_000)
    ox, oy, oz = vector(origin, 3, "viewer origin")
    return vector([x + ox, oy - z, y + oz], 3, "IFC world vertex")


def project_world_point(world, parameters, width, height):
    """Project one validated SI point using a validated supplied camera."""
    fx, fy, cx, cy, rotation, translation = parameters
    camera = [
        math.fsum(rotation[i][j] * world[j] for j in range(3)) + translation[i] for i in range(3)
    ]
    projected, status = None, "behind_camera"
    if camera[2] > NEAR_PLANE_M:
        projected = [fx * camera[0] / camera[2] + cx, fy * camera[1] / camera[2] + cy]
        status = (
            "projected"
            if 0 <= projected[0] < width and 0 <= projected[1] < height
            else "outside_image"
        )
    return camera, projected, status


def validate_and_project(calibration: dict, points: list[dict], width: int, height: int) -> dict:
    parameters = validate_calibration(calibration, width, height)
    if not isinstance(points, list) or not 4 <= len(points) <= 24:
        raise ValueError("Provide 4–24 labelled IFC vertex correspondences")
    result, labels, vertices = [], set(), set()
    for point in points:
        label, element, index = (
            point.get("label"),
            point.get("element_id"),
            point.get("vertex_index"),
        )
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 100:
            raise ValueError("Each reference point requires a label of 1–100 characters")
        if not isinstance(element, str) or not element or type(index) is not int or index < 0:
            raise ValueError("Each reference point requires a saved element and vertex index")
        if label in labels or (element, index) in vertices:
            raise ValueError("Reference labels and element vertices must be unique")
        labels.add(label)
        vertices.add((element, index))
        world = vector(point.get("world_point_m"), 3, "IFC world vertex")
        measured = vector(point.get("observed_pixel"), 2, "observed pixel")
        if not (0 <= measured[0] < width and 0 <= measured[1] < height):
            raise ValueError("Observed reference pixels must be within the saved preview")
        camera, projected, status = project_world_point(world, parameters, width, height)
        residual = (
            math.hypot(projected[0] - measured[0], projected[1] - measured[1])
            if projected is not None
            else None
        )
        result.append(
            {
                **deepcopy(point),
                "world_point_m": world,
                "observed_pixel": measured,
                "camera_point_m": camera,
                "projected_pixel": projected,
                "residual_px": residual,
                "status": status,
            }
        )
    count = sum(point["status"] == "projected" for point in result)
    complete = count == len(result)
    return {
        "points": result,
        "rmse_px": math.sqrt(math.fsum(point["residual_px"] ** 2 for point in result) / len(result))
        if complete
        else None,
        "max_residual_px": max(point["residual_px"] for point in result) if complete else None,
        "projected_count": count,
        "unsupported_count": len(result) - count,
    }
