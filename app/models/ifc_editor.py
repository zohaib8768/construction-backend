"""Trusted CLI only: bounded native IFC edit inside the existing Linux sandbox."""

import base64
import hashlib
import json
import math
import sys
from pathlib import Path

import ifcopenshell
import ifcopenshell.util.placement
import numpy as np

from app.models.edit_schemas import ENGINE_VERSION
from app.models.ifc_parser import MAX_INPUT_BYTES, IfcParseError, parse_ifc
from app.models.ifc_sandbox import restrict_process

TOLERANCE_M = 1e-7
ALLOWED_INVERSES = {
    "IfcRelContainedInSpatialStructure",
    "IfcRelDefinesByProperties",
    "IfcRelDefinesByType",
    "IfcRelAssociatesMaterial",
    "IfcRelAssociatesClassification",
}


class Unsupported(ValueError):
    pass


def world_meshes(parsed):
    origin = parsed["viewer"]["origin_m"]
    return {
        mesh["element_key"]: {
            "indices": mesh["indices"],
            "world": np.array(
                [
                    [x + origin[0], -z + origin[1], y + origin[2]]
                    for x, y, z in zip(
                        mesh["positions"][::3],
                        mesh["positions"][1::3],
                        mesh["positions"][2::3],
                        strict=True,
                    )
                ]
            ),
        }
        for mesh in parsed["viewer"]["meshes"]
    }


def volume(element):
    quantity = next(q for q in element["quantities"] if q["kind"] == "geometry_volume")
    if quantity["status"] != "available" or float(quantity["value"]) <= 0:
        raise Unsupported("A positive closed native geometry volume is required")
    return quantity["value"]


def validate_change(before, after, selected_key, delta):
    if before["parameters"]["source_units"] != after["parameters"]["source_units"]:
        raise Unsupported("Declared units changed during native serialization")
    old_elements = {e["key"]: e for e in before["elements"]}
    new_elements = {e["key"]: e for e in after["elements"]}
    old_meshes, new_meshes = world_meshes(before), world_meshes(after)
    if (
        set(old_elements) != set(new_elements)
        or set(old_meshes) != set(old_elements)
        or set(new_meshes) != set(old_elements)
    ):
        raise Unsupported("Every physical element must retain a native mesh and identity")
    max_error = 0.0
    for key, old in old_elements.items():
        new = new_elements[key]
        for field in ("external_guid", "element_type", "name", "storey", "properties"):
            if old[field] != new[field]:
                raise Unsupported("Element identity or authored properties changed")
        a, b = old_meshes[key], new_meshes[key]
        if a["indices"] != b["indices"] or a["world"].shape != b["world"].shape:
            raise Unsupported("Native mesh topology changed")
        expected = a["world"] + (delta if key == selected_key else 0)
        error = float(np.max(np.abs(b["world"] - expected)))
        max_error = max(max_error, error)
        if error > TOLERANCE_M:
            raise Unsupported("Native vertices do not preserve the requested isolated translation")
        for q, other in zip(old["quantities"], new["quantities"], strict=True):
            if (q["kind"], q["unit"], q["status"]) != (
                other["kind"],
                other["unit"],
                other["status"],
            ):
                raise Unsupported("Quantity scope changed")
            if q["kind"] == "geometry_volume" and q["value"] is not None:
                if not math.isclose(
                    float(q["value"]), float(other["value"]), rel_tol=1e-8, abs_tol=1e-8
                ):
                    raise Unsupported("Native geometry volume changed")
            elif q["value"] != other["value"]:
                raise Unsupported("Authored quantities changed")
    old_volume, new_volume = volume(old_elements[selected_key]), volume(new_elements[selected_key])
    return {
        "all_element_count": len(old_elements),
        "other_elements_unchanged": len(old_elements) - 1,
        "selected_vertex_count": len(old_meshes[selected_key]["world"]),
        "selected_world_bounds_before_m": [
            old_meshes[selected_key]["world"].min(axis=0).tolist(),
            old_meshes[selected_key]["world"].max(axis=0).tolist(),
        ],
        "selected_world_bounds_after_m": [
            new_meshes[selected_key]["world"].min(axis=0).tolist(),
            new_meshes[selected_key]["world"].max(axis=0).tolist(),
        ],
        "selected_volume_before_m3": old_volume,
        "selected_volume_after_m3": new_volume,
        "max_vertex_error_m": max_error,
        "vertex_tolerance_m": TOLERANCE_M,
        "volume_absolute_tolerance_m3": 1e-8,
        "volume_relative_tolerance": 1e-8,
        "authored_quantities_unchanged": True,
        "topology_unchanged": True,
        "native_version": ifcopenshell.version,
        "quantity_engine": "ifc-import/1.0.0",
        "coordinate_system": "ifc_world_z_up",
        "structural_analysis": "unsupported",
    }


def translate(source, output_directory, operation):
    before = parse_ifc(source)
    model = ifcopenshell.open(str(source))
    delta = np.asarray(operation["translation_m"], dtype=float)
    if (
        delta.shape != (3,)
        or not np.isfinite(delta).all()
        or max(abs(delta)) > 10
        or max(abs(delta)) < 0.0001
    ):
        raise Unsupported("Translation must be finite, nonzero and within ten metres per axis")
    selected = model.by_id(operation["express_id"])
    selected_key = f"ifc:{selected.id()}"
    if (
        selected.is_a() != "IfcColumn"
        or not next(e for e in before["elements"] if e["key"] == selected_key)["external_guid"]
    ):
        raise Unsupported("Only uniquely identified IFC4 IfcColumn occurrences are supported")
    if model.by_type("IfcMapConversion"):
        raise Unsupported("Georeferenced models are unsupported for placement editing")
    if any(ref.is_a() not in ALLOWED_INVERSES for ref in model.get_inverse(selected)):
        raise Unsupported(
            "Connected, decomposed, nested, opened or other referenced columns are unsupported"
        )
    placement = selected.ObjectPlacement
    chain, seen, placements = placement, set(), []
    while chain is not None:
        if (
            chain.id() in seen
            or len(seen) >= 32
            or not chain.is_a("IfcLocalPlacement")
            or chain.RelativePlacement is None
            or not chain.RelativePlacement.is_a("IfcAxis2Placement3D")
            or chain.RelativePlacement.Location is None
        ):
            raise Unsupported("Only bounded acyclic 3D local placement chains are supported")
        seen.add(chain.id())
        placements.append(chain)
        chain = chain.PlacementRelTo
    if placement is None or any(
        ref.is_a("IfcLocalPlacement") for ref in model.get_inverse(placement)
    ):
        raise Unsupported("A column placement with dependent child placements is unsupported")
    units = before["parameters"]["source_units"]["LENGTHUNIT"]
    if units["status"] != "available":
        raise Unsupported("One supported declared length unit is required")
    factor = float(units["unit_factor_to_si"])
    parent = ifcopenshell.util.placement.get_local_placement(placement.PlacementRelTo)
    rotation = parent[:3, :3]
    for node in placements:
        matrix = ifcopenshell.util.placement.get_local_placement(node)
        basis = matrix[:3, :3]
        if (
            not np.isfinite(matrix).all()
            or not np.allclose(basis.T @ basis, np.eye(3), atol=1e-10, rtol=0)
            or not math.isclose(float(np.linalg.det(basis)), 1, abs_tol=1e-10)
        ):
            raise Unsupported("Finite rigid placement transforms are required at every chain node")
    volume(next(e for e in before["elements"] if e["key"] == selected_key))
    old_entities = {item.id(): item.to_string() for item in model}
    relative = placement.RelativePlacement
    if relative.Location is None:
        raise Unsupported("An explicit placement location is required")
    coordinates = np.asarray(relative.Location.Coordinates, dtype=float)
    if (
        coordinates.shape != (3,)
        or not np.isfinite(coordinates).all()
        or not math.isfinite(factor)
        or factor <= 0
    ):
        raise Unsupported("A finite explicit three-dimensional placement and unit are required")
    moved = coordinates + rotation.T @ delta / factor
    point = model.create_entity("IfcCartesianPoint", Coordinates=tuple(float(v) for v in moved))
    axis = model.create_entity(
        "IfcAxis2Placement3D",
        Location=point,
        Axis=relative.Axis,
        RefDirection=relative.RefDirection,
    )
    selected.ObjectPlacement = model.create_entity(
        "IfcLocalPlacement", PlacementRelTo=placement.PlacementRelTo, RelativePlacement=axis
    )
    if any(
        model.by_id(key).to_string() != value
        for key, value in old_entities.items()
        if key != selected.id()
    ):
        raise Unsupported("An unrelated IFC entity changed")
    edited = output_directory / "edited.ifc"
    model.write(str(edited))
    if edited.stat().st_size > MAX_INPUT_BYTES:
        raise Unsupported("Edited IFC exceeds the native input limit")
    after = parse_ifc(edited)
    validation = validate_change(before, after, selected_key, delta)
    raw = edited.read_bytes()
    return {
        "source_hash": before["source_hash"],
        "status": "validated",
        "reason": None,
        "engine_version": ENGINE_VERSION,
        "output_hash": hashlib.sha256(raw).hexdigest(),
        "validation": validation,
        "edited_base64": base64.b64encode(raw).decode("ascii"),
    }


def main():
    source, output = map(Path, sys.argv[1:3])
    try:
        operation = json.loads(sys.argv[3])
        restrict_process(source, output.parent)
        result = translate(source, output.parent, operation)
    except Unsupported as exc:
        result = {
            "source_hash": hashlib.sha256(source.read_bytes()).hexdigest(),
            "status": "unsupported",
            "reason": str(exc),
            "output_hash": None,
            "validation": {},
        }
    except IfcParseError as exc:
        result = {"error_code": exc.code}
    except Exception:
        result = {"error_code": "parser_failure"}
    output.write_text(json.dumps(result, allow_nan=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
