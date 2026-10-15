"""Pure IFC occurrence/property/quantity comparison; never a geometry matcher."""

import copy
import math
import re
from collections import Counter, defaultdict

from app.models.ifc_schemas import IfcElementRead, IfcModelRead
from app.models.revision_schemas import (
    ComparisonCounts,
    ComparisonEntry,
    ComparisonResult,
    FieldChange,
)

ENGINE_VERSION = "ifc-revision-diff/1.0.0"
REPORT_VERSION = "ifc-revision-report/1.0.0"
GUID = re.compile(r"[0-3][0-9A-Za-z_$]{21}\Z")
CATEGORIES = ("added", "removed", "changed", "unchanged", "ambiguous", "unmatched")
# Evidence is explicitly scoped: STEP identifiers, hashes, warning text and
# duplicated element labels are provenance, not semantic quantity measurements.
QUANTITY_EVIDENCE = (
    "qset_name",
    "quantity_name",
    "quantity_class",
    "original_value",
    "unit_source",
    "unit_class",
    "unit_name",
    "unit_prefix",
    "unit_factor_to_si",
    "geometry_engine",
    "coordinate_system",
    "precision_m3",
    "arithmetic",
)
ASSUMPTIONS = [
    "Matching requires the same unique valid IFC occurrence GUID in both frozen sources; GUID equality alone does not establish business or physical equivalence.",
    "Scalar properties are matched by exact property-set name, property name and IFC value type; source literal types and values are preserved without unit conversion.",
    "Repeated property-set/name pairs are ambiguous even when their IFC value types differ; no duplicate property is selected or collapsed.",
    "Supported quantities compare normalized SI value/unit/status/method and explicitly retained measurement evidence; no totals, costs or dates are calculated.",
    "Counts describe comparison entries; ambiguous entries can contain multiple source elements. Every source element is accounted for once.",
]
EXCLUSIONS = [
    "Complete geometry, placements, topology and mesh changes are unsupported and are not compared; unchanged means unchanged only within this supported attribute/quantity scope.",
    "Property units, complex/non-scalar properties, type-level inheritance, relationships and source records not retained by the IFC importer are outside the comparison scope.",
    "EXPRESS identifiers, database identifiers, short element display names, storey ordinal, source/file hashes and warning text are excluded from semantic equality. Retained original names and scalar property text may also be truncated or normalized by import; those retained literals are compared with visible import warnings.",
    "No guessed matching by name, class, position or similarity; no automatic quantity, cost or schedule recalculation, baseline mutation, engineering certification or approval.",
]


def _escape(value):
    return str(value).replace("~", "~0").replace("/", "~1")


def _typed(value):
    """Python equality conflates bool/int and int/float; source literals must not."""
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Nonfinite source literals cannot be compared")
    if isinstance(value, dict):
        return ("object", tuple((key, _typed(child)) for key, child in sorted(value.items())))
    if isinstance(value, list):
        return ("array", tuple(_typed(child) for child in value))
    return (type(value).__name__, value)


def _valid_guid(value):
    return isinstance(value, str) and GUID.fullmatch(value) is not None


def _original_guid(element):
    return element.inputs.get("original_guid", element.external_guid)


def _properties(element):
    if len(element.properties) > 100:
        raise ValueError("At most 100 retained scalar properties per source element are supported")
    groups = defaultdict(list)
    for index, prop in enumerate(element.properties):
        if (
            not isinstance(prop.get("set_name"), str)
            or not isinstance(prop.get("name"), str)
            or (prop.get("value_type") is not None and not isinstance(prop["value_type"], str))
            or "value" not in prop
            or not isinstance(prop["value"], (str, int, float, bool, type(None)))
        ):
            raise ValueError("Only retained, explicitly typed scalar IFC properties are supported")
        _typed(prop["value"])
        groups[(prop["set_name"], prop["name"], prop.get("value_type"))].append((index, prop))
    return groups


def _quantity_groups(model):
    if len(model.snapshot.quantities) > 1400:
        raise ValueError("At most 1400 retained source quantity slots are supported")
    element_ids = {element.id for element in model.snapshot.elements}
    groups = defaultdict(lambda: defaultdict(list))
    for index, quantity in enumerate(model.snapshot.quantities):
        if quantity.element_id not in element_ids:
            raise ValueError("Every source quantity must refer to a frozen source element")
        groups[quantity.element_id][quantity.kind].append((index, quantity))
    return groups


def _fields(element: IfcElementRead, index, properties, quantities):
    root = f"/snapshot/elements/{index}"
    fields = {}
    for path, original, fallback in (
        ("/ifc_class", "original_ifc_class", "element_type"),
        ("/name", "original_name", "name"),
    ):
        if original in element.inputs:
            fields[path] = (element.inputs[original], f"{root}/inputs/{original}")
        else:
            fields[path] = (getattr(element, fallback), f"{root}/{fallback}")
    for key in ("storey_guid", "storey_name", "container_name"):
        if key in element.inputs:
            fields[f"/spatial/{key}"] = (element.inputs[key], f"{root}/inputs/{key}")
    for identity, records in properties.items():
        property_index, prop = records[0]
        # JSON encodes null distinctly from a literal IFC type name "null".
        type_key = "null" if identity[2] is None else f"type:{identity[2]}"
        path = "/properties/" + "/".join(_escape(key) for key in (*identity[:2], type_key))
        fields[path] = (prop["value"], f"{root}/properties/{property_index}/value")
    for kind, records in quantities.items():
        quantity_index, quantity = records[0]
        pointer = f"/snapshot/quantities/{quantity_index}"
        path = f"/quantities/{_escape(kind)}"
        for key in ("value", "unit", "status", "method"):
            fields[f"{path}/{key}"] = (getattr(quantity, key), f"{pointer}/{key}")
        for key in QUANTITY_EVIDENCE:
            if key in quantity.inputs:
                fields[f"{path}/evidence/{key}"] = (
                    quantity.inputs[key],
                    f"{pointer}/inputs/{key}",
                )
    return fields


def _changes(before, after):
    changes = []
    for path in sorted(before.keys() | after.keys()):
        before_present, after_present = path in before, path in after
        left, left_pointer = before.get(path, (None, None))
        right, right_pointer = after.get(path, (None, None))
        if before_present == after_present and _typed(left) == _typed(right):
            continue
        changes.append(
            FieldChange(
                path=path,
                before_present=before_present,
                after_present=after_present,
                before=copy.deepcopy(left),
                after=copy.deepcopy(right),
                before_pointer=f"/before{left_pointer}" if left_pointer is not None else None,
                after_pointer=f"/after{right_pointer}" if right_pointer is not None else None,
            )
        )
    return changes


def compare_revisions(before: IfcModelRead, after: IfcModelRead) -> ComparisonResult:
    """Return a deterministic frozen result without I/O or mutating either source."""
    if before.id == after.id:
        raise ValueError("Select two distinct IFC model versions")
    if before.project_id != after.project_id:
        raise ValueError("Both IFC versions must belong to the same project")
    sources = {"before": before, "after": after}
    records, by_guid, properties, quantities = {}, {}, {}, {}
    blocked = set()
    for side, model in sources.items():
        elements = model.snapshot.elements
        if len(elements) > 200 or len({element.id for element in elements}) != len(elements):
            raise ValueError("At most 200 uniquely identified source elements are supported")
        if model.snapshot.model_version_id != model.id:
            raise ValueError("Frozen snapshot must belong to its IFC source version")
        records[side] = {element.id: (index, element) for index, element in enumerate(elements)}
        quantities[side] = _quantity_groups(model)
        properties[side] = {element.id: _properties(element) for element in elements}
        by_guid[side] = defaultdict(list)
        originals = Counter(
            _original_guid(element) for element in elements if _valid_guid(_original_guid(element))
        )
        externals = Counter(
            element.external_guid for element in elements if _valid_guid(element.external_guid)
        )
        blocked.update(guid for guid, count in originals.items() if count > 1)
        blocked.update(guid for guid, count in externals.items() if count > 1)
        for element in elements:
            original = _original_guid(element)
            if _valid_guid(original):
                by_guid[side][original].append(element)
                if element.external_guid is None:
                    # Importer nulls external_guid for collisions with ANY IfcRoot,
                    # including roots outside the physical element snapshot.
                    blocked.add(original)
            elif _valid_guid(element.external_guid):
                by_guid[side][element.external_guid].append(element)
    entries = []
    consumed = {"before": set(), "after": set()}
    warnings = [
        "Human review is required; the supported attribute/quantity diff is not a complete geometry or engineering change assessment."
    ]
    for guid in sorted(blocked):
        left, right = by_guid["before"].get(guid, []), by_guid["after"].get(guid, [])
        if not left and not right:
            continue
        entries.append(
            ComparisonEntry(
                key=f"guid:{guid}",
                category="ambiguous",
                guid=guid,
                reason="duplicate_or_unverified_source_guid",
                before_element_ids=sorted((element.id for element in left), key=str),
                after_element_ids=sorted((element.id for element in right), key=str),
                changes=[],
            )
        )
        consumed["before"].update(element.id for element in left)
        consumed["after"].update(element.id for element in right)
    eligible = {"before": {}, "after": {}}
    for side, model in sources.items():
        for element in model.snapshot.elements:
            if element.id in consumed[side]:
                continue
            original = _original_guid(element)
            if (
                not _valid_guid(element.external_guid)
                or not _valid_guid(original)
                or original != element.external_guid
            ):
                entries.append(
                    ComparisonEntry(
                        key=f"unmatched:{side}:{element.id}",
                        category="unmatched",
                        guid=None,
                        reason="invalid_missing_or_inconsistent_source_guid",
                        before_element_ids=[element.id] if side == "before" else [],
                        after_element_ids=[element.id] if side == "after" else [],
                        changes=[],
                    )
                )
            else:
                eligible[side][element.external_guid] = element
    matched_pairs = 0
    for guid in sorted(eligible["before"].keys() | eligible["after"].keys()):
        left, right = eligible["before"].get(guid), eligible["after"].get(guid)
        category = "added" if left is None else "removed" if right is None else "unchanged"
        reason = "unique_valid_guid" if left and right else "unique_valid_guid_only_in_one_source"
        changes = []
        ambiguous = []
        for side, element in (("before", left), ("after", right)):
            if element is None:
                continue
            property_names = Counter(
                (prop["set_name"], prop["name"]) for prop in element.properties
            )
            if any(
                not prop["set_name"].strip() or not prop["name"].strip()
                for prop in element.properties
            ):
                ambiguous.append("missing_scalar_property_identity")
            if any(count > 1 for count in property_names.values()):
                ambiguous.append("duplicate_scalar_property_identity")
            if any(len(group) > 1 for group in quantities[side][element.id].values()):
                ambiguous.append("duplicate_quantity_kind")
        if ambiguous:
            category, reason = "ambiguous", ";".join(sorted(set(ambiguous)))
        elif left is not None and right is not None:
            matched_pairs += 1
            left_fields = _fields(
                left,
                records["before"][left.id][0],
                properties["before"][left.id],
                quantities["before"][left.id],
            )
            right_fields = _fields(
                right,
                records["after"][right.id][0],
                properties["after"][right.id],
                quantities["after"][right.id],
            )
            changes = _changes(left_fields, right_fields)
            if changes:
                category = "changed"
        entries.append(
            ComparisonEntry(
                key=f"guid:{guid}",
                category=category,
                guid=guid,
                reason=reason,
                before_element_ids=[left.id] if left else [],
                after_element_ids=[right.id] if right else [],
                changes=changes,
            )
        )
    entries.sort(key=lambda entry: entry.key)
    counts = Counter(entry.category for entry in entries)
    blockers = [category for category in ("ambiguous", "unmatched") if counts[category]]
    if counts["ambiguous"]:
        warnings.append(
            "Ambiguous GUID, scalar-property or quantity identities are retained for review; no candidate record was automatically selected or merged."
        )
    if counts["unmatched"]:
        warnings.append(
            "Invalid or missing source GUIDs remain unmatched; no similarity matching was attempted."
        )
    if before.snapshot.engine_version != after.snapshot.engine_version:
        warnings.append(
            "Source import engine versions differ; extraction or quantity-method changes may affect the comparison."
        )
    if any(
        quantity.status == "unavailable"
        for model in sources.values()
        for quantity in model.snapshot.quantities
    ):
        warnings.append(
            "Some source quantities are unavailable; missing measurements are not zero and cannot support a complete impact calculation."
        )
    for side, model in sources.items():
        # Full text stays in the frozen source; avoid duplicating potentially
        # large importer warnings, while making evidence limitations visible.
        if model.warnings:
            warnings.append(
                f"{side.capitalize()} source has {len(model.warnings)} retained import warnings; review the frozen source warnings for truncation, normalization or unsupported evidence."
            )
    return ComparisonResult(
        engine_version=ENGINE_VERSION,
        report_version=REPORT_VERSION,
        before=before.model_copy(deep=True),
        after=after.model_copy(deep=True),
        counts=ComparisonCounts(
            **{category: counts[category] for category in CATEGORIES},
            before_elements=len(before.snapshot.elements),
            after_elements=len(after.snapshot.elements),
            matched_pairs=matched_pairs,
        ),
        entries=entries,
        warnings=warnings,
        assumptions=list(ASSUMPTIONS),
        exclusions=list(EXCLUSIONS),
        recalculation_required=any(
            counts[category] for category in CATEGORIES if category != "unchanged"
        ),
        approval_blockers=blockers,
    )
