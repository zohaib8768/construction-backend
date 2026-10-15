"""Bounded IFC4 extraction. Production invokes this module inside the isolated child."""

import hashlib
import json
import math
import re
import sys
from collections import Counter
from decimal import Decimal, localcontext
from pathlib import Path

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element

ENGINE_VERSION = "ifc-import/1.0.0"
MAX_INPUT_BYTES = 10 * 1024 * 1024
MAX_ENTITIES = 50000
MAX_ELEMENTS = 200
MAX_VERTICES = 250000
MAX_TRIANGLES = 500000
MAX_OUTPUT_BYTES = 32 * 1024 * 1024
MAX_PROPERTIES = 100
VOLUME_CLASSES = ("IfcWall", "IfcSlab", "IfcColumn", "IfcBeam")
VOLUME_QUANTUM = Decimal("0.000000001")
PREFIX_POWERS = {
    None: 0,
    "EXA": 18,
    "PETA": 15,
    "TERA": 12,
    "GIGA": 9,
    "MEGA": 6,
    "KILO": 3,
    "HECTO": 2,
    "DECA": 1,
    "DECI": -1,
    "CENTI": -2,
    "MILLI": -3,
    "MICRO": -6,
    "NANO": -9,
    "PICO": -12,
    "FEMTO": -15,
    "ATTO": -18,
}
UNIT_RULES = {
    "LENGTHUNIT": ("METRE", "m", 1),
    "AREAUNIT": ("SQUARE_METRE", "m2", 2),
    "VOLUMEUNIT": ("CUBIC_METRE", "m3", 3),
}
SLOTS = {
    "net_volume": ("m3", "VOLUMEUNIT", "IfcQuantityVolume", {"NetVolume"}),
    "gross_volume": ("m3", "VOLUMEUNIT", "IfcQuantityVolume", {"GrossVolume"}),
    "net_area": ("m2", "AREAUNIT", "IfcQuantityArea", {"NetArea", "NetSideArea"}),
    "gross_area": ("m2", "AREAUNIT", "IfcQuantityArea", {"GrossArea", "GrossSideArea"}),
    "length": ("m", "LENGTHUNIT", "IfcQuantityLength", {"Length"}),
    "count": ("each", None, "IfcQuantityCount", {"Count"}),
}


class IfcParseError(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message
        super().__init__(message)


def plain(value):
    result = format(value, "f")
    return result.rstrip("0").rstrip(".") if "." in result else result


def finite_decimal(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        raise ValueError("Unsupported numeric value")
    number = Decimal(str(value))
    if not number.is_finite() or number < 0:
        raise ValueError("Finite nonnegative value required")
    return number


def storage_decimal(number):
    normalized = number.normalize()
    decimals = max(0, -normalized.as_tuple().exponent)
    integer_digits = max(1, normalized.adjusted() + 1)
    if decimals > 24 or integer_digits > 24:
        raise ValueError("Quantity exceeds Numeric(48,24) precision")
    return plain(number)


def unit_factor(unit, expected, seen=None):
    if unit is None or unit.UnitType != expected:
        raise ValueError("Missing or dimensionally incompatible declared unit")
    seen = set() if seen is None else set(seen)
    if unit.id() in seen or len(seen) >= 8:
        raise ValueError("Cyclic or excessive unit conversion chain")
    seen.add(unit.id())
    if unit.is_a("IfcSIUnit"):
        name, _, exponent = UNIT_RULES[expected]
        if unit.Name != name or unit.Prefix not in PREFIX_POWERS:
            raise ValueError("Unsupported SI unit")
        return Decimal(1).scaleb(PREFIX_POWERS[unit.Prefix] * exponent)
    if unit.is_a("IfcConversionBasedUnit") and not unit.is_a("IfcConversionBasedUnitWithOffset"):
        factor = unit.ConversionFactor
        value = finite_decimal(factor.ValueComponent.wrappedValue)
        if not 0 < value <= Decimal("1e24"):
            raise ValueError("Unsupported conversion factor")
        result = value * unit_factor(factor.UnitComponent, expected, seen)
        if not Decimal("1e-24") <= result <= Decimal("1e24"):
            raise ValueError("Unsupported normalized unit scale")
        return result
    raise ValueError("Unsupported context-dependent, offset or derived unit")


def unit_evidence(unit, factor=None):
    if unit is None:
        return {
            "unit_express_id": None,
            "unit_class": None,
            "unit_name": None,
            "unit_prefix": None,
            "unit_factor_to_si": None,
        }
    return {
        "unit_express_id": unit.id(),
        "unit_class": unit.is_a(),
        "unit_name": getattr(unit, "Name", None),
        "unit_prefix": getattr(unit, "Prefix", None),
        "unit_factor_to_si": plain(factor) if factor is not None else None,
    }


def text(value, limit, warnings, label):
    value = "" if value is None else str(value)
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        value = "".join(char if ord(char) >= 32 and ord(char) != 127 else " " for char in value)
        warnings.append(
            f"{label}: control characters normalized for display; original source retained"
        )
    if len(value) > limit:
        warnings.append(
            f"{label}: display value truncated to {limit} characters; original source retained"
        )
    return value[:limit]


def definitions(element):
    return sorted(
        [
            relationship.RelatingPropertyDefinition
            for relationship in element.IsDefinedBy
            if relationship.is_a("IfcRelDefinesByProperties")
            and relationship.RelatingPropertyDefinition.is_a("IfcPropertySetDefinition")
        ],
        key=lambda item: item.id(),
    )


def properties(element, warnings):
    result = []
    for definition in definitions(element):
        if not definition.is_a("IfcPropertySet"):
            continue
        for prop in sorted(definition.HasProperties, key=lambda item: item.id()):
            if len(result) >= MAX_PROPERTIES:
                raise IfcParseError("resource_limit", "IFC property limit exceeded")
            if not prop.is_a("IfcPropertySingleValue"):
                warnings.append(
                    f"#{prop.id()}: unsupported non-scalar property retained only in source"
                )
                continue
            nominal = prop.NominalValue
            value = nominal.wrappedValue if nominal is not None else None
            if isinstance(value, float) and not math.isfinite(value):
                warnings.append(f"#{prop.id()}: nonfinite property unavailable")
                value = None
            if isinstance(value, str):
                value = text(value, 2000, warnings, f"Property #{prop.id()}")
            elif value is not None and not isinstance(value, (int, float, bool)):
                warnings.append(f"#{prop.id()}: unsupported property value unavailable")
                value = None
            result.append(
                {
                    "set_name": text(definition.Name, 200, warnings, "Property set"),
                    "set_express_id": definition.id(),
                    "name": text(prop.Name, 200, warnings, "Property name"),
                    "express_id": prop.id(),
                    "value": value,
                    "value_type": nominal.is_a() if nominal is not None else None,
                }
            )
    return result


def quantity_candidates(element, warnings):
    result = {kind: [] for kind in SLOTS}
    total = 0
    for definition in definitions(element):
        if not definition.is_a("IfcElementQuantity"):
            continue
        is_base = bool(
            definition.Name
            and definition.Name.startswith("Qto_")
            and definition.Name.endswith("BaseQuantities")
        )
        for quantity in sorted(definition.Quantities, key=lambda item: item.id()):
            total += 1
            if total > 100:
                raise IfcParseError("resource_limit", "IFC quantity-set limit exceeded")
            matched = False
            for kind, (_, _, _, names) in SLOTS.items():
                if quantity.Name in names and is_base:
                    result[kind].append((definition, quantity))
                    matched = True
            if not matched:
                warnings.append(
                    f"#{quantity.id()}: quantity {quantity.Name!s} is outside the supported occurrence base-quantity slots"
                )
    return result


def quantities(element, project_units, warnings):
    candidates = quantity_candidates(element, warnings)
    result = []
    for kind, (unit_name, unit_type, quantity_class, _) in SLOTS.items():
        values = candidates[kind]
        value, method = None, "No supported occurrence base quantity"
        inputs = {
            "element_express_id": element.id(),
            "qset_express_id": None,
            "qset_name": None,
            "quantity_express_id": None,
            "quantity_name": None,
            "quantity_class": None,
            "original_value": None,
            "unit_source": None,
            **unit_evidence(None),
        }
        notes = []
        if len(values) > 1:
            notes.append("Ambiguous repeated base quantities; no automatic selection or sum")
            inputs["candidate_express_ids"] = ",".join(str(item.id()) for _, item in values)
        elif len(values) == 1:
            definition, quantity = values[0]
            inputs.update(
                qset_express_id=definition.id(),
                qset_name=definition.Name,
                quantity_express_id=quantity.id(),
                quantity_name=quantity.Name,
                quantity_class=quantity.is_a(),
            )
            try:
                if not quantity.is_a(quantity_class):
                    raise ValueError("Quantity class does not match semantic slot")
                original = finite_decimal(quantity[3])
                inputs["original_value"] = plain(original)
                if unit_type is None:
                    if quantity.Unit is not None:
                        raise ValueError("Explicit count unit is unsupported")
                    factor = Decimal(1)
                    inputs.update(unit_source="dimensionless IFC count", unit_factor_to_si="1")
                else:
                    explicit = quantity.Unit
                    options = project_units.get(unit_type, [])
                    if explicit is None and len(options) != 1:
                        raise ValueError("Missing or ambiguous project unit")
                    selected = explicit if explicit is not None else options[0]
                    factor = unit_factor(selected, unit_type)
                    inputs.update(
                        unit_source="quantity override"
                        if explicit is not None
                        else "project assignment",
                        **unit_evidence(selected, factor),
                    )
                value = storage_decimal(original * factor)
                method = (
                    "Declared occurrence IFC base quantity * validated explicit unit factor to SI"
                )
            except (ValueError, ArithmeticError, AttributeError, IndexError):
                notes.append(
                    "Authored quantity is invalid, exceeds precision, or has unsupported/missing units; no value inferred"
                )
        elif kind == "count":
            value = "1"
            method = (
                "Observed unique EXPRESS element entity count; not a material or assembly count"
            )
            inputs.update(original_value="1", unit_source="observed entity", unit_factor_to_si="1")
        if value is None:
            notes.append(f"{kind}: unavailable; no missing value replaced with zero")
        if kind in {"net_volume", "gross_volume", "net_area", "gross_area"} and value is not None:
            notes.append(
                "Review gross/net scope and overlapping element quantities before assigning prices; these quantities are not additive by default"
            )
        result.append(
            {
                "kind": kind,
                "value": value,
                "unit": unit_name,
                "status": "available" if value is not None else "unavailable",
                "source_type": "ifc",
                "method": method,
                "inputs": inputs,
                "warnings": notes,
            }
        )
    return result


def mesh_volume(element, vertices, indices):
    if not any(element.is_a(kind) for kind in VOLUME_CLASSES):
        return None, "Geometry volume is unsupported for this IFC class"
    if element.IsDecomposedBy:
        return (
            None,
            "Aggregate element geometry is not used for volume to avoid duplicated child scope",
        )
    edges, directions = Counter(), Counter()
    anchor = tuple(vertices[:3])
    terms = []
    for a, b, c in zip(indices[::3], indices[1::3], indices[2::3], strict=True):
        if len({a, b, c}) != 3:
            return None, "Degenerate triangles prevent geometry-volume calculation"
        for u, v in ((a, b), (b, c), (c, a)):
            edge = tuple(sorted((u, v)))
            edges[edge] += 1
            directions[edge] += 1 if u < v else -1
        points = [tuple(vertices[3 * i + j] - anchor[j] for j in range(3)) for i in (a, b, c)]
        p, q, r = points
        terms.append(
            (
                p[0] * (q[1] * r[2] - q[2] * r[1])
                + p[1] * (q[2] * r[0] - q[0] * r[2])
                + p[2] * (q[0] * r[1] - q[1] * r[0])
            )
            / 6
        )
    if any(count != 2 or directions[edge] != 0 for edge, count in edges.items()):
        return (
            None,
            "Mesh is not a closed, consistently oriented two-manifold; geometry volume unavailable",
        )
    value = abs(math.fsum(terms))
    if not math.isfinite(value) or value <= 0:
        return None, "Mesh volume is nonpositive or nonfinite"
    try:
        return storage_decimal(Decimal(str(value)).quantize(VOLUME_QUANTUM)), None
    except ArithmeticError:
        return None, "Mesh volume exceeds supported precision"


def geometry(element, settings, geometry_allowed, warnings):
    if not geometry_allowed:
        warnings.append(
            "Geometry unavailable: missing, ambiguous or unsupported declared project length unit"
        )
        return None
    if element.Representation is None:
        warnings.append("Geometry unavailable: IFC element has no representation")
        return None
    try:
        shape = ifcopenshell.geom.create_shape(settings, element)
        vertices, indices = list(shape.geometry.verts), list(shape.geometry.faces)
    except Exception:
        warnings.append(
            "Geometry unavailable: native IFC tessellation failed; authored quantities remain separately available"
        )
        return None
    if len(vertices) % 3 or len(indices) % 3 or not vertices or not indices:
        warnings.append("Geometry unavailable: empty or malformed native mesh")
        return None
    if len(vertices) // 3 > MAX_VERTICES or len(indices) // 3 > MAX_TRIANGLES:
        raise IfcParseError("resource_limit", "IFC geometry limit exceeded")
    if any(
        not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > 1e9 for v in vertices
    ):
        warnings.append("Geometry unavailable: nonfinite or excessive world coordinates")
        return None
    if any(not isinstance(i, int) or i < 0 or i >= len(vertices) // 3 for i in indices):
        warnings.append("Geometry unavailable: invalid native triangle indices")
        return None
    return vertices, indices


def _parse_ifc(path):
    raw = Path(path).read_bytes()
    source_hash = hashlib.sha256(raw).hexdigest()
    if not raw or len(raw) > MAX_INPUT_BYTES:
        raise IfcParseError("resource_limit", "IFC source file limit exceeded")
    if not raw.lstrip().startswith(b"ISO-10303-21;") or b"END-ISO-10303-21;" not in raw[-1024:]:
        raise IfcParseError("invalid_ifc", "Upload a complete plain IFC STEP file")
    try:
        model = ifcopenshell.open(str(path))
    except Exception as exc:
        raise IfcParseError("invalid_ifc", "IFC STEP parsing failed") from exc
    if model.schema != "IFC4":
        raise IfcParseError("unsupported_schema", "Only IFC4 is supported for this importer")
    entities = 0
    for _ in model:
        entities += 1
        if entities > MAX_ENTITIES:
            raise IfcParseError("resource_limit", "IFC entity limit exceeded")
    projects = model.by_type("IfcProject")
    if len(projects) != 1:
        raise IfcParseError("invalid_ifc", "IFC must declare exactly one project")
    project = projects[0]
    project_units = {}
    if project.UnitsInContext is not None:
        for unit in project.UnitsInContext.Units:
            project_units.setdefault(getattr(unit, "UnitType", None), []).append(unit)
    warnings, units = [], {}
    for unit_type in UNIT_RULES:
        assigned = project_units.get(unit_type, [])
        factor = None
        if len(assigned) == 1:
            try:
                factor = unit_factor(assigned[0], unit_type)
            except (ValueError, AttributeError, ArithmeticError):
                pass
        units[unit_type] = {
            "status": "available" if factor is not None else "unavailable",
            "assignment_count": len(assigned),
            **unit_evidence(assigned[0] if len(assigned) == 1 else None, factor),
        }
        if factor is None:
            warnings.append(
                f"{unit_type}: declared project unit is missing, ambiguous or unsupported"
            )
    source_elements = sorted(
        [item for item in model.by_type("IfcElement") if not item.is_a("IfcFeatureElement")],
        key=lambda item: item.id(),
    )
    if not source_elements:
        raise IfcParseError("invalid_ifc", "IFC contains no supported physical element entities")
    if len(source_elements) > MAX_ELEMENTS:
        raise IfcParseError("resource_limit", "IFC physical element limit exceeded")
    guid_counts = Counter(item.GlobalId for item in model.by_type("IfcRoot"))
    storeys = sorted(model.by_type("IfcBuildingStorey"), key=lambda item: item.id())
    storey_numbers = {storey.id(): index + 1 for index, storey in enumerate(storeys)}
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    settings.set("convert-back-units", False)
    settings.set("weld-vertices", True)
    elements, meshes = [], []
    vertices_total = triangles_total = 0
    for element in source_elements:
        notes = []
        guid = element.GlobalId
        external_guid = guid
        if not isinstance(guid, str) or not re.fullmatch(r"[0-3][0-9A-Za-z_$]{21}", guid):
            notes.append("Invalid or missing source GUID; EXPRESS identity retained for review")
            external_guid = None
        elif guid_counts[guid] != 1:
            notes.append(
                "Duplicate source GUID; no merging or semantic matching, EXPRESS identities retained"
            )
            external_guid = None
        key = f"ifc:{element.id()}"
        name = text(element.Name or element.is_a(), 100, notes, f"Element #{element.id()} name")
        try:
            container = ifcopenshell.util.element.get_container(element)
            storey = ifcopenshell.util.element.get_container(element, ifc_class="IfcBuildingStorey")
        except Exception:
            container = storey = None
            notes.append("Spatial containment unavailable or ambiguous")
        inputs = {
            "express_id": element.id(),
            "original_guid": guid,
            "original_name": text(element.Name, 2000, notes, "Original element name"),
            "container_express_id": container.id() if container is not None else None,
            "container_name": text(container.Name, 200, notes, "Container")
            if container is not None
            else None,
            "storey_express_id": storey.id() if storey is not None else None,
            "storey_guid": storey.GlobalId if storey is not None else None,
            "storey_name": text(storey.Name, 200, notes, "Storey") if storey is not None else None,
            "placement_express_id": element.ObjectPlacement.id()
            if element.ObjectPlacement is not None
            else None,
            "geometry_units": "SI metres; world placements applied by IfcOpenShell",
        }
        props = properties(element, notes)
        qs = quantities(element, project_units, notes)
        for quantity in qs:
            quantity["inputs"].update(
                element_name=name,
                ifc_class=element.is_a(),
                express_id=element.id(),
                source_guid=guid,
                source_hash=source_hash,
            )
        mesh = geometry(element, settings, units["LENGTHUNIT"]["status"] == "available", notes)
        volume, volume_warning = None, "Geometry unavailable; no geometry-volume calculation"
        if mesh is not None:
            verts, indices = mesh
            vertices_total += len(verts) // 3
            triangles_total += len(indices) // 3
            if vertices_total > MAX_VERTICES or triangles_total > MAX_TRIANGLES:
                raise IfcParseError("resource_limit", "IFC total geometry limit exceeded")
            volume, volume_warning = mesh_volume(element, verts, indices)
            meshes.append(
                {
                    "express_id": element.id(),
                    "element_key": key,
                    "ifc_guid": external_guid,
                    "ifc_class": element.is_a(),
                    "name": name,
                    "positions": verts,
                    "indices": indices,
                    "color": [0.44, 0.62, 0.57, 1.0],
                }
            )
        qs.append(
            {
                "kind": "geometry_volume",
                "value": volume,
                "unit": "m3",
                "status": "available" if volume is not None else "unavailable",
                "source_type": "ifc",
                "method": "Approximate signed tetrahedron sum on closed consistently oriented native body mesh; rounded to 1e-9 m3",
                "inputs": {
                    "element_express_id": element.id(),
                    "element_name": name,
                    "ifc_class": element.is_a(),
                    "express_id": element.id(),
                    "source_guid": guid,
                    "source_hash": source_hash,
                    "geometry_engine": f"IfcOpenShell/{ifcopenshell.version}",
                    "coordinate_system": "ifc_world_z_up",
                    "precision_m3": "0.000000001",
                    "arithmetic": "native float triangulation; math.fsum; decimal output rounding",
                },
                "warnings": [volume_warning]
                if volume_warning
                else [
                    "Approximate geometry volume; 1e-9 m3 is output rounding precision, not a measured accuracy guarantee; self-intersections/material overlaps are not validated"
                ],
            }
        )
        element_type = text(element.is_a(), 30, notes, "IFC class")
        if element_type != element.is_a():
            inputs["original_ifc_class"] = element.is_a()
        elements.append(
            {
                "key": key,
                "express_id": element.id(),
                "external_guid": external_guid,
                "element_type": element_type,
                "name": name,
                "storey": storey_numbers.get(storey.id()) if storey is not None else None,
                "geometry": {
                    "primitive": "mesh" if mesh is not None else "unavailable",
                    "render": mesh is not None,
                },
                "source_type": "ifc",
                "method": "IFC occurrence element extraction; EXPRESS identity preserved",
                "inputs": inputs,
                "properties": props,
                "quantities": qs,
                "warnings": notes,
            }
        )
        warnings.extend(f"#{element.id()}: {note}" for note in notes)
    origin = [0.0, 0.0, 0.0]
    if meshes:
        for axis in range(3):
            lows = [min(mesh["positions"][axis::3]) for mesh in meshes]
            highs = [max(mesh["positions"][axis::3]) for mesh in meshes]
            origin[axis] = (min(lows) + max(highs)) / 2
        for mesh in meshes:
            world = mesh["positions"]
            mesh["positions"] = [
                coordinate
                for x, y, z in zip(world[::3], world[1::3], world[2::3], strict=True)
                for coordinate in (x - origin[0], z - origin[2], -(y - origin[1]))
            ]
    available = sum(q["status"] == "available" for e in elements for q in e["quantities"])
    result = {
        "schema": "IFC4",
        "engine_version": ENGINE_VERSION,
        "source_hash": source_hash,
        "coordinate_system": "ifc_world_z_up",
        "canonical_unit_system": "SI",
        "parameters": {
            "ifcopenshell_version": ifcopenshell.version,
            "source_units": units,
            "native_entities": entities,
            "project_express_id": project.id(),
            "project_name": text(project.Name, 200, warnings, "IFC project name"),
            "storeys": [
                {
                    "express_id": storey.id(),
                    "name": text(storey.Name, 200, warnings, "Storey name"),
                    "guid": storey.GlobalId,
                    "source_elevation": str(storey.Elevation)
                    if storey.Elevation is not None
                    else None,
                }
                for storey in storeys
            ],
            "mesh_vertices": vertices_total,
            "mesh_triangles": triangles_total,
            "map_conversion_count": len(model.by_type("IfcMapConversion")),
            "quantity_policy": "Seven slots: six authored/count slots plus distinct approximate geometry_volume",
        },
        "assumptions": [
            "Occurrence IFC4 entities are model-assisted source records; human review is required",
            "Native geometry is SI world metres with placements applied once; viewer coordinates are recentered and rotated from IFC Z-up to Three.js Y-up",
            "World coordinates mean the IFC engineering placement frame; geographic CRS/map conversion reprojection is not performed",
            "Viewer colors are neutral display colors; source material appearance and specifications are not interpreted",
            "Authored quantities use Decimal(str(native parsed value)) and explicit validated unit factors; original STEP source and entity references retain source precision",
            "Observed count is one physical EXPRESS entity, not material/assembly/productivity scope; mappings must explicitly review overlapping gross/net quantities",
        ],
        "exclusions": [
            "IFC2x3/IFC4x3, IFC XML/ZIP, external resource fetching and IFC geometry edits",
            "Inherited type quantities, custom/complex Qto semantics and inferred units or missing quantities",
            "Geometry volume outside wall/slab/column/beam closed oriented meshes, AABB takeoff, self-intersection/material validation and engineering certification",
            "Openings and other feature elements are omitted from physical entity pricing; native opening cuts still apply to represented bodies",
        ],
        "warnings": list(dict.fromkeys(warnings)),
        "coverage": {
            "elements": len(elements),
            "rendered": len(meshes),
            "geometry_unavailable": len(elements) - len(meshes),
            "quantity_available": available,
            "quantity_unavailable": len(elements) * 7 - available,
        },
        "elements": elements,
        "viewer": {
            "schema": "ifc-mesh/1.0.0",
            "engine_version": ENGINE_VERSION,
            "source_hash": source_hash,
            "coordinate_system": "local_x_width_y_up_z_depth",
            "origin_m": origin,
            "world_to_view": "(x-originX,z-originZ,-(y-originY))",
            "meshes": meshes,
        },
    }
    if len(json.dumps(result, allow_nan=False, separators=(",", ":")).encode()) > MAX_OUTPUT_BYTES:
        raise IfcParseError("resource_limit", "IFC parser output limit exceeded")
    return result


def parse_ifc(path) -> dict:
    with localcontext() as context:
        context.prec = 100
        return _parse_ifc(path)


def main():
    from app.models.ifc_sandbox import restrict_process

    source, output = map(Path, sys.argv[1:3])
    try:
        restrict_process(source, output.parent)
        result = parse_ifc(source)
    except IfcParseError as exc:
        output.write_text(json.dumps({"error_code": exc.code, "error_message": exc.message}))
        return 1
    except Exception as exc:
        code = getattr(exc, "code", "parser_failure")
        output.write_text(
            json.dumps({"error_code": code, "error_message": "Isolated IFC parser failed"})
        )
        return 1
    output.write_text(json.dumps(result, allow_nan=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
