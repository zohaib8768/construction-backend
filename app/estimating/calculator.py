import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal, localcontext

from fastapi import HTTPException

from app.design.schemas import ConceptRead
from app.estimating.schemas import (
    AdditionRead,
    CoverageRead,
    EstimateInput,
    EstimateResult,
    LibraryRead,
    LineRead,
)
from app.models.ifc_schemas import IfcModelRead
from app.quantities.calculator import decimal_string

ENGINE_VERSION = "quantity-cost/1.0.0"


def calculate(
    concept: ConceptRead | IfcModelRead, library: LibraryRead, payload: EstimateInput
) -> EstimateResult:
    quantities = {q.id: q for q in concept.snapshot.quantities}
    if set(quantities) != {m.quantity_id for m in payload.mappings}:
        raise HTTPException(
            422,
            "Provide exactly one explicit disposition for every quantity in this saved snapshot",
        )
    rates = {r.id: r for r in library.items}
    counts = dict.fromkeys(["priced", "unpriced", "unavailable", "excluded"], 0)
    lines = []
    with localcontext() as context:
        context.prec = 100  # Numeric(48,24) * rate(24,6), then percentage additions.
        quantum = Decimal(1).scaleb(-library.minor_units)

        def money(value: Decimal) -> str:
            return format(value.quantize(quantum, rounding=ROUND_HALF_UP), "f")

        for mapping in sorted(
            payload.mappings,
            key=lambda m: (quantities[m.quantity_id].kind, str(m.quantity_id)),
        ):
            q = quantities[mapping.quantity_id]
            rate = rates.get(mapping.rate_item_id) if mapping.rate_item_id else None
            if mapping.rate_item_id and rate is None:
                raise HTTPException(422, "Mapped rate must belong to the selected library version")
            if rate and rate.unit != q.unit:
                raise HTTPException(
                    422,
                    f"Incompatible units for {q.kind}: {q.unit} quantity / {rate.unit} rate; no implicit conversion",
                )
            status = (
                "excluded"
                if mapping.disposition == "exclude"
                else "unavailable"
                if q.status == "unavailable"
                else "priced"
                if rate
                else "unpriced"
            )
            warnings = list(q.warnings)
            if status != "priced":
                warnings.append(
                    {
                        "excluded": "Explicitly excluded from priced scope.",
                        "unavailable": "Quantity unavailable; no amount calculated.",
                        "unpriced": "No price selected; amount is unpriced, not zero.",
                    }[status]
                )
            unrounded = Decimal(q.value) * Decimal(rate.unit_rate) if status == "priced" else None
            lines.append(
                LineRead(
                    quantity_id=q.id,
                    element_id=q.element_id,
                    kind=q.kind,
                    quantity=q.value,
                    unit=q.unit,
                    quantity_method=q.method,
                    quantity_inputs=q.inputs,
                    quantity_source_type=q.source_type,
                    disposition=mapping.disposition,
                    status=status,
                    rate_item_id=rate.id if rate else None,
                    cost_code=rate.cost_code if rate else None,
                    description=rate.description if rate else None,
                    category=rate.category if rate else None,
                    unit_rate=rate.unit_rate if rate else None,
                    rate_source_row=rate.source_row if rate else None,
                    unrounded_amount=decimal_string(unrounded) if unrounded is not None else None,
                    amount=money(unrounded) if unrounded is not None else None,
                    method="quantity * unit_rate; ROUND_HALF_UP per line to currency minor units"
                    if status == "priced"
                    else "no calculation",
                    reason=mapping.reason,
                    warnings=warnings,
                )
            )
            counts[status] += 1
        direct = (
            sum((Decimal(line.amount) for line in lines if line.amount is not None), Decimal(0))
            if counts["priced"]
            else None
        )
        additions = []
        for kind, percent in payload.additions.model_dump().items():
            unrounded = direct * Decimal(percent) / 100 if direct is not None else None
            additions.append(
                AdditionRead(
                    kind=kind,
                    percent=percent,
                    basis="priced_direct_subtotal",
                    unrounded_amount=decimal_string(unrounded) if unrounded is not None else None,
                    amount=money(unrounded) if unrounded is not None else None,
                )
            )
        subtotal = (
            direct + sum((Decimal(a.amount) for a in additions), Decimal(0))
            if direct is not None
            else None
        )
        coverage = CoverageRead(
            total=len(lines),
            **counts,
            status="incomplete" if counts["unpriced"] or counts["unavailable"] else "priced_scope",
        )
        is_ifc = concept.source_type == "ifc"
        warnings = (
            [
                "Priced subtotal for declared model-assisted scope; not a full project budget or binding quote.",
                "Authored net/gross quantities and approximate geometry volume are separate scope measures; review overlaps before pricing.",
                *concept.warnings,
            ]
            if is_ifc
            else [
                "Priced subtotal for the declared conceptual scope; not a full project budget or binding quote."
            ]
        )
        if coverage.status == "incomplete":
            warnings.append(
                "Incomplete pricing: unresolved or unavailable quantities remain; missing amounts are not zero."
            )
        if counts["excluded"]:
            warnings.append(
                f"{counts['excluded']} quantities explicitly excluded. Review scope for overlaps and omissions."
            )
        if library.is_demo_data:
            warnings.append(
                "Synthetic demonstration rates included; not market prices and not for contracts."
            )
        if is_ifc and concept.is_demo_data:
            warnings.append(
                "Demonstration IFC source included; this estimate uses demonstration model data."
            )
        # A canonical settings order makes equivalent request ordering reproducible.
        settings = payload.model_copy(
            update={"mappings": sorted(payload.mappings, key=lambda m: str(m.quantity_id))}
        )
        result = EstimateResult(
            model_version_id=concept.id,
            snapshot_id=concept.snapshot.id,
            design_content_hash=concept.snapshot.content_hash,
            design_engine_version=concept.snapshot.engine_version,
            rate_library_id=library.id,
            rate_source_hash=library.source_hash,
            rate_source=library.source,
            rate_region=library.region,
            rate_effective_date=library.effective_date,
            currency=library.currency,
            minor_units=library.minor_units,
            currency_rules_version=library.currency_rules_version,
            is_demo_data=library.is_demo_data or (is_ifc and concept.is_demo_data),
            calculation_rules_version=ENGINE_VERSION,
            content_hash="",
            settings_snapshot=settings,
            coverage=coverage,
            direct_subtotal=money(direct) if direct is not None else None,
            additions=additions,
            priced_subtotal=money(subtotal) if subtotal is not None else None,
            warnings=warnings,
            assumptions=[
                *concept.snapshot.assumptions,
                "Explicit one-to-one quantity/cost-code mapping; matching SI units only.",
                "All five additions are independently based on the rounded priced direct subtotal; no compounded tax/markup.",
                "Currency amounts use ROUND_HALF_UP per line and per addition; totals sum rounded stored amounts.",
            ],
            exclusions=[
                *[item for item in concept.snapshot.exclusions if not item.startswith("Costs,")],
                "Schedules, IFC export and professional certification",
                "Unmapped materials, assemblies and activities; no inferred quantities, implicit conversions or FX."
                if is_ifc
                else "Unmapped materials, assemblies and activities; no net quantities, implicit conversions or FX.",
            ],
            lines=lines,
        )
        # Name and generated estimate/line IDs are labels, not calculation inputs.
        semantic = result.model_dump(mode="json", exclude={"content_hash"})
        semantic["settings_snapshot"].pop("name")
        result.content_hash = hashlib.sha256(
            json.dumps(semantic, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return result
