"""Frozen, source-traceable IFC revision comparison contracts."""

import math
import re
from collections import Counter
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from app.models.ifc_schemas import IfcModelRead

Category = Literal["added", "removed", "changed", "unchanged", "ambiguous", "unmatched"]
ReviewStatus = Literal["needs_review", "request_changes", "approved"]


def _same_literal(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _same_literal(value, right[key]) for key, value in left.items()
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _same_literal(value, other) for value, other in zip(left, right, strict=True)
        )
    return left == right


def _pointer_value(source, pointer, side, element_ids):
    """Resolve a strict JSON pointer, bound to this entry's frozen occurrence."""
    if not pointer.startswith(f"/{side}/"):
        raise ValueError("Change pointers must address their own frozen source side")
    raw_tokens = pointer.split("/")[2:]
    if any(re.search(r"~(?![01])", token) for token in raw_tokens):
        raise ValueError("Change pointers require valid JSON pointer escaping")
    tokens = [token.replace("~1", "/").replace("~0", "~") for token in raw_tokens]
    if (
        len(tokens) < 4
        or tokens[0] != "snapshot"
        or tokens[1] not in {"elements", "quantities"}
        or not re.fullmatch(r"0|[1-9][0-9]*", tokens[2])
    ):
        raise ValueError("Change pointers must address retained element or quantity fields")
    records = source["snapshot"][tokens[1]]
    index = int(tokens[2])
    if index >= len(records):
        raise ValueError("Change pointer does not resolve in its frozen source")
    record = records[index]
    owner = record["id"] if tokens[1] == "elements" else record["element_id"]
    if owner not in element_ids:
        raise ValueError("Change pointer must belong to the entry's source element")
    value = source
    for token in tokens:
        if isinstance(value, dict) and token in value:
            value = value[token]
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", token):
            index = int(token)
            if index >= len(value):
                raise ValueError("Change pointer does not resolve in its frozen source")
            value = value[index]
        else:
            raise ValueError("Change pointer does not resolve in its frozen source")
    return value


class RevisionContract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ComparisonInput(RevisionContract):
    name: str = Field(min_length=1, max_length=200)
    before_model_version_id: UUID
    after_model_version_id: UUID

    @field_validator("name")
    @classmethod
    def name_text(cls, value):
        value = value.strip()
        if not value or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("A nonempty single-line comparison name is required")
        return value

    @model_validator(mode="after")
    def distinct_versions(self):
        if self.before_model_version_id == self.after_model_version_id:
            raise ValueError("Select two distinct IFC model versions")
        return self


class FieldChange(RevisionContract):
    # path is a semantic identity; pointers address the corresponding frozen DTO.
    path: str
    before_present: bool
    after_present: bool
    before: JsonValue
    after: JsonValue
    before_pointer: str | None
    after_pointer: str | None

    @field_validator("before", "after")
    @classmethod
    def finite_json(cls, value):
        def check(item):
            if isinstance(item, float) and not math.isfinite(item):
                raise ValueError("Comparison values must be finite JSON literals")
            if isinstance(item, dict):
                for child in item.values():
                    check(child)
            elif isinstance(item, list):
                for child in item:
                    check(child)

        check(value)
        return value


class ComparisonEntry(RevisionContract):
    key: str
    category: Category
    guid: str | None
    reason: str
    before_element_ids: list[UUID] = Field(max_length=200)
    after_element_ids: list[UUID] = Field(max_length=200)
    changes: list[FieldChange] = Field(max_length=2000)


class ComparisonCounts(RevisionContract):
    added: int = Field(ge=0)
    removed: int = Field(ge=0)
    changed: int = Field(ge=0)
    unchanged: int = Field(ge=0)
    ambiguous: int = Field(ge=0)
    unmatched: int = Field(ge=0)
    before_elements: int = Field(ge=0, le=200)
    after_elements: int = Field(ge=0, le=200)
    matched_pairs: int = Field(ge=0, le=200)


class ComparisonResult(RevisionContract):
    engine_version: str
    report_version: str
    before: IfcModelRead
    after: IfcModelRead
    counts: ComparisonCounts
    entries: list[ComparisonEntry] = Field(max_length=400)
    warnings: list[str]
    assumptions: list[str]
    exclusions: list[str]
    recalculation_required: bool
    approval_blockers: list[Literal["ambiguous", "unmatched"]] = Field(max_length=2)

    @model_validator(mode="after")
    def consistent_coverage(self):
        categories = Counter(entry.category for entry in self.entries)
        for category in ("added", "removed", "changed", "unchanged", "ambiguous", "unmatched"):
            if getattr(self.counts, category) != categories[category]:
                raise ValueError("Comparison category counts must match its frozen entries")
        if len({entry.key for entry in self.entries}) != len(self.entries):
            raise ValueError("Comparison entry keys must be unique")
        if self.counts.matched_pairs != categories["changed"] + categories["unchanged"]:
            raise ValueError("Matched-pair counts must match unambiguous paired entries")
        for side in ("before", "after"):
            source_ids = [element.id for element in getattr(self, side).snapshot.elements]
            entry_ids = [
                element_id
                for entry in self.entries
                for element_id in getattr(entry, f"{side}_element_ids")
            ]
            if len(set(source_ids)) != len(source_ids) or Counter(source_ids) != Counter(entry_ids):
                raise ValueError("Every source element must occur in exactly one comparison entry")
            if getattr(self.counts, f"{side}_elements") != len(source_ids):
                raise ValueError("Source element counts must match frozen sources")
        expected = [category for category in ("ambiguous", "unmatched") if categories[category]]
        if self.approval_blockers != expected:
            raise ValueError("Ambiguous and unmatched entries require review resolution")
        if self.recalculation_required != any(
            entry.category != "unchanged" for entry in self.entries
        ):
            raise ValueError("Recalculation state must match the supported comparison categories")
        frozen = {side: getattr(self, side).model_dump(mode="json") for side in ("before", "after")}
        elements = {
            side: {element.id: element for element in getattr(self, side).snapshot.elements}
            for side in ("before", "after")
        }
        original_guids = {
            side: Counter(
                element.inputs.get("original_guid", element.external_guid)
                for element in source.values()
                if isinstance(element.inputs.get("original_guid", element.external_guid), str)
            )
            for side, source in elements.items()
        }
        external_guids = {
            side: Counter(element.external_guid for element in source.values())
            for side, source in elements.items()
        }
        for entry in self.entries:
            before_count, after_count = len(entry.before_element_ids), len(entry.after_element_ids)
            paired = entry.category in {"changed", "unchanged"}
            if paired and (before_count, after_count) != (1, 1):
                raise ValueError("Matched entries require one element from each frozen source")
            if entry.category == "added" and (before_count, after_count) != (0, 1):
                raise ValueError("Added entries require only one after-source element")
            if entry.category == "removed" and (before_count, after_count) != (1, 0):
                raise ValueError("Removed entries require only one before-source element")
            if entry.category == "unmatched" and (before_count, after_count) not in {
                (1, 0),
                (0, 1),
            }:
                raise ValueError("Unmatched entries require one element on exactly one side")
            if entry.category == "unmatched" and entry.guid is not None:
                raise ValueError("Unmatched entries cannot claim a canonical matched GUID")
            if entry.category == "ambiguous" and before_count + after_count == 0:
                raise ValueError("Ambiguous entries must retain source elements")
            if (entry.category == "changed") != bool(entry.changes):
                raise ValueError("Only changed entries contain nonempty field changes")
            if paired or entry.category in {"added", "removed"}:
                if not isinstance(entry.guid, str) or not re.fullmatch(
                    r"[0-3][0-9A-Za-z_$]{21}", entry.guid
                ):
                    raise ValueError(
                        "Matched, added and removed entries require a valid canonical GUID"
                    )
                for side in ("before", "after"):
                    source_ids = getattr(entry, f"{side}_element_ids")
                    if original_guids[side][entry.guid] != len(source_ids) or external_guids[side][
                        entry.guid
                    ] != len(source_ids):
                        raise ValueError("Canonical GUID entries must be unique in each source")
                    for element_id in source_ids:
                        element = elements[side][element_id]
                        if (
                            element.external_guid != entry.guid
                            or element.inputs.get("original_guid", element.external_guid)
                            != entry.guid
                        ):
                            raise ValueError(
                                "Canonical GUID entries must retain their exact source GUID"
                            )
            if len({change.path for change in entry.changes}) != len(entry.changes):
                raise ValueError("Changed field paths must be unique")
            for change in entry.changes:
                for side in ("before", "after"):
                    present = getattr(change, f"{side}_present")
                    pointer = getattr(change, f"{side}_pointer")
                    value = getattr(change, side)
                    if not present:
                        if pointer is not None or value is not None:
                            raise ValueError(
                                "Absent fields require a null value and null source pointer"
                            )
                        continue
                    if pointer is None:
                        raise ValueError("Present fields require a retained source pointer")
                    source_value = _pointer_value(
                        frozen[side],
                        pointer,
                        side,
                        {str(element_id) for element_id in getattr(entry, f"{side}_element_ids")},
                    )
                    if not _same_literal(source_value, value):
                        raise ValueError(
                            "Change values must exactly match the typed retained source literal"
                        )
                if change.before_present == change.after_present and _same_literal(
                    change.before, change.after
                ):
                    raise ValueError(
                        "A field change must retain an actual presence or typed-value difference"
                    )
        return self


class ComparisonSummary(RevisionContract):
    id: UUID
    project_id: UUID
    ordinal: int
    name: str
    before_model_version_id: UUID
    after_model_version_id: UUID
    actor_id: UUID
    actor_email: str
    actor_role: str
    created_at: datetime
    engine_version: str
    content_hash: str
    review_status: ReviewStatus = "needs_review"
    latest_review_id: UUID | None = None


class ComparisonRead(ComparisonSummary):
    result: ComparisonResult


class ComparisonList(RevisionContract):
    items: list[ComparisonSummary]
    total: int
    offset: int
    limit: int
