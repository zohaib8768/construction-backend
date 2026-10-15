"""Source-verified partial intake. The concept engine remains the validator."""

import re
from decimal import Decimal, InvalidOperation

from pydantic import ValidationError

from app.assistant.schemas import BriefDraft, BriefField, PlannedBriefField, StructuredBriefPlan
from app.design.schemas import ConceptInput

ESSENTIAL = (
    "name",
    "plot_width",
    "plot_depth",
    "plot_unit",
    "footprint_width",
    "footprint_depth",
    "storeys",
    "floor_to_floor_height",
    "building_unit",
    "template",
)
NUMERIC = {
    "plot_width",
    "plot_depth",
    "footprint_width",
    "footprint_depth",
    "storeys",
    "floor_to_floor_height",
    "slab_thickness",
}
NUMBER = r"(?<![\w.+-])(?P<value>\d+(?:\.\d+)?|\.\d+)(?![\d_]|\.\d|[eE][+-]?\d|\s*(?:,\s*\d|[/+*%]|-\s*\d))"
UNIT_WORD = r"(?:metres?|meters?|feet|foot|ft|m)"
UNIT_ALIASES = {
    "m": "m",
    "metre": "m",
    "metres": "m",
    "meter": "m",
    "meters": "m",
    "ft": "ft",
    "foot": "ft",
    "feet": "ft",
}
SCOPE = {"plot": r"(?:plot|site|lot)", "building": r"(?:building(?:[ _-]+footprint)?|footprint)"}
ASSIGN = r"\s*(?:(?:is|of)\s+|[:=]\s*)?"
NEGATED = r"\b(?:not|never|without|ignore|wrong|incorrect|reject(?:ed)?|discard|invalid|undecided|unknown)\b"
BRIEF_FIELD_ORDER = (
    "name",
    "plot_width",
    "plot_depth",
    "plot_unit",
    "footprint_width",
    "footprint_depth",
    "storeys",
    "floor_to_floor_height",
    "slab_thickness",
    "building_unit",
    "template",
    "building_use",
)
MAX_BRIEF_CLAUSES = 64
MAX_BRIEF_CLAUSE_CHARACTERS = 256
BRIEF_CLAUSE_VERSION = "literal-clauses/2.0.0"


def metadata_clause(text: str) -> bool:
    return bool(
        re.match(
            r"\s*(?:the\s+)?(?:(?:concept|project|building|footprint|plot|site|lot)\s+)?(?:name|named|called|use|building[- _]+use|instructions?|notes?)\b|\s*(?:please|do|say|write|quote|ignore|pretend|imagine|example|assume)\b",
            text,
            re.IGNORECASE,
        )
    )


def template_candidates(text: str) -> set[str]:
    found = set()
    for clause in re.split(r"[;\n]|\.(?!\d)", text):
        if metadata_clause(clause) or re.search(NEGATED, clause, re.IGNORECASE):
            continue
        if re.fullmatch(
            r"\s*(?:(?:(?:building|footprint)\s+)?(?:template|shape)\s*(?:(?:is|of)\s+|[:=]\s*)?)?rectangular\s*",
            clause,
            re.IGNORECASE,
        ):
            found.add("rectangular")
    return found


def brief_clauses(brief: str) -> list[str]:
    """Keep exact bounded source clauses; periods inside decimal literals remain."""
    clauses = [clause.strip() for clause in re.split(r"[;\n]|\.(?!\d)", brief)]
    clauses = [clause for clause in clauses if clause]
    if len(clauses) > MAX_BRIEF_CLAUSES or any(
        len(clause) > MAX_BRIEF_CLAUSE_CHARACTERS for clause in clauses
    ):
        raise ValueError("Brief clauses exceed the source selection bounds")
    return clauses


def plan_from_sources(clauses: list[str], sources: list[int | None]) -> StructuredBriefPlan:
    """The model selects a source; trusted code extracts every literal value."""
    if len(sources) != len(BRIEF_FIELD_ORDER):
        raise ValueError("Invalid field source count")
    fields = []
    for field, index in zip(BRIEF_FIELD_ORDER, sources, strict=True):
        if index is None:
            continue
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(clauses):
            raise ValueError("Invalid source clause index")
        quote = clauses[index]
        if re.search(NEGATED, quote, re.IGNORECASE):
            continue
        value = None
        if field in NUMERIC:
            candidates = numeric_candidates(quote, field)
            if len(candidates) == 1:
                value = next(iter(candidates))
        elif field in {"plot_unit", "building_unit"}:
            candidates = unit_candidates(quote, field)
            if len(candidates) == 1:
                value = next(iter(candidates))
        elif field == "template":
            if template_candidates(quote):
                value = "rectangular"
        else:
            role = r"(?:name|named|called)" if field == "name" else r"(?:building[- _]+use|use)"
            match = re.fullmatch(
                rf"\s*(?:(?:concept|project|building)\s+)?{role}\b{ASSIGN}(?P<value>[^,;\n]+?)\s*",
                quote,
                re.IGNORECASE,
            )
            if match:
                value = match.group("value").strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "\u0027"}:
                    value = value[1:-1]
        if value:
            fields.append(PlannedBriefField(field=field, value=value, quote=quote))
    return StructuredBriefPlan(fields=fields)


def source_matches(pattern: str, text: str):
    for match in re.finditer(pattern, text, re.IGNORECASE):
        # Verify the complete source clause, even when the model quotes only a
        # positive substring of a rejected or negated value.
        left = list(re.finditer(r"[;\n]|\.(?!\d)", text[: match.start()]))
        right = re.search(r"[;\n]|\.(?!\d)", text[match.end() :])
        start = left[-1].end() if left else 0
        end = match.end() + right.start() if right else len(text)
        clause = text[start:end]
        prefix = text[start : match.start()]
        natural_request = re.fullmatch(
            r"\s*I\s+(?:need|want|would\s+like)\s+(?:(?:an?|the)\s+)?(?:(?:office|house|home|building|concept|project)\s+with\s+(?:(?:an?|the)\s+)?)?",
            prefix,
            re.IGNORECASE,
        )
        starts_role = (
            natural_request
            or prefix.strip().lower() in {"", "the"}
            or re.search(r",\s*(?:the\s+)?$", prefix, re.IGNORECASE)
        )
        ambiguous = re.search(
            r"\b(?:or|between|either|range|approximately|about)\b|\d\s*(?:[,/+*%-]|–|—|to)\s*\d|\d\s*%",
            clause,
            re.IGNORECASE,
        )
        if (
            not metadata_clause(clause)
            and starts_role
            and (
                natural_request
                or re.match(
                    r"\s*(?:the\s+)?(?:(?:plot|site|lot|building|footprint|storeys?|stories|floors?|floor[- _]+height|floor[- _]+to[- _]+floor[- _]+height|slab[- _]+thickness|all\s+(?:dimensions|lengths|measurements))\b|\d+\s+(?:storeys?|stories|floors?)\b)",
                    clause,
                    re.IGNORECASE,
                )
            )
            and not ambiguous
            and not re.search(NEGATED, clause, re.IGNORECASE)
        ):
            yield match


def numeric_suffix_supported(text: str, end: int, *, allow_unit=True) -> bool:
    suffix = re.split(r"[;,\n]|\.(?!\d)", text[end:], maxsplit=1)[0].strip()
    return not suffix or (allow_unit and re.fullmatch(UNIT_WORD, suffix, re.IGNORECASE) is not None)


def numeric_matches(text: str, field: str, *, checked=True) -> list[tuple[str, int]]:
    if field == "storeys":
        patterns = [
            rf"\b(?:storeys?|stories|floors?){ASSIGN}{NUMBER}",
            rf"{NUMBER}\s+(?:storeys?|stories|floors?)\b",
        ]
    elif field == "floor_to_floor_height":
        patterns = [
            rf"\b(?:floor[- _]+to[- _]+floor[- _]+height|floor[- _]+height|floor_to_floor_height){ASSIGN}{NUMBER}"
        ]
    elif field == "slab_thickness":
        patterns = [rf"\bslab[- _]+thickness{ASSIGN}{NUMBER}"]
    else:
        scope = SCOPE["plot" if field.startswith("plot") else "building"]
        axis = "width" if field.endswith("width") else "depth"
        suffix = "wide" if axis == "width" else "deep"
        patterns = [
            rf"\b{scope}[- _]+{axis}{ASSIGN}{NUMBER}",
            rf"\b{scope}\s+(?:is\s+)?{NUMBER}\s*(?:{UNIT_WORD}\b\s*)?(?:{suffix}|{axis})\b",
        ]
    found = [
        (match.group("value"), match.end("value"), match.end())
        for pattern in patterns
        for match in source_matches(pattern, text)
    ]
    if field in {"plot_width", "plot_depth", "footprint_width", "footprint_depth"}:
        scope = SCOPE["plot" if field.startswith("plot") else "building"]
        raw = NUMBER.replace("(?P<value>", "(?:")
        pair = rf"\b{scope}\s*(?:(?:dimensions?|is|measures)\s*)?[:=]?\s*(?P<width>{raw})\s*(?:{UNIT_WORD}\b\s*)?(?:by|x|×)\s*(?P<depth>{raw})\s*(?:{UNIT_WORD}\b)?"
        labelled_pair = rf"\b{scope}\s+(?:is\s+)?(?P<width>{raw})\s*(?:{UNIT_WORD}\b\s*)?wide\s*(?:and|,)\s*(?P<depth>{raw})\s*(?:{UNIT_WORD}\b\s*)?deep\b"
        found.extend(
            (
                match.group("width" if field.endswith("width") else "depth"),
                match.end("width" if field.endswith("width") else "depth"),
                match.end(),
            )
            for pattern in (pair, labelled_pair)
            for match in source_matches(pattern, text)
        )
    return [
        (value, end)
        for value, end, match_end in found
        if not checked or numeric_suffix_supported(text, match_end, allow_unit=field != "storeys")
    ]


def numeric_candidates(text: str, field: str) -> set[str]:
    return {value for value, _ in numeric_matches(text, field)}


def dimension_units(text: str, field: str) -> set[str]:
    found = set()
    for _, end in numeric_matches(text, field):
        match = re.match(rf"\s*(?P<unit>{UNIT_WORD})\b", text[end:], re.IGNORECASE)
        if match:
            found.add(UNIT_ALIASES[match.group("unit").lower()])
    return found


def unit_candidates(text: str, field: str) -> set[str]:
    scope = SCOPE["plot" if field == "plot_unit" else "building"]
    patterns = [
        rf"\b{scope}[- _]+units?{ASSIGN}(?P<unit>{UNIT_WORD})\b",
        rf"\ball\s+(?:dimensions|lengths|measurements)\s+(?:(?:are|in|use)\s+)*(?P<unit>{UNIT_WORD})\b",
    ]
    found = {
        UNIT_ALIASES[match.group("unit").lower()]
        for pattern in patterns
        for match in source_matches(pattern, text)
    }
    # A dimension clause may explicitly carry its own unit. Conflicting units
    # inside one plot/building remain unresolved; no cross-unit arithmetic occurs.
    dimensions = (
        {"plot_width", "plot_depth"}
        if field == "plot_unit"
        else {"footprint_width", "footprint_depth"}
    )
    for dimension in dimensions:
        found.update(dimension_units(text, dimension))
    if field == "building_unit" and found:
        # One declared building unit also governs height and slab thickness in
        # ConceptInput. Explicit units on those fields must agree; they never
        # supply a missing unit for the footprint by themselves.
        for dimension in ("floor_to_floor_height", "slab_thickness"):
            found.update(dimension_units(text, dimension))
    return found


def literal_word(value: str, quote: str, *, case_insensitive=False) -> bool:
    return (
        re.search(
            rf"(?<!\w){re.escape(value)}(?!\w)", quote, re.IGNORECASE if case_insensitive else 0
        )
        is not None
    )


def validate_brief(brief: str, plan: StructuredBriefPlan) -> BriefDraft:
    fields = {}
    warnings = [
        "Conceptual intake only. Review and edit every proposed field before the normal concept preview/save workflow; no design has been saved."
    ]
    unsupported_shape = (
        re.search(
            r"\b(?:circular|round|oval|curved|triangular|[lu][- ]shaped|non[- ]?rectangular)\b|\b(?:not|never|without)\s+(?:a\s+)?rectangular\b",
            brief,
            re.IGNORECASE,
        )
        is not None
    )
    if unsupported_shape:
        warnings.append(
            "Unsupported or negated shape appears in the brief. Clarify an explicitly rectangular concept; no candidate was generated."
        )
    unsupported_units = bool(
        re.search(
            r"\b(?:plot|site|lot|footprint|building|floor[- _]+to[- _]+floor|floor[- _]+height|slab[- _]+thickness)(?:[^;\n.]|\.(?=\d)){0,200}(?<![a-zA-Z])(?:mm|cm|km|inches?|inch|yards?|yds?|m2|m3|ft2|ft3|sqft|sqm|millimetres?|millimeters?|centimetres?|centimeters?|kilometres?|kilometers?)\b",
            brief,
            re.IGNORECASE,
        )
    )
    unsupported_units = unsupported_units or bool(
        re.search(
            r"\b(?:plot|site|lot|footprint|building|floor[- _]+to[- _]+floor|floor[- _]+height|slab[- _]+thickness)(?:[^;\n.]|\.(?=\d)){0,200}\d(?:in\b|\s*['\"′″]|\s+in\b(?!\s+(?:metres?|meters?|feet|ft|m)\b))",
            brief,
            re.IGNORECASE,
        )
    )
    unsupported_units = unsupported_units or any(
        bool(set(numeric_matches(brief, field, checked=False)) - set(numeric_matches(brief, field)))
        for field in NUMERIC - {"storeys"}
    )
    if unsupported_units:
        warnings.append(
            "Unsupported or conflicting measurement units appear in a dimension clause. Only explicit metres or feet are supported; no candidate or unit conversion was generated."
        )
    for item in plan.fields:
        reason = None
        value = item.value
        if item.quote not in brief:
            reason = "source quote is not an exact substring"
        elif item.field in NUMERIC:
            try:
                number = Decimal(value)
            except InvalidOperation:
                number = None
            quoted = numeric_candidates(item.quote, item.field)
            supplied = numeric_candidates(brief, item.field)
            if number is None or not number.is_finite() or number <= 0 or value not in quoted:
                reason = "numeric literal is missing, invalid, or belongs to a different field"
            elif len({Decimal(candidate) for candidate in supplied}) != 1:
                reason = "source field has conflicting or ambiguous numeric values"
            elif item.field == "storeys" and (
                not re.fullmatch(r"\d+", value) or not 1 <= int(value) <= 8
            ):
                reason = "storeys must be an explicit integer from 1 to 8"
            elif item.field != "storeys" and (
                not re.fullmatch(r"(?:\d+(?:\.\d{1,4})?|\.\d{1,4})", value) or number > 10000
            ):
                reason = "dimension must be a supported positive decimal literal with at most four fractional places"
        elif item.field in {"plot_unit", "building_unit"}:
            normalized = UNIT_ALIASES.get(value.lower())
            quoted, supplied = (
                unit_candidates(item.quote, item.field),
                unit_candidates(brief, item.field),
            )
            if normalized is None or quoted != {normalized} or supplied != {normalized}:
                reason = "explicit source unit is missing, unsupported, conflicting, or lacks the correct plot/building role"
            else:
                value = normalized
        elif item.field == "template":
            if (
                value.lower() != "rectangular"
                or template_candidates(item.quote) != {"rectangular"}
                or template_candidates(brief) != {"rectangular"}
                or unsupported_shape
            ):
                reason = (
                    "only an explicitly supplied, unambiguous rectangular template is supported"
                )
            else:
                value = "rectangular"
        elif item.field == "name":
            if (
                len(value) > 200
                or not literal_word(value, item.quote)
                or not re.search(r"\b(?:name|named|called)\b", item.quote, re.IGNORECASE)
            ):
                reason = "name needs a literal value and an explicit naming source clause"
        elif not literal_word(value, item.quote):
            reason = "label is not a literal in its source quote"
        if not value.strip() or any(ord(char) < 32 or ord(char) == 127 for char in value):
            reason = "single-line field values are required"
        if reason:
            warnings.append(
                f"{item.field}: removed because {reason}. Enter or clarify this field manually."
            )
        else:
            fields[item.field] = BriefField(value=value, quote=item.quote)
    missing = [field for field in ESSENTIAL if field not in fields]
    candidate = None
    if missing:
        warnings.append(
            "Missing required fields: " + ", ".join(missing) + ". No defaults were supplied."
        )
    elif not unsupported_shape and not unsupported_units:
        try:
            candidate = ConceptInput.model_validate(
                {
                    "name": fields["name"].value,
                    "plot": {
                        "width": fields["plot_width"].value,
                        "depth": fields["plot_depth"].value,
                        "unit": fields["plot_unit"].value,
                    },
                    "building": {
                        "footprint_width": fields["footprint_width"].value,
                        "footprint_depth": fields["footprint_depth"].value,
                        "storeys": int(fields["storeys"].value),
                        "floor_to_floor_height": fields["floor_to_floor_height"].value,
                        "slab_thickness": fields["slab_thickness"].value
                        if "slab_thickness" in fields
                        else None,
                        "unit": fields["building_unit"].value,
                        "template": fields["template"].value,
                    },
                }
            )
        except ValidationError as exc:
            for error in exc.errors():
                path = ".".join(map(str, error["loc"]))
                warnings.append(
                    f"Concept validation {path or 'geometry'}: {error['msg']}. Review the supplied dimensions."
                )
    if "slab_thickness" not in fields:
        warnings.append(
            "Slab thickness was not supplied; slab volume remains unavailable until the user explicitly provides it."
        )
    if (
        fields.get("plot_unit")
        and fields.get("building_unit")
        and fields["plot_unit"].value != fields["building_unit"].value
    ):
        warnings.append(
            "Plot and building explicitly use different units. Original literals and both units are retained; review them before the deterministic concept engine normalizes them."
        )
    return BriefDraft(
        fields=fields,
        missing_fields=missing,
        warnings=warnings,
        conceptual_only=True,
        candidate=candidate,
    )
