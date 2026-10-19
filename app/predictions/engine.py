"""Small reproducible research baseline. Training never sees calibration/test labels."""

import hashlib
import json
import math
from decimal import ROUND_HALF_UP, Decimal

import numpy as np

from app.predictions.schemas import ResearchInput, ResearchReport

PARTITIONS = ("train", "calibration", "test")
LIMITATIONS = [
    "Research only. User-supplied permission, historical labels and baseline timing are attestations; independently verify their accuracy and relevance.",
    "Two supplied pre-work features only: planned cost in one currency and planned working days. OLS is trained on training projects only; project groups cannot cross partitions. No causal or production accuracy claim.",
    "Calibration envelopes are the observed signed log-residual range of calibration projects, not confidence intervals, guaranteed coverage or contingency allowances. Test labels never fit the model or envelopes.",
    "A forecast requires full-rank training, interpolation inside its feature convex hull, and held-out improvement over the planned-value baseline for both targets. Estimates/schedules/scenarios remain unchanged and authoritative.",
    "Repeated testing can overfit a holdout. Keep an untouched external evaluation set and obtain professional review before operational use. Synthetic datasets establish arithmetic only.",
]


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode()
    ).hexdigest()


def features(rows):
    return np.asarray(
        [[math.log(float(row.planned_cost)), math.log(row.planned_working_days)] for row in rows],
        dtype=float,
    )


def design(raw, mean, scale):
    return np.column_stack((np.ones(len(raw)), (raw - mean) / scale))


def inside_hull(point, training):
    """2-D monotone hull; a range box alone would permit unsupported extrapolation."""
    points = sorted(set(map(tuple, training.tolist())))

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for item in points:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], item) <= 0:
            lower.pop()
        lower.append(item)
    for item in reversed(points):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], item) <= 0:
            upper.pop()
        upper.append(item)
    hull = lower[:-1] + upper[:-1]
    return len(hull) >= 3 and all(
        cross(hull[i], hull[(i + 1) % len(hull)], point) >= -1e-10 for i in range(len(hull))
    )


def money(value):
    return format(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


def evaluate(payload: ResearchInput):
    dataset = payload.dataset
    rows = {
        partition: [row for row in dataset.records if row.partition == partition]
        for partition in PARTITIONS
    }
    report = dict(
        dataset_hash=digest(dataset.model_dump(mode="json")),
        dataset_kind=dataset.dataset_kind,
        currency=dataset.currency,
        status="unsupported",
        reason=None,
        hours_per_working_day=dataset.hours_per_working_day,
        forecast_input=payload.forecast,
        partition_counts={key: len(value) for key, value in rows.items()},
        project_counts={
            key: len({row.project_group for row in value}) for key, value in rows.items()
        },
        metrics=[],
        model_parameters={},
        forecast=None,
        limitations=LIMITATIONS,
    )
    raw = features(rows["train"])
    mean, scale = raw.mean(axis=0), raw.std(axis=0)
    if np.any(scale < 1e-8):
        report["reason"] = "Training features have insufficient independent variation"
        return finish(report)
    x = design(raw, mean, scale)
    targets = np.asarray(
        [
            [math.log(float(row.actual_cost)), math.log(row.actual_working_days)]
            for row in rows["train"]
        ]
    )
    coefficients, _, rank, singular = np.linalg.lstsq(x, targets, rcond=None)
    if rank != 3 or singular[-1] / singular[0] < 1e-6 or not np.isfinite(coefficients).all():
        report["reason"] = "Training design is rank deficient or numerically unstable"
        return finish(report)
    report["model_parameters"] = {
        "features": [
            "intercept",
            "standardized_log_planned_cost",
            "standardized_log_planned_working_days",
        ],
        "log_feature_mean": mean.tolist(),
        "log_feature_scale": scale.tolist(),
        "target_order": ["log_final_cost", "log_final_working_days"],
        "coefficients": coefficients.tolist(),
        "rank": int(rank),
    }
    predictions = {}
    for partition in ("calibration", "test"):
        predicted_log = design(features(rows[partition]), mean, scale) @ coefficients
        # Never publish overflow, absurd out-of-range regression or zero-duration results.
        if not np.isfinite(predicted_log).all() or np.any(np.abs(predicted_log) > 40):
            report["reason"] = "Regression exceeds supported numerical output bounds"
            return finish(report)
        predictions[partition] = np.exp(predicted_log)
    actual = {
        partition: np.asarray(
            [[float(row.actual_cost), row.actual_working_days] for row in rows[partition]]
        )
        for partition in ("calibration", "test")
    }
    residuals = np.log(actual["calibration"]) - np.log(predictions["calibration"])
    low, high = residuals.min(axis=0), residuals.max(axis=0)
    baseline = np.asarray(
        [[float(row.planned_cost), row.planned_working_days] for row in rows["test"]]
    )
    for index, target in enumerate(("final_cost", "final_working_days")):
        errors = np.abs(predictions["test"][:, index] - actual["test"][:, index])
        naive = np.abs(baseline[:, index] - actual["test"][:, index])

        def project_mean(values):
            return float(
                np.mean(
                    [
                        np.mean(
                            [
                                value
                                for row, value in zip(rows["test"], values, strict=True)
                                if row.project_group == group
                            ]
                        )
                        for group in sorted({row.project_group for row in rows["test"]})
                    ]
                )
            )

        mae, naive_mae = project_mean(errors), project_mean(naive)
        report["metrics"].append(
            dict(
                target=target,
                unit=dataset.currency if index == 0 else "working_day",
                test_mae=mae,
                baseline_mae=naive_mae,
                test_mean_absolute_relative_error=project_mean(errors / actual["test"][:, index]),
                beats_baseline=mae + 1e-8 < naive_mae,
                calibration_log_residual_min=float(low[index]),
                calibration_log_residual_max=float(high[index]),
            )
        )
    report["status"] = "evaluated"
    if payload.forecast is not None:
        point = features([payload.forecast])
        if not inside_hull((point[0] - mean) / scale, (raw - mean) / scale):
            report["reason"] = (
                "Forecast is outside the training feature convex hull; extrapolation is unsupported"
            )
        elif not all(metric["beats_baseline"] for metric in report["metrics"]):
            report["reason"] = (
                "Both targets must improve held-out MAE over the planned-value baseline before forecasting"
            )
        else:
            log_prediction = (design(point, mean, scale) @ coefficients)[0]
            combined = np.asarray([log_prediction, log_prediction + low, log_prediction + high])
            if np.isfinite(combined).all() and np.max(np.abs(combined)) <= 40:
                predicted, lower, upper = np.exp(combined)
                if all(
                    0.01 <= values[0] <= 1e12 and 0.001 <= values[1] <= 100000
                    for values in (predicted, lower, upper)
                ):
                    report["forecast"] = dict(
                        final_cost=money(predicted[0]),
                        final_working_days=float(predicted[1]),
                        cost_calibration_envelope=[money(lower[0]), money(upper[0])],
                        days_calibration_envelope=[float(lower[1]), float(upper[1])],
                    )
                else:
                    report["reason"] = (
                        "Forecast/envelope exceeds supported cost or working-day bounds"
                    )
            else:
                report["reason"] = "Forecast exceeds supported numerical bounds"
    return finish(report)


def finish(value):
    # Hash the full public report, including explicit engine/schema/authority defaults.
    result = ResearchReport(**value, content_hash="0" * 64)
    result.content_hash = digest(result.model_dump(mode="json", exclude={"content_hash"}))
    return result
