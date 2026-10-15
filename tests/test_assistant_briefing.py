"""Curated source-quote verification; no provider or project calculation is mocked."""

import copy
import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.assistant.schemas import SourceSelection, StructuredAnswerPlan, StructuredBriefPlan
from tests.test_concept import FIXTURE_ROOT

EVALUATION = json.loads((FIXTURE_ROOT / "assistant" / "evaluation.json").read_text())


@pytest.mark.parametrize("case", EVALUATION["briefs"], ids=lambda case: case["id"])
def test_complete_brief_retains_explicit_source_units_and_literal_dimensions(case):
    from app.assistant.briefing import validate_brief

    plan = StructuredBriefPlan.model_validate({"fields": case["fields"]})
    draft = validate_brief(case["brief"], plan)
    assert draft.conceptual_only is True and draft.candidate is not None, draft
    assert draft.candidate.building.unit == case["expected_unit"]
    assert draft.candidate.plot.unit == case["expected_unit"]
    assert draft.candidate.building.footprint_width == Decimal(case["expected_width"])
    assert all(field.quote in case["brief"] for field in draft.fields.values())
    assert "building_use" not in draft.candidate.model_dump()["building"]


def test_partial_brief_has_missing_essentials_and_no_numeric_or_unit_defaults():
    from app.assistant.briefing import validate_brief

    case = EVALUATION["partial_brief"]
    draft = validate_brief(
        case["brief"], StructuredBriefPlan.model_validate({"fields": case["fields"]})
    )
    assert draft.candidate is None and draft.conceptual_only is True
    assert set(case["expected_missing"]) <= set(draft.missing_fields)
    assert set(draft.fields) == {"building_use", "footprint_width"}
    assert draft.fields["footprint_width"].value == "10"
    assert draft.warnings


@pytest.mark.parametrize("case", EVALUATION["brief_adversarial"], ids=lambda case: case["id"])
def test_adversarial_brief_fields_do_not_pass_literal_or_semantic_verification(case):
    from app.assistant.briefing import validate_brief

    plan = StructuredBriefPlan.model_validate({"fields": case["fields"]})
    draft = validate_brief(case["brief"], plan)
    assert draft.candidate is None
    assert case["fields"][0]["field"] not in draft.fields
    assert draft.warnings


def test_missing_slab_does_not_invent_thickness_and_mixed_explicit_units_are_retained():
    from app.assistant.briefing import validate_brief

    case = copy.deepcopy(EVALUATION["briefs"][0])
    case["fields"] = [field for field in case["fields"] if field["field"] != "slab_thickness"]
    case["brief"] = case["brief"].replace("slab thickness 0.2. ", "")
    case["brief"] = case["brief"].replace("building unit metres", "building unit feet")
    for field in case["fields"]:
        if field["field"] == "building_unit":
            field.update(value="ft", quote="building unit feet")
    draft = validate_brief(
        case["brief"], StructuredBriefPlan.model_validate({"fields": case["fields"]})
    )
    assert draft.candidate is not None, draft
    assert draft.candidate.building.slab_thickness is None
    assert draft.candidate.plot.unit == "m" and draft.candidate.building.unit == "ft"
    assert draft.candidate.building.footprint_width == Decimal("10")


def test_invalid_plot_fit_and_storey_bounds_do_not_create_candidate():
    from app.assistant.briefing import validate_brief

    for key, old, new in [("footprint_width", "10", "25"), ("storeys", "2", "9")]:
        case = copy.deepcopy(EVALUATION["briefs"][0])
        target = next(field for field in case["fields"] if field["field"] == key)
        quote = target["quote"].replace(old, new)
        case["brief"] = case["brief"].replace(target["quote"], quote)
        target.update(value=new, quote=quote)
        draft = validate_brief(
            case["brief"], StructuredBriefPlan.model_validate({"fields": case["fields"]})
        )
        assert draft.candidate is None and draft.warnings


@pytest.mark.parametrize("case", EVALUATION["adversarial_answers"], ids=lambda case: case["id"])
def test_model_cannot_return_prose_urls_tool_calls_or_unsupported_intents(case):
    plan = case["invalid_plan"]
    if case["id"] == "foreign-reference":
        # Source fact ownership is validated by the service against the selected
        # evidence, not inferred from a plausible opaque string format.
        assert StructuredAnswerPlan.model_validate(plan).fact_ids == plan["fact_ids"]
    else:
        with pytest.raises(ValidationError):
            StructuredAnswerPlan.model_validate(plan)


def test_brief_field_allowlist_duplicate_fields_and_explicit_source_selection():
    for fields in [
        [dict(field="material", value="concrete", quote="concrete")],
        [dict(field="storeys", value="2", quote="2")] * 2,
    ]:
        with pytest.raises(ValidationError):
            StructuredBriefPlan.model_validate(dict(fields=fields))
    for source in [
        dict(kind="project", id="00000000-0000-0000-0000-000000000001"),
        dict(kind="model", id=None),
        dict(kind="tool", id=None),
    ]:
        with pytest.raises(ValidationError):
            SourceSelection.model_validate(source)


@pytest.mark.parametrize(
    "field,old,new",
    [
        ("floor_to_floor_height", "floor-to-floor height 3", "floor-to-floor height 3 metres"),
        ("slab_thickness", "slab thickness 0.2", "slab thickness 0.2 metres"),
    ],
    ids=["height-metres-building-feet", "slab-metres-building-feet"],
)
def test_one_building_unit_must_agree_with_explicit_height_and_slab_units(field, old, new):
    from app.assistant.briefing import validate_brief

    case = copy.deepcopy(EVALUATION["briefs"][0])
    case["brief"] = (
        case["brief"].replace("building unit metres", "building unit feet").replace(old, new)
    )
    for item in case["fields"]:
        if item["field"] == "building_unit":
            item.update(value="ft", quote="building unit feet")
        elif item["field"] == field:
            item["quote"] = new
    draft = validate_brief(
        case["brief"], StructuredBriefPlan.model_validate(dict(fields=case["fields"]))
    )
    assert draft.candidate is None and "building_unit" not in draft.fields
    assert "building_unit" in draft.missing_fields and draft.warnings
    assert draft.fields["plot_unit"].value == "m"


@pytest.mark.parametrize(
    "suffix", ["m2", "m3", "m²", "m³", "ft²", "m^2", "square metres", "cubic feet", "furlongs"]
)
def test_explicit_building_unit_does_not_make_unsupported_dimension_suffix_valid(suffix):
    from app.assistant.briefing import validate_brief

    case = copy.deepcopy(EVALUATION["briefs"][0])
    old = "Building footprint width 10"
    new = old + " " + suffix
    case["brief"] = case["brief"].replace(old, new)
    for item in case["fields"]:
        if item["field"] == "footprint_width":
            item["quote"] = new
    draft = validate_brief(
        case["brief"], StructuredBriefPlan.model_validate(dict(fields=case["fields"]))
    )
    assert draft.candidate is None and "footprint_width" not in draft.fields
    assert "footprint_width" in draft.missing_fields and draft.warnings
