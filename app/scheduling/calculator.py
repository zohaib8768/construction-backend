import hashlib
import json
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from math import ceil

from fastapi import HTTPException

from app.design.schemas import ConceptRead
from app.scheduling.csv_io import topological
from app.scheduling.schemas import (
    CalendarRead,
    GraphRead,
    ScheduleInput,
    ScheduleLineRead,
    ScheduleResult,
)

ENGINE = "fs0-working-day-cpm/1.0.0"
MAX_DURATION = 10000


def content_hash(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    ).hexdigest()


def working_dates(start, count, calendar):
    holidays = set(calendar.holidays)
    weekdays = set(calendar.working_weekdays)
    dates = []
    current = start
    while len(dates) < count:
        if current.weekday() in weekdays and current not in holidays:
            dates.append(current)
        current += timedelta(days=1)
    return dates


def calculate(
    graph: GraphRead,
    calendar: CalendarRead,
    payload: ScheduleInput,
    concept: ConceptRead | None = None,
) -> ScheduleResult:
    order, predecessors = topological(
        [a.key for a in graph.activities],
        [(e.predecessor, e.successor) for e in graph.dependencies],
    )
    activities = {a.key: a for a in graph.activities}
    ids = {a.id: a for a in graph.activities}
    mappings = {m.activity_id: m for m in payload.duration_mappings}
    quantities = {q.id: q for q in concept.snapshot.quantities} if concept else {}
    for mapping in mappings.values():
        if mapping.activity_id not in ids:
            raise HTTPException(422, "Duration mapping activity must belong to the selected graph")
        if ids[mapping.activity_id].duration_workdays is not None:
            raise HTTPException(
                422,
                "Fixed CSV durations cannot be overridden; import a new graph with blank duration",
            )
        if mapping.quantity_id not in quantities:
            raise HTTPException(422, "Mapped quantity must belong to the selected model snapshot")
        if quantities[mapping.quantity_id].unit != mapping.unit:
            raise HTTPException(
                422, "Productivity unit must match the SI quantity unit; no implicit conversion"
            )
    lines = {}
    warnings = []
    used = [m.quantity_id for m in mappings.values()]
    if len(set(used)) != len(used):
        warnings.append(
            "Quantity reused across activities: review explicit scope reasons for overlapping work"
        )
    for key in order:
        activity = activities[key]
        duration = activity.duration_workdays
        method = "fixed_csv" if duration is not None else "unavailable"
        evidence = {
            "original_duration_workdays": duration,
            "source": graph.source,
            "source_row": activity.source_row,
        }
        line_warnings = []
        mapping = mappings.get(activity.id)
        if mapping:
            quantity = quantities[mapping.quantity_id]
            evidence.update(
                quantity=quantity.value,
                unit=quantity.unit,
                daily_productivity=mapping.daily_productivity,
                reason=mapping.reason,
                quantity_method=quantity.method,
                quantity_inputs=quantity.inputs,
                quantity_source_type=quantity.source_type,
                element_id=str(quantity.element_id),
            )
            if quantity.value is not None and quantity.status == "available":
                # Fraction avoids rounding a quotient near an integer before ceiling.
                duration = ceil(
                    Fraction(Decimal(quantity.value))
                    / Fraction(Decimal(mapping.daily_productivity))
                )
                method = "quantity_productivity_ceiling"
            else:
                line_warnings.extend(quantity.warnings)
        if duration is None:
            line_warnings.append(
                f"{key}: duration unavailable; provide fixed duration or explicit quantity/productivity"
            )
        elif duration > MAX_DURATION:
            raise HTTPException(422, "Calculated activity duration exceeds 10000 working days")
        lines[key] = ScheduleLineRead(
            activity_id=activity.id,
            key=key,
            name=activity.name,
            source_row=activity.source_row,
            predecessors=predecessors[key],
            duration_workdays=duration,
            duration_method=method,
            quantity_id=mapping.quantity_id if mapping else None,
            evidence=evidence,
            warnings=line_warnings,
        )
        warnings.extend(line_warnings)
    complete = all(line.duration_workdays is not None for line in lines.values())
    project_duration = None
    effective_start = finish_date = None
    critical_edges = []
    if complete:
        successors = {key: [] for key in order}
        for edge in graph.dependencies:
            successors[edge.predecessor].append(edge.successor)
        for key in order:
            line = lines[key]
            line.earliest_start = max(
                (lines[p].earliest_finish for p in predecessors[key]), default=0
            )
            line.earliest_finish = line.earliest_start + line.duration_workdays
        project_duration = max(line.earliest_finish for line in lines.values())
        if project_duration > MAX_DURATION:
            raise HTTPException(422, "Project horizon exceeds 10000 working days")
        dates = working_dates(payload.start_date, project_duration + 1, calendar)
        effective_start = dates[0]
        finish_date = dates[max(0, project_duration - 1)]
        for key in reversed(order):
            line = lines[key]
            line.latest_finish = min(
                (lines[s].latest_start for s in successors[key]), default=project_duration
            )
            line.latest_start = line.latest_finish - line.duration_workdays
            line.total_float = line.latest_start - line.earliest_start
            line.critical = line.total_float == 0
            line.start_date = dates[line.earliest_start]
            line.finish_date = (
                dates[line.earliest_finish - 1]
                if line.duration_workdays
                else dates[line.earliest_start]
            )
        # A zero-duration terminal milestone occurs at its offset, possibly the next workday.
        finish_date = max(line.finish_date for line in lines.values())
        critical_edges = [
            edge
            for edge in graph.dependencies
            if lines[edge.predecessor].critical
            and lines[edge.successor].critical
            and lines[edge.predecessor].earliest_finish == lines[edge.successor].earliest_start
        ]
    else:
        warnings.append(
            "Incomplete graph: CPM dates, float and project finish are unavailable for the entire run"
        )
    settings = payload.model_copy(
        update={
            "duration_mappings": sorted(payload.duration_mappings, key=lambda m: str(m.activity_id))
        }
    )
    result = ScheduleResult(
        activity_version_id=graph.id,
        calendar_id=calendar.id,
        model_version_id=concept.id if concept else None,
        snapshot_id=concept.snapshot.id if concept else None,
        design_content_hash=concept.snapshot.content_hash if concept else None,
        design_engine_version=concept.snapshot.engine_version if concept else None,
        activities_hash=graph.activities_hash,
        dependencies_hash=graph.dependencies_hash,
        activity_source=graph.source,
        is_demo_data=graph.is_demo_data,
        calendar_snapshot=calendar,
        settings_snapshot=settings,
        engine_version=ENGINE,
        content_hash="",
        status="complete" if complete else "incomplete",
        project_duration_workdays=project_duration,
        effective_start_date=effective_start,
        project_finish_date=finish_date,
        critical_activities=[key for key in order if lines[key].critical],
        critical_dependencies=critical_edges,
        dependencies=graph.dependencies,
        lines=[lines[key] for key in sorted(lines)],
        warnings=warnings,
        assumptions=[
            "FS zero lag only; integer working days; earliest start aligned to the next working date",
            "Finish offsets are exclusive; displayed finish is the last occupied working date; zero-duration milestones occur at their start offset",
            "Daily productivity already expresses working-day capacity; hours per day do not rescale durations",
            "Timezone labels local calendar dates; no hourly shifts or DST arithmetic",
        ],
        exclusions=[
            "Resource levelling, crew scaling, procurement inference, non-FS links, lags, subday work and scenarios",
            "Human review required; calculated dates are a conceptual plan, not a completion guarantee",
        ],
    )
    hashed = result.model_dump(mode="json", exclude={"content_hash"})
    hashed["settings_snapshot"].pop("name")
    hashed["calendar_snapshot"].pop("name")
    hashed["calendar_snapshot"].pop("created_at")
    result.content_hash = content_hash(hashed)
    return result
