"""Original synthetic formulas test research arithmetic and leakage gates, not accuracy."""

import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.predictions.engine import digest, evaluate, inside_hull
from app.predictions.schemas import ResearchInput

DATASET = json.loads(
    (
        Path(__file__).resolve().parents[1] / "fixtures/predictions/synthetic-baseline.json"
    ).read_text()
)
FORECAST = dict(planned_cost="2000", planned_working_days=15, as_of="2026-10-19T00:00:00Z")


def payload():
    return dict(dataset=copy.deepcopy(DATASET), forecast=FORECAST.copy())


def test_synthetic_formula_heldout_prediction_and_reproducible_hash():
    body = payload()
    original = copy.deepcopy(body)
    result = evaluate(ResearchInput.model_validate(body))
    assert result.status == "evaluated" and result.reason is None
    assert (
        result.dataset_kind == "synthetic"
        and result.authoritative is False
        and result.persisted is False
    )
    assert result.forecast.final_cost == "2400.00"
    assert result.forecast.final_working_days == pytest.approx(16.5)
    assert result.forecast.cost_calibration_envelope == ["2400.00", "2400.00"]
    assert result.forecast_input.model_dump(mode="json")["planned_cost"] == "2000"
    assert all(metric.beats_baseline and metric.test_mae < 1e-8 for metric in result.metrics)
    assert result.partition_counts == dict(train=10, calibration=5, test=5)
    assert result.project_counts == dict(train=2, calibration=1, test=1)
    assert result.content_hash == digest(result.model_dump(mode="json", exclude={"content_hash"}))
    assert evaluate(ResearchInput.model_validate(body)) == result and body == original


def test_test_labels_never_fit_coefficients_or_calibration_envelopes():
    before = evaluate(ResearchInput.model_validate(payload()))
    changed = payload()
    for row in changed["dataset"]["records"]:
        if row["partition"] == "test":
            row["actual_cost"] = row["planned_cost"]
            row["actual_working_days"] = row["planned_working_days"]
    after = evaluate(ResearchInput.model_validate(changed))
    assert after.model_parameters == before.model_parameters
    assert [
        (m.calibration_log_residual_min, m.calibration_log_residual_max) for m in after.metrics
    ] == [(m.calibration_log_residual_min, m.calibration_log_residual_max) for m in before.metrics]
    assert after.forecast is None and "Both targets" in after.reason
    assert after.metrics[0].baseline_mae == 0


def test_calibration_labels_affect_only_residual_envelopes_not_fit_or_test_scores():
    before = evaluate(ResearchInput.model_validate(payload()))
    changed = payload()
    for row in changed["dataset"]["records"]:
        if row["partition"] == "calibration":
            row["actual_cost"] = str(Decimal(row["actual_cost"]) * Decimal("1.1"))
    after = evaluate(ResearchInput.model_validate(changed))
    assert after.model_parameters == before.model_parameters
    assert after.metrics[0].test_mae == before.metrics[0].test_mae
    assert after.forecast.final_cost == before.forecast.final_cost
    assert after.forecast.cost_calibration_envelope != before.forecast.cost_calibration_envelope


@pytest.mark.parametrize(
    "change",
    [
        "permission",
        "baseline",
        "group",
        "duplicate",
        "chronology",
        "naive_time",
        "future_label",
        "negative_cost",
        "zero_cost",
        "tiny_days",
        "float_cost",
        "bool_days",
        "nonfinite",
        "unknown_feature",
        "undersized",
    ],
)
def test_rejects_invalid_data_and_common_leakage(change):
    body = payload()
    records = body["dataset"]["records"]
    if change == "permission":
        body["dataset"]["permission_to_use"] = False
    elif change == "baseline":
        body["dataset"]["confirm_baseline_features_only"] = False
    elif change == "group":
        records[-1]["project_group"] = records[0]["project_group"]
    elif change == "duplicate":
        records[-1].update(
            {
                key: records[0][key]
                for key in (
                    "planned_cost",
                    "planned_working_days",
                    "actual_cost",
                    "actual_working_days",
                )
            }
        )
    elif change == "chronology":
        records[0]["completed_at"] = "2024-01-01T00:00:00Z"
    elif change == "naive_time":
        records[0]["baseline_at"] = "2021-01-01T00:00:00"
    elif change == "future_label":
        body["forecast"]["as_of"] = "2025-01-01T00:00:00Z"
    elif change == "negative_cost":
        records[0]["actual_cost"] = "-1"
    elif change == "zero_cost":
        records[0]["actual_cost"] = "0"
    elif change == "tiny_days":
        records[0]["actual_working_days"] = 1e-300
    elif change == "float_cost":
        records[0]["planned_cost"] = 1000
    elif change == "bool_days":
        records[0]["actual_working_days"] = True
    elif change == "nonfinite":
        records[0]["actual_working_days"] = float("inf")
    elif change == "unknown_feature":
        records[0]["actual_progress"] = 100
    elif change == "undersized":
        records.pop()
    with pytest.raises(ValidationError):
        ResearchInput.model_validate(body)


def test_rank_deficient_and_extrapolated_forecasts_abstain():
    body = payload()
    for row in body["dataset"]["records"][:10]:
        row["planned_working_days"] = 10
    result = evaluate(ResearchInput.model_validate(body))
    assert result.status == "unsupported" and result.forecast is None
    body = payload()
    body["forecast"]["planned_cost"] = "50000"
    result = evaluate(ResearchInput.model_validate(body))
    assert (
        result.status == "evaluated" and result.forecast is None and "convex hull" in result.reason
    )


def test_convex_hull_rejects_range_box_extrapolation():
    import numpy as np

    points = np.asarray([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]])
    assert inside_hull([0.1, 0.1], points)
    assert inside_hull([0.0, 1.0], points)
    assert not inside_hull([0.9, 0.9], points)


def test_metrics_weight_projects_equally_instead_of_overweighting_large_groups():
    body = payload()
    rows = body["dataset"]["records"][-5:]
    for index, row in enumerate(rows):
        row["project_group"] = "test_A" if index < 2 else "test_B"
        multiplier = Decimal("1") if index < 2 else Decimal("1.5")
        row["actual_cost"] = str(Decimal(row["planned_cost"]) * multiplier)
    result = evaluate(ResearchInput.model_validate(body))
    assert result.metrics[0].test_mae == pytest.approx(820, abs=1e-8)
    assert result.project_counts["test"] == 2
