"""Synthetic domain fixtures; no IFC parser, database or business figures needed."""

import copy
import json
from datetime import UTC, datetime
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.models.ifc_schemas import IfcModelRead
from app.models.revision_diff import compare_revisions
from app.models.revision_schemas import ComparisonInput, ComparisonResult


def uid(value):
    return UUID(int=value)


def guid(value):
    return f"0{value:021d}"


def scalar(value, *, name="Reference", set_name="Pset/Synthetic~fixture", value_type="IfcLabel"):
    return dict(
        set_name=set_name,
        set_express_id=500,
        name=name,
        express_id=501,
        value=value,
        value_type=value_type,
    )


def source(version, specifications):
    elements, quantities = [], []
    for ordinal, spec in enumerate(specifications):
        identity = spec.get("guid", guid(ordinal + 1))
        element_id = uid(version * 1000 + ordinal + 1)
        express_id = version * 100 + ordinal + 1
        inputs = dict(
            original_guid=identity,
            original_name="Synthetic occurrence",
            storey_guid=guid(999),
            storey_name="Synthetic storey",
            container_name="Synthetic storey",
        ) | spec.get("inputs", {})
        element = dict(
            id=element_id,
            key=f"ifc:{express_id}",
            external_guid=spec.get("external_guid", identity),
            express_id=express_id,
            element_type=spec.get("element_type", "IfcWall"),
            name="Synthetic occurrence",
            storey=version,
            geometry=dict(primitive="mesh", render=True),
            source_type="ifc",
            method="Synthetic parser fixture",
            inputs=inputs,
            properties=copy.deepcopy(spec.get("properties", [scalar("Synthetic")])),
        )
        elements.append(element)
        for quantity_ordinal, quantity in enumerate(
            spec.get("quantities", [dict(kind="count", value="1", unit="each")])
        ):
            quantities.append(
                dict(
                    id=uid(version * 10000 + ordinal * 100 + quantity_ordinal + 1),
                    element_id=element_id,
                    element_key=element["key"],
                    kind=quantity["kind"],
                    value=quantity["value"],
                    unit=quantity["unit"],
                    status=quantity.get("status", "available"),
                    source_type="ifc",
                    method=quantity.get("method", "Synthetic observed entity"),
                    inputs=dict(
                        source_hash=str(version) * 64,
                        element_express_id=express_id,
                        quantity_express_id=express_id + 200,
                        original_value=quantity["value"],
                    )
                    | quantity.get("inputs", {}),
                    warnings=quantity.get("warnings", []),
                )
            )
    return IfcModelRead(
        id=uid(version),
        project_id=uid(999),
        name="Synthetic version",
        ordinal=version,
        parent_version_id=None,
        source_type="ifc",
        design_status="model_assisted",
        created_at=datetime(2026, 10, 14, tzinfo=UTC),
        source="Synthetic pure domain test",
        schema="IFC4",
        source_hash=str(version) * 64,
        is_demo_data=True,
        import_job_id=uid(version + 100),
        viewer_hash=str(version) * 64,
        warnings=[],
        coverage=dict(elements=len(elements)),
        snapshot=dict(
            id=uid(version + 200),
            model_version_id=uid(version),
            original_input={},
            parameters={},
            coordinate_system="ifc_world_z_up",
            canonical_unit_system="SI",
            engine_version="Synthetic/importer",
            content_hash=str(version) * 64,
            assumptions=[],
            exclusions=[],
            elements=elements,
            quantities=quantities,
        ),
    )


def test_clean_guid_categories_account_for_every_source_element():
    before = source(1, [dict(guid=guid(1)), dict(guid=guid(2)), dict(guid=guid(3))])
    after = source(
        2,
        [
            dict(guid=guid(1)),
            dict(guid=guid(2), inputs=dict(original_name="Revised synthetic name")),
            dict(guid=guid(4)),
        ],
    )
    result = compare_revisions(before, after)
    assert result.counts.model_dump() == dict(
        added=1,
        removed=1,
        changed=1,
        unchanged=1,
        ambiguous=0,
        unmatched=0,
        before_elements=3,
        after_elements=3,
        matched_pairs=2,
    )
    assert result.approval_blockers == []
    assert result.recalculation_required
    assert (
        next(entry for entry in result.entries if entry.category == "changed").changes[0].path
        == "/name"
    )


def test_express_database_file_hashes_geometry_and_storey_ordinal_are_not_semantics():
    before, after = source(1, [{}]), source(2, [{}])
    left, right = before.snapshot.elements[0], after.snapshot.elements[0]
    left.inputs.update(storey_express_id=10, placement_express_id=20)
    right.inputs.update(storey_express_id=100, placement_express_id=200)
    right.geometry = dict(primitive="unavailable", render=False)
    right.name = "Different display label"
    right.properties[0].update(express_id=999, set_express_id=1000)
    right.inputs["source_hash"] = "unrelated source metadata"
    after.snapshot.quantities[0].warnings = ["#1234 arbitrary importer wording"]
    result = compare_revisions(before, after)
    assert result.counts.unchanged == 1
    assert not result.recalculation_required
    assert any("Complete geometry" in exclusion for exclusion in result.exclusions)


@pytest.mark.parametrize(
    ("before_value", "after_value"), [(True, 1), (1, 1.0), ("1", 1), (None, "")]
)
def test_scalar_property_comparison_preserves_exact_json_types(before_value, after_value):
    before = source(1, [dict(properties=[scalar(before_value)])])
    after = source(2, [dict(properties=[scalar(after_value)])])
    result = compare_revisions(before, after)
    change = result.entries[0].changes[0]
    assert result.counts.changed == 1
    assert type(change.before) is type(before_value)
    assert type(change.after) is type(after_value)
    assert change.path == "/properties/Pset~1Synthetic~0fixture/Reference/type:IfcLabel"
    assert change.before_pointer == "/before/snapshot/elements/0/properties/0/value"
    assert change.after_pointer == "/after/snapshot/elements/0/properties/0/value"


def test_absent_property_is_distinct_from_explicit_null_and_type_change_is_traceable():
    before = source(1, [dict(properties=[])])
    after = source(2, [dict(properties=[scalar(None)])])
    change = compare_revisions(before, after).entries[0].changes[0]
    assert not change.before_present and change.after_present
    assert change.before is None and change.after is None
    assert change.before_pointer is None
    before = source(1, [dict(properties=[scalar(1, value_type="IfcInteger")])])
    after = source(2, [dict(properties=[scalar(1, value_type="IfcReal")])])
    changes = compare_revisions(before, after).entries[0].changes
    assert len(changes) == 2
    assert {(change.before_present, change.after_present) for change in changes} == {
        (True, False),
        (False, True),
    }


def test_property_order_and_step_identifiers_do_not_create_changes():
    props = [scalar("A", name="First"), scalar("B", name="Second")]
    before = source(1, [dict(properties=props)])
    after = source(2, [dict(properties=list(reversed(props)))])
    assert compare_revisions(before, after).counts.unchanged == 1


@pytest.mark.parametrize("same_type", [True, False])
def test_duplicate_property_names_are_ambiguous_even_with_different_types(same_type):
    props = [
        scalar(1, value_type="IfcInteger"),
        scalar(1, value_type="IfcInteger" if same_type else "IfcReal"),
    ]
    result = compare_revisions(source(1, [dict(properties=props)]), source(2, [{}]))
    assert result.counts.ambiguous == 1
    assert result.entries[0].reason == "duplicate_scalar_property_identity"
    assert result.entries[0].changes == []
    assert result.approval_blockers == ["ambiguous"]


def test_guid_collision_on_either_side_blocks_unique_counterpart_and_retains_all_ids():
    before = source(
        1, [dict(guid=guid(1), external_guid=None), dict(guid=guid(1), external_guid=None)]
    )
    after = source(2, [dict(guid=guid(1))])
    result = compare_revisions(before, after)
    assert result.counts.ambiguous == 1
    assert result.counts.matched_pairs == 0
    assert len(result.entries[0].before_element_ids) == 2
    assert len(result.entries[0].after_element_ids) == 1
    assert result.approval_blockers == ["ambiguous"]


def test_importer_collision_against_nonphysical_ifcroot_still_blocks_guid():
    before = source(1, [dict(guid=guid(1), external_guid=None)])
    after = source(2, [dict(guid=guid(1))])
    result = compare_revisions(before, after)
    assert result.counts.ambiguous == 1
    assert result.counts.added == result.counts.removed == 0


@pytest.mark.parametrize("invalid", [None, "", "invalid", "4" + "0" * 21])
def test_missing_and_invalid_guids_are_unmatched_without_name_matching(invalid):
    result = compare_revisions(
        source(1, [dict(guid=invalid, external_guid=None)]),
        source(2, [dict(guid=invalid, external_guid=None)]),
    )
    assert result.counts.unmatched == 2
    assert result.counts.matched_pairs == 0
    assert result.approval_blockers == ["unmatched"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("value", "2"),
        ("unit", "m"),
        ("status", "unavailable"),
        ("method", "Different measurement recipe"),
    ],
)
def test_quantity_measurements_and_method_are_compared(field, value):
    before, after = source(1, [{}]), source(2, [{}])
    setattr(after.snapshot.quantities[0], field, value)
    result = compare_revisions(before, after)
    assert result.counts.changed == 1
    assert any(change.path == f"/quantities/count/{field}" for change in result.entries[0].changes)


def test_quantity_semantic_evidence_is_traceable_but_step_evidence_is_ignored():
    before, after = source(1, [{}]), source(2, [{}])
    before.snapshot.quantities[0].inputs["unit_factor_to_si"] = "1"
    after.snapshot.quantities[0].inputs["unit_factor_to_si"] = "0.001"
    change = compare_revisions(before, after).entries[0].changes[0]
    assert change.path == "/quantities/count/evidence/unit_factor_to_si"
    assert change.before_pointer == "/before/snapshot/quantities/0/inputs/unit_factor_to_si"
    assert change.after_pointer == "/after/snapshot/quantities/0/inputs/unit_factor_to_si"


def test_duplicate_quantity_kinds_are_ambiguous_without_automatic_sum():
    quantity = dict(kind="count", value="1", unit="each")
    result = compare_revisions(source(1, [dict(quantities=[quantity, quantity])]), source(2, [{}]))
    assert result.counts.ambiguous == 1
    assert result.entries[0].reason == "duplicate_quantity_kind"


@pytest.mark.parametrize("identity", [dict(set_name=""), dict(name=""), dict(name=" ")])
def test_missing_property_identity_is_ambiguous_without_matching_unnamed_scalars(identity):
    before = source(1, [dict(properties=[scalar("Synthetic", **identity)])])
    after = source(2, [dict(properties=[scalar("Synthetic", **identity)])])
    result = compare_revisions(before, after)
    assert result.counts.ambiguous == 1
    assert result.entries[0].reason == "missing_scalar_property_identity"
    assert result.approval_blockers == ["ambiguous"]


def test_original_untruncated_name_class_and_spatial_identity_are_compared():
    before, after = source(1, [{}]), source(2, [{}])
    before.snapshot.elements[0].inputs.update(
        original_name="x" * 101 + "before", original_ifc_class="IfcSyntheticLongClassBefore"
    )
    after.snapshot.elements[0].inputs.update(
        original_name="x" * 101 + "after",
        original_ifc_class="IfcSyntheticLongClassAfter",
        storey_name="Different storey",
    )
    changes = compare_revisions(before, after).entries[0].changes
    assert {change.path for change in changes} == {"/name", "/ifc_class", "/spatial/storey_name"}


def test_result_is_reproducible_and_independently_frozen():
    before, after = source(1, [{}]), source(2, [{}])
    old_before, old_after = before.model_dump(mode="json"), after.model_dump(mode="json")
    result = compare_revisions(before, after)
    assert before.model_dump(mode="json") == old_before
    assert after.model_dump(mode="json") == old_after
    assert result.model_dump_json() == compare_revisions(before, after).model_dump_json()
    before.snapshot.elements[0].properties[0]["value"] = "Mutated caller"
    assert result.before.snapshot.elements[0].properties[0]["value"] == "Synthetic"
    assert ComparisonResult.model_validate(json.loads(result.model_dump_json())) == result


def test_incomplete_import_warnings_are_visible_without_lost_source_evidence():
    before, after = source(1, [{}]), source(2, [{}])
    before.warnings = [
        "Original name truncated",
        "Unsupported non-scalar property retained only in source",
    ]
    after.snapshot.quantities[0].status = "unavailable"
    after.snapshot.quantities[0].value = None
    after.snapshot.engine_version = "Synthetic/other-importer"
    result = compare_revisions(before, after)
    assert result.before.warnings == before.warnings
    assert any("2 retained import warnings" in warning for warning in result.warnings)
    assert any("unavailable" in warning for warning in result.warnings)
    assert any("engine versions differ" in warning for warning in result.warnings)


def test_source_and_result_bounds_fail_closed():
    before, after = source(1, [{}]), source(2, [{}])
    with pytest.raises(ValueError, match="distinct"):
        compare_revisions(before, before)
    after.project_id = uid(1000)
    with pytest.raises(ValueError, match="same project"):
        compare_revisions(before, after)
    after.project_id = before.project_id
    after.snapshot.elements.append(after.snapshot.elements[0].model_copy(deep=True))
    with pytest.raises(ValueError, match="uniquely identified"):
        compare_revisions(before, after)
    result = compare_revisions(source(1, [{}]), source(2, [{}])).model_dump(mode="json")
    result["counts"]["changed"] = 1
    with pytest.raises(ValidationError, match="category counts"):
        ComparisonResult.model_validate(result)
    with pytest.raises(ValidationError, match="distinct"):
        ComparisonInput(
            name="Synthetic", before_model_version_id=uid(1), after_model_version_id=uid(1)
        )


def test_nonfinite_or_non_scalar_property_values_are_not_silently_compared():
    before, after = source(1, [{}]), source(2, [{}])
    after.snapshot.elements[0].properties[0]["value"] = float("inf")
    with pytest.raises(ValueError, match="Nonfinite"):
        compare_revisions(before, after)
    after.snapshot.elements[0].properties[0]["value"] = {"unsupported": "complex property"}
    with pytest.raises(ValueError, match="scalar"):
        compare_revisions(before, after)


def pointer_result():
    before = source(1, [dict(properties=[scalar(True)]), dict(properties=[scalar(True)])])
    after = source(2, [dict(properties=[scalar(False)]), dict(properties=[scalar(False)])])
    return compare_revisions(before, after).model_dump(mode="json")


@pytest.mark.parametrize(
    "mutation",
    [
        "wrong_side",
        "other_element",
        "other_quantity",
        "missing_field",
        "negative_index",
        "invalid_escape",
        "bool_as_int",
        "absent_pointer",
        "absent_value",
        "present_without_pointer",
        "identical_change",
        "false_recalculation",
        "empty_changed",
        "duplicate_path",
        "wrong_guid",
    ],
)
def test_frozen_change_pointer_category_and_typed_value_corruption_is_rejected(mutation):
    result = pointer_result()
    entry = result["entries"][0]
    change = entry["changes"][0]
    if mutation == "wrong_side":
        change["before_pointer"] = "/after/snapshot/elements/0/properties/0/value"
    elif mutation == "other_element":
        change["before_pointer"] = "/before/snapshot/elements/1/properties/0/value"
    elif mutation == "other_quantity":
        change["before_pointer"] = "/before/snapshot/quantities/1/value"
        change["before"] = "1"
    elif mutation == "missing_field":
        change["before_pointer"] = "/before/snapshot/elements/0/inputs/not_retained"
    elif mutation == "negative_index":
        change["before_pointer"] = "/before/snapshot/elements/-1/properties/0/value"
    elif mutation == "invalid_escape":
        change["before_pointer"] = "/before/snapshot/elements/0/inputs/~9"
    elif mutation == "bool_as_int":
        change["before"] = 1
    elif mutation == "absent_pointer":
        change["before_present"] = False
        change["before"] = None
    elif mutation == "absent_value":
        change["before_present"] = False
        change["before_pointer"] = None
    elif mutation == "present_without_pointer":
        change["before_pointer"] = None
    elif mutation == "identical_change":
        result["after"]["snapshot"]["elements"][0]["properties"][0]["value"] = True
        change["after"] = True
    elif mutation == "false_recalculation":
        result["recalculation_required"] = False
    elif mutation == "empty_changed":
        entry["changes"] = []
    elif mutation == "duplicate_path":
        entry["changes"].append(copy.deepcopy(change))
    elif mutation == "wrong_guid":
        entry["guid"] = guid(123)
    with pytest.raises(ValidationError):
        ComparisonResult.model_validate(result)


def test_reordered_property_pointer_resolves_exact_retained_value_and_owner():
    before = source(1, [dict(properties=[scalar(None, name="First"), scalar(1, name="Second")])])
    after = source(2, [dict(properties=[scalar(2, name="Second"), scalar(None, name="First")])])
    result = compare_revisions(before, after)
    change = result.entries[0].changes[0]
    assert change.before_pointer == "/before/snapshot/elements/0/properties/1/value"
    assert change.after_pointer == "/after/snapshot/elements/0/properties/0/value"
    assert ComparisonResult.model_validate_json(result.model_dump_json()) == result
