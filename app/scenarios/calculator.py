from decimal import ROUND_HALF_UP, Decimal, localcontext

from fastapi import HTTPException
from pydantic import ValidationError

from app.design.generator import ENGINE_VERSION as DESIGN_ENGINE
from app.design.generator import generate
from app.design.schemas import ConceptInput
from app.estimating.calculator import ENGINE_VERSION as COST_ENGINE
from app.estimating.calculator import calculate as calculate_cost
from app.quantities.calculator import decimal_string
from app.scenarios.schemas import (
    BaselineRead,
    DimensionChange,
    DurationChange,
    Metric,
    RateChange,
    ScenarioInput,
    ScenarioResult,
)
from app.scheduling.calculator import (
    ENGINE as SCHEDULE_ENGINE,
)
from app.scheduling.calculator import (
    calculate as calculate_schedule,
)
from app.scheduling.calculator import (
    content_hash,
)

ENGINE = "concept-scenario/1.0.0"
REPORT_VERSION = "scenario-review/1.0.0"


def verify_engines(baseline: BaselineRead):
    if (
        baseline.engine_version != ENGINE
        or baseline.concept.snapshot.engine_version != DESIGN_ENGINE
        or baseline.estimate.calculation_rules_version != COST_ENGINE
        or baseline.schedule.engine_version != SCHEDULE_ENGINE
    ):
        raise HTTPException(
            409, "Pinned calculation engines are unavailable; capture a compatible baseline"
        )
    if (
        generate(baseline.concept.snapshot.original_input).content_hash
        != baseline.concept.snapshot.content_hash
    ):
        raise HTTPException(409, "Pinned concept cannot be reproduced with the available engine")
    estimate = calculate_cost(
        baseline.concept, baseline.library, baseline.estimate.settings_snapshot
    )
    schedule = calculate_schedule(
        baseline.graph,
        baseline.schedule.calendar_snapshot,
        baseline.schedule.settings_snapshot,
        baseline.concept if baseline.schedule.model_version_id else None,
    )
    if (
        estimate.content_hash != baseline.estimate.content_hash
        or schedule.content_hash != baseline.schedule.content_hash
    ):
        raise HTTPException(
            409, "Pinned estimate or schedule cannot be reproduced with the available engines"
        )


def metric(key, category, label, unit, old, new, evidence, warnings=None, money_places=None):
    available = old is not None and new is not None
    delta = percent = None
    percentage_status = "unavailable"
    if available:
        with localcontext() as context:
            context.prec = 100
            difference = Decimal(new) - Decimal(old)
            delta = (
                format(difference, f".{money_places}f")
                if money_places is not None
                else decimal_string(difference)
            )
            if Decimal(old):
                percent = decimal_string(
                    (difference / Decimal(old) * 100).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                )
                percentage_status = "available"
            else:
                percentage_status = "not_applicable"
    return Metric(
        key=key,
        category=category,
        label=label,
        unit=unit,
        baseline=str(old) if old is not None else None,
        proposed=str(new) if new is not None else None,
        delta=delta,
        percent_change=percent,
        status="available" if available else "unavailable",
        percentage_status=percentage_status,
        method="proposed - baseline; percentage = delta / nonzero baseline * 100, ROUND_HALF_UP to four decimal places",
        evidence=evidence,
        warnings=warnings
        or (
            []
            if available
            else ["Missing values remain unavailable; no zero or percentage inferred"]
        ),
    )


def calculate(baseline: BaselineRead, payload: ScenarioInput) -> ScenarioResult:
    verify_engines(baseline)
    changes = sorted(
        payload.changes,
        key=lambda change: (
            change.operation,
            str(change.rate_item_id)
            if isinstance(change, RateChange)
            else str(change.activity_id)
            if isinstance(change, DurationChange)
            else "concept",
        ),
    )
    original = baseline.concept.snapshot.original_input.model_dump(mode="json")
    library = baseline.library.model_copy(deep=True)
    graph = baseline.graph.model_copy(deep=True)
    schedule_settings = baseline.schedule.settings_snapshot.model_copy(deep=True)
    rates = {r.id: r for r in library.items}
    activities = {a.id: a for a in graph.activities}
    warnings = []
    overrides = {}
    for change in changes:
        if isinstance(change, DimensionChange):
            if change.unit != original["building"]["unit"]:
                raise HTTPException(
                    422,
                    "Scenario dimensions must use the frozen concept building source unit; create a new concept version to change units",
                )
            if change.slab_thickness is not None and original["building"]["slab_thickness"] is None:
                raise HTTPException(
                    422,
                    "unsupported: slab thickness can only change when explicitly present in the baseline",
                )
            for field in (
                "footprint_width",
                "footprint_depth",
                "storeys",
                "floor_to_floor_height",
                "slab_thickness",
            ):
                value = getattr(change, field)
                if value is not None:
                    original["building"][field] = value
        elif isinstance(change, RateChange):
            if change.rate_item_id not in rates:
                raise HTTPException(
                    422, "Rate override target must belong to the frozen baseline library"
                )
            rates[change.rate_item_id].unit_rate = decimal_string(Decimal(change.unit_rate))
        else:
            if change.activity_id not in activities:
                raise HTTPException(
                    422, "Activity override target must belong to the frozen baseline graph"
                )
            activity = activities[change.activity_id]
            overrides[activity.key] = change
            activity.duration_workdays = change.duration_workdays
            removed = [
                m
                for m in schedule_settings.duration_mappings
                if m.activity_id == change.activity_id
            ]
            schedule_settings.duration_mappings = [
                m
                for m in schedule_settings.duration_mappings
                if m.activity_id != change.activity_id
            ]
            if removed:
                warnings.append(
                    f"{activity.key}: explicit duration override replaces the frozen quantity/productivity mapping for this scenario"
                )
    try:
        preview = generate(ConceptInput.model_validate(original))
    except ValidationError as exc:
        raise HTTPException(
            422, "Scenario geometry violates the validated concept limits or plot bounds"
        ) from exc
    # The adapter retains source IDs solely as logical correspondence to the frozen aggregate
    # quantities. Proposed geometry has no persisted model/element/quantity identity.
    concept = baseline.concept.model_copy(deep=True)
    source_quantities = {(q.element_key, q.kind): q for q in concept.snapshot.quantities}
    for quantity in preview.quantities:
        source = source_quantities.get((quantity.element_key, quantity.kind))
        if source is None or source.unit != quantity.unit:
            raise HTTPException(
                422, "unsupported: changed quantity topology invalidates frozen mappings"
            )
    source_elements = {e.key: e.id for e in concept.snapshot.elements}
    snapshot_updates = preview.model_dump(exclude={"quantities", "elements"})
    snapshot_updates["quantities"] = [
        q.model_copy(
            update={
                "id": source_quantities[(q.element_key, q.kind)].id,
                "element_id": source_quantities[(q.element_key, q.kind)].element_id,
            }
        )
        for q in preview.quantities
    ]
    snapshot_updates["elements"] = [
        e.model_copy(update={"id": source_elements.get(e.key)}) for e in preview.elements
    ]
    snapshot_updates["original_input"] = ConceptInput.model_validate(original)
    concept.snapshot = concept.snapshot.model_copy(update=snapshot_updates)
    # model_copy does not validate nested fields; keep the normalized parameters typed.
    concept.snapshot.parameters = preview.parameters
    estimate = calculate_cost(concept, library, baseline.estimate.settings_snapshot)
    schedule = calculate_schedule(
        graph,
        baseline.schedule.calendar_snapshot,
        schedule_settings,
        concept if baseline.schedule.model_version_id else None,
    )
    for line in schedule.lines:
        if line.key in overrides:
            change = overrides[line.key]
            old = next(item for item in baseline.schedule.lines if item.key == line.key)
            line.evidence.update(
                scenario_operation="activity_duration_override",
                original_duration_workdays=next(
                    activity.duration_workdays
                    for activity in baseline.graph.activities
                    if activity.key == line.key
                ),
                override_duration_workdays=change.duration_workdays,
                actual_method="scenario_fixed_override",
                engine_duration_method="fixed_csv",
                override_reason=change.reason,
                baseline_duration_workdays=old.duration_workdays,
                baseline_duration_method=old.duration_method,
                baseline_duration_evidence=old.evidence,
            )
            line.warnings.append(
                "Fixed duration supplied explicitly by scenario author; baseline graph unchanged"
            )
    # Preserve the source engine hash and separately hash the overlay/evidence result.
    estimate_engine_hash, schedule_engine_hash = estimate.content_hash, schedule.content_hash
    metrics = []
    old_quantities = {q.kind: q for q in baseline.concept.snapshot.quantities}
    for quantity in preview.quantities:
        old = old_quantities[quantity.kind]
        metrics.append(
            metric(
                f"quantity:{quantity.kind}",
                "quantity",
                quantity.kind.replace("_", " "),
                quantity.unit,
                old.value,
                quantity.value,
                {
                    "source_quantity_id": str(old.id),
                    "source_element_id": str(old.element_id),
                    "baseline_method": old.method,
                    "proposed_method": quantity.method,
                    "baseline_inputs": old.inputs,
                    "proposed_inputs": quantity.inputs,
                },
            )
        )
    cost_unit = baseline.library.currency
    cost_places = baseline.library.minor_units
    for key in ("direct_subtotal", "priced_subtotal"):
        metrics.append(
            metric(
                f"cost:{key}",
                "cost",
                key.replace("_", " "),
                cost_unit,
                getattr(baseline.estimate, key),
                getattr(estimate, key),
                {
                    "estimate_id": str(baseline.estimate_id),
                    "baseline_hash": baseline.estimate.content_hash,
                    "proposed_engine_hash": estimate_engine_hash,
                    "baseline_coverage": baseline.estimate.coverage.model_dump(),
                    "proposed_coverage": estimate.coverage.model_dump(),
                },
                money_places=cost_places,
            )
        )
    old_lines = {line.kind: line for line in baseline.estimate.lines}
    cost_lines = []
    for line in estimate.lines:
        old = old_lines[line.kind]
        item = metric(
            f"cost:line:{line.kind}",
            "cost",
            line.kind.replace("_", " "),
            cost_unit,
            old.amount,
            line.amount,
            {
                "source_quantity_id": str(line.quantity_id),
                "source_rate_item_id": str(line.rate_item_id) if line.rate_item_id else None,
                "baseline": old.model_dump(mode="json"),
                "proposed": line.model_dump(mode="json"),
            },
            money_places=cost_places,
        )
        metrics.append(item)
        cost_lines.append(item)
    old_additions = {item.kind: item for item in baseline.estimate.additions}
    for addition in estimate.additions:
        metrics.append(
            metric(
                f"cost:addition:{addition.kind}",
                "cost",
                addition.kind,
                cost_unit,
                old_additions[addition.kind].amount,
                addition.amount,
                {"percent": addition.percent, "basis": addition.basis},
                money_places=cost_places,
            )
        )
    metrics.append(
        metric(
            "schedule:project_duration_workdays",
            "schedule",
            "project duration",
            "workdays",
            baseline.schedule.project_duration_workdays,
            schedule.project_duration_workdays,
            {
                "schedule_run_id": str(baseline.schedule_run_id),
                "baseline_hash": baseline.schedule.content_hash,
                "proposed_engine_hash": schedule_engine_hash,
                "baseline_critical_activities": baseline.schedule.critical_activities,
                "proposed_critical_activities": schedule.critical_activities,
                "baseline_finish_date": str(baseline.schedule.project_finish_date)
                if baseline.schedule.project_finish_date
                else None,
                "proposed_finish_date": str(schedule.project_finish_date)
                if schedule.project_finish_date
                else None,
            },
        )
    )
    old_schedule = {line.key: line for line in baseline.schedule.lines}
    schedule_lines = []
    for line in schedule.lines:
        old = old_schedule[line.key]
        item = metric(
            f"schedule:activity:{line.key}",
            "schedule",
            f"{line.key}: {line.name}",
            "workdays",
            old.duration_workdays,
            line.duration_workdays,
            {
                "source_activity_id": str(line.activity_id),
                "baseline": old.model_dump(mode="json"),
                "proposed": line.model_dump(mode="json"),
                "non_additive": "Activity duration deltas do not sum to project duration delta",
            },
        )
        metrics.append(item)
        schedule_lines.append(item)

    def contributors(items):
        return sorted(
            [item for item in items if item.delta is not None and Decimal(item.delta) != 0],
            key=lambda item: (Decimal(item.delta).copy_abs().copy_negate(), item.key),
        )[:10]

    old_keys = {e.key for e in baseline.concept.snapshot.elements}
    new_keys = {e.key for e in preview.elements}
    incomplete = estimate.coverage.status == "incomplete" or schedule.status == "incomplete"
    warnings.extend(
        [
            *estimate.warnings,
            *schedule.warnings,
            "Source model, snapshot, element, quantity, rate and activity IDs identify frozen baseline evidence; proposed geometry/quantities are scenario-only results with no new persisted model IDs",
            "Conceptual comparison requires human review; no scenario has been approved or applied",
        ]
    )
    result = ScenarioResult(
        baseline=baseline,
        changes=changes,
        proposed_concept=preview,
        proposed_estimate=estimate,
        proposed_schedule=schedule,
        metrics=metrics,
        top_cost_contributors=contributors(cost_lines),
        top_schedule_contributors=contributors(schedule_lines),
        added_element_keys=sorted(new_keys - old_keys),
        removed_element_keys=sorted(old_keys - new_keys),
        warnings=list(dict.fromkeys(warnings)),
        assumptions=[
            "Frozen mappings, scope reasons, additions, currency rules, calendar, start date and daily productivity are reused exactly",
            "Supported rectangle aggregate quantities correspond by element key and quantity kind; source IDs are logical evidence references",
            "Signed deltas use proposed minus baseline; activity changes are not summed into project duration",
            "An empty change list explicitly compares the unchanged frozen baseline",
        ],
        exclusions=[
            "Material substitutions, IFC revisions or geometry changes, structural design, resource levelling and automatic approvals",
            "Missing prices, quantities and durations remain unavailable; no inferred market rates or productivity",
        ],
        status="needs_review" if incomplete else "compared",
        engine_version=ENGINE,
        report_version=REPORT_VERSION,
        content_hash="",
    )
    result.content_hash = content_hash(result.model_dump(mode="json", exclude={"content_hash"}))
    return result
