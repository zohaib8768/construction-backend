"""Bounded native-mesh ray samples, independent of AI or photo appearance.

Eight triangle centroids per selected element at most. Results describe only
those samples against retained model triangles, never full or real-site visibility.
Near-plane crossing and incomplete geometry fail closed rather than guessing.
"""

import numpy as np

from app.sitetwin.registration_engine import (
    NEAR_PLANE_M,
    validate_calibration,
    viewer_to_world,
)

MAX_TRIANGLES = 20000
MAX_SAMPLES = 8


def camera_meshes(meshes, origin, rotation, translation):
    transformed, triangles, owners = {}, [], []
    count = 0
    for element_id, mesh in meshes.items():
        positions, indices = mesh.get("positions"), mesh.get("indices")
        if (
            not isinstance(positions, list)
            or not positions
            or len(positions) % 3
            or not isinstance(indices, list)
            or not indices
            or len(indices) % 3
            or any(type(i) is not int or not 0 <= i < len(positions) // 3 for i in indices)
        ):
            raise ValueError("Visibility requires valid saved triangle indices and positions")
        count += len(indices) // 3
        if count > MAX_TRIANGLES:
            raise ValueError("Visibility exceeds the supported 20000-triangle budget")
        world = np.asarray(
            [viewer_to_world(positions[i : i + 3], origin) for i in range(0, len(positions), 3)]
        )
        camera = world @ np.asarray(rotation).T + np.asarray(translation)
        native_triangles = camera[np.asarray(indices).reshape(-1, 3)]
        transformed[element_id] = (camera, native_triangles)
        triangles.append(native_triangles)
        owners.extend([element_id] * len(native_triangles))
    if not triangles:
        raise ValueError("Visibility requires saved native triangle meshes")
    return transformed, np.concatenate(triangles), np.asarray(owners)


def sample_visible(point, triangles, owners, element_id):
    """Two-sided Möller–Trumbore intersections along a camera-to-centroid ray."""
    edge1, edge2 = triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]
    h = np.cross(np.broadcast_to(point, edge2.shape), edge2)
    determinant = np.einsum("ij,ij->i", edge1, h)
    valid = np.abs(determinant) > 1e-12
    inv = np.zeros_like(determinant)
    np.divide(1, determinant, out=inv, where=valid)
    s = -triangles[:, 0]
    u = inv * np.einsum("ij,ij->i", s, h)
    q = np.cross(s, edge1)
    v = inv * (q @ point)
    distance = inv * np.einsum("ij,ij->i", edge2, q)
    hits = valid & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (distance > 0)
    # Other elements at the same depth are ambiguous and do not establish visibility.
    blockers = hits & (owners != element_id) & (distance <= 1 + 1e-7)
    # Self-occluded back-face samples are not counted as visible either.
    self_blocked = hits & (owners == element_id) & (distance < 1 - 1e-7)
    own_surface = hits & (owners == element_id) & (np.abs(distance - 1) <= 1e-7)
    return bool(np.any(own_surface)) and not bool(np.any(blockers | self_blocked))


def candidates(calibration, meshes, origin, selected, width, height):
    fx, fy, cx, cy, rotation, translation = validate_calibration(calibration, width, height)
    transformed, triangles, owners = camera_meshes(meshes, origin, rotation, translation)
    result = []
    for element_id, ifc_class in selected:
        record = dict(
            element_id=element_id,
            ifc_class=ifc_class,
            projected_bounds_px=None,
            geometry_status="unsupported",
            sampled_count=0,
            visible_sample_count=0,
            assessment="not_assessed",
        )
        if element_id not in transformed:
            result.append(record)
            continue
        vertices, native_triangles = transformed[element_id]
        if np.max(vertices[:, 2]) <= NEAR_PLANE_M:
            record["geometry_status"] = "behind_camera"
        elif np.min(vertices[:, 2]) <= NEAR_PLANE_M:
            pass  # No unsupported near-plane clipping or invented projected bounds.
        else:
            pixels = vertices[:, :2] / vertices[:, 2, None] * [fx, fy] + [cx, cy]
            lower, upper = np.min(pixels, axis=0), np.max(pixels, axis=0)
            if upper[0] < 0 or upper[1] < 0 or lower[0] >= width or lower[1] >= height:
                record["geometry_status"] = "outside_image"
            else:
                record["projected_bounds_px"] = [
                    float(max(0, lower[0])),
                    float(max(0, lower[1])),
                    float(min(width - 1, upper[0])),
                    float(min(height - 1, upper[1])),
                ]
                centroids = native_triangles.mean(axis=1)
                projected = centroids[:, :2] / centroids[:, 2, None] * [fx, fy] + [cx, cy]
                inside = (
                    (projected[:, 0] >= 0)
                    & (projected[:, 0] < width)
                    & (projected[:, 1] >= 0)
                    & (projected[:, 1] < height)
                )
                samples = centroids[inside]
                if len(samples):
                    samples = samples[
                        np.linspace(0, len(samples) - 1, min(MAX_SAMPLES, len(samples)), dtype=int)
                    ]
                    visible = sum(
                        sample_visible(point, triangles, owners, element_id) for point in samples
                    )
                    record.update(
                        geometry_status="sampled_visible" if visible else "sampled_occluded",
                        sampled_count=len(samples),
                        visible_sample_count=visible,
                    )
        result.append(record)
    # Large same-class projection overlap cannot establish identity from appearance.
    for record in result:
        bounds = record["projected_bounds_px"]
        if record["geometry_status"] != "sampled_visible" or bounds is None:
            continue
        for other in result:
            box = other["projected_bounds_px"]
            if other is record or box is None or record["ifc_class"] != other["ifc_class"]:
                continue
            intersection = max(0, min(bounds[2], box[2]) - max(bounds[0], box[0])) * max(
                0, min(bounds[3], box[3]) - max(bounds[1], box[1])
            )
            union = (
                (bounds[2] - bounds[0]) * (bounds[3] - bounds[1])
                + (box[2] - box[0]) * (box[3] - box[1])
                - intersection
            )
            if union > 0 and intersection / union >= 0.5:
                record["assessment"] = "ambiguous"
    return result
