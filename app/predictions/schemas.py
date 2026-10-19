"""Permissioned, baseline-only historical research inputs; no learned artifacts trusted."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

Money = Annotated[str, Field(pattern=r"^(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,6})?$")]
Days = Annotated[float, Field(strict=True, ge=0.001, le=100000, allow_inf_nan=False)]


def positive_cost(value):
    if Decimal(value) <= 0:
        raise ValueError("Cost must be positive")
    return value


class ResearchPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    planned_cost: Money
    planned_working_days: Days

    _positive_planned = field_validator("planned_cost")(positive_cost)


class HistoricalRecord(ResearchPoint):
    record_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    project_group: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    partition: Literal["train", "calibration", "test"]
    baseline_at: datetime
    completed_at: datetime
    actual_cost: Money
    actual_working_days: Days
    _positive_actual = field_validator("actual_cost")(positive_cost)

    @model_validator(mode="after")
    def chronological(self):
        if (
            self.baseline_at.tzinfo is None
            or self.completed_at.tzinfo is None
            or self.baseline_at >= self.completed_at
        ):
            raise ValueError(
                "Use timezone-aware baseline/completion times, with baseline before completion"
            )
        return self


class ForecastPoint(ResearchPoint):
    as_of: datetime

    @field_validator("as_of")
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None:
            raise ValueError("Forecast as-of time must include its timezone")
        return value


class ResearchDataset(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    schema_version: Literal["prediction-dataset/1.0.0"]
    name: str = Field(min_length=1, max_length=200)
    source: str = Field(min_length=1, max_length=2000)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    hours_per_working_day: float = Field(strict=True, gt=0, le=24, allow_inf_nan=False)
    dataset_kind: Literal["historical", "synthetic"]
    permission_to_use: StrictBool
    confirm_baseline_features_only: StrictBool
    records: list[HistoricalRecord] = Field(min_length=20, max_length=300)

    @field_validator("name", "source")
    @classmethod
    def plain_text(cls, value):
        if any((ord(char) < 32 and char not in "\n\t") or ord(char) == 127 for char in value):
            raise ValueError("Use text, newlines and tabs only")
        return value

    @model_validator(mode="after")
    def permissions_and_splits(self):
        if not self.permission_to_use or not self.confirm_baseline_features_only:
            raise ValueError(
                "Confirm data permission and that features existed at the pre-work baseline"
            )
        if len({row.record_id for row in self.records}) != len(self.records):
            raise ValueError("Historical record IDs must be unique")
        groups = {}
        features = {}
        for row in self.records:
            if row.project_group in groups and groups[row.project_group] != row.partition:
                raise ValueError("A project group cannot cross train/calibration/test partitions")
            groups[row.project_group] = row.partition
            # Exact copied feature/label rows across partitions are another common leak.
            signature = (
                str(Decimal(row.planned_cost).normalize()),
                row.planned_working_days,
                str(Decimal(row.actual_cost).normalize()),
                row.actual_working_days,
            )
            if signature in features and features[signature] != row.partition:
                raise ValueError("Duplicate historical observations cannot cross partitions")
            features[signature] = row.partition
        for partition, minimum, group_minimum in (
            ("train", 10, 2),
            ("calibration", 5, 1),
            ("test", 5, 1),
        ):
            rows = [row for row in self.records if row.partition == partition]
            if len(rows) < minimum or len({row.project_group for row in rows}) < group_minimum:
                raise ValueError(
                    f"{partition} requires at least {minimum} records and {group_minimum} distinct project groups"
                )
        for earlier, later in (("train", "calibration"), ("calibration", "test")):
            if max(row.completed_at for row in self.records if row.partition == earlier) >= min(
                row.baseline_at for row in self.records if row.partition == later
            ):
                raise ValueError(
                    "Train, calibration and test must be chronological: earlier labels must be available before later baselines"
                )
        return self


class ResearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: ResearchDataset
    forecast: ForecastPoint | None = None

    @model_validator(mode="after")
    def forecast_cutoff(self):
        if (
            self.forecast
            and max(row.completed_at for row in self.dataset.records) > self.forecast.as_of
        ):
            raise ValueError(
                "Historical completion labels must be available by the forecast as-of time"
            )
        return self


class TargetMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: Literal["final_cost", "final_working_days"]
    unit: str
    test_mae: float = Field(ge=0, allow_inf_nan=False)
    baseline_mae: float = Field(ge=0, allow_inf_nan=False)
    test_mean_absolute_relative_error: float = Field(ge=0, allow_inf_nan=False)
    beats_baseline: bool
    calibration_log_residual_min: float = Field(allow_inf_nan=False)
    calibration_log_residual_max: float = Field(allow_inf_nan=False)


class ResearchForecast(BaseModel):
    model_config = ConfigDict(extra="forbid")
    final_cost: str
    final_working_days: float
    cost_calibration_envelope: list[str]
    days_calibration_envelope: list[float]
    research_only: Literal[True] = True


class ResearchReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["prediction-research/1.0.0"] = "prediction-research/1.0.0"
    engine_version: Literal["baseline-log-ols/1.0.0"] = "baseline-log-ols/1.0.0"
    dataset_hash: str = Field(pattern="^[a-f0-9]{64}$")
    dataset_kind: Literal["historical", "synthetic"]
    currency: str
    hours_per_working_day: float
    forecast_input: ForecastPoint | None
    status: Literal["evaluated", "unsupported"]
    reason: str | None
    partition_counts: dict[str, int]
    project_counts: dict[str, int]
    metrics: list[TargetMetrics]
    model_parameters: dict
    forecast: ResearchForecast | None
    limitations: list[str]
    persisted: Literal[False] = False
    authoritative: Literal[False] = False
    content_hash: str = Field(pattern="^[a-f0-9]{64}$")
